from backend.speaker_aligner import (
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
