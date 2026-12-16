from pathlib import Path
import time
import httpx
import pytest

from backend.ai_clients import KlienAI
from backend.stt_worker import WorkerTranskrip


@pytest.mark.asyncio
async def test_worker_stt_sukses_dan_retry_429(dbUji, configUji, tmp_path: Path):
    fileMp3 = tmp_path / "loopback_0001.mp3"
    fileMp3.write_bytes(b"ID3dummy-mp3-data")

    dbUji.buatSesi("sesi-stt", "Kuliah Cloud Computing", "gmeet")
    dbUji.gabungDaftarPeserta("sesi-stt", ["Dosen Andi", "M. Rafly Saputra"])
    dbUji.tambahSpeakerEvents(
        "sesi-stt",
        [
            {"mulaiMs": 0, "selesaiMs": 5000, "namaPembicara": "Dosen Andi", "sumberSinyal": "caption", "confidence": 2.0}
        ],
    )
    chunkId = dbUji.tambahChunk("sesi-stt", 1, "loopback", str(fileMp3), 0, 10000)

    panggilan = {"count": 0, "prompt": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        panggilan["count"] += 1
        bodyText = request.content.decode("utf-8", errors="ignore")
        panggilan["prompt"] = bodyText
        if panggilan["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "rate limit"})
        return httpx.Response(
            200,
            json={
                "segments": [
                    {"start": 0.0, "end": 4.2, "text": "Silakan kerjakan tugas Docker sebelum Minggu."}
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as httpClient:
        klien = KlienAI(lambda: configUji, httpClient=httpClient)
        notified: list = []
        worker = WorkerTranskrip(
            dbUji,
            klien,
            lambda: configUji,
            onTranskripBaru=lambda sid, segs: notified.append((sid, segs)),
        )

        # panggilan pertama kena 429 -> masuk status retry
        assert await worker.prosesSatuChunk() is True
        c1 = dbUji.daftarChunkSesi("sesi-stt")[0]
        assert c1["status"] == "retry"
        assert c1["percobaan"] == 1

        # simulasi waktu retry sudah tiba
        dbUji.perbaruiChunk(chunkId, retry_setelah=time.time() - 1)
        assert await worker.prosesSatuChunk() is True

    c2 = dbUji.daftarChunkSesi("sesi-stt")[0]
    assert c2["status"] == "done"
    assert "Kuliah Cloud Computing" in panggilan["prompt"]
    assert "Dosen Andi" in panggilan["prompt"]
    assert "Topik:" not in panggilan["prompt"]
    assert "Lanjutan:" not in panggilan["prompt"]

    transkrip = dbUji.ambilTranskripSesi("sesi-stt")
    assert len(transkrip) == 1
    assert transkrip[0]["nama_pembicara"] == "Dosen Andi"
    assert "Docker" in transkrip[0]["teks"]
    assert len(notified) == 1


@pytest.mark.asyncio
async def test_prompt_konteks_alami_batas_kata_dan_chunk_halusinasi_penuh(
    dbUji, configUji, tmp_path: Path
):
    from backend.stt_worker import _potongAkhirBatasKata

    # batas kata tidak boleh memotong kata di tengah saat teks panjang
    teksPanjang = (
        "Pengujian dilakukan dengan membandingkan hasil perhitungan manual pada studi kasus "
        "data keluarga Budi Santoso terhadap keluaran implementasi aplikasi web fuzzy inference "
        "Mamdani yang menggunakan metode defuzifikasi centroid"
    )
    potongan = _potongAkhirBatasKata(teksPanjang, maksKarakter=90)
    assert len(potongan) <= 90
    assert not potongan.startswith("ementasi")
    assert potongan.startswith("aplikasi web") or potongan.startswith("implementasi")

    # kode room GMeet tanpa peserta menghasilkan prompt kosong di chunk pertama
    dbUji.buatSesi("sesi-kode", "ioy-pzkx-spm", "gmeet")
    file1 = tmp_path / "loopback_0001.mp3"
    file1.write_bytes(b"ID3c1")
    dbUji.tambahChunk("sesi-kode", 1, "loopback", str(file1), 0, 10000)

    # chunk ke-2 punya riwayat ucapan asli -> kirim ucapan alami di prompt
    file2 = tmp_path / "loopback_0002.mp3"
    file2.write_bytes(b"ID3c2")
    dbUji.tambahChunk("sesi-kode", 2, "loopback", str(file2), 10000, 20000)

    panggilanLog: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        panggilanLog.append(request.content.decode("utf-8", errors="ignore"))
        if len(panggilanLog) == 1:
            return httpx.Response(
                200,
                json={"segments": [{"start": 0.0, "end": 2.0, "text": "Tepuk tangan."}]},
            )
        return httpx.Response(
            200,
            json={"segments": [{"start": 0.0, "end": 3.0, "text": "Materi berlanjut ke validasi web."}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        worker = WorkerTranskrip(dbUji, klien, lambda: configUji)

        # chunk 1 berisi hanya halusinasi -> selesai "done", 0 segmen sampah tersimpan
        assert await worker.prosesSatuChunk() is True
        c1 = dbUji.daftarChunkSesi("sesi-kode")[0]
        assert c1["status"] == "done"
        assert dbUji.ambilTranskripSesi("sesi-kode") == []
        assert 'name="prompt"' not in panggilanLog[0]

        # tambahkan ucapan asli agar chunk 2 mewarisi ucapan alami tanpa label Topik/Lanjutan
        dbUji.tambahSegmenTranskrip(
            "sesi-kode",
            c1["id"],
            [{"mulai_ms": 1000, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": teksPanjang}],
        )
        assert await worker.prosesSatuChunk() is True
        assert 'name="prompt"' in panggilanLog[1]
        assert "Topik:" not in panggilanLog[1]
        assert "Lanjutan:" not in panggilanLog[1]
        assert "Mamdani yang menggunakan metode defuzifikasi centroid" in panggilanLog[1]


@pytest.mark.asyncio
async def test_putus_bola_salju_prompt_dan_jarak_waktu_overlap(
    dbUji, configUji, tmp_path: Path
):
    dbUji.buatSesi("sesi-anti-salju", "Presentasi Docker", "gmeet")

    f1 = tmp_path / "loopback_0001.mp3"
    f1.write_bytes(b"ID3a")
    c1 = dbUji.tambahChunk("sesi-anti-salju", 1, "loopback", str(f1), 0, 45_000)

    # segmen pendek berulang tidak boleh masuk ke prompt chunk berikutnya
    dbUji.tambahSegmenTranskrip(
        "sesi-anti-salju",
        c1,
        [{"mulai_ms": 40_000, "selesai_ms": 44_000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Terima kasih. Terima kasih."}],
    )
    f2 = tmp_path / "loopback_0002.mp3"
    f2.write_bytes(b"ID3b")
    dbUji.tambahChunk("sesi-anti-salju", 2, "loopback", str(f2), 43_000, 88_000)

    # chunk setelah jeda >90 detik tetap harus memutus prompt meski sudah bukan chunk pertama
    fJeda = tmp_path / "loopback_0003.mp3"
    fJeda.write_bytes(b"ID3jeda")
    dbUji.tambahChunk("sesi-anti-salju", 3, "loopback", str(fJeda), 200_000, 245_000)

    f3 = tmp_path / "loopback_0004.mp3"
    f3.write_bytes(b"ID3c")
    c3 = dbUji.tambahChunk("sesi-anti-salju", 4, "loopback", str(f3), 300_000, 345_000)

    # ucapan panjang yang selesai dalam <15 detik wajib tetap terkena dedup overlap meski mulai_ms > 15 detik lalu
    dbUji.tambahSegmenTranskrip(
        "sesi-anti-salju",
        c3,
        [
            {
                "mulai_ms": 310_000,
                "selesai_ms": 344_500,
                "nama_pembicara": "Dosen",
                "sumber_audio": "loopback",
                "teks": "Selanjutnya kita cek bagian konfigurasi jaringan Docker Compose agar port bisa diakses dari browser lokal",
            }
        ],
    )
    f4 = tmp_path / "loopback_0005.mp3"
    f4.write_bytes(b"ID3d")
    dbUji.tambahChunk("sesi-anti-salju", 5, "loopback", str(f4), 343_000, 388_000)

    promptTerekam: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        promptTerekam.append(request.content.decode("utf-8", errors="ignore"))
        idx = len(promptTerekam)
        if idx == 3:
            return httpx.Response(
                200,
                json={"segments": [{"start": 0.0, "end": 4.0, "text": "port bisa diakses dari browser lokal lewat HTTP."}]},
            )
        return httpx.Response(200, json={"segments": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        worker = WorkerTranskrip(dbUji, klien, lambda: configUji)

        # c1 & c3 sudah selesai; c2, cJeda, c4 siap diproses
        dbUji.perbaruiChunk(c1, status="done")
        dbUji.perbaruiChunk(c3, status="done")

        assert await worker.prosesSatuChunk() is True
        assert await worker.prosesSatuChunk() is True
        assert await worker.prosesSatuChunk() is True

    # chunk 2: teksSebelum cuma "Terima kasih. Terima kasih." -> prompt harus kosong
    assert 'name="prompt"' not in promptTerekam[0]
    # chunk 3: jarak ke segmen terakhir > 90 detik & bukan chunk pertama -> prompt harus kosong
    assert 'name="prompt"' not in promptTerekam[1]
    # chunk 5: ucapan substantif baru selesai 344.5s (< 90s & < 15s untuk overlap) -> prompt terkirim dan overlap ter-dedup
    assert 'name="prompt"' in promptTerekam[2]
    assert "browser lokal" in promptTerekam[2]

    seg4 = [s for s in dbUji.ambilTranskripSesi("sesi-anti-salju") if s["mulai_ms"] >= 343_000]
    assert len(seg4) == 1
    assert seg4[0]["teks"] == "lewat HTTP."


@pytest.mark.asyncio
async def test_filter_anti_echo_silang_dua_arah_dan_sse_hapus(
    dbUji, configUji, tmp_path: Path
):
    dbUji.buatSesi("sesi-anti-echo", "Tes Echo Speaker", "manual")

    # skenario Arah 1: loopback masuk duluan, lalu mic berisi echo harus langsung dibuang sebelum simpan
    fLoop1 = tmp_path / "loopback_0001.mp3"
    fLoop1.write_bytes(b"ID3L1")
    cLoop1 = dbUji.tambahChunk("sesi-anti-echo", 1, "loopback", str(fLoop1), 10_000, 30_000)

    fMicEcho1 = tmp_path / "mic_0001.mp3"
    fMicEcho1.write_bytes(b"ID3M1")
    cMicEcho1 = dbUji.tambahChunk("sesi-anti-echo", 1, "mic", str(fMicEcho1), 12_000, 32_000)

    # skenario Arah 2: mic auto-flush lebih dulu datang di 110 detik, baru loopback menyusul di 112 detik
    fMicEcho2 = tmp_path / "mic_0002.mp3"
    fMicEcho2.write_bytes(b"ID3M2")
    cMicEcho2 = dbUji.tambahChunk("sesi-anti-echo", 2, "mic", str(fMicEcho2), 110_000, 125_000)

    fLoop2 = tmp_path / "loopback_0002.mp3"
    fLoop2.write_bytes(b"ID3L2")
    cLoop2 = dbUji.tambahChunk("sesi-anti-echo", 2, "loopback", str(fLoop2), 112_000, 145_000)

    teksLoopUtama = (
        "Ada AI lagi yang kalian pakai baru-baru ini yang lagi rame dibikinin "
        "tutorialnya untuk membuat workflow AI."
    )
    teksMicEcho = (
        "Ada AI lagi yang kalian pakai baru-baru ini yang lagi rame dibikin "
        "tutorialnya untuk membuat workflow baru."
    )
    teksMicAsli = "Baik, di sini saya mengerjakan Dockerfile dan docker compose backend."

    responPerChunk = {
        "loopback_0001.mp3": [{"start": 1.0, "end": 8.0, "text": teksLoopUtama}],
        "mic_0001.mp3": [
            {"start": 1.0, "end": 6.0, "text": teksMicEcho},
            {"start": 7.0, "end": 12.0, "text": teksMicAsli},
        ],
        "mic_0002.mp3": [
            {"start": 1.0, "end": 7.0, "text": teksMicEcho},
            {"start": 8.0, "end": 13.0, "text": "Untuk container utama sudah aman."},
        ],
        "loopback_0002.mp3": [{"start": 1.0, "end": 9.0, "text": teksLoopUtama}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode("utf-8", errors="ignore")
        for namaFile, segs in responPerChunk.items():
            if namaFile in body:
                return httpx.Response(200, json={"segments": segs})
        return httpx.Response(200, json={"segments": []})

    eventBaru: list = []
    eventHapus: list = []

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        worker = WorkerTranskrip(
            dbUji,
            klien,
            lambda: configUji,
            onTranskripBaru=lambda sid, segs: eventBaru.append((sid, segs)),
            onTranskripDihapus=lambda sid, ids: eventHapus.append((sid, ids)),
        )

        # proses urut cLoop1 -> cMicEcho1 -> cMicEcho2 -> cLoop2
        for _ in range(4):
            assert await worker.prosesSatuChunk() is True

    semuaTeks = [(s["sumber_audio"], s["teks"]) for s in dbUji.ambilTranskripSesi("sesi-anti-echo")]
    # hanya loopback + ucapan asli mic yang tersisa, echo mic Arah 1 & Arah 2 bersih total
    assert ("loopback", teksLoopUtama) in semuaTeks
    assert ("mic", teksMicAsli) in semuaTeks
    assert ("mic", "Untuk container utama sudah aman.") in semuaTeks
    assert not any(t == teksMicEcho for _, t in semuaTeks)
    # arah 2 wajib memicu callback penghapusan SSE
    assert len(eventHapus) == 1
    assert eventHapus[0][0] == "sesi-anti-echo"
    assert len(eventHapus[0][1]) == 1
    assert cLoop1 and cMicEcho1 and cMicEcho2 and cLoop2
