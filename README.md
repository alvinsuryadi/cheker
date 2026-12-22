# WhatsApp Group Link Checker — v0.2

Aplikasi untuk mengecek banyak link grup WhatsApp secara massal dengan aturan:
- **Valid & berfungsi**: Link masih aktif dan jumlah anggota `>= 50` (dapat diubah) dipertahankan di `valid_links.txt`.
- **Link mati dihapus**: Link kedaluwarsa, tidak valid, direset/dicabut, atau format salah dihapus dari hasil bersih dan dicatat di `deleted_links.csv`.
- **Anggota di bawah 50 dihapus**: Grup dengan jumlah anggota `< 50` otomatis dihapus dari hasil bersih dan dicatat di `deleted_links.csv`.

File input asli **tidak diubah**; semua hasil disimpan ke file baru:
- `valid_links.txt` — daftar link yang lolos (siap pakai)
- `deleted_links.csv` — daftar link yang dihapus beserta alasannya
- `hasil_pemeriksaan.csv` & `hasil_pemeriksaan.xlsx` — laporan lengkap semua link

## 1. Persiapan Python (Windows)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2. WhatsApp Web Bridge (Untuk Akurasi Jumlah Anggota)
Halaman publik WhatsApp sering tidak menampilkan jumlah anggota tanpa login. Jalankan bridge lokal (butuh Node.js dan scan QR sekali):
```bash
cd wa_bridge
npm install
node server.js
```
Scan QR Code yang muncul di terminal (atau langsung di jendela Kivy melalui tombol **Hubungkan WA Web (QR)**). Sesi tersimpan di `wa_bridge/auth_info/`.

## 3. Menjalankan Aplikasi

### Antarmuka Desktop (Kivy)
```bash
python main.py
```

### CLI (Command Line)
```bash
python cli.py links.txt --min-members 50 --mode auto --delay 2
```
Opsi `--mode`:
- `auto` (default): memakai WhatsApp Web Bridge jika terhubung, atau fallback ke HTTP publik.
- `wa-web`: wajib memakai WhatsApp Web Bridge (jumlah anggota akurat).
- `http`: cek halaman publik tanpa login. Tambahkan `--remove-unknown` jika link yang jumlah anggotanya tidak terdeteksi ingin ikut dihapus.

## 4. Build APK Android (Buildozer)
Buildozer dijalankan di Linux atau WSL2 Ubuntu:
```bash
pip install buildozer
buildozer android debug
```
Catatan: Di Android, aplikasi dapat terhubung ke WhatsApp Web Bridge yang berjalan di PC/server dalam jaringan yang sama dengan mengisi URL Bridge di aplikasi (mis. `http://192.168.1.10:8765`), atau menggunakan mode `HTTP Publik`.
