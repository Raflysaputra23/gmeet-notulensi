# Notulen GMeet Otomatis

Asisten notulen Google Meet pribadi untuk Windows 10/11 yang berjalan otomatis di latar belakang, gratis tanpa kartu kredit, ringan di laptop spesifikasi rendah, serta otomatis menyimpan rangkuman rapi secara lokal dan ke Google Docs.

**Pembuat:** M. Rafly Saputra

## Fitur Utama
- **Otomatis Penuh (Zero-Click):** Masuk panggilan Google Meet di Chrome langsung merekam; keluar panggilan langsung menyusun rangkuman final.
- **Akurat di Semua Perangkat Audio:** Otomatis mendeteksi speaker laptop, headset kabel, maupun TWS Bluetooth (`eConsole` dan `eCommunications`) serta otomatis berpindah jika headset dicabut atau dipasang di tengah meeting.
- **Diskusi Beserta Nama Pembicara:** Chrome Extension melacak pembicara aktif di Google Meet dan menyelaraskannya dengan transkrip Whisper, ditambah jalur mikrofon terpisah saat Anda unmute (`auto_gmeet` agar bebas echo speaker).
- **Live Catch-up & Sorotan Tugas:** Ringkasan berjalan setiap ~3 menit lengkap dengan kotak sorotan tugas, deadline, ujian, dan pengumuman penting.
- **Anti Hilang Data:** Audio dipotong per 45 detik (+2 detik overlap), disimpan lokal dulu dengan antrean SQLite dan *auto-retry* jika internet sempat putus.
- **Simpan Otomatis ke Google Docs:** Tersimpan rapi ke folder Google Drive `Notulen GMeet` melalui Google Apps Script pribadi (tidak pernah expired tiap 7 hari).
- **Mendukung Platform Lain:** Bisa dipakai juga secara manual untuk Zoom, Discord, Microsoft Teams, atau rekaman video kuliah.

## Prasyarat
- Windows 10 / 11
- Python 3.10 atau lebih baru (termasuk Python 3.14)
- FFmpeg tersedia di `PATH` sistem
- Google Chrome (atau browser Chromium yang mendukung Manifest V3)

## Cara Setup (1 Kali Saja)

1. **Clone & Pasang Dependensi**
   Buka PowerShell di dalam folder project ini, lalu jalankan:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
   ```

2. **Jalankan Layanan Sementara**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\run_dev.ps1
   ```
   Lalu buka `http://127.0.0.1:8765` dan masuk ke tab **Pengaturan**.

3. **Isi API Key Gratis**
   - **Groq API Key** (gratis ~8 jam audio/hari + Live LLM): buat di `https://console.groq.com/keys`
   - **Gemini API Key** (gratis context 1 juta token untuk Rangkuman Final): buat di `https://aistudio.google.com/app/api-keys`
   - Isi **Nama Anda**, klik **Simpan Pengaturan**, lalu klik **Tes Groq** dan **Tes Gemini**.

4. **Pasang Google Docs Exporter**
   - Di tab **Pengaturan**, klik **Salin Kode Code.gs**.
   - Buka `https://script.google.com` -> **New Project** -> tempel kode.
   - Klik **Deploy > New deployment > Web app** (Execute as: *Me*, Who has access: *Anyone*).
   - Salin URL Web App (`/exec`) ke kolom **URL Web App Google Apps Script**, simpan, lalu klik **Tes Buat 1 Dokumen**.

5. **Pasang Mini Chrome Extension**
   - Buka `chrome://extensions` di Google Chrome.
   - Aktifkan **Developer mode** di pojok kanan atas.
   - Klik **Load unpacked**, lalu pilih folder `extension` di dalam direktori project ini.

