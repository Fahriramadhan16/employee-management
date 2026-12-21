from __future__ import annotations

import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from difflib import get_close_matches
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

WIB = ZoneInfo("Asia/Jakarta")


def now_wib():
    return datetime.now(WIB)


def today_wib():
    return now_wib().date()


APP_NAME = "Employee Management"
COMPANY = os.getenv("EMP_COMPANY", "").strip() or APP_NAME
DEPTS = ["IT", "HR", "Finance", "Operations", "Logistics", "Procurement", "Maintenance", "Administration"]
STATUSES = ["Aktif", "Nonaktif"]
FIELDS = ["ID Karyawan", "Nama", "Departemen", "Jabatan", "Tanggal Masuk", "Status"]
COLS = ["employee_id", "name", "department", "position", "joined", "status"]


DEPT_CODE = {
    "IT": "IT",
    "HR": "HR",
    "Finance": "FIN",
    "Operations": "OPS",
    "Logistics": "LOG",
    "Procurement": "PRC",
    "Maintenance": "MNT",
    "Administration": "ADM",
}

DEPT_COLOR = {
    "IT": "#2f6db5",
    "HR": "#8a5cb8",
    "Finance": "#1f7a5c",
    "Operations": "#c9831f",
    "Logistics": "#1c8fa3",
    "Procurement": "#b8527a",
    "Maintenance": "#66788c",
    "Administration": "#4a5fc1",
}
# Sinonim yang sering muncul pada file Excel berbahasa Indonesia (kunci sudah dinormalisasi).
DEPT_ALIAS = {
    "sdm": "HR",
    "hrd": "HR",
    "human resource": "HR",
    "human resources": "HR",
    "personalia": "HR",
    "keuangan": "Finance",
    "akuntansi": "Finance",
    "accounting": "Finance",
    "operasional": "Operations",
    "operasi": "Operations",
    "produksi": "Operations",
    "logistik": "Logistics",
    "gudang": "Logistics",
    "pengadaan": "Procurement",
    "purchasing": "Procurement",
    "pembelian": "Procurement",
    "pemeliharaan": "Maintenance",
    "perawatan": "Maintenance",
    "teknik": "Maintenance",
    "administrasi": "Administration",
    "admin": "Administration",
    "umum": "Administration",
    "general affairs": "Administration",
    "ga": "Administration",
    "ti": "IT",
    "teknologi informasi": "IT",
    "information technology": "IT",
}
STATUS_ALIAS = {
    "aktif": "Aktif",
    "active": "Aktif",
    "ya": "Aktif",
    "y": "Aktif",
    "1": "Aktif",
    "true": "Aktif",
    "nonaktif": "Nonaktif",
    "non aktif": "Nonaktif",
    "tidak aktif": "Nonaktif",
    "inactive": "Nonaktif",
    "resign": "Nonaktif",
    "keluar": "Nonaktif",
    "0": "Nonaktif",
    "false": "Nonaktif",
}
HEADER_ALIASES = {
    "employee_id": ["idkaryawan", "id", "employeeid", "empid", "nip", "kodekaryawan"],
    "name": ["nama", "namalengkap", "namakaryawan", "name", "employeename"],
    "department": ["departemen", "department", "dept", "divisi", "bagian", "unitkerja"],
    "position": ["jabatan", "posisi", "position", "title", "jobtitle"],
    "joined": ["tanggalmasuk", "tglmasuk", "tanggalbergabung", "joined", "joindate", "tmt"],
    "status": ["status", "statuskaryawan", "statuskerja"],
}
TENURE_BANDS = ["< 1 tahun", "1–3 tahun", "3–5 tahun", "≥ 5 tahun"]
PROBATION_DAYS = 90  # asumsi masa percobaan untuk agenda HR
MAX_IMPORT_ROWS = 10_000
MIN_DATE = date(1970, 1, 1)
ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{1,59}$")
MONTHS_ID = [
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]
MONTH_TO_EN = {
    "januari": "January",
    "februari": "February",
    "maret": "March",
    "mei": "May",
    "juni": "June",
    "juli": "July",
    "agustus": "August",
    "oktober": "October",
    "desember": "December",
    "agu": "Aug",
    "agt": "Aug",
    "okt": "Oct",
    "des": "Dec",
}

