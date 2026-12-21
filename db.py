"""SQLite. Semua penulisan aplikasi melewati transaksi dengan pemeriksaan peran."""

import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd

from validation import (
    COLS,
    DEPT_CODE,
    FIELD_LABEL,
    WIB,
    clean_record,
    error_text,
    norm_text,
    now_wib,
    today_wib,
)

SCHEMA = {
    "employees": """employee_id TEXT PRIMARY KEY, name TEXT NOT NULL, department TEXT NOT NULL,
position TEXT NOT NULL, joined TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('Aktif','Nonaktif')),
source TEXT NOT NULL DEFAULT 'manual',exited TEXT,contract TEXT NOT NULL DEFAULT 'Belum tercatat',
contract_end TEXT,deleted_at TEXT,version INTEGER NOT NULL DEFAULT 1""",
    "audit": """id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,action TEXT NOT NULL,
employee_id TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL DEFAULT 'Sistem lama'""",
    "departments": "name TEXT PRIMARY KEY COLLATE NOCASE,code TEXT UNIQUE NOT NULL COLLATE NOCASE",
    "requests": """id INTEGER PRIMARY KEY AUTOINCREMENT,employee_id TEXT NOT NULL REFERENCES employees(employee_id),
kind TEXT NOT NULL,starts TEXT NOT NULL,ends TEXT NOT NULL,reason TEXT NOT NULL,
state TEXT NOT NULL DEFAULT 'Menunggu' CHECK(state IN ('Menunggu','Disetujui','Ditolak','Dibatalkan'))""",
    "letters": """id INTEGER PRIMARY KEY AUTOINCREMENT,employee_id TEXT NOT NULL REFERENCES employees(employee_id),
number TEXT NOT NULL UNIQUE,issued TEXT NOT NULL,subject TEXT NOT NULL,recipient TEXT NOT NULL""",
    "documents": """id INTEGER PRIMARY KEY AUTOINCREMENT,employee_id TEXT NOT NULL REFERENCES employees(employee_id),
filename TEXT NOT NULL,uploaded TEXT NOT NULL,content BLOB NOT NULL""",
    "metadata": "id INTEGER PRIMARY KEY CHECK(id=1),revision TEXT NOT NULL,format_version INTEGER NOT NULL",
}
EXTRA = ("source", "deleted_at", "version")
MAX_BACKUP = 96 * 1024**2


class Conflict(ValueError):
    def __init__(self):
        super().__init__(
            "Data telah berubah di sesi lain. Muat ulang data dan periksa kembali sebelum menyimpan."
        )


def stamp():
    return now_wib().isoformat(timespec="seconds")


def document_ok(name, content):
    signatures = {
        ".pdf": b"%PDF-",
        ".png": b"\x89PNG\r\n\x1a\n",
        ".jpg": b"\xff\xd8\xff",
        ".jpeg": b"\xff\xd8\xff",
    }
    ext = Path(name).suffix.lower()
    if (
        not isinstance(content, bytes)
        or len(content) > 5 * 1024**2
        or ext not in signatures
        or not content.startswith(signatures[ext])
        or len(name) > 150
        or "/" in name
        or "\\" in name
        or not name.isprintable()
    ):
        raise ValueError("Gunakan PDF, PNG, JPG atau JPEG hingga 5 MB dengan nama berkas yang valid.")


def check_code(name, code):
    if not norm_text(name) or len(name) > 60 or not re.fullmatch("[A-Z][A-Z0-9]{1,7}", code):
        raise ValueError("Nama wajib diisi (maks. 60 karakter). Kode 2–8 huruf/angka, dimulai dengan huruf.")