6. **Aktifkan Auto-Start Windows (Agar Tidak Perlu Jalanin Program Lagi)**
   Hentikan terminal `run_dev.ps1` (`Ctrl+C`), lalu jalankan sekali:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\install_autostart.ps1
   ```
   Setelah ini, ikon status kecil akan muncul otomatis di Windows System Tray setiap laptop dinyalakan.

   *(Untuk menonaktifkan auto-start sewaktu-waktu, jalankan `powershell -ExecutionPolicy Bypass -File .\scripts\uninstall_autostart.ps1`.)*

## Cara Menggunakan

### 1. Google Meet (Otomatis Penuh)
- Setelah auto-start aktif, ikon lingkaran **abu-abu** (*Siap*) selalu standby di Windows System Tray.
- Begitu Anda masuk (*Join*) ke panggilan Google Meet di Chrome, ikon Tray otomatis berubah **merah** (*Merekam*), badge extension menampilkan **`REC`**, dan transkrip + ringkasan berjalan (*Live Catch-up*) muncul setiap ~3 menit di `http://127.0.0.1:8765`.
- Saat keluar (*Leave*) atau menutup tab panggilan, ikon Tray berubah **kuning** (*Menyusun Rangkuman*) hingga rangkuman akhir selesai disusun dan otomatis tersimpan lokal serta ke Google Docs.
- **Tips diskusi ramai:** Klik ikon **Notulen GMeet Sensor** di toolbar Chrome lalu centang **Auto nyalakan Live Captions (CC)** agar pelacakan nama pembicara saat diskusi menjadi lebih akurat.

### 2. Mematikan Rekaman Jika Tidak Ingin Mencatat GMeet
- **Jika sudah terlanjur masuk room:** Klik kanan ikon merah di System Tray lalu klik **Hentikan Rekaman** (atau tekan **Hentikan Rekaman** di Dashboard). Room tersebut otomatis dikunci agar tidak merekam ulang selama Anda masih di panggilan itu, dan jika belum ada ucapan yang masuk sistem tidak membuat file Google Docs kosong.
- **Sebelum masuk room:** Buka `chrome://extensions` lalu matikan sementara sakelar **Notulen GMeet Sensor**, atau klik kanan ikon System Tray lalu pilih **Keluar** untuk mematikan layanan hingga laptop dinyalakan ulang.

### 3. Zoom, Discord, Microsoft Teams, Webinar & YouTube (Mode Manual)
- Buka `http://127.0.0.1:8765` dan klik **Rekam Manual** (isi judul sesi), atau klik kanan ikon System Tray -> **Mulai Rekaman Manual**.
- Setelah selesai, klik **Hentikan Rekaman** di Dashboard atau System Tray.
- Pada mode manual, suara pemateri/lawan bicara dilabeli `Pembicara` (karena sensor pembicara aktif khusus membaca halaman Google Meet), sedangkan suara Anda sendiri melalui mikrofon tetap dilabeli nama Anda bila mikrofon diaktifkan.

### 4. Panduan Mode Mikrofon & Perangkat Audio
- **Mode Mikrofon** dapat diatur dari Dashboard atau klik kanan ikon System Tray:
  - `Auto ikut GMeet` *(default)*: mikrofon hanya aktif merekam suara Anda ketika Anda *unmute* di Google Meet, sehingga bebas echo speaker saat Anda *mute* atau saat menonton YouTube/webinar.
  - `Selalu Aktif`: gunakan saat Anda ikut berbicara/diskusi di **Zoom, Discord, atau Teams** (disarankan memakai headset/TWS agar suara lawan bicara tidak bocor masuk ke mikrofon).
  - `Mati (Fokus Pemateri)`: mikrofon tidak direkam sama sekali.
- **Perangkat Audio:** Secara default (`Otomatis`), sistem mendukung speaker laptop, headset kabel, maupun TWS Bluetooth (`eConsole` dan `eCommunications`) serta otomatis berpindah jika perangkat diganti di tengah meeting. Anda juga bisa memilih perangkat tertentu dan mengujinya lewat tombol **Tes Audio 3 Detik** di tab **Pengaturan**.

### 5. Melihat & Mengelola Hasil Notulen
- **Dashboard Web Lokal (`http://127.0.0.1:8765`):** Buka tab **Arsip Notulen** untuk membaca rangkuman terstruktur (TL;DR, Info Penting/Tugas & Deadline, Materi per Topik, Konsep/Istilah, Diskusi, dan Lampiran Transkrip), menyalin/mengunduh `.md`, mengirim ke Google Docs, atau klik **Buat Ulang Rangkuman** *(aman: otomatis membuat revisi baru di Google Docs tanpa menimpa catatan pribadi pada dokumen lama)*.
- **File Lokal:** Tersimpan otomatis sebagai Markdown di folder `data/notes/`.
- **Google Docs:** Tersimpan otomatis di folder Google Drive bernama **`Notulen GMeet`**.

## Lisensi
Copyright (c) 2026 M. Rafly Saputra. Proyek ini dirilis di bawah lisensi [MIT](LICENSE).