POSITION_CATALOG = {
    "IT": ["Software Engineer", "IT Support", "System Administrator", "Data Analyst", "IT Manager"],
    "HR": ["HR Officer", "Recruiter", "Payroll Specialist", "Training Coordinator", "HR Manager"],
    "Finance": ["Accountant", "Finance Staff", "Tax Officer", "Budget Analyst", "Finance Manager"],
    "Operations": ["Operations Staff", "Production Supervisor", "Quality Control", "Operations Manager"],
    "Logistics": ["Warehouse Staff", "Logistics Coordinator", "Fleet Coordinator", "Logistics Supervisor"],
    "Procurement": ["Procurement Officer", "Purchasing Staff", "Vendor Relations", "Procurement Manager"],
    "Maintenance": ["Technician", "Facility Staff", "Maintenance Engineer", "Maintenance Supervisor"],
    "Administration": [
        "Administration Staff",
        "Document Controller",
        "Receptionist",
        "Secretary",
        "Office Manager",
    ],
}
FIRST_NAMES = [
    "Adi",
    "Agus",
    "Ahmad",
    "Aldi",
    "Andini",
    "Anisa",
    "Arif",
    "Ayu",
    "Bagas",
    "Bayu",
    "Budi",
    "Cahya",
    "Citra",
    "Dedi",
    "Dewi",
    "Dian",
    "Dimas",
    "Eko",
    "Elisa",
    "Fajar",
    "Farah",
    "Gita",
    "Hendra",
    "Indah",
    "Irfan",
    "Joko",
    "Kartika",
    "Laras",
    "Maya",
    "Mega",
    "Nadia",
    "Nanda",
    "Novi",
    "Putri",
    "Rafi",
    "Rahmat",
    "Rani",
    "Reza",
    "Rina",
    "Sari",
    "Siti",
    "Tegar",
    "Utami",
    "Wahyu",
    "Yoga",
    "Yulia",
]
LAST_NAMES = [
    "Pratama",
    "Saputra",
    "Wijaya",
    "Santoso",
    "Hidayat",
    "Kurniawan",
    "Lestari",
    "Permata",
    "Nugroho",
    "Setiawan",
    "Rahmawati",
    "Wulandari",
    "Firmansyah",
    "Maulana",
    "Ramadhan",
    "Susanto",
    "Purnama",
    "Anggraini",
    "Syahputra",
    "Hakim",
    "Gunawan",
    "Utomo",
    "Handayani",
    "Siregar",
    "Nasution",
    "Lubis",
    "Simanjuntak",
    "Harahap",
    "Pane",
    "Damanik",
]


REQUIRED = COLS.copy()
COLS += ["exited", "contract", "contract_end"]
FIELDS += ["Tanggal Keluar", "Jenis Kontrak", "Akhir Kontrak"]
FIELD_LABEL = dict(zip(COLS, FIELDS))
HEADER_ALIASES.update(
    exited=["exited", "tanggalkeluar", "tglkeluar", "exitdate"],
    contract=["contract", "jeniskontrak", "kontrak"],
    contract_end=["akhirkontrak", "contractend", "tanggalberakhirkontrak", "tanggalakhirkontrak"],
)
CONTRACTS = ["Belum tercatat", "PKWTT", "PKWT", "Magang"]


