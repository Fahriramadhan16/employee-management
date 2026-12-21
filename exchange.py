from __future__ import annotations

import re
from io import BytesIO

import pandas as pd

from validation import (
    COLS,
    FIELD_LABEL,
    FIELDS,
    HEADER_ALIASES,
    MAX_IMPORT_ROWS,
    REQUIRED,
    _s,
    clean_record,
    error_text,
    norm_text,
    num,
    today_wib,
)


def squash(header) -> str:
    return norm_text(header).replace(" ", "")


def map_headers(columns) -> dict:
    """Petakan judul kolom file (huruf bebas, sinonim) ke nama kolom baku."""
    mapping: dict[str, str] = {}
    for column in columns:
        key = squash(column)
        for canonical, aliases in HEADER_ALIASES.items():
            if key in aliases and canonical not in mapping.values():
                mapping[column] = canonical
                break
    return mapping


def read_upload(uploaded) -> pd.DataFrame:
    data = uploaded.getvalue()
    if len(data) > 12 * 1024**2:
        raise ValueError("Maksimal 12 MB.")
    if uploaded.name.lower().endswith(".xlsx"):
        from zipfile import ZipFile

        with ZipFile(BytesIO(data)) as archive:
            if sum(it.file_size for it in archive.infolist()) > 64 * 1024**2:
                raise ValueError("Isi Excel terlalu besar.")
        return pd.read_excel(BytesIO(data), dtype=str, nrows=MAX_IMPORT_ROWS + 1, engine="openpyxl").fillna(
            ""
        )
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp1252"):
        try:  # sep=None: deteksi otomatis koma / titik koma (umum pada Excel Indonesia)
            return pd.read_csv(
                BytesIO(data),
                dtype=str,
                nrows=MAX_IMPORT_ROWS + 1,
                keep_default_na=False,
                sep=None,
                engine="python",
                encoding=encoding,
            )
        except UnicodeDecodeError as error:
            last_error = error
        except Exception:
            return pd.read_csv(
                BytesIO(data), dtype=str, nrows=MAX_IMPORT_ROWS + 1, keep_default_na=False, encoding=encoding
            )
    raise ValueError(f"Encoding file tidak dikenali: {last_error}")


def plan_import(raw: pd.DataFrame, existing: dict, departments=None, today=None) -> list[dict]:
    """Validasi seluruh baris SEBELUM menulis apa pun.

    Tiap baris berstatus 'new', 'exists' (ID sudah ada di basis data), atau 'error'.
    ID ganda di dalam file juga terdeteksi. `existing` memetakan ID huruf besar ke baris saat pratinjau.
    """
    today = today or today_wib()
    mapping = map_headers(raw.columns)
    missing = [FIELD_LABEL[c] for c in REQUIRED if c not in mapping.values()]
    if missing:
        raise ValueError(
            "Kolom belum tersedia: "
            + ", ".join(missing)
            + ". Kolom yang terbaca: "
            + (", ".join(map(str, raw.columns)) or "(kosong)")
        )
    if len(raw) > MAX_IMPORT_ROWS:
        raise ValueError(f"Maksimum {num(MAX_IMPORT_ROWS)} baris per impor.")
    plan, seen = [], {}
    for line, row in enumerate(raw.to_dict("records"), start=2):
        values = {canonical: row[column] for column, canonical in mapping.items()}
        if not any(_s(v).strip() for v in values.values()):
            continue  # lewati baris kosong
        previous = existing.get(re.sub(r"\s+", "-", _s(values.get("employee_id")).strip()).upper())
        if previous:
            for c in COLS[len(REQUIRED) :]:
                if c not in values:
                    values[c] = previous[c]
        rec, errors, notes = clean_record(values, departments=departments, today=today)
        state, db_id = "new", None
        if not errors:
            key = rec["employee_id"]
            if key in seen:
                errors.append(
                    ("employee_id", "invalid", f"ID duplikat dengan baris {seen[key]} di dalam file.")
                )
            else:
                seen[key] = line
                if key in existing:
                    state, db_id = "exists", existing[key]["employee_id"]
                    if previous.get("deleted_at"):
                        errors.append(
                            ("employee_id", "invalid", "ID ada di Sampah. Pulihkan terlebih dahulu.")
                        )
                    rec["employee_id"] = db_id
        if errors:
            state = "error"
        plan.append(
            {
                "row": line,
                "rec": rec,
                "state": state,
                "errors": errors,
                "notes": notes,
                "db_id": db_id,
                "version": previous["version"] if previous else None,
            }
        )
    if not plan:
        raise ValueError("File tidak berisi baris data.")
    return plan


STATE_LABEL = {"new": "Baru", "exists": "ID sudah ada", "error": "Ditolak"}


