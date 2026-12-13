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


@pytest.mark.asyncio
async def test_tanya_notulen_routing_multi_turn_dan_catchup_instan(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-fitur", "Kuliah Kubernetes", "gmeet")
    c1 = dbUji.tambahChunk("sesi-fitur", 1, "loopback", "a.mp3", 0, 650000, status="done")

    # sesi kosong harus menolak tanyaNotulen & buatCatchupInstan mengembalikan adaTranskrip False
    dbUji.buatSesi("sesi-kosong", "Sesi Kosong", "manual")
    with pytest.raises(ValueError, match="Belum ada transkrip"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as hc:
            pKosong = PerangkumNotulen(dbUji, KlienAI(lambda: configUji, httpClient=hc), lambda: configUji, tmp_path / "n0")
            await pKosong.tanyaNotulen("sesi-kosong", "Apa bahasannya?")

    dbUji.tambahSegmenTranskrip(
        "sesi-fitur",
        c1,
        [
            {"mulai_ms": 15000, "selesai_ms": 25000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Deployment Kubernetes mengatur replika Pod."},
            {"mulai_ms": 580000, "selesai_ms": 600000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Tugas dikumpulkan hari Rabu jam 20.00 melalui portal."},
        ],
    )

    panggilan: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        panggilan.append({"url": url, "body": body})
        if "api.groq.com" in url:
            pesanUser = body["messages"][-1]["content"]
            if "Jendela Waktu:" in pesanUser:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "topik": "Info Tugas Kubernetes",
                                            "ringkasanSingkat": "Dosen mengumumkan jadwal pengumpulan tugas.",
                                            "poinUtama": ["Tugas dikumpulkan Rabu 20.00 di portal."],
                                            "infoPenting": ["Deadline tugas Rabu jam 20.00"],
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
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "jawaban": "Tugas dikumpulkan Rabu jam 20.00 melalui portal.",
                                        "rujukan": [
                                            {
                                                "waktu": "09:40",
                                                "pembicara": "Dosen",
                                                "kutipan": "Tugas dikumpulkan hari Rabu jam 20.00",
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
                                            "jawaban": "Jawaban dari Gemini untuk transkrip panjang.",
                                            "rujukan": [],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as httpClient:
        klien = KlienAI(lambda: configUji, httpClient=httpClient)
        perangkum = PerangkumNotulen(dbUji, klien, lambda: configUji, tmp_path / "notes")

        kosongCatchup = await perangkum.buatCatchupInstan("sesi-kosong", menit=5)
        assert kosongCatchup["ok"] is False
        assert kosongCatchup["adaTranskrip"] is False

        catchup5 = await perangkum.buatCatchupInstan("sesi-fitur", menit=5)
        assert catchup5["ok"] is True
        assert catchup5["menit"] == 5
        assert catchup5["jumlahSegmen"] == 1
        assert "Info Tugas" in catchup5["topik"]
        # pastikan catchup instan tidak mencemari live_summaries maupun important_alerts
        assert dbUji.ambilLiveSummaries("sesi-fitur") == []
        assert dbUji.ambilImportantAlerts("sesi-fitur") == []

        qa1 = await perangkum.tanyaNotulen("sesi-fitur", "Kapan deadline tugasnya?")
        assert qa1["sumber_model"] == "Groq"
        assert "Rabu" in qa1["jawaban"]
        assert qa1["rujukan"][0]["waktu"] == "09:40"

        # tanya kedua harus membawa riwayat sebelumnya dalam prompt
        await perangkum.tanyaNotulen("sesi-fitur", "Dikumpulkan lewat apa?")
        promptKedua = panggilan[-1]["body"]["messages"][-1]["content"]
        assert "Kapan deadline tugasnya?" in promptKedua

        # transkrip sangat panjang (>26000 char) harus mengutamakan Gemini
        dbUji.buatSesi("sesi-panjang", "Kuliah 3 Jam", "gmeet")
        c2 = dbUji.tambahChunk("sesi-panjang", 1, "loopback", "b.mp3", 0, 90000, status="done")
        dbUji.tambahSegmenTranskrip(
            "sesi-panjang",
            c2,
            [{"mulai_ms": 1000, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Materi sangat panjang " * 1400}],
        )
        qaPanjang = await perangkum.tanyaNotulen("sesi-panjang", "Ringkas materi panjang ini")
        assert qaPanjang["sumber_model"] == "Gemini"


@pytest.mark.asyncio
async def test_buat_catchup_instan_panjang_dan_item_dict(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-catchup-padat", "Rapat Panjang Padat", "gmeet")
    c1 = dbUji.tambahChunk("sesi-catchup-padat", 1, "loopback", "a.mp3", 0, 900000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-catchup-padat",
        c1,
        [
            {"mulai_ms": 1000, "selesai_ms": 20000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Detail panjang topik awal " * 1200},
            {"mulai_ms": 700000, "selesai_ms": 720000, "nama_pembicara": "Budi", "sumber_audio": "loopback", "teks": "Deadline revisi UI pada hari Senin sore."},
        ],
    )

    panggilan: list[dict] = []

    def handlerPadat(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        panggilan.append({"url": url, "body": body})
        if "generativelanguage.googleapis.com" in url:
            # simulasikan Gemini sementara unavailable agar fallback Groq potongan <= 22k juga teruji
            return httpx.Response(503, json={"error": "overloaded"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "topik": "Finalisasi UI",
                                    "ringkasanSingkat": "Tim menyepakati jadwal revisi UI.",
                                    "poinUtama": [{"poin": "Revisi UI difinalkan sebelum Senin."}],
                                    "infoPenting": [
                                        {
                                            "kategori": "deadline",
                                            "waktuLabel": "11:40",
                                            "namaPembicara": "Budi",
                                            "isi": "Deadline revisi UI Senin sore",
                                        }
                                    ],
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerPadat)) as httpClient:
        klien = KlienAI(lambda: configUji, httpClient=httpClient)
        perangkum = PerangkumNotulen(dbUji, klien, lambda: configUji, tmp_path / "notes")
        res = await perangkum.buatCatchupInstan("sesi-catchup-padat", menit=15)

    assert len(panggilan) == 2
    assert "generativelanguage.googleapis.com" in panggilan[0]["url"]
    assert "api.groq.com" in panggilan[1]["url"]
    assert len(panggilan[1]["body"]["messages"][-1]["content"]) <= 23000
    assert res["ok"] is True
    assert res["poinUtama"] == ["Revisi UI difinalkan sebelum Senin."]
    assert len(res["infoPenting"]) == 1
    assert "{" not in res["infoPenting"][0]
    assert "[DEADLINE]" in res["infoPenting"][0]
    assert "Deadline revisi UI Senin sore" in res["infoPenting"][0]
