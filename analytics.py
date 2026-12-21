from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import get_close_matches

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process

from validation import (
    DEPT_CODE,
    MONTHS_ID,
    PROBATION_DAYS,
    TENURE_BANDS,
    fmt_date,
    name_key,
    norm_text,
)


def tenure_text(months: int) -> str:
    return (
        "< 1 bln"
        if months < 1
        else (f"{months} bln" if months < 12 else f"{months // 12} th {months % 12} bln")
    )


def months_between(joined: date, today: date) -> int:
    months = (today.year - joined.year) * 12 + today.month - joined.month - (today.day < joined.day)
    return max(months, 0)


def enrich(df: pd.DataFrame, today: date) -> pd.DataFrame:
    """Tambahkan kolom turunan (masa kerja, pita masa kerja, kunci pencarian)."""
    out = df.copy()
    for key, default in {
        "contract": "Belum tercatat",
        "exited": None,
        "contract_end": None,
        "version": 1,
    }.items():
        if key not in out:
            out[key] = default
    out["joined_dt"] = pd.to_datetime(out["joined"], errors="coerce")
    t = pd.Timestamp(today)

    out["exit_dt"] = pd.to_datetime(out.exited, errors="coerce")
    out["end_dt"] = pd.to_datetime(out.contract_end, errors="coerce")
    out["is_active"] = out.status.eq("Aktif") & out.joined_dt.le(t)
    end = out.exit_dt.where(out.status.eq("Nonaktif"), t)
    months = (
        (end.dt.year - out.joined_dt.dt.year) * 12
        + end.dt.month
        - out.joined_dt.dt.month
        - (end.dt.day < out.joined_dt.dt.day).astype(int)
    )
    out["tenure_months"] = months.where(out.joined_dt.le(t)).clip(lower=0)
    out["tenure_years"] = out.tenure_months / 12
    out["tenure_label"] = out.tenure_months.map(
        lambda m: tenure_text(int(m)) if pd.notna(m) else "Belum diketahui"
    )
    out.loc[out.joined_dt.gt(t), "tenure_label"] = "Belum mulai"
    out["tenure_band"] = pd.cut(out.tenure_months, [-1, 11, 35, 59, 10**6], labels=TENURE_BANDS)
    out["match_name"] = out.name.map(name_key)
    out["join_year"] = out.joined_dt.dt.year
    out["s_id"] = out["employee_id"].map(norm_text)
    out["s_name"] = out["name"].map(norm_text)
    out["s_pos"] = out["position"].map(norm_text)
    out["s_dept"] = out["department"].map(norm_text)
    out["s_blob"] = (out["s_id"] + " " + out["s_name"] + " " + out["s_pos"] + " " + out["s_dept"]).str.strip()
    return out


# ---- pencarian cerdas -------------------------------------------------------
def search_employees(df: pd.DataFrame, query: str) -> tuple[pd.DataFrame, str]:
    """Pencarian multi-kata dengan peringkat relevansi dan toleransi salah ketik.

    Tahap 1 (cepat, vektor): setiap kata harus cocok di ID/nama/jabatan/departemen; skor
    tertinggi untuk ID persis, lalu awalan ID, awal kata nama, dan seterusnya.
    Tahap 2 (hanya bila tahap 1 kosong): cocokkan setiap kata ke kosakata data dengan
    kemiripan teks, sehingga 'Rina Wulandri' tetap menemukan 'Rina Wulandari'.
    Mengembalikan (hasil terurut, mode) dengan mode: all | exact | fuzzy.
    """
    q = norm_text(query)
    if not q or df.empty:
        return df, "all"
    tokens = q.split()
    n = len(df)
    per_token = []
    for t in tokens:
        score = np.zeros(n)
        for column, mode, weight in (
            ("s_id", "eq", 100),
            ("s_id", "start", 70),
            ("s_name", "word", 55),
            ("s_name", "in", 40),
            ("s_id", "in", 35),
            ("s_pos", "in", 20),
            ("s_dept", "in", 15),
        ):
            col = df[column]
            if mode == "eq":
                hit = (col == t).to_numpy()
            elif mode == "start":
                hit = col.str.startswith(t).to_numpy()
            elif mode == "word":
                hit = col.str.contains(r"(?:^| )" + re.escape(t), regex=True).to_numpy()
            else:
                hit = col.str.contains(t, regex=False).to_numpy()
            score = np.maximum(score, hit * weight)
        per_token.append(score)
    matrix = np.vstack(per_token)
    mask = (matrix > 0).all(axis=0)
    if mask.any():
        total = matrix.sum(axis=0) + 200 * (df["s_id"] == q).to_numpy()
        hit = df[mask].assign(_score=total[mask])
        return hit.sort_values(["_score", "name"], ascending=[False, True]).drop(columns="_score"), "exact"
    vocab = sorted({w for blob in df["s_blob"] for w in blob.split()})
    keep = np.ones(n, dtype=bool)
    for t in tokens:
        near = get_close_matches(t, vocab, n=6, cutoff=0.74)
        if not near:
            return df.iloc[0:0], "fuzzy"
        pattern = r"(?:^| )(?:" + "|".join(map(re.escape, near)) + r")(?: |$)"
        keep &= df["s_blob"].str.contains(pattern, regex=True).to_numpy()
    return df[keep], "fuzzy"


