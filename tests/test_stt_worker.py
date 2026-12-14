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