def _s(value) -> str:
    """Konversi aman ke string: None dan NaN menjadi string kosong."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    return str(value)


def norm_text(value) -> str:
    """Normalisasi untuk pencocokan: huruf kecil, tanpa aksen/tanda baca, spasi tunggal."""
    text = unicodedata.normalize("NFKD", _s(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def name_key(name) -> str:
    """Kunci nama yang tidak peka urutan kata ('Budi Santoso' = 'Santoso Budi')."""
    tokens = norm_text(name).split()
    if len(tokens) > 1 and tokens[0] in {
        "m",
        "muh",
        "mhd",
        "moh",
        "muhamad",
        "mohammad",
        "mohamad",
        "muhammad",
    }:
        tokens[0] = "muhammad"
    return " ".join(sorted(tokens))


def tidy_name(name) -> str:
    """Rapikan spasi; ubah ke Title Case hanya bila semuanya huruf kecil/besar."""
    text = re.sub(r"\s+", " ", _s(name)).strip()
    return text.title() if text and (text.islower() or text.isupper()) else text


def fmt_date(value, short: bool = False) -> str:
    if value is None or pd.isna(value):
        return "-"
    month = MONTHS_ID[value.month - 1]
    return f"{value.day} {month[:3] if short else month} {value.year}"


def num(value: float, digits: int = 0) -> str:
    """Format angka gaya Indonesia: 1.234,5."""
    return f"{value:,.{digits}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def parse_date(value) -> date | None:
    """Baca tanggal dari berbagai format (ISO, DD/MM/YYYY, '5 Januari 2026', sel Excel)."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _s(value).strip()
    if not text or text.lower() in {"nan", "nat", "none"}:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    text = re.sub(r"[T ]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?$", "", text)  # buang bagian jam
    text = re.sub(r"[A-Za-z]+", lambda m: MONTH_TO_EN.get(m.group(0).lower(), m.group(0)), text)
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y/%m/%d",
        "%d/%m/%y",
        "%d-%m-%y",
        "%d %B %Y",
        "%d %b %Y",
        "%B %d, %Y",
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def resolve_department(value, departments=None):
    mapping = departments if departments is not None else DEPT_CODE
    key = norm_text(value)
    if not key:
        return None
    if value in mapping:
        return value
    names = {norm_text(d): d for d in mapping}
    aliases = {k: v for k, v in DEPT_ALIAS.items() if v in mapping}
    if isinstance(mapping, dict):
        aliases.update({norm_text(code): d for d, code in mapping.items()})
    aliases.update(names)
    if key in aliases:
        return aliases[key]
    close = get_close_matches(key, aliases, n=1, cutoff=0.8)
    return aliases[close[0]] if close else None


def resolve_status(value) -> str | None:
    return STATUS_ALIAS.get(norm_text(value))


