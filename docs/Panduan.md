# Panduan administrasi SDM

[Petunjuk instalasi](../README.md) · [Diagram sistem](Flowchart_Employee_Management.pdf)

## Pindahkan data lama

Jika data lama tidak diperlukan, langsung gunakan direktori baru yang kosong. Untuk memindahkan data dari WSL, hentikan aplikasi lama lalu jalankan perintah di folder proyek baru sebelum login pertama. Jalankan `bash jalankan.sh` satu kali untuk menyiapkan dependensi dan tekan Ctrl+C sebelum masuk.

```bash
.venv/bin/python3 migrasi.py ~/projects/employee-management/employee_management.db --zona UTC
bash jalankan.sh
```

Sesuaikan jalur sumber. Jika server lama sudah mencatat WIB tanpa offset, gunakan `--zona Asia/Jakarta`. Skrip membuka sumber dalam mode baca dan menolak menimpa database tujuan. Gunakan folder Linux WSL yang mendukung hard link. Cadangan dengan skema versi 2 juga dapat diunggah melalui **Pengaturan data → Cadangan**. Migrasi mempertahankan data lama, termasuk entri latihan yang sudah tersimpan. Periksa isinya sebelum digunakan.

## Hak akses

| Modul | Admin | Pembaca |
| --- | --- | --- |
| Dashboard dan Analitik HR | Lihat dan terapkan standardisasi | Lihat |
| Direktori Karyawan | Lihat, ubah, pindah ke Sampah | Lihat |
| Riwayat Aktivitas | Lihat dan unduh CSV | Lihat dan unduh CSV |
| Tambah Karyawan, Impor dan Ekspor | Kelola | Tidak tersedia |
| Administrasi SDM dan Pengaturan data | Kelola | Tidak tersedia |

## Kelola direktori

1. Tambahkan departemen dan kode ID di **Pengaturan data** bila diperlukan. Kode memengaruhi saran ID baru. ID lama tetap dipertahankan.
2. Buka **Tambah Karyawan**. Setelah nama diterima, aplikasi menunggu 350 ms sebelum memeriksa nama serupa. Pastikan orangnya berbeda bila ada peringatan. Formulir menyimpan setelah input memenuhi syarat.
3. Pilih satu atau beberapa baris di direktori untuk mengubah data. Jika karyawan berhenti bekerja, gunakan status Nonaktif dan isi tanggal keluar. Jika entri salah, pindahkan ke Sampah. Admin dapat memulihkannya dengan ID, status, dan dokumen tetap utuh.
4. Saat muncul konflik revisi, muat ulang data dan tinjau perubahan sebelum mengisi ulang formulir. Aplikasi menolak penyimpanan yang memakai versi baris lama.

![Formulir tambah karyawan dengan identitas fiktif](tambah.png)

## Impor, kontrak, dan administrasi

- Unduh template XLSX di **Impor dan Ekspor**. Hapus dua baris contoh sebelum impor. CSV dan XLSX dibatasi 12 MB dan 10.000 baris. Tinjau ID yang sudah ada, unduh daftar kesalahan, lalu tentukan apakah entri lama diperbarui atau dilewati.
- Akhir kontrak wajib untuk PKWT. Agenda juga menampilkan tanggal mulai, hari jadi kerja, dan simulasi masa percobaan 90 hari khusus PKWTT. Lewatnya tanggal akhir kontrak tidak otomatis mengubah status.
- Di **Administrasi SDM**, pilih karyawan untuk mencatat cuti atau izin, mengelola keputusan, menerbitkan nomor surat, dan menyimpan dokumen. Aplikasi menolak tanggal yang berbenturan dengan permintaan menunggu atau disetujui. Saldo cuti tidak dihitung.
- Nomor surat memakai pola `0001/SDM/MM/YYYY` dan urutannya dimulai kembali setiap tahun. Aplikasi menyediakan register surat. Dokumen PDF, PNG, atau JPEG maksimal 5 MB per berkas disimpan dalam SQLite. Pemeriksaan format tidak mencakup pemindaian antivirus.
- Unduh cadangan dari **Pengaturan data → Cadangan**. Simpan salinan terbaru secara privat sebelum mengganti isi database. Pemulihan menerima berkas tepercaya dengan skema versi 2 hingga 96 MB, memerlukan konfirmasi `PULIHKAN`, lalu memeriksa integritas dan struktur. Cadangan memuat seluruh dokumen serta audit tanpa enkripsi.

## Perhitungan dashboard

Tanggal keluar adalah hari pertama sudah tidak bekerja. Karyawan dengan tanggal masuk mendatang belum menambah jumlah aktif. Masa kerja dihitung dalam bulan penuh sampai hari ini di WIB atau tanggal keluar. Grafik menunjukkan jumlah aktif pada akhir periode dan jumlah karyawan masuk.

Turnover 365 hari dihitung dari jumlah keluar dibagi rata-rata jumlah aktif awal dan akhir periode. Retensi adalah proporsi anggota awal yang masih aktif. Penyebut nol ditandai dengan tanda pisah. Jika tanggal keluar lama belum tersedia, aplikasi menahan angka historis terkait dan menandai masa kerja yang belum diketahui. Satu ID mewakili satu masa kerja dan departemen yang dipakai adalah penempatan terkini.

## Struktur kode

| Berkas | Tanggung jawab |
| --- | --- |
| `employee_management.py`, `ui.py`, `style.css` | Titik masuk, tampilan, dan navigasi |
| `access.py`, `db.py`, `migrasi.py` | Akses akun, transaksi, audit, cadangan, dan migrasi |
| `validation.py`, `exchange.py` | Validasi dan pertukaran data |
| `analytics.py`, `dashboard.py`, `charts.py` | Perhitungan, cache per sesi, dan grafik |
| `tests/`, `.github/workflows/ci.yml` | Pengujian otomatis dan integrasi berkelanjutan |
