from backend.speaker_aligner import (
    adalahEchoSpeakerKeMic,
    adalahHalusinasiWhisper,
    bersihkanNamaPembicara,
    dedupOverlapTeks,
    prosesSegmenWhisper,
    tentukanPembicaraSegmen,
)


def test_dedup_overlap_teks():
    sebelum = "Hari ini kita membahas arsitektur microservices dan database"
    baru = "microservices dan database untuk sistem terdistribusi"
    hasil = dedupOverlapTeks(sebelum, baru)
    assert hasil == "untuk sistem terdistribusi"


def test_tentukan_pembicara_prioritas_caption_dan_diskusi_dua_orang():
    events = [
        {"mulai_ms": 1000, "selesai_ms": 6000, "nama_pembicara": "Andi", "sumber_sinyal": "tile", "confidence": 1.0},
        {"mulai_ms": 1500, "selesai_ms": 6000, "nama_pembicara": "Pak Budi", "sumber_sinyal": "caption", "confidence": 2.0},
    ]
    # caption punya bobot >= 2x sehingga keduaSkor (1.0) vs utamaSkor (2.0) -> 50% >= 35% -> keduanya tampil
    hasil = tentukanPembicaraSegmen(1500, 5500, events, "loopback", "M. Rafly Saputra")
    assert hasil == "Pak Budi / Andi"

    # jika event kedua jauh lebih singkat, hanya pembicara utama
    eventsTunggal = [
        {"mulai_ms": 1000, "selesai_ms": 10000, "nama_pembicara": "Pak Budi", "sumber_sinyal": "caption", "confidence": 2.0},
        {"mulai_ms": 9500, "selesai_ms": 10000, "nama_pembicara": "Andi", "sumber_sinyal": "tile", "confidence": 1.0},
    ]
    assert tentukanPembicaraSegmen(1500, 8000, eventsTunggal, "loopback", "M. Rafly Saputra") == "Pak Budi"


def test_mic_lokal_dan_fallback_dom_kosong():
    assert tentukanPembicaraSegmen(0, 4000, [], "mic", "M. Rafly Saputra") == "M. Rafly Saputra (Anda)"
    assert tentukanPembicaraSegmen(0, 4000, [], "loopback", "M. Rafly Saputra") == "Pembicara"


def test_proses_segmen_whisper_diskusi_penuh():
    segmen = [
        {"start": 0.0, "end": 4.0, "text": "tugas dikumpulkan hari Jumat ya"},
        {"start": 4.5, "end": 8.2, "text": "Baik pak, formatnya PDF atau repo GitHub?"},
    ]
    events = [
        {"mulai_ms": 40000, "selesai_ms": 44500, "nama_pembicara": "Dosen Eko", "sumber_sinyal": "caption", "confidence": 2.0},
        {"mulai_ms": 44600, "selesai_ms": 49000, "nama_pembicara": "Siti", "sumber_sinyal": "caption", "confidence": 2.0},
    ]
    hasil = prosesSegmenWhisper(
        segmen,
        chunkMulaiMs=40000,
        speakerEvents=events,
        sumberAudio="loopback",
        namaPengguna="M. Rafly Saputra",
        teksSebelumnya="Jangan lupa nanti tugas dikumpulkan",
    )
    assert len(hasil) == 2
    assert hasil[0]["teks"] == "hari Jumat ya"
    assert hasil[0]["nama_pembicara"] == "Dosen Eko"
    assert hasil[1]["nama_pembicara"] == "Siti"


def test_bersihkan_nama_pembicara_dobel_dan_nama_asli_aman():
    assert bersihkanNamaPembicara("Abdul GhodirAbdul Ghodir") == "Abdul Ghodir"
    assert (
        bersihkanNamaPembicara("M. SURYA GYMNASTYARM. SURYA GYMNASTYAR")
        == "M. SURYA GYMNASTYAR"
    )
    assert bersihkanNamaPembicara("Abdul Ghodir Abdul Ghodir") == "Abdul Ghodir"
    assert bersihkanNamaPembicara("Elena (Anda)Elena (Anda)") == "Elena (Anda)"

    # nama pendek atau berulang alami tidak boleh terpotong
    assert bersihkanNamaPembicara("Dodo") == "Dodo"
    assert bersihkanNamaPembicara("Ani Ani") == "Ani Ani"
    assert bersihkanNamaPembicara("Dedi Dedi") == "Dedi Dedi"
    assert bersihkanNamaPembicara("Budi Santoso") == "Budi Santoso"

    eventsDobel = [
        {
            "mulai_ms": 0,
            "selesai_ms": 4000,
            "nama_pembicara": "Abdul GhodirAbdul Ghodir",
            "sumber_sinyal": "tile",
            "confidence": 1.0,
        }
    ]
    assert (
        tentukanPembicaraSegmen(500, 3500, eventsDobel, "loopback", "M. Rafly Saputra")
        == "Abdul Ghodir"
    )