class Store:
    def __init__(self, path, actor, role):
        self.path = Path(path)
        self.actor = actor
        self.role = role

    @property
    def admin(self):
        return self.role == "admin"

    def require_admin(self):
        if not self.admin:
            raise PermissionError("Hanya admin yang dapat melakukan tindakan ini.")

    @contextmanager
    def _connect(self, write=False, expected=None):
        if write:
            self.require_admin()
        with closing(sqlite3.connect(self.path, timeout=10)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA trusted_schema=OFF")
            if not write:
                con.execute("PRAGMA query_only=ON")
            with con:
                con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if expected is not None and self._rev(con) != expected:
                    raise Conflict()
                yield con
                if write and con.total_changes:
                    con.execute("UPDATE metadata SET revision=? WHERE id=1", (uuid4().hex,))

    def initialize(self, old_zone="UTC"):
        """Migrasi satu kali. Waktu lama tanpa offset dikonversi sesuai pengaturan operator."""
        if self.path.exists():
            with self._connect() as con:
                if con.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata'"
                ).fetchone():
                    if con.execute("SELECT format_version FROM metadata").fetchone()[0] != 2:
                        raise ValueError("Versi database tidak didukung.")
                    return
        with self._connect(True) as con:
            for table, ddl in SCHEMA.items():
                con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({ddl})")
            if con.execute("SELECT 1 FROM metadata").fetchone():
                return
            for table, fields in {
                "employees": {
                    "source": "TEXT NOT NULL DEFAULT 'manual'",
                    "exited": "TEXT",
                    "contract": "TEXT NOT NULL DEFAULT 'Belum tercatat'",
                    "contract_end": "TEXT",
                    "deleted_at": "TEXT",
                    "version": "INTEGER NOT NULL DEFAULT 1",
                },
                "audit": {
                    "detail": "TEXT NOT NULL DEFAULT ''",
                    "actor": "TEXT NOT NULL DEFAULT 'Sistem lama'",
                },
            }.items():
                existing = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                for col, ddl in fields.items():
                    if col not in existing:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            con.executemany("INSERT INTO departments VALUES(?,?)", DEPT_CODE.items())
            for i, (name,) in enumerate(con.execute("SELECT DISTINCT department FROM employees")):
                con.execute("INSERT OR IGNORE INTO departments VALUES(?,?)", (name, f"DP{i:04d}"))
            zone = ZoneInfo(old_zone)
            for rid, ts in con.execute("SELECT id,ts FROM audit").fetchall():
                when = datetime.fromisoformat(ts)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=zone)
                con.execute(
                    "UPDATE audit SET ts=? WHERE id=?",
                    (when.astimezone(WIB).isoformat(timespec="seconds"), rid),
                )
            con.execute("CREATE INDEX IF NOT EXISTS idx_audit_emp ON audit(employee_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_emp_dept ON employees(department)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_emp_status ON employees(status)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_emp_joined ON employees(joined)")
            con.execute("CREATE INDEX IF NOT EXISTS emp_id_ci ON employees(employee_id COLLATE NOCASE)")
            con.execute("INSERT INTO metadata VALUES(1,?,2)", (uuid4().hex,))

    @staticmethod
    def _rev(con):
        return con.execute("SELECT revision FROM metadata WHERE id=1").fetchone()[0]

    def version(self):
        with self._connect() as con:
            return self._rev(con)

    @staticmethod
    def _master(con):
        return dict(con.execute("SELECT name, code FROM departments ORDER BY rowid"))

    def snapshot(self):
        with self._connect() as con:
            cols = COLS + list(EXTRA)
            frame = pd.read_sql_query(f"SELECT {','.join(cols)} FROM employees ORDER BY employee_id", con)
            return self._rev(con), self._master(con), frame

    def _audit(self, con, action, eid, detail=""):
        con.execute(
            "INSERT INTO audit(ts,action,employee_id,detail,actor) VALUES(?,?,?,?,?)",
            (stamp(), action, eid, detail, self.actor),
        )

    def history(self, eid=None, limit=None):
        sql = "SELECT id,ts,action,employee_id,detail,actor FROM audit"
        if eid:
            sql += " WHERE employee_id=?"
        sql += " ORDER BY id DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._connect() as con:
            out = pd.read_sql_query(sql, con, params=(eid,) if eid else ())
        out["ts"] = pd.to_datetime(out.ts, utc=True, format="mixed").dt.tz_convert(WIB).dt.tz_localize(None)
        return out

    def department(self, name, code, old, expected):
        name = " ".join(name.split())
        code = code.strip().upper()
        check_code(name, code)
        with self._connect(True, expected) as con:
            master = self._master(con)
            if any(
                d != old and ({norm_text(name), code.lower()} & {norm_text(d), v.lower()})
                for d, v in master.items()
            ):
                raise ValueError("Nama atau kode bertabrakan dengan departemen lain.")
            if old:
                if old not in master:
                    raise Conflict()
                con.execute("UPDATE departments SET name=?,code=? WHERE name=?", (name, code, old))
                con.execute(
                    "UPDATE employees SET department=?,version=version+1 WHERE department=? COLLATE NOCASE",
                    (name, old),
                )
            else:
                con.execute("INSERT INTO departments VALUES(?,?)", (name, code))
            self._audit(
                con,
                "Ubah departemen" if old else "Tambah departemen",
                "—",
                f"{old or ''} {master.get(old, '')} → {name} ({code})",
            )

    def _insert(self, con, rec, source, action):
        eid = rec["employee_id"]
        if con.execute("SELECT 1 FROM employees WHERE employee_id=? COLLATE NOCASE", (eid,)).fetchone():
            raise ValueError(f"ID {eid} sudah digunakan. Periksa juga Sampah.")
        con.execute(
            f"INSERT INTO employees({','.join(COLS)},source) VALUES({','.join('?' for _ in COLS)},?)",
            (*[rec[c] for c in COLS], source),
        )
        self._audit(con, action, eid, f"{rec['name']} ({rec['department']}, {rec['position']})")

    def insert(self, raw):
        with self._connect(True) as con:
            rec, errors, _ = clean_record(raw, departments=self._master(con))
            if errors:
                raise ValueError(error_text(errors))
            self._insert(con, rec, "manual", "Tambah")

    @staticmethod
    def _current(con, eid, version, deleted=False):
        row = con.execute("SELECT * FROM employees WHERE employee_id=?", (eid,)).fetchone()
        if row is None or row["version"] != version or bool(row["deleted_at"]) != deleted:
            raise Conflict()
        return dict(row)

    def _edit(self, con, eid, values, version, action, master):
        old = self._current(con, eid, version)
        rec, errors, _ = clean_record(
            {**old, **values, "employee_id": eid},
            keep_id=True,
            departments=master,
            legacy=old["status"] == "Nonaktif" and not old["exited"] and "status" not in values,
        )
        if errors:
            raise ValueError(error_text(errors))
        keys = [k for k in COLS[1:] if old[k] != rec[k]]
        if not keys:
            return ""
        detail = "; ".join(f"{FIELD_LABEL[k]}: {old[k] or '—'} → {rec[k] or '—'}" for k in keys)
        fields = ",".join(f"{k}=?" for k in keys)
        if not con.execute(
            f"UPDATE employees SET {fields},version=version+1 WHERE employee_id=? AND version=? AND deleted_at IS NULL",
            (*[rec[k] for k in keys], eid, version),
        ).rowcount:
            raise Conflict()
        self._audit(con, action, eid, detail)
        return detail

    def update(self, eid, values, version):
        with self._connect(True) as con:
            return self._edit(con, eid, values, version, "Edit", self._master(con))

    def bulk(self, versions, values):
        with self._connect(True) as con:
            master = self._master(con)
            return sum(
                bool(self._edit(con, k, values, v, "Edit massal", master)) for k, v in versions.items()
            )

    def standardize(self, groups, expected):
        with self._connect(True, expected) as con:
            master = self._master(con)
            return sum(
                bool(self._edit(con, k, {"position": g["canonical"]}, v, "Standardisasi", master))
                for g in groups
                for k, v in g["versions"].items()
            )

    def archive(self, versions, recover=False, action="Hapus"):
        with self._connect(True) as con:
            for eid, version in versions.items():
                row = self._current(con, eid, version, recover)
                con.execute(
                    "UPDATE employees SET deleted_at=?,version=version+1 WHERE employee_id=? AND version=?",
                    (None if recover else stamp(), eid, version),
                )
                self._audit(con, "Pulihkan" if recover else action, eid, row["name"])
            return len(versions)

    def apply_import(self, plan, expected, on_exists="skip", on_error="skip"):
        bad = sum(p["state"] == "error" for p in plan)
        dup = sum(p["state"] == "exists" for p in plan)
        if (bad and on_error == "abort") or (dup and on_exists == "abort"):
            raise ValueError(f"Impor dibatalkan. {bad} baris bermasalah, {dup} ID terdaftar.")
        inserted = updated = 0
        with self._connect(True, expected) as con:
            master = self._master(con)
            for p in plan:
                rec = p["rec"]
                if p["state"] == "new":
                    self._insert(con, rec, "import", "Impor")
                    inserted += 1
                elif p["state"] == "exists" and on_exists == "update":
                    updated += bool(
                        self._edit(con, p["db_id"], rec, p["version"], "Impor (perbarui)", master)
                    )
        return dict(inserted=inserted, updated=updated, skipped=dup - updated, rejected=bad)

    def register(self, table):
        if table not in {"requests", "letters", "documents"}:
            raise ValueError("Register tidak dikenal.")
        if table == "documents":
            self.require_admin()
            fields = "t.id,t.employee_id,t.filename,t.uploaded,length(t.content) AS ukuran"
        else:
            fields = "t.*"
        with self._connect() as con:
            return pd.read_sql_query(
                f"SELECT {fields},e.name FROM {table} t JOIN employees e USING(employee_id) WHERE e.deleted_at IS NULL ORDER BY t.id DESC",
                con,
            )

    def request(self, eid, version, kind, start, end, reason):
        if start > end or not reason.strip() or kind not in ("Cuti", "Izin"):
            raise ValueError("Periksa rentang dan alasan.")
        with self._connect(True) as con:
            row = self._current(con, eid, version)
            if row["status"] != "Aktif" or start.isoformat() < row["joined"]:
                raise ValueError("Pilih karyawan aktif dan tanggal sejak mulai bekerja.")
            if con.execute(
                "SELECT 1 FROM requests WHERE employee_id=? AND state IN ('Menunggu','Disetujui') AND starts<=? AND ends>=?",
                (eid, end.isoformat(), start.isoformat()),
            ).fetchone():
                raise ValueError("Tanggal bertumpang tindih dengan pengajuan lain.")
            rid = con.execute(
                "INSERT INTO requests(employee_id,kind,starts,ends,reason) VALUES(?,?,?,?,?)",
                (eid, kind, start.isoformat(), end.isoformat(), reason.strip()),
            ).lastrowid
            self._audit(con, "Tambah " + kind.lower(), eid, f"#{rid} · {start} – {end}")

    def decide(self, rid, state, expected):
        if state not in ("Disetujui", "Ditolak", "Dibatalkan"):
            raise ValueError("Keputusan tidak valid.")
        with self._connect(True, expected) as con:
            row = con.execute(
                "SELECT r.employee_id,r.state,e.status FROM requests r JOIN employees e USING(employee_id) WHERE r.id=? AND e.deleted_at IS NULL",
                (rid,),
            ).fetchone()
            if not row or (row[1] != "Menunggu" and not (row[1] == "Disetujui" and state == "Dibatalkan")):
                raise Conflict()
            if state == "Disetujui" and row[2] != "Aktif":
                raise ValueError("Karyawan nonaktif.")
            con.execute("UPDATE requests SET state=? WHERE id=?", (state, rid))
            self._audit(con, "Keputusan cuti/izin", row[0], f"#{rid} · {state}")

    def letter(self, eid, version, subject, recipient):
        if not subject.strip() or not recipient.strip():
            raise ValueError("Perihal dan tujuan wajib diisi.")
        today = today_wib()
        with self._connect(True) as con:
            self._current(con, eid, version)
            n = con.execute(
                "SELECT COUNT(*)+1 FROM letters WHERE substr(issued,1,4)=?", (str(today.year),)
            ).fetchone()[0]
            number = f"{n:04d}/SDM/{today:%m/%Y}"
            con.execute(
                "INSERT INTO letters(employee_id,number,issued,subject,recipient) VALUES(?,?,?,?,?)",
                (eid, number, today.isoformat(), subject.strip(), recipient.strip()),
            )
            self._audit(con, "Tambah surat", eid, number)
            return number

    def upload(self, eid, version, name, content):
        self.require_admin()
        document_ok(name, content)
        with self._connect(True) as con:
            self._current(con, eid, version)
            if self.path.stat().st_size + len(content) > MAX_BACKUP - 1024**2:
                raise ValueError("Ruang dokumen penuh.")
            con.execute(
                "INSERT INTO documents(employee_id,filename,uploaded,content) VALUES(?,?,?,?)",
                (eid, name, stamp(), content),
            )
            self._audit(con, "Tambah dokumen", eid, name)

    def download(self, docid):
        self.require_admin()
        with self._connect() as con:
            row = con.execute(
                "SELECT filename,content FROM documents JOIN employees USING(employee_id) WHERE id=? AND deleted_at IS NULL",
                (docid,),
            ).fetchone()
            if not row:
                raise Conflict()
            return tuple(row)

    def backup(self):
        self.require_admin()
        with self._connect() as src, closing(sqlite3.connect(":memory:")) as target:
            src.backup(target)
            return target.serialize()

    def restore(self, blob, expected):
        """Salin nilai tabel yang dikenal saja. Jangan jalankan DDL dari unggahan."""
        self.require_admin()
        if len(blob) > MAX_BACKUP or not blob.startswith(b"SQLite format 3\x00"):
            raise ValueError("Gunakan cadangan SQLite aplikasi versi 2 hingga 96 MB.")
        with closing(sqlite3.connect(":memory:")) as src, self._connect(True, expected) as dst:
            src.deserialize(blob)
            src.execute("PRAGMA trusted_schema=OFF")
            src.execute("PRAGMA query_only=ON")
            src.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024**2)
            src.set_progress_handler(lambda counter=iter(range(30000)): next(counter, None) is None, 10000)
            objects = src.execute(
                "SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if {n for t, n, s in objects if t == "table"} != set(SCHEMA) or any(
                t not in ("table", "index") or "VIRTUAL" in s.upper() for t, n, s in objects
            ):
                raise ValueError("Struktur cadangan tidak cocok.")
            if src.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",) or src.execute(
                "SELECT format_version FROM metadata"
            ).fetchall() != [(2,)]:
                raise ValueError("Cadangan rusak atau versinya berbeda.")
            tables = [k for k in SCHEMA if k != "metadata"]
            max_old = dst.execute("SELECT COALESCE(MAX(version),0) FROM employees").fetchone()[0]
            for table in reversed(tables):
                dst.execute(f"DELETE FROM {table}")
            for table in tables:
                cols = [r[1] for r in dst.execute(f"PRAGMA table_info({table})")]
                if set(cols) != {r[1] for r in src.execute(f"PRAGMA table_info({table})")}:
                    raise ValueError("Kolom cadangan tidak cocok.")
                fields = ",".join(cols)
                dst.executemany(
                    f"INSERT INTO {table}({fields}) VALUES({','.join('?' for _ in cols)})",
                    src.execute(f"SELECT {fields} FROM {table}"),
                )
            master = self._master(dst)
            if not master:
                raise ValueError("Master departemen kosong.")
            for name, code in master.items():
                check_code(name, code)
            for row in dst.execute("SELECT * FROM employees"):
                if (
                    row["department"] not in master
                    or not isinstance(row["version"], int)
                    or row["version"] < 1
                ):
                    raise ValueError("Rekaman karyawan tidak valid.")
                date.fromisoformat(row["joined"])
                for k in ("exited", "contract_end"):
                    if row[k]:
                        date.fromisoformat(row[k])
                if row["deleted_at"]:
                    datetime.fromisoformat(row["deleted_at"])
            for name, content in dst.execute("SELECT filename,content FROM documents"):
                document_ok(name, content)
            for (ts,) in dst.execute("SELECT ts FROM audit"):
                datetime.fromisoformat(ts)
            dst.execute("UPDATE employees SET version=version+?", (max_old + 1,))
            self._audit(dst, "Pulihkan cadangan", "—", "Database dipulihkan dari cadangan versi 2.")
