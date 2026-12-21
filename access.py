"""Otorisasi akun server. Tanpa konfigurasi tidak ada akses ke data."""

import os
from pathlib import Path
from secrets import compare_digest

from db import Store

ROLES = {"admin": "EMP_ADMIN_PASSWORD", "pembaca": "EMP_READER_PASSWORD"}
IDLE_SECONDS = 1800


def configured_roles():
    admin = os.environ.get(ROLES["admin"], "")
    reader = os.environ.get(ROLES["pembaca"], "")
    if len(admin.strip()) < 12 or (reader and (len(reader.strip()) < 12 or reader == admin)):
        return []
    return ["admin", "pembaca"] if reader else ["admin"]


def login(username, password):
    if username not in configured_roles() or not compare_digest(
        os.environ[ROLES[username]].encode(), password.encode()
    ):
        raise ValueError("Akun atau kata sandi salah.")
    path = Path(os.getenv("EMP_DB_PATH") or Path(__file__).with_name("employee_management.db")).expanduser()
    store = Store(path, username, username)
    if not store.admin and not path.is_file():
        raise ValueError("Admin perlu menyiapkan database terlebih dahulu.")
    if store.admin:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    store.initialize(os.getenv("EMP_LEGACY_TZ", "UTC"))
    return store
