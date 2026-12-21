"""Employee Management System - Streamlit entry point."""

import os
import streamlit as st

keys = (
    "EMP_ADMIN_PASSWORD",
    "EMP_READER_PASSWORD",
    "EMP_COMPANY",
    "EMP_DB_PATH",
    "EMP_LEGACY_TZ",
)

try:
    for key in keys:
        if key in st.secrets:
            os.environ[key] = str(st.secrets[key])
except FileNotFoundError:
    pass

admin = os.environ.get("EMP_ADMIN_PASSWORD", "")
reader = os.environ.get("EMP_READER_PASSWORD", "")

print("[AUTH DEBUG] Admin configured:", bool(admin), flush=True)
print("[AUTH DEBUG] Admin length valid:", len(admin.strip()) >= 12, flush=True)
print("[AUTH DEBUG] Reader configured:", bool(reader), flush=True)
print("[AUTH DEBUG] Reader length valid:", not reader or len(reader.strip()) >= 12, flush=True)
print("[AUTH DEBUG] Passwords distinct:", not reader or admin != reader, flush=True)

from access import configured_roles

print("[AUTH DEBUG] Available roles:", configured_roles(), flush=True)

from ui import main

if __name__ == "__main__":
    main()