def test_filter_halusinasi_whisper_konservatif_dan_urutan_dedup():
    assert adalahHalusinasiWhisper({"text": "Tepuk tangan."}) is True
    assert adalahHalusinasiWhisper({"text": "Tepuk berpengaruh."}) is True
    assert adalahHalusinasiWhisper({"text": "Topik."}) is True
    assert adalahHalusinasiWhisper({"text": "Topik. Lanjutan,"}) is True
    assert (
        adalahHalusinasiWhisper(
            {"text": "Suara hening acak", "no_speech_prob": 0.92, "avg_logprob": -1.2}
        )
        is True
    )
    assert (
        adalahHalusinasiWhisper(
            {"text": "teks berulang terus menerus", "compression_ratio": 2.9}
        )
        is True
    )

    # kalimat rapat wajar dan pembicara pelan wajib lolos
    assert (
        adalahHalusinasiWhisper(
            {"text": "Mari kita tepuk tangan untuk presentasi kelompok 1."}
        )
        is False
    )
    assert adalahHalusinasiWhisper({"text": "Oke, Kak."}) is False
    assert adalahHalusinasiWhisper({"text": "Terima kasih, Kak."}) is False
    assert (
        adalahHalusinasiWhisper(
            {"text": "Ini kondisi fisiknya.", "no_speech_prob": 0.65, "avg_logprob": -0.8}
        )
        is False
    )
    assert adalahHalusinasiWhisper({"text": "Tanpa metrik tetap lolos."}) is False

    # urutan dedup: segmen 1 halusinasi dibuang, segmen 2 tetap di-dedup terhadap teksSebelumnya
    segmenCampur = [
        {"start": 0.0, "end": 1.0, "text": "Tepuk tangan."},
        {"start": 1.2, "end": 4.0, "text": "hasil akhirnya dipakai untuk menentukan desil"},
        {"start": 4.2, "end": 6.0, "text": "Terima kasih, Kak."},
    ]
    hasil = prosesSegmenWhisper(
        segmenCampur,
        chunkMulaiMs=10000,
        speakerEvents=[],
        sumberAudio="loopback",
        namaPengguna="M. Rafly Saputra",
        teksSebelumnya="Jadi setelah defuzifikasi hasil akhirnya dipakai",
    )
    assert [h["teks"] for h in hasil] == [
        "untuk menentukan desil",
        "Terima kasih, Kak.",
    ]


