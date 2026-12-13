from pathlib import Path
import time

import pytest

from backend.config import (
    KonfigurasiApp,
    muatKonfigurasi,
    perbaruiKonfigurasi,
    samarkanKonfigurasi,
    validasiUrlWebhookGdocs,
)


def test_config_masking_dan_preserve_secret(tmp_path: Path):
    pathCfg = tmp_path / "config.json"
    cfg = muatKonfigurasi(pathCfg)
    assert cfg.localToken
    assert cfg.gdocsWebhookSecret

    cfg = perbaruiKonfigurasi(
        cfg,
        {"groqApiKey": "gsk_rahasia_9876", "geminiApiKey": "AIza_rahasia_4321"},
        pathCfg,
    )
    tersamar = samarkanKonfigurasi(cfg)
    assert tersamar["groqApiKey"] == "****9876"
    assert tersamar["geminiApiKey"] == "****4321"
    assert tersamar["groqTersedia"] is True
    assert "localToken" not in tersamar

    # update pengaturan lain dengan nilai tersamar tidak menghapus key asli
    # dan field terkunci localToken/port tidak boleh bisa ditimpa
    tokenAsli = cfg.localToken
    cfg2 = perbaruiKonfigurasi(
        cfg,
        {
            "groqApiKey": "****9876",
            "geminiApiKey": "****4321",
            "bahasaTranskrip": "en",
            "localToken": "lemah",
            "port": 9999,
        },
        pathCfg,
    )
    assert cfg2.groqApiKey == "gsk_rahasia_9876"
    assert cfg2.geminiApiKey == "AIza_rahasia_4321"
    assert cfg2.bahasaTranskrip == "en"
    assert cfg2.localToken == tokenAsli
    assert cfg2.port == 8765


def test_validasi_url_webhook_gdocs():
    assert validasiUrlWebhookGdocs("") == ""
    ok = validasiUrlWebhookGdocs("https://script.google.com/macros/s/AKfycb123/exec")
    assert ok.startswith("https://script.google.com/macros/s/")
    for buruk in [
        "http://script.google.com/macros/s/abc/exec",
        "https://evil.example.com/macros/s/abc/exec",
        "http://127.0.0.1:8765/api/health",
    ]:
        with pytest.raises(ValueError):
            validasiUrlWebhookGdocs(buruk)


def test_crud_sesi_dan_antrean_chunk(dbUji):
    sesi = dbUji.buatSesi("sesi-01", "Kuliah Sistem Terdistribusi", "gmeet", meetingCode="abc-defg-hij")
    assert sesi["judul"] == "Kuliah Sistem Terdistribusi"
    assert sesi["status"] == "RECORDING"

    peserta = dbUji.gabungDaftarPeserta("sesi-01", ["Pak Budi", "M. Rafly Saputra", "Pak Budi"])
    assert peserta == ["Pak Budi", "M. Rafly Saputra"]

    c1 = dbUji.tambahChunk("sesi-01", 1, "loopback", "a.mp3", 0, 45000)
    c2 = dbUji.tambahChunk("sesi-01", 2, "loopback", "b.mp3", 43000, 88000, status="retry")
    dbUji.perbaruiChunk(c2, retry_setelah=time.time() + 120)

    siap = dbUji.ambilChunkSiapProses()
    assert siap is not None
    assert siap["id"] == c1
    assert dbUji.hitungChunkBelumSelesai("sesi-01") == 2

    dbUji.perbaruiChunk(c1, status="done")
    assert dbUji.hitungChunkBelumSelesai("sesi-01") == 1


