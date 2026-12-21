"""Employee Management System - Streamlit entry point."""

import os
import streamlit as st

# Load Streamlit secrets before importing application modules.
try:
    for key in (
        "EMP_ADMIN_PASSWORD",
        "EMP_READER_PASSWORD",
        "EMP_COMPANY",
        "EMP_DB_PATH",
        "EMP_LEGACY_TZ",
    ):
        if key in st.secrets:
            os.environ.setdefault(key, str(st.secrets[key]))
except FileNotFoundError:
    pass

from ui import main

if __name__ == "__main__":
    main()
