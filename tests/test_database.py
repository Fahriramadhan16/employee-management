import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from access import login
from dashboard import Snapshot
from db import Conflict, Store
from validation import today_wib

DAY = date(2026, 12, 21)


@pytest.mark.parametrize("zone,hour,day", [("UTC", 1, 2), ("Asia/Jakarta", 18, 1)])
def test_migrate(tmp_path, zone, hour, day):
    path = tmp_path / "lama.db"
    with sqlite3.connect(path) as con:
        con.executescript("""
        CREATE TABLE employees(employee_id TEXT PRIMARY KEY,name TEXT,department TEXT,position TEXT,joined TEXT,status TEXT);
        CREATE TABLE audit(id INTEGER PRIMARY KEY,ts TEXT,action TEXT,employee_id TEXT);
        INSERT INTO employees VALUES('KU-01','Ani','Khusus','Staf','2018-01-01','Nonaktif');
        INSERT INTO audit VALUES(1,'2026-12-01T18:00:00','Tambah','KU-01');
        """)
    con.close()
    db = Store(path, "admin", "admin")
    db.initialize(zone)
    first = db.version()
    db.initialize("UTC")
    assert db.version() == first
    s = Snapshot(db, DAY)
    assert "Khusus" in s.master and s.df.tenure_label.iloc[0] == "Belum diketahui"
    assert s.overview(())["movement"]["turnover"] is None
    assert "aktif" not in s.series((), "MS")
    ts = db.history().ts.iloc[0]
    assert ts.hour == hour and ts.day == day
    db.update("KU-01", dict(exited="2020-02-01"), 1)
    assert Snapshot(db, DAY).df.tenure_months.iloc[0] == 25
    db.restore(db.backup(), db.version())
    assert len(db.snapshot()[2]) == 1


def test_stale_and_rollback(store, rec):
    store.insert(rec)
    store.insert(dict(rec, employee_id="IT-002"))
    other = Store(store.path, "editor 2", "admin")
    before = store.version()
    other.update("IT-001", {"name": "Dita"}, 1)
    with pytest.raises(Conflict):
        store.update("IT-001", {"name": "Ani"}, 1)
    with pytest.raises(Conflict):
        store.bulk({"IT-002": 1, "IT-001": 1}, {"department": "HR"})
    with pytest.raises(Conflict):
        store.archive({"IT-001": 1})
    with pytest.raises(Conflict):
        store.department("People", "PPL", None, before)
    df = store.snapshot()[2]
    assert list(df.name) == ["Dita", rec["name"]] and list(df.department) == ["IT", "IT"]
    assert store.history().actor.iloc[0] == "editor 2"


def test_trash_and_recovery(store, rec):
    store.insert(rec)
    store.upload("IT-001", 1, "file.pdf", b"%PDF-1.4\n%%EOF")
    store.archive({"IT-001": 1})
    s = Snapshot(store, DAY)
    assert s.df.empty and s.trash.shape[0] == 1 and store.register("documents").empty
    with pytest.raises(ValueError):
        store.insert(rec)
    store.archive({"IT-001": 2}, recover=True)
    row = store.snapshot()[2].iloc[0]
    assert all(row[k] == v for k, v in rec.items()) and row.version == 3
    assert store.download(1)[0] == "file.pdf" and store.history().action.iloc[0] == "Pulihkan"


def test_master(store, rec):
    store.insert(rec)
    store.department("Teknologi", "TEC", "IT", store.version())
    store.department("Legal", "LGL", None, store.version())
    store.insert(dict(rec, department="LGL", employee_id="LGL-001"))
    s = Snapshot(store, DAY)
    assert list(s.df.department) == ["Teknologi", "Legal"] and s.master["Legal"] == "LGL"
    with pytest.raises(ValueError):
        store.department("Lain", "TEC", None, store.version())