def similar_employees(df: pd.DataFrame, name: str, threshold: float = 0.86, limit: int = 4) -> list[dict]:

    key = name_key(name)
    if not key or df.empty:
        return []
    hits = process.extract(
        key, df.match_name.tolist(), scorer=fuzz.ratio, score_cutoff=threshold * 100, limit=limit
    )
    return [
        dict(ratio=score / 100, id=r.employee_id, name=r["name"], department=r.department)
        for _, score, index in hits
        for r in [df.iloc[index]]
    ]


SORT_OPTIONS = {
    "Terbaru masuk": ("joined_dt", False),
    "Terlama masuk": ("joined_dt", True),
    "Nama A–Z": ("name", True),
    "ID Karyawan": ("employee_id", True),
    "Masa kerja terlama": ("tenure_months", False),
}


def sort_frame(df: pd.DataFrame, option: str) -> pd.DataFrame:
    if option not in SORT_OPTIONS:  # 'Paling relevan': pertahankan urutan hasil pencarian
        return df
    column, ascending = SORT_OPTIONS[option]
    return df.sort_values([column, "employee_id"], ascending=[ascending, True], kind="stable")


# ---- ringkasan angka --------------------------------------------------------
def compute_kpis(df: pd.DataFrame, today: date) -> dict:
    t = pd.Timestamp(today)
    active = df[df["is_active"]]
    last = int(((df["joined_dt"] > t - pd.Timedelta(days=90)) & (df["joined_dt"] <= t)).sum())
    prev = int(
        (
            (df["joined_dt"] > t - pd.Timedelta(days=180)) & (df["joined_dt"] <= t - pd.Timedelta(days=90))
        ).sum()
    )
    return {
        "total": len(df),
        "active": len(active),
        "inactive": int(df.status.eq("Nonaktif").sum()),
        "future": int(df.joined_dt.gt(t).sum()),
        "depts": int(df["department"].nunique()),
        "new90": last,
        "prev90": prev,
        "avg_tenure": float(active["tenure_years"].mean()) if len(active) else 0.0,
        "junior_share": float((active["tenure_months"] < 12).mean()) if len(active) else 0.0,
    }


def missing_exits(df):
    return int((df.status.eq("Nonaktif") & df.exit_dt.isna()).sum())


def workforce(df, today, days=365):
    # Tanggal keluar adalah tanggal efektif berhenti, bukan hari kerja terakhir.
    start = pd.Timestamp(today) - pd.Timedelta(days=days - 1)
    t = pd.Timestamp(today)
    before = df.joined_dt.lt(start) & (df.exit_dt.isna() | df.exit_dt.ge(start))
    n = int(before.sum())
    active = int(df.is_active.sum())
    exits = int(df.exit_dt.between(start, t).sum())
    kept = int((before & df.is_active).sum())
    unknown = missing_exits(df)
    return dict(
        start=start.date(),
        opening=None if unknown else n,
        closing=active,
        exits=exits,
        missing=unknown,
        turnover=None if unknown or not (n + active) else 200 * exits / (n + active),
        retention=None if unknown or not n else 100 * kept / n,
    )


def monthly_trend(df, today, months=12):
    periods = pd.period_range(end=pd.Period(today, "M"), periods=months, freq="M")
    ends = [min(p.end_time, pd.Timestamp(today)) for p in periods]
    head = (
        []
        if missing_exits(df)
        else [int((df.joined_dt.le(d) & (df.exit_dt.isna() | df.exit_dt.gt(d))).sum()) for d in ends]
    )
    new = [int(df.joined_dt.between(p.start_time, d).sum()) for p, d in zip(periods, ends)]
    return head, new


