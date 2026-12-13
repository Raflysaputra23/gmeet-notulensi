import json
from pathlib import Path
import httpx
import pytest

from backend.ai_clients import KlienAI
from backend.summarizer import PerangkumNotulen, ekstrakJsonDariTeks, formatTimestamp, renderMarkdownNotulen


def test_ekstrak_json_dan_timestamp():
    assert formatTimestamp(65000) == "01:05"
    assert formatTimestamp(3661000) == "01:01:01"
    obj = ekstrakJsonDariTeks('```json\n{"topik": "REST API"}\n```')
    assert obj["topik"] == "REST API"

    mdFallback = renderMarkdownNotulen(
        {"judul": "Uji Item Non-Dict"},
        {
            "ringkasanSingkat": "Ringkas",
            "infoPenting": ["Tugas dikumpulkan Senin"],
            "topikMateri": ["Topik Polos"],
            "konsepIstilah": ["Istilah Polos"],
            "diskusiTanyaJawab": ["Diskusi Polos"],
            "tindakLanjut": ["Review catatan"],
        },
        [],
    )
    assert "Tugas dikumpulkan Senin" in mdFallback
    assert "Topik Polos" in mdFallback
    assert "Review catatan" in mdFallback


@pytest.mark.asyncio
async def test_split_routing_live_groq_dan_final_gemini_diskusi(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-sum", "Kuliah Arsitektur API", "gmeet", meetUrl="https://meet.google.com/abc-defg-hij")
    dbUji.gabungDaftarPeserta("sesi-sum", ["Dosen Rina", "Budi", "M. Rafly Saputra"])
    c1 = dbUji.tambahChunk("sesi-sum", 1, "loopback", "a.mp3", 0, 45000, status="done")
    folderAudio = tmp_path / "audio" / "sesi-sum"
    folderAudio.mkdir(parents=True)
    (folderAudio / "loopback_0001.mp3").write_bytes(b"audio")

    dbUji.tambahSegmenTranskrip(
        "sesi-sum",
        c1,
        [
            {"mulai_ms": 1000, "selesai_ms": 12000, "nama_pembicara": "Dosen Rina", "sumber_audio": "loopback", "teks": "Hari ini kita bahas idempotency pada REST API dan tugas proyek dikumpulkan Jumat jam 23.59."},
            {"mulai_ms": 13000, "selesai_ms": 20000, "nama_pembicara": "Budi", "sumber_audio": "loopback", "teks": "Bu Rina, apakah metode PUT harus selalu idempoten?"},
            {"mulai_ms": 21000, "selesai_ms": 30000, "nama_pembicara": "M. Rafly Saputra (Anda)", "sumber_audio": "mic", "teks": "Izin tanya juga bu, tugasnya dikerjakan per kelompok atau individu?"},
        ],
    )

    panggilanUrl: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        panggilanUrl.append(str(request.url))
        if "api.groq.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "rentangWaktu": "00:01 - 00:30",
                                        "topik": "Idempotency REST API & Info Tugas",
                                        "poinRingkas": ["Dosen Rina menjelaskan konsep idempotency REST API."],
                                        "infoPenting": [
                                            {
                                                "kategori": "deadline",
                                                "waktuLabel": "00:01",
                                                "namaPembicara": "Dosen Rina",
                                                "isi": "Tugas proyek dikumpulkan Jumat jam 23.59",
                                            }
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "ringkasanSingkat": "Dosen Rina membahas idempotency REST API dan mengumumkan deadline tugas.",
                                            "infoPenting": [
                                                {
                                                    "kategori": "deadline",
                                                    "waktuLabel": "00:01",
                                                    "namaPembicara": "Dosen Rina",
                                                    "isi": "Tugas proyek dikumpulkan Jumat jam 23.59",
                                                }
                                            ],
                                            "topikMateri": [
                                                {
                                                    "judul": "Idempotency pada REST API",
                                                    "rentangWaktu": "00:01 - 00:30",
                                                    "penjelasan": "Membahas perilaku metode PUT dan desain endpoint.",
                                                    "poinKunci": ["PUT bersifat idempoten"],
                                                }
                                            ],
                                            "konsepIstilah": [{"istilah": "Idempotency", "penjelasan": "Hasil request berulang tetap sama."}],
                                            "diskusiTanyaJawab": [
                                                {
                                                    "waktu": "00:13",
                                                    "penanya": "Budi",
                                                    "penjawab": "Dosen Rina",
                                                    "pertanyaan": "Apakah PUT harus selalu idempoten?",
                                                    "jawaban": "Ya, sesuai standar REST.",
                                                },
                                                {
                                                    "waktu": "00:21",
                                                    "penanya": "M. Rafly Saputra (Anda)",
                                                    "penjawab": "Dosen Rina",
                                                    "pertanyaan": "Apakah tugas dikerjakan per kelompok atau individu?",
                                                    "jawaban": "Dibahas di sesi penutup.",
                                                },
                                            ],
                                            "tindakLanjut": ["Kerjakan tugas proyek sebelum Jumat 23.59"],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    folderNotes = tmp_path / "notes"
    async with httpx.AsyncClient(transport=transport) as httpClient:
        klien = KlienAI(lambda: configUji, httpClient=httpClient)
        perangkum = PerangkumNotulen(dbUji, klien, lambda: configUji, folderNotes)

        live = await perangkum.buatLiveCatchup("sesi-sum")
        assert live is not None
        assert "api.groq.com" in panggilanUrl[0]
        assert len(live["importantAlerts"]) == 1

        final = await perangkum.buatRangkumanFinal("sesi-sum")
        assert any("generativelanguage.googleapis.com" in u for u in panggilanUrl)
        assert "Budi" in final["markdown"]
        assert "M. Rafly Saputra (Anda)" in final["markdown"]
        assert "Jumat jam 23.59" in final["markdown"]
        assert Path(final["pathMarkdown"]).exists()
        assert not folderAudio.exists()


@pytest.mark.asyncio
async def test_map_reduce_groq_fallback_retry_429(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-mr", "Kuliah Panjang", "gmeet")
    c1 = dbUji.tambahChunk("sesi-mr", 1, "loopback", "a.mp3", 0, 45000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-mr",
        c1,
        [{"mulai_ms": 1000, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Pembahasan sistem terdistribusi dan konsensus Raft."}],
    )

    state = {"groqCalls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in str(request.url):
            return httpx.Response(503, json={"error": "unavailable"})
        state["groqCalls"] += 1
        if state["groqCalls"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "tpm"})
        if state["groqCalls"] == 2:
            return httpx.Response(200, json={"choices": [{"message": {"content": "Ringkasan bagian 1: Raft."}}]})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "ringkasanSingkat": "Membahas konsensus Raft.",
                                    "infoPenting": [],
                                    "topikMateri": [],
                                    "konsepIstilah": [],
                                    "diskusiTanyaJawab": [],
                                    "tindakLanjut": [],
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as httpClient:
        klien = KlienAI(lambda: configUji, httpClient=httpClient)
        perangkum = PerangkumNotulen(dbUji, klien, lambda: configUji, tmp_path / "notes", jedaMapReduceDetik=0.0)
        hasil = await perangkum.buatRangkumanFinal("sesi-mr")

    assert state["groqCalls"] == 3
    assert "konsensus Raft" in hasil["markdown"]
