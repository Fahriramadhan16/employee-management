# Employee Management

Aplikasi administrasi SDM berbasis Python, Streamlit, dan SQLite. Admin mengelola direktori karyawan, kontrak, cuti, surat, dan arsip. Pembaca dapat meninjau data dan riwayat dengan akun terpisah.

**Login wajib.** Instalasi baru dimulai dengan direktori kosong. Aplikasi tidak menyediakan sandi bawaan, akses tamu, pengisian otomatis data karyawan, atau tombol untuk berganti peran.

[Flowchart PDF](docs/Flowchart_Employee_Management.pdf) · [Diagram yang dapat diedit](docs/Flowchart_Employee_Management.drawio) · [Alur utama](docs/Alur_Utama.png) · [Panduan pengoperasian](docs/Panduan.md)

![Halaman masuk Employee Management](docs/login.png)

## Jalankan di Ubuntu atau WSL 2

Gunakan Python 3.12. Ekstrak proyek ke folder baru, buka terminal Ubuntu di folder yang memuat `jalankan.sh`, lalu jalankan perintah berikut.

```bash
bash jalankan.sh
```

Skrip membuat `.venv` khusus proyek dan memasang seluruh dependensi termasuk RapidFuzz. Jika modul venv belum tersedia, jalankan `sudo apt install python3-venv`. Internet diperlukan untuk instalasi awal.