def hiring_series(df, today, freq):
    t = pd.Timestamp(today)

    def counts(col):
        valid = df.loc[df[col].le(t), col]
        if valid.empty:
            return pd.Series(dtype="int64", index=pd.DatetimeIndex([]))
        return valid.value_counts().resample(freq).sum()

    hires = counts("joined_dt")
    full = pd.date_range(hires.index.min(), t, freq=freq) if len(hires) else pd.DatetimeIndex([])
    out = pd.DataFrame(
        {"masuk": hires.reindex(full, fill_value=0), "keluar": counts("exit_dt").reindex(full, fill_value=0)}
    )
    if not missing_exits(df):
        out["aktif"] = (out.masuk - out.keluar).cumsum()
    out["periode"] = [
        str(d.year)
        if freq == "YS"
        else f"K{d.quarter} {d.year}"
        if freq == "QS"
        else f"{MONTHS_ID[d.month - 1][:3]} {d.year}"
        for d in full
    ]
    return out.rename_axis("period").reset_index()


def build_insights(df: pd.DataFrame, today: date, issues=None, agenda=None) -> list[tuple[str, str]]:
    """Mesin aturan sederhana yang menerjemahkan angka menjadi temuan yang bisa ditindaklanjuti."""
    if df.empty:
        return []
    out: list[tuple[str, str]] = []
    k = compute_kpis(df, today)
    sizes = df.groupby("department").size().sort_values(ascending=False)
    out.append(
        (
            "info",
            f"{sizes.index[0]} adalah departemen terbesar dengan {sizes.iloc[0]} karyawan "
            f"({sizes.iloc[0] / len(df):.0%} dari total).",
        )
    )
    g = df.groupby("department").agg(
        total=("status", "size"), off=("status", lambda s: int(s.eq("Nonaktif").sum()))
    )
    g = g[g["total"] >= 4]  # hindari rasio menyesatkan dari departemen yang sangat kecil
    if not g.empty:
        g["ratio"] = g["off"] / g["total"]
        worst = g.sort_values("ratio", ascending=False).iloc[0]
        if worst["ratio"] >= 0.2:
            out.append(
                (
                    "warn",
                    f"Rasio nonaktif tertinggi ada di {worst.name}: {int(worst['off'])} dari "
                    f"{int(worst['total'])} karyawan ({worst['ratio']:.0%}). Tinjau penyebab pergantian.",
                )
            )
        else:
            out.append(("ok", "Rasio karyawan nonaktif di setiap departemen masih di bawah 20%."))
    if k["new90"] or k["prev90"]:
        verb = "naik" if k["new90"] > k["prev90"] else ("turun" if k["new90"] < k["prev90"] else "stabil")
        out.append(
            (
                "ok" if verb != "turun" else "info",
                f"Rekrutmen {verb}: {k['new90']} karyawan masuk dalam 90 hari terakhir "
                f"dibanding {k['prev90']} pada 90 hari sebelumnya.",
            )
        )
    if k["junior_share"] >= 0.3:
        out.append(
            (
                "info",
                f"{k['junior_share']:.0%} karyawan aktif belum genap 1 tahun. "
                "Pertimbangkan program onboarding dan mentoring.",
            )
        )
    if agenda is None:
        agenda = build_agenda(df, today, 30)
    soon = len(agenda["probation"])
    if soon:
        out.append(
            (
                "warn",
                f"{soon} karyawan akan menyelesaikan masa percobaan dalam 30 hari. Siapkan evaluasi kinerja.",
            )
        )
    if issues is None:
        issues = find_quality_issues(df, today)
    if len(issues):
        urgent = int((issues["Prioritas"] == "Perlu tindakan").sum())
        out.append(
            (
                "warn" if urgent else "info",
                f"{len(issues)} temuan kualitas data"
                + (f", {urgent} di antaranya perlu tindakan" if urgent else "")
                + ". Lihat menu Analitik HR.",
            )
        )
    else:
        out.append(("ok", "Tidak ada temuan kualitas data. Data siap dipakai untuk pelaporan."))
    return out


# ---- agenda HR --------------------------------------------------------------
def next_anniversary(joined: date, today: date) -> date:
    def on_year(year: int) -> date:
        try:
            return joined.replace(year=year)
        except ValueError:  # 29 Februari pada tahun non-kabisat
            return date(year, 2, 28)

    candidate = on_year(today.year)
    return candidate if candidate >= today else on_year(today.year + 1)


def _in_days(days: int) -> str:
    return "Hari ini" if days == 0 else f"{days} hari lagi"