def test_speaker_events_live_summary_dan_pulihkan_sesi(dbUji):
    dbUji.buatSesi("sesi-02", "Diskusi Tugas", "gmeet")
    c1 = dbUji.tambahChunk("sesi-02", 1, "loopback", "x.mp3", 0, 45000, status="transcribing")
    dbUji.tambahSpeakerEvents(
        "sesi-02",
        [
            {"mulaiMs": 1000, "selesaiMs": 8000, "namaPembicara": "Bu Sari", "sumberSinyal": "caption", "confidence": 2.0},
            {"mulaiMs": 9000, "selesaiMs": 15000, "namaPembicara": "Andi", "sumberSinyal": "tile", "confidence": 1.0},
        ],
    )
    hasilEv = dbUji.ambilSpeakerEvents("sesi-02", 2000, 10000)
    assert len(hasilEv) == 2

    segmen = dbUji.tambahSegmenTranskrip(
        "sesi-02",
        c1,
        [{"mulai_ms": 1200, "selesai_ms": 6000, "nama_pembicara": "Bu Sari", "sumber_audio": "loopback", "teks": "Deadline Jumat"}],
    )
    assert len(segmen) == 1

    ringkas = dbUji.tambahLiveSummary("sesi-02", "00:00 - 03:00", "Pengumuman", ["Deadline Jumat"], segmen[0]["id"])
    assert ringkas["poin"] == ["Deadline Jumat"]

    alerts = dbUji.tambahImportantAlerts(
        "sesi-02",
        [{"kategori": "deadline", "waktuLabel": "00:01", "namaPembicara": "Bu Sari", "isi": "Deadline Jumat"}],
    )
    assert len(alerts) == 1

    tertunda = dbUji.pulihkanSesiMenggantung()
    assert "sesi-02" in tertunda
    sesiSetelah = dbUji.ambilSesi("sesi-02")
    assert sesiSetelah["status"] == "FINALIZING"
    chunkSetelah = dbUji.ambilChunkSiapProses()
    assert chunkSetelah is not None
    assert chunkSetelah["status"] == "pending"


def test_qa_history_cascade_dan_rentang_transkrip_terakhir(dbUji):
    dbUji.buatSesi("sesi-qa", "Kuliah Cloud", "gmeet")
    c1 = dbUji.tambahChunk("sesi-qa", 1, "loopback", "c1.mp3", 0, 700000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-qa",
        c1,
        [
            {"mulai_ms": 10000, "selesai_ms": 20000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Segmen awal menit 0."},
            {"mulai_ms": 420000, "selesai_ms": 430000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Segmen menit 7."},
            {"mulai_ms": 680000, "selesai_ms": 700000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Segmen terbaru menit 11."},
        ],
    )

    # jendela 5 menit (300000 ms) dari 700000 ms => batas 400000 ms (segmen menit 7 & 11 masuk)
    rentang5 = dbUji.ambilTranskripRentangTerakhir("sesi-qa", 300000)
    assert [s["mulai_ms"] for s in rentang5] == [420000, 680000]
    assert dbUji.ambilTranskripRentangTerakhir("sesi-tidak-ada", 300000) == []

    qa = dbUji.tambahRiwayatTanya(
        "sesi-qa",
        "Apa tugasnya?",
        "Tugas tentang Kubernetes.",
        "Groq",
        [{"waktu": "11:20", "pembicara": "Dosen", "kutipan": "Segmen terbaru"}],
    )
    assert qa["sumber_model"] == "Groq"
    assert len(dbUji.ambilRiwayatTanya("sesi-qa")) == 1
    assert dbUji.ambilRiwayatTanya("sesi-qa")[0]["rujukan"][0]["waktu"] == "11:20"

    assert dbUji.hapusRiwayatTanya("sesi-qa") == 1
    assert dbUji.ambilRiwayatTanya("sesi-qa") == []

    # verifikasi ON DELETE CASCADE saat sesi dihapus
    dbUji.tambahRiwayatTanya("sesi-qa", "Tanya kedua", "Jawab kedua", "Gemini", [])
    assert dbUji.hapusSesi("sesi-qa") is True
    assert dbUji.ambilRiwayatTanya("sesi-qa") == []