def test_filter_halusinasi_terima_kasih_dan_pengulangan_kata_serta_window_ketat():
    assert adalahHalusinasiWhisper({"text": "Tertima kasih."}) is True
    assert adalahHalusinasiWhisper({"text": "Terlihat terlihat."}) is True
    assert adalahHalusinasiWhisper({"text": "Oke oke oke."}) is True
    assert (
        adalahHalusinasiWhisper(
            {"text": "Terima kasih.", "no_speech_prob": 0.65, "avg_logprob": -0.35}
        )
        is True
    )
    assert (
        adalahHalusinasiWhisper(
            {"text": "Teks acak hening.", "no_speech_prob": 0.91, "avg_logprob": -0.3}
        )
        is True
    )
    assert (
        adalahHalusinasiWhisper(
            {"text": "Halo semua.", "no_speech_prob": 0.72, "avg_logprob": -0.65}
        )
        is True
    )

    # kata ulang wajar Bahasa Indonesia dan ucapan terima kasih nyata wajib tetap lolos
    assert adalahHalusinasiWhisper({"text": "Sama-sama."}) is False
    assert adalahHalusinasiWhisper({"text": "Kadang-kadang."}) is False
    assert adalahHalusinasiWhisper({"text": "Terima kasih, Kak."}) is False

    # chunk yang isinya hanya frasa rawan halusinasi tanpa konteks lain wajib dibuang
    hasilHeningTerimaKasih = prosesSegmenWhisper(
        [
            {"start": 0.0, "end": 1.2, "text": "Terima kasih."},
            {"start": 1.5, "end": 2.4, "text": "Terima kasih."},
        ],
        chunkMulaiMs=20000,
        speakerEvents=[],
        sumberAudio="loopback",
        namaPengguna="M. Rafly Saputra",
    )
    assert hasilHeningTerimaKasih == []

    hasilHeningTerserah = prosesSegmenWhisper(
        [{"start": 0.0, "end": 1.2, "text": "Terserah."}],
        chunkMulaiMs=30000,
        speakerEvents=[],
        sumberAudio="loopback",
        namaPengguna="M. Rafly Saputra",
    )
    assert hasilHeningTerserah == []

    # chunk dengan konteks kalimat asli tetap menyimpan ucapan terima kasihnya
    hasilPenutupAsli = prosesSegmenWhisper(
        [
            {"start": 0.0, "end": 3.0, "text": "Presentasi dari kelompok kami sudah selesai."},
            {"start": 3.2, "end": 4.2, "text": "Terima kasih."},
        ],
        chunkMulaiMs=40000,
        speakerEvents=[],
        sumberAudio="loopback",
        namaPengguna="M. Rafly Saputra",
    )
    assert [h["teks"] for h in hasilPenutupAsli] == [
        "Presentasi dari kelompok kami sudah selesai.",
        "Terima kasih.",
    ]

    # jendela pembicara ketat mengutamakan irisan langsung sebelum toleransi +-1 detik
    eventsKetat = [
        {"mulai_ms": 0, "selesai_ms": 3800, "nama_pembicara": "Pembicara A", "sumber_sinyal": "caption", "confidence": 2.0},
        {"mulai_ms": 4000, "selesai_ms": 8000, "nama_pembicara": "Pembicara B", "sumber_sinyal": "caption", "confidence": 2.0},
    ]
    assert (
        tentukanPembicaraSegmen(4100, 7500, eventsKetat, "loopback", "M. Rafly Saputra")
        == "Pembicara B"
    )
    assert (
        tentukanPembicaraSegmen(8500, 9500, eventsKetat, "loopback", "M. Rafly Saputra")
        == "Pembicara B"
    )


def test_deteksi_echo_speaker_ke_mic_dan_ucapan_asli_aman():
    # contoh nyata kebocoran speaker laptop ke mic saat memutar video YouTube
    teksLoopbackNyata = (
        "God. Hmm, ada AI lagi yang kalian pakai baru-baru ini yang lagi rame "
        "dibikinin tutorialnya oleh siapapun di luar sana bagaimana cara membuat "
        "sebuah produk dengan full AI anti-gravity opus 45 dan seterusnya untuk "
        "membuat sebuah workflow AI yang membuat kalian enak ngoding. Eh gak ngoding."
    )
    teksMicEchoNyata = (
        "Ada AI lagi yang kalian pakai baru-baru ini yang lagi rame dibikin "
        "tutorialnya oleh siapapun di luar sana bagaimana cara membuat sebuah "
        "produk dengan full AI, RT Graffiti, Focus 45, dan seterusnya."
    )
    assert adalahEchoSpeakerKeMic(teksMicEchoNyata, teksLoopbackNyata) is True

    # echo identik minimal 4 kata wajib terdeteksi
    assert (
        adalahEchoSpeakerKeMic(
            "Bagaimana cara membuat sebuah produk",
            "Ini menjelaskan bagaimana cara membuat sebuah produk web",
        )
        is True
    )

    # balasan singkat <4 kata dan tanggapan asli pengguna tidak boleh dianggap echo
    assert adalahEchoSpeakerKeMic("Iya, sudah jelas, Kak.", teksLoopbackNyata) is False
    assert adalahEchoSpeakerKeMic("Terima kasih, Kak.", teksLoopbackNyata) is False
    assert (
        adalahEchoSpeakerKeMic(
            "Semuanya sudah commit, Kak. Kita baginya per view.",
            "Itu semuanya komit ya? Komit kan itu?",
        )
        is False
    )
    assert (
        adalahEchoSpeakerKeMic(
            "Saya mengerjakan Dockerfile dan docker compose untuk tiga container aplikasi.",
            teksLoopbackNyata,
        )
        is False
    )
