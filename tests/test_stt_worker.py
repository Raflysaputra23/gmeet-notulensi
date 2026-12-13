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

    transkrip = dbUji.ambilTranskripSesi("sesi-stt")
    assert len(transkrip) == 1
    assert transkrip[0]["nama_pembicara"] == "Dosen Andi"
    assert "Docker" in transkrip[0]["teks"]
    assert len(notified) == 1
