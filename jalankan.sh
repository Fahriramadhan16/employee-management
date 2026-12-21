#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $# -gt 0 && "$1" != "lokal" ]]; then echo "Gunakan bash jalankan.sh"; exit 2; fi
python3 -c 'import sys; assert sys.version_info >= (3,11), "Gunakan Python 3.11 atau 3.12"'
if [[ ! -x .venv/bin/python3 ]]; then
  python3 -m venv .venv || { echo "Di Ubuntu, pasang python3-venv dengan sudo apt install python3-venv lalu ulangi."; exit 1; }
fi
if [[ ! -f .venv/.terpasang ]] || ! cmp -s requirements.txt .venv/.terpasang; then
  .venv/bin/python3 -m pip install -r requirements.txt
  cp requirements.txt .venv/.terpasang
fi
if [[ ! -f .streamlit/secrets.toml ]]; then
  if [[ -z "${EMP_ADMIN_PASSWORD:-}" ]]; then
    read -rsp "Tentukan sandi admin (minimal 12 karakter) untuk server ini: " EMP_ADMIN_PASSWORD
    echo
  fi
  [[ -n "$EMP_ADMIN_PASSWORD" ]] || { echo "Sandi admin wajib diisi."; exit 1; }
  if [[ ! -v EMP_READER_PASSWORD ]]; then
    read -rsp "Sandi pembaca minimal 12 karakter (Enter untuk menonaktifkan akun pembaca): " EMP_READER_PASSWORD
    echo
  fi
  [[ "$EMP_ADMIN_PASSWORD" != "$EMP_READER_PASSWORD" ]] || { echo "Bedakan sandi kedua akun."; exit 1; }
  if (( ${#EMP_ADMIN_PASSWORD} < 12 || ( ${#EMP_READER_PASSWORD} > 0 && ${#EMP_READER_PASSWORD} < 12 ) )); then echo "Gunakan minimal 12 karakter per sandi."; exit 1; fi
  export EMP_ADMIN_PASSWORD EMP_READER_PASSWORD
fi
exec .venv/bin/python3 -m streamlit run employee_management.py --server.address 127.0.0.1 --server.headless true