def build_agenda(df: pd.DataFrame, today: date, horizon: int) -> dict[str, pd.DataFrame]:
    """Agenda kontrak, hari jadi kerja, akhir masa percobaan, dan tanggal mulai."""
    anniversaries, probation, starting = [], [], []
    contracts = []
    for r in df[df.status.eq("Aktif")].itertuples():
        if pd.notna(r.end_dt) and 0 <= (r.end_dt.date() - today).days <= horizon:
            days = (r.end_dt.date() - today).days
            contracts.append(
                {
                    "Nama": r.name,
                    "Departemen": r.department,
                    "Kontrak": r.contract,
                    "Berakhir": r.end_dt.date(),
                    "Waktu": _in_days(days),
                    "_d": days,
                }
            )
        joined = r.joined_dt.date()
        if joined > today:
            if (joined - today).days <= horizon:
                starting.append(
                    {
                        "Nama": r.name,
                        "Departemen": r.department,
                        "Jabatan": r.position,
                        "Mulai bekerja": joined,
                        "Waktu": _in_days((joined - today).days),
                    }
                )
            continue
        nxt = next_anniversary(joined, today)
        if nxt.year - joined.year >= 1 and (nxt - today).days <= horizon:
            anniversaries.append(
                {
                    "Nama": r.name,
                    "Departemen": r.department,
                    "Tanggal": nxt,
                    "Waktu": _in_days((nxt - today).days),
                    "Masa kerja": f"{nxt.year - joined.year} tahun",
                    "_d": (nxt - today).days,
                }
            )
        end = joined + timedelta(days=PROBATION_DAYS)
        if r.contract == "PKWTT" and 0 <= (end - today).days <= horizon:
            probation.append(
                {
                    "Nama": r.name,
                    "Departemen": r.department,
                    "Jabatan": r.position,
                    "Masa percobaan berakhir": end,
                    "Waktu": _in_days((end - today).days),
                    "_d": (end - today).days,
                }
            )

    def frame(rows, sort_key, cols):
        out = pd.DataFrame(rows)
        if out.empty:
            return pd.DataFrame(columns=cols)
        return out.sort_values(sort_key).drop(columns=["_d"], errors="ignore").reset_index(drop=True)

    return {
        "contracts": frame(contracts, "_d", ["Nama", "Departemen", "Kontrak", "Berakhir", "Waktu"]),
        "anniversary": frame(anniversaries, "_d", ["Nama", "Departemen", "Tanggal", "Waktu", "Masa kerja"]),
        "probation": frame(
            probation, "_d", ["Nama", "Departemen", "Jabatan", "Masa percobaan berakhir", "Waktu"]
        ),
        "starting": frame(
            starting, "Mulai bekerja", ["Nama", "Departemen", "Jabatan", "Mulai bekerja", "Waktu"]
        ),
    }


# ---- kualitas data ----------------------------------------------------------
def position_variants(df: pd.DataFrame) -> list[dict]:
    """Kelompokkan jabatan yang sama tetapi ditulis berbeda ('Staff', 'staff ', 'STAFF')
    dan tentukan penulisan baku = bentuk terbanyak (seri: yang berawalan huruf kapital)."""
    groups = []
    mask = df.groupby("s_pos")["position"].transform("nunique").gt(1)
    for _, g in df.loc[mask].groupby("s_pos"):
        counts = g["position"].value_counts()
        if len(counts) < 2:
            continue
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], not kv[0][:1].isupper(), kv[0]))
        canonical = ranked[0][0]
        variants = [v for v, _ in ranked[1:]]
        hit = g[g["position"].isin(variants)]
        groups.append(
            {
                "canonical": canonical,
                "variants": variants,
                "count": len(hit),
                "ids": hit["employee_id"].tolist(),
                "names": hit["name"].tolist(),
                "versions": dict(zip(hit.employee_id, hit.version)),
            }
        )
    return groups


ISSUE_ORDER = {"Perlu tindakan": 0, "Tinjau": 1, "Info": 2}
ISSUE_COLUMNS = ["Prioritas", "Jenis", "ID Karyawan", "Nama", "Keterangan"]


