"""Salin database lama tanpa menimpa berkas yang sudah ada."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from db import Store


def migrate(source, destination, zone):
    source = Path(source).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError("Tujuan sudah ada. Pilih folder baru atau gunakan --tujuan.")
    with TemporaryDirectory(dir=destination.parent) as folder:
        target = Path(folder) / "salinan.db"
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(target)) as dst,
        ):
            columns = {row[1] for row in src.execute("PRAGMA table_info(employees)")}
            if not {"employee_id", "name", "department", "position", "joined", "status"}.issubset(columns):
                raise ValueError("Skema karyawan tidak cocok.")
            src.backup(dst)
        store = Store(target, "Migrasi", "admin")
        store.initialize(zone)
        n = len(store.snapshot()[2])
        target.chmod(0o600)
        os.link(target, destination)
        return n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sumber", type=Path)
    parser.add_argument("--zona", choices=["UTC", "Asia/Jakarta"], required=True)
    parser.add_argument("--tujuan", type=Path, default=Path(__file__).with_name("employee_management.db"))
    args = parser.parse_args()
    try:
        n = migrate(args.sumber, args.tujuan, args.zona)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(f"Berhasil menyalin {n} rekaman ke {args.tujuan}. Berkas sumber tetap utuh.")