1. Tentukan sandi Admin minimal 12 karakter di terminal. Karakter yang diketik sengaja disembunyikan.
2. Masukkan sandi Pembaca yang berbeda atau tekan Enter untuk menonaktifkan akun itu.
3. Buka [http://127.0.0.1:8501](http://127.0.0.1:8501) di browser Windows. Masuk sebagai **Admin** terlebih dahulu untuk menyiapkan database.
4. Pilih **Tambah karyawan** atau **Impor data**. Hentikan server dengan Ctrl+C.

Sandi yang dimasukkan melalui skrip hanya berlaku selama server berjalan. Untuk menyimpan konfigurasi privat di komputer ini, salin template berikut, ubah nilainya, lalu jalankan skrip kembali.

```bash
cp -n .streamlit/secrets.example.toml .streamlit/secrets.toml
chmod 600 .streamlit/secrets.toml
nano .streamlit/secrets.toml
```

Jangan kirim berkas `secrets.toml`, database, atau cadangan ke GitHub. Untuk mengakses data dari versi sebelumnya, baca [panduan pemindahan](docs/Panduan.md#pindahkan-data-lama) sebelum login pertama.

## Publikasikan kode ke GitHub

Buat repositori kosong di [GitHub](https://github.com/new) dengan nama `employee-management`. Pilih **Private** bila akses kode perlu dibatasi. Biarkan pilihan inisialisasi README, lisensi, dan .gitignore kosong karena proyek sudah memuat dokumentasi dan aturan pengabaian berkas. Buka terminal di folder hasil ekstraksi yang berisi `employee_management.py`. Ganti `USERNAME` dengan akun GitHub Anda.

```bash
git init -b main
git add .
git status --short
```

Periksa daftar berkas. Pastikan folder `.github`, `.streamlit/config.toml`, dan `.streamlit/secrets.example.toml` ikut masuk. Pastikan tidak ada data pegawai, sandi, atau berkas privat. Setelah diperiksa, jalankan perintah berikut.

```bash
git commit -m "Siapkan aplikasi administrasi SDM dengan login dan akses berbasis peran"
git remote add origin https://github.com/USERNAME/employee-management.git
git push -u origin main
```

GitHub Actions menjalankan pengujian Python dan pemeriksaan Ruff, lalu membangun dan memeriksa layanan Docker. Workflow tersebut tidak menerbitkan situs secara otomatis.

## Menjalankan aplikasi dari GitHub

GitHub menyimpan kode. Aplikasi ini memerlukan proses Python yang berjalan di server. GitHub Pages hanya melayani konten statis.

### Opsi A · Streamlit Community Cloud

1. Masuk ke [Streamlit Community Cloud](https://share.streamlit.io/) dan pilih **Create app**. Hubungkan repositori GitHub.
2. Pilih cabang `main` dan masukkan `employee_management.py` sebagai **Main file path**. Pastikan file ini ada di akar repositori.
3. Buka **Advanced settings**, pilih Python **3.12**, lalu salin isi [template Secrets](.streamlit/secrets.example.toml) ke kolom **Secrets**. Isi sandi privat di panel tersebut. Jangan mengisi sandi di template yang ada di GitHub.
4. Simpan pengaturan dan pilih **Deploy**. Masuk sebagai Admin dan cek bahwa direktori baru kosong. Gunakan akun Pembaca untuk menguji akses terbatas.

**Penyimpanan lokal di Community Cloud dapat hilang sewaktu-waktu.** Gunakan data sintetis untuk evaluasi di sana. Jika data harus bertahan setelah server dibuat ulang, jalankan opsi B pada server dengan penyimpanan tetap. Akun dalam satu instalasi melihat database yang sama.

### Opsi B · Docker Compose dengan volume SQLite

Gunakan Docker Engine dan Docker Compose pada server dengan disk tetap. Di Bash, siapkan sandi di lingkungan server. Akun Pembaca bersifat opsional.

```bash
read -rsp 'Sandi Admin: ' EMP_ADMIN_PASSWORD && echo
read -rsp 'Sandi Pembaca (boleh kosong): ' EMP_READER_PASSWORD && echo
export EMP_ADMIN_PASSWORD EMP_READER_PASSWORD
docker compose up --build -d
docker compose ps
```

Layanan terikat pada `127.0.0.1:8501`. Database tersimpan di volume bernama `sdm_data`, pada jalur `/data/employee_management.db` di dalam kontainer. Jalankan satu replika. Gunakan `docker compose down` untuk menghentikan layanan. Opsi `--volumes` menghapus data. Siapkan HTTPS dan pembatasan akses melalui reverse proxy untuk akses dari luar server. Cadangkan database secara terpisah sebelum pemindahan atau pembaruan.

## Pengaturan akses

| Pengaturan | Fungsi |
| --- | --- |
| `EMP_ADMIN_PASSWORD` | Sandi wajib. Minimal 12 karakter setelah spasi tepi diabaikan dalam pemeriksaan panjang. |
| `EMP_READER_PASSWORD` | Opsional. Jika diisi, panjang minimal 12 karakter dan harus berbeda dari sandi admin. |
| `EMP_COMPANY` | Nama yang muncul pada tampilan. Nilai awal Employee Management. |
| `EMP_DB_PATH` | Lokasi berkas SQLite pada server. Nilai awal di folder aplikasi saat dijalankan langsung. |
| `EMP_LEGACY_TZ` | Zona waktu untuk audit lama tanpa offset, awalnya UTC. |

Jika konfigurasi sandi tidak lengkap atau tidak sesuai, akses data ditutup. Untuk berganti peran, klik **Keluar**, kemudian masuk dengan sandi akun tujuan. Setelah 30 menit tanpa aktivitas, interaksi berikutnya meminta login ulang. Lima kegagalan login memicu jeda satu menit dalam sesi yang sama. Jeda ini tidak membatasi percobaan lintas sesi.

Kedua akun mewakili peran bersama. Riwayat menunjukkan akun yang melakukan tindakan dan tidak membedakan orang yang memakai akun yang sama. Pembaca dapat mengunduh riwayat. Berikan akses hanya kepada pihak yang berwenang. Untuk penggunaan organisasi, tinjau autentikasi individual, kebijakan dokumen, pencadangan, dan akses server sebelum memasukkan data pribadi.

## Pemeriksaan pengembang

```bash
.venv/bin/python3 -m pip install -r requirements-dev.txt
.venv/bin/python3 -m pytest -q
.venv/bin/python3 -m ruff check .
.venv/bin/python3 benchmark.py
```

Pengujian dan benchmark memakai database sementara. Lihat [workflow CI](.github/workflows/ci.yml) dan [hasil pengukuran](BENCHMARK.txt).

### Referensi deployment

- [GitHub Pages dan situs statis](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)
- [Deployment dari GitHub ke Streamlit](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
- [Streamlit Secrets](https://docs.streamlit.io/develop/concepts/connections/secrets-management)
- [Batas penyimpanan lokal Streamlit](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data)