def find_quality_issues(
    df: pd.DataFrame, today: date, window: int = 5, threshold: float = 0.9, departments=None
) -> pd.DataFrame:
    """Periksa data dengan aturan: nama identik, nama mirip (sorted-neighbourhood per departemen,
    jadi hampir O(n log n) bukan O(n²)), jabatan tidak seragam, tanggal mendatang, status nonaktif
    pada karyawan yang sangat baru, dan awalan ID yang tidak cocok dengan departemen."""
    rows: list[dict] = []

    def add(level, kind, ids, name, note):
        rows.append({"Prioritas": level, "Jenis": kind, "ID Karyawan": ids, "Nama": name, "Keterangan": note})

    if df.empty:
        return pd.DataFrame(columns=ISSUE_COLUMNS)

    keys = df.match_name
    candidates = df.assign(_key=keys)
    cols = ["_key", "department", "joined"]
    duplicated = candidates.duplicated(cols, keep=False) & keys.ne("")
    for _, g in candidates.loc[duplicated].groupby(cols, sort=False):
        add(
            "Tinjau",
            "Nama identik",
            ", ".join(g.employee_id),
            g.name.iloc[0],
            f"{len(g)} entri dengan nama setara, departemen dan tanggal masuk yang sama. Verifikasi identitas.",
        )
    # Batasi pembandingan nama mirip ke departemen yang sama dan tanggal masuk berdekatan.
    ordered = candidates.sort_values(["department", "_key", "joined"])
    records = list(
        zip(
            ordered.department,
            ordered._key,
            ordered.joined_dt.to_numpy(dtype="datetime64[D]").astype("int64").tolist(),
            ordered.employee_id,
            ordered.name,
        )
    )
    for i, (dept, k1, d1, e1, n1) in enumerate(records):
        for dep, k2, d2, e2, n2 in records[i + 1 : i + 1 + window]:
            if dept != dep:
                break
            if k1 == k2 or abs(d2 - d1) > 30:
                continue
            ratio = fuzz.ratio(k1, k2) / 100
            if ratio >= threshold:
                add(
                    "Tinjau",
                    "Nama mirip",
                    f"{e1}, {e2}",
                    f"{n1} / {n2}",
                    f"Kemiripan {ratio:.0%} di {dept}, selisih masuk ≤ 30 hari.",
                )
    for r in df[df.status.eq("Nonaktif") & df.exit_dt.isna()].itertuples():
        add(
            "Perlu tindakan",
            "Tanggal keluar kosong",
            r.employee_id,
            r.name,
            "Lengkapi tanggal keluar agar masa kerja dan retensi dapat dihitung.",
        )
    for r in df[df.is_active & df.end_dt.lt(pd.Timestamp(today))].itertuples():
        add(
            "Perlu tindakan",
            "Kontrak lewat",
            r.employee_id,
            r.name,
            "Periksa perpanjangan kontrak atau status keluar.",
        )
    CODE_DEPT = {code: name for name, code in (departments or DEPT_CODE).items()}
    for grp in position_variants(df):
        more = " dan lainnya" if grp["count"] > 3 else ""
        add(
            "Perlu tindakan",
            "Penulisan jabatan",
            ", ".join(grp["ids"][:3]) + more,
            ", ".join(grp["names"][:3]) + more,
            f"Ditulis '{', '.join(grp['variants'])}'. Seragamkan menjadi '{grp['canonical']}'.",
        )
    t = pd.Timestamp(today)
    for r in df[df["joined_dt"] > t].itertuples():
        add(
            "Info",
            "Tanggal masuk mendatang",
            r.employee_id,
            r.name,
            f"Mulai {fmt_date(r.joined_dt.date())}. Status saat ini {r.status}.",
        )
    for r in df[
        (~df["is_active"]) & (df["joined_dt"] >= t - pd.Timedelta(days=30)) & (df["joined_dt"] <= t)
    ].itertuples():
        add(
            "Perlu tindakan",
            "Status mencurigakan",
            r.employee_id,
            r.name,
            "Nonaktif padahal baru bergabung kurang dari 30 hari. Periksa kemungkinan salah input.",
        )
    for r in df.itertuples():
        m = re.match(r"^([A-Z][A-Z0-9]{1,7})-\d+$", r.employee_id)
        if m and m.group(1) in CODE_DEPT and CODE_DEPT[m.group(1)] != r.department:
            add(
                "Perlu tindakan",
                "Awalan ID tidak cocok",
                r.employee_id,
                r.name,
                f"Awalan {m.group(1)} milik {CODE_DEPT[m.group(1)]}, tetapi departemennya {r.department}.",
            )
    out = pd.DataFrame(rows, columns=ISSUE_COLUMNS)
    out["_o"] = out["Prioritas"].map(ISSUE_ORDER)
    return out.sort_values(["_o", "Jenis"], kind="stable").drop(columns="_o").reset_index(drop=True)