# =============================================================================
# 3. VALIDASI REKAMAN
# =============================================================================
def clean_record(
    raw: dict, *, keep_id: bool = False, today: date | None = None, departments=None, legacy=False
):
    """Bersihkan dan validasi satu rekaman karyawan.

    Mengembalikan (rekaman, galat, catatan). Galat berupa daftar (kolom, jenis, pesan)
    dengan jenis 'required' atau 'invalid', sehingga SEMUA masalah dilaporkan sekaligus,
    bukan hanya masalah pertama.
    """
    today = today or today_wib()
    errors: list[tuple[str, str, str]] = []
    notes: list[str] = []

    eid = _s(raw.get("employee_id")).strip()
    if not keep_id:
        eid = re.sub(r"\s+", "-", eid).upper()
        if not eid:
            errors.append(("employee_id", "required", "ID Karyawan wajib diisi."))
        elif not ID_PATTERN.match(eid):
            errors.append(
                (
                    "employee_id",
                    "invalid",
                    "ID hanya boleh berisi huruf, angka, dan tanda - _ . / (2–60 karakter).",
                )
            )

    name = tidy_name(raw.get("name"))
    if not name:
        errors.append(("name", "required", "Nama wajib diisi."))
    elif not 2 <= len(name) <= 120:
        errors.append(("name", "invalid", "Nama harus 2–120 karakter."))
    elif not re.search(r"[^\W\d_]", name):
        errors.append(("name", "invalid", "Nama harus memuat huruf."))

    position = re.sub(r"\s+", " ", _s(raw.get("position"))).strip()
    if not position:
        errors.append(("position", "required", "Jabatan wajib diisi."))
    elif not 2 <= len(position) <= 120:
        errors.append(("position", "invalid", "Jabatan harus 2–120 karakter."))

    dept_raw = _s(raw.get("department")).strip()
    dept = resolve_department(dept_raw, departments)
    if not dept_raw:
        errors.append(("department", "required", "Departemen wajib diisi."))
    elif dept is None:
        errors.append(
            (
                "department",
                "invalid",
                f"Departemen '{dept_raw}' tidak dikenal. Pilihan: {', '.join(departments or DEPTS)}.",
            )
        )
    elif dept_raw != dept:
        notes.append(f"Departemen '{dept_raw}' dibaca sebagai {dept}.")

    status_raw = _s(raw.get("status")).strip()
    status = resolve_status(status_raw)
    if not status_raw:
        errors.append(("status", "required", "Status wajib diisi."))
    elif status is None:
        errors.append(("status", "invalid", "Status harus Aktif atau Nonaktif."))
    elif status_raw != status:
        notes.append(f"Status '{status_raw}' dibaca sebagai {status}.")

    joined_raw = raw.get("joined")
    joined = parse_date(joined_raw)
    if not _s(joined_raw).strip():
        errors.append(("joined", "required", "Tanggal masuk wajib diisi."))
    elif joined is None:
        errors.append(("joined", "invalid", "Tanggal masuk tidak valid. Gunakan YYYY-MM-DD atau DD/MM/YYYY."))
    elif joined < MIN_DATE:
        errors.append(("joined", "invalid", "Tanggal masuk sebelum 1970 tidak diterima."))
    elif joined > today + timedelta(days=365):
        errors.append(("joined", "invalid", "Tanggal masuk lebih dari 1 tahun ke depan."))

    record = {
        "employee_id": eid,
        "name": name,
        "department": dept or dept_raw,
        "position": position,
        "joined": joined.isoformat() if joined else "",
        "status": status or status_raw,
    }
    contract = _s(raw.get("contract")).strip().upper() or "Belum tercatat"
    if contract == "BELUM TERCATAT":
        contract = "Belum tercatat"
    if contract == "MAGANG":
        contract = "Magang"
    if contract not in CONTRACTS:
        errors.append(("contract", "invalid", "Jenis kontrak tidak dikenal."))
    record["contract"] = contract
    for col in ("exited", "contract_end"):
        value = raw.get(col)
        d = parse_date(value)
        record[col] = d.isoformat() if d else None
        if _s(value).strip() and not d:
            errors.append((col, "invalid", FIELD_LABEL[col] + " tidak valid."))
        elif d and joined and d < joined:
            errors.append((col, "invalid", FIELD_LABEL[col] + " mendahului tanggal masuk."))
    if status == "Aktif" and record["exited"]:
        errors.append(("exited", "invalid", "Kosongkan tanggal keluar untuk status Aktif."))
    if status == "Nonaktif" and not record["exited"] and not legacy:
        errors.append(("exited", "required", "Isi tanggal keluar untuk status Nonaktif."))
    if record["exited"] and date.fromisoformat(record["exited"]) > today:
        errors.append(("exited", "invalid", "Tanggal keluar tidak boleh di masa depan."))
    if contract == "PKWT" and not record["contract_end"]:
        errors.append(("contract_end", "required", "Isi akhir kontrak PKWT."))
    if contract == "PKWTT" and record["contract_end"]:
        errors.append(("contract_end", "invalid", "Kosongkan akhir kontrak untuk PKWTT."))
    return record, errors, notes


def error_text(errors) -> str:
    return "; ".join(message for _, _, message in errors)