def plan_report(plan: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Baris": p["row"],
                "ID Karyawan": p["rec"]["employee_id"],
                "Nama": p["rec"]["name"],
                "Departemen": p["rec"]["department"],
                "Hasil": STATE_LABEL[p["state"]],
                "Catatan": error_text(p["errors"]) if p["errors"] else "; ".join(p["notes"]),
            }
            for p in plan
        ]
    )


def safe_export(df: pd.DataFrame) -> pd.DataFrame:
    """Cegah injeksi rumus: teks yang diawali = + - @ diberi apostrof di depan."""
    out = df.copy()
    for col in out.columns:
        out[col] = out[col].map(
            lambda x: "'" + x if isinstance(x, str) and x.startswith(("=", "+", "-", "@", "\t", "\r")) else x
        )
    return out


def excel_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    """Tulis beberapa sheet bergaya: header berwarna, filter, freeze panes, lebar kolom otomatis."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    buffer = BytesIO()
    header_fill = PatternFill("solid", fgColor="17304F")
    thin = Side(style="thin", color="DCE3EE")
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for title, frame in sheets.items():
            frame = frame.copy()
            for field in ("Tanggal Masuk", "Tanggal Keluar", "Akhir Kontrak"):
                if field not in frame.columns:
                    continue  # tulis sebagai tanggal sungguhan, bukan teks
                frame[field] = pd.to_datetime(frame[field], errors="coerce").dt.date
            safe_export(frame).to_excel(writer, index=False, sheet_name=title)
            ws = writer.sheets[title]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            ws.row_dimensions[1].height = 24
            for idx, column in enumerate(frame.columns, start=1):
                longest = max([len(str(column))] + [len(_s(v)) for v in frame[column].head(500)])
                ws.column_dimensions[get_column_letter(idx)].width = min(max(longest + 3, 12), 52)
                for cell in ws[get_column_letter(idx)]:
                    cell.border = Border(bottom=thin)
                    if cell.row == 1:
                        cell.fill, cell.font = header_fill, Font(bold=True, color="FFFFFF")
                        cell.alignment = Alignment(vertical="center")
                    elif column in ("Tanggal Masuk", "Tanggal Keluar", "Akhir Kontrak"):
                        cell.number_format = "DD/MM/YYYY"
    return buffer.getvalue()


def template_bytes(departments) -> bytes:
    sample = pd.DataFrame(
        [
            [
                "EMP-001",
                "Contoh Karyawan",
                departments[0],
                "Software Engineer",
                "2026-01-05",
                "Aktif",
                None,
                "PKWTT",
                None,
            ],
            [
                "EMP-002",
                "Contoh Karyawan Dua",
                departments[-1],
                "Accountant",
                "2026-02-12",
                "Aktif",
                None,
                "PKWT",
                "2027-02-11",
            ],
        ],
        columns=FIELDS,
    )
    guide = pd.DataFrame(
        {
            "Kolom": FIELDS,
            "Aturan": [
                "Unik. Huruf, angka, dan tanda - _ . / (contoh: FIN-014).",
                "Nama lengkap, 2–120 karakter.",
                "Salah satu: "
                + ", ".join(departments)
                + ". Sinonim seperti Keuangan atau SDM ikut dikenali.",
                "Nama jabatan, 2–120 karakter.",
                "YYYY-MM-DD atau DD/MM/YYYY. Contoh: 2026-01-05.",
                "Aktif atau Nonaktif.",
                "Wajib untuk Nonaktif, kosong untuk Aktif.",
                "PKWT, PKWTT, Magang atau Belum tercatat.",
                "Wajib untuk PKWT. Kosong untuk PKWTT.",
            ],
        }
    )
    return excel_bytes({"Karyawan": sample, "Panduan": guide})


def export_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = df[COLS].rename(columns=FIELD_LABEL)
    return out


def department_summary(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(
            columns=[
                "Departemen",
                "Total",
                "Aktif",
                "Nonaktif",
                "Belum mulai",
                "% Aktif",
                "Rata-rata masa kerja aktif (tahun)",
            ]
        )
    rows = []
    for dept, g in df.groupby("department"):
        active = g[g["is_active"]]
        rows.append(
            {
                "Departemen": dept,
                "Total": len(g),
                "Aktif": len(active),
                "Nonaktif": int(g.status.eq("Nonaktif").sum()),
                "Belum mulai": int(g.status.eq("Aktif").sum() - len(active)),
                "% Aktif": round(len(active) / len(g) * 100, 1),
                "Rata-rata masa kerja aktif (tahun)": round(active["tenure_years"].mean(), 1)
                if len(active)
                else 0.0,
            }
        )
    return pd.DataFrame(rows).sort_values("Total", ascending=False).reset_index(drop=True)
