from backend.speaker_aligner import (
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