def test_reader_permissions(store, rec, monkeypatch):
    monkeypatch.setenv("EMP_DB_PATH", str(store.path))
    from secrets import token_urlsafe

    reader_key = token_urlsafe(20)
    monkeypatch.setenv("EMP_ADMIN_PASSWORD", token_urlsafe(20))
    monkeypatch.setenv("EMP_READER_PASSWORD", reader_key)
    with pytest.raises(ValueError):
        login("pembaca", "")
    reader = login("pembaca", reader_key)
    for action in [
        lambda: reader.insert(rec),
        lambda: reader.archive({}),
        reader.backup,
        lambda: reader.restore(b"", reader.version()),
        lambda: reader.register("documents"),
    ]:
        with pytest.raises(PermissionError):
            action()
    assert reader.snapshot()[2].empty


def test_leave(store, rec):
    store.insert(rec)
    store.request("IT-001", 1, "Cuti", DAY, DAY + timedelta(days=2), "Keluarga")
    with pytest.raises(ValueError):
        store.request("IT-001", 1, "Izin", DAY, DAY, "Lain")
    store.decide(1, "Disetujui", store.version())
    with pytest.raises(Conflict):
        store.decide(1, "Ditolak", store.version())
    store.decide(1, "Dibatalkan", store.version())
    store.request("IT-001", 1, "Izin", DAY, DAY, "Keluarga")
    assert len(store.register("requests")) == 2


def test_numbering(store, rec):
    store.insert(rec)
    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(lambda i: store.letter("IT-001", 1, f"Tugas {i}", "Direksi"), range(12)))
    assert len(set(numbers)) == 12 and sorted(numbers)[0] == f"0001/SDM/{today_wib():%m/%Y}"


def test_restore_atomic(store, rec, tmp_path):
    store.insert(rec)
    with pytest.raises(ValueError):
        store.upload("IT-001", 1, "test.pdf", b"invalid")
    store.upload("IT-001", 1, "test.pdf", b"%PDF-1.4")
    store.letter("IT-001", 1, "Tugas", "SDM")
    store.request("IT-001", 1, "Cuti", DAY, DAY, "Pribadi")
    blob = store.backup()
    store.archive({"IT-001": 1})
    old = store.version()
    with pytest.raises(ValueError):
        store.restore(b"file salah", old)
    bad = tmp_path / "bad.db"
    bad.write_bytes(blob)
    with sqlite3.connect(bad) as con:
        con.execute("UPDATE employees SET joined='?'")
    con.close()
    with pytest.raises(ValueError):
        store.restore(bad.read_bytes(), old)
    assert store.version() == old and Snapshot(store, DAY).df.empty
    store.restore(blob, old)
    assert store.version() != old and store.download(1)[1] == b"%PDF-1.4"
    assert len(store.register("requests")) == len(store.register("letters")) == 1
    assert store.history().action.iloc[0] == "Pulihkan cadangan"
    with pytest.raises(Conflict):
        store.update("IT-001", {"name": "Oops"}, 1)


def test_migration_copy(tmp_path):
    from migrasi import migrate

    path = tmp_path / "lama.db"
    new = tmp_path / "hasil.db"
    with sqlite3.connect(path) as con:
        con.executescript("""
        CREATE TABLE employees(employee_id TEXT PRIMARY KEY,name TEXT,department TEXT,position TEXT,joined TEXT,status TEXT);
        INSERT INTO employees VALUES('IT-01','Ayu','IT','Staf','2018-01-01','Aktif');
        """)
    con.close()
    old = path.read_bytes()
    assert migrate(path, new, "UTC") == 1 and path.read_bytes() == old
    with pytest.raises(FileExistsError):
        migrate(path, new, "UTC")


def test_standardize(store, rec):
    from analytics import position_variants

    store.insert(rec)
    store.insert(dict(rec, position="programmer", employee_id="IT-002"))
    s = Snapshot(store, DAY)
    assert store.standardize(position_variants(s.df), s.revision) == 1
    assert store.snapshot()[2].position.nunique() == 1
