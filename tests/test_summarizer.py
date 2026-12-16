import json
from pathlib import Path
import httpx
import pytest

from backend.ai_clients import ErrorKoneksiAI, ErrorKonfigurasiAI, ErrorRateLimit, KlienAI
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
        timeoutTercatat: list[float] = []
        panggilGeminiAsli = klien.panggilGemini

        async def spyGemini(*args, **kwargs):
            timeoutTercatat.append(float(kwargs.get("timeoutDetik", 0.0)))
            return await panggilGeminiAsli(*args, **kwargs)

        klien.panggilGemini = spyGemini  # type: ignore[method-assign]
        perangkum = PerangkumNotulen(dbUji, klien, lambda: configUji, folderNotes)

        live = await perangkum.buatLiveCatchup("sesi-sum")
        assert live is not None
        assert "api.groq.com" in panggilanUrl[0]
        assert len(live["importantAlerts"]) == 1

        final = await perangkum.buatRangkumanFinal("sesi-sum")
        assert any("generativelanguage.googleapis.com" in u for u in panggilanUrl)
        assert timeoutTercatat == [150.0]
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

    assert state["groqCalls"] == 2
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

    assert len(panggilan) == 5
    assert all("generativelanguage.googleapis.com" in p["url"] for p in panggilan[:4])
    assert "api.groq.com" in panggilan[4]["url"]
    assert len(panggilan[4]["body"]["messages"][-1]["content"]) <= 23000
    assert res["ok"] is True
    assert res["poinUtama"] == ["Revisi UI difinalkan sebelum Senin."]
    assert len(res["infoPenting"]) == 1
    assert "{" not in res["infoPenting"][0]
    assert "[DEADLINE]" in res["infoPenting"][0]
    assert "Deadline revisi UI Senin sore" in res["infoPenting"][0]


def _payloadGeminiSukses(teks: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": teks}]}}]},
    )


def _payloadGroqSukses(teks: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": teks}}]},
    )


def _rangkumanJsonContoh(judul: str = "Ringkasan Berhasil") -> str:
    return json.dumps(
        {
            "ringkasanSingkat": judul,
            "infoPenting": [],
            "topikMateri": [],
            "konsepIstilah": [],
            "diskusiTanyaJawab": [],
            "tindakLanjut": [],
        }
    )


@pytest.mark.asyncio
async def test_fallback_multimodel_gemini_503_400_dan_timeout(configUji):
    # skenario 1: model utama 503 -> langsung pindah ke gemini-4-hydrogen dan sukses
    url503: list[str] = []
    progres503: list[dict] = []

    def handler503(request: httpx.Request) -> httpx.Response:
        url503.append(str(request.url))
        if "gemini-3.8-flash" in str(request.url):
            return httpx.Response(503, json={"error": "overloaded"})
        return _payloadGeminiSukses("OK dari 4 hydrogen")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler503)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        hasil = await klien.panggilGemini(
            "sys", "usr", jsonMode=True, onProgres=progres503.append
        )
    assert hasil == "OK dari 4 hydrogen"
    assert len(url503) == 2
    assert "gemini-4-hydrogen" in url503[1]
    assert any(p.get("tahap") == "fallback" for p in progres503)

    # skenario 2: 400 di mode JSON -> retry 1x tanpa responseMimeType dan sukses
    body400: list[dict] = []

    def handler400(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        body400.append(body)
        if len(body400) == 1:
            return httpx.Response(400, json={"error": "responseMimeType tidak didukung"})
        return _payloadGeminiSukses('{"ok": true}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler400)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        hasil400 = await klien.panggilGemini("sys", "usr", jsonMode=True)
    assert hasil400 == '{"ok": true}'
    assert "responseMimeType" in body400[0]["generationConfig"]
    assert "responseMimeType" not in body400[1]["generationConfig"]

    # skenario 3: ReadTimeout -> pindah ke model Gemini berikutnya dan sukses
    urlTimeout: list[str] = []

    def handlerTimeout(request: httpx.Request) -> httpx.Response:
        urlTimeout.append(str(request.url))
        if "gemini-3.8-flash" in str(request.url):
            raise httpx.ReadTimeout("timeout simulasi", request=request)
        return _payloadGeminiSukses("Pulih setelah timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerTimeout)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        hasilTimeout = await klien.panggilGemini("sys", "usr")
    assert hasilTimeout == "Pulih setelah timeout"
    assert len(urlTimeout) == 2


@pytest.mark.asyncio
async def test_fallback_groq_400_json_validate_failed_dan_rotasi_429(configUji):
    # skenario 1: 400 json_validate_failed tanpa kata response_format -> lepas response_format dan sukses
    bodyGroq: list[dict] = []

    def handlerJsonValidate(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodyGroq.append(body)
        if len(bodyGroq) == 1:
            return httpx.Response(
                400,
                json={"error": {"code": "json_validate_failed", "message": "Failed to generate JSON"}},
            )
        return _payloadGroqSukses('{"jawaban": "Berhasil"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerJsonValidate)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        res = await klien.panggilGroqChat("sys", "usr", jsonMode=True)
    assert "Berhasil" in res
    assert "response_format" in bodyGroq[0]
    assert "response_format" not in bodyGroq[1]

    # skenario 2: model 1 -> 404, model 2 -> 429 -> rotasi ke model 3 llama-3.1-8b-instant dan sukses
    modelDicoba: list[str] = []

    def handlerRotasi429(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content.decode("utf-8"))["model"]
        modelDicoba.append(model)
        if model == "llama-3.3-70b-versatile":
            return httpx.Response(404, json={"error": "not found"})
        if model == "openai/gpt-oss-20b":
            return httpx.Response(429, headers={"Retry-After": "3"}, json={"error": "rate limit"})
        return _payloadGroqSukses("Sukses dari 8b instant")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerRotasi429)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        resRotasi = await klien.panggilGroqChat("sys", "usr")
    assert resRotasi == "Sukses dari 8b instant"
    assert modelDicoba == [
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-20b",
        "llama-3.1-8b-instant",
    ]

    # skenario 3: 404 pada model pertama lalu 429 pada model tersisa wajib tetap melempar ErrorRateLimit
    def handlerSemua429(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content.decode("utf-8"))["model"]
        if model == "llama-3.3-70b-versatile":
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "rate limit"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerSemua429)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        with pytest.raises(ErrorRateLimit) as errInfo:
            await klien.panggilGroqChat("sys", "usr")
    assert errInfo.value.retryAfter == 2.0


@pytest.mark.asyncio
async def test_retry_final_dua_putaran_dan_progres_realtime(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-retry2", "Kuliah Arsitektur", "gmeet")
    c1 = dbUji.tambahChunk("sesi-retry2", 1, "loopback", "a.mp3", 0, 15000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-retry2",
        c1,
        [{"mulai_ms": 1000, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Membahas circuit breaker."}],
    )

    state = {"gemini": 0}
    progresList: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "generativelanguage.googleapis.com" in url:
            state["gemini"] += 1
            # putaran 1 (4 kandidat Gemini) seluruhnya 503; putaran 2 kandidat pertama langsung 200
            if state["gemini"] <= 4:
                return httpx.Response(503, json={"error": "overload"})
            return _payloadGeminiSukses(_rangkumanJsonContoh("Sukses di percobaan kedua"))
        # putaran 1 Groq map-reduce seluruh model mengembalikan 500
        return httpx.Response(500, json={"error": "groq sementara gangguan"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        perangkum = PerangkumNotulen(
            dbUji,
            klien,
            lambda: configUji,
            tmp_path / "notes",
            jedaMapReduceDetik=0.0,
            jedaRetryFinalDetik=0.0,
            maksPercobaanFinal=2,
        )
        hasil = await perangkum.buatRangkumanFinal("sesi-retry2", onProgres=progresList.append)

    assert "Sukses di percobaan kedua" in hasil["markdown"]
    pesanGabung = [p["pesan"] for p in progresList]
    assert any("Percobaan 1/2" in m for m in pesanGabung)
    assert any("fallback Groq" in m for m in pesanGabung)
    assert any("retry ke-2" in m for m in pesanGabung)
    assert any("Percobaan 2/2" in m for m in pesanGabung)


@pytest.mark.asyncio
async def test_fail_fast_connect_error_dan_401(dbUji, configUji, tmp_path: Path):
    # uji ConnectError langsung berhenti di host tanpa coba model ke-2/3 atau putaran ke-2
    hitungan = {"gemini": 0, "groq": 0}

    def handlerPutus(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "generativelanguage.googleapis.com" in url:
            hitungan["gemini"] += 1
            raise httpx.ConnectError("internet putus", request=request)
        hitungan["groq"] += 1
        raise httpx.ConnectError("internet putus", request=request)

    dbUji.buatSesi("sesi-putus", "Sesi Offline", "manual")
    c1 = dbUji.tambahChunk("sesi-putus", 1, "loopback", "a.mp3", 0, 5000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-putus",
        c1,
        [{"mulai_ms": 0, "selesai_ms": 3000, "nama_pembicara": "Pembicara", "sumber_audio": "loopback", "teks": "Tes offline fail-fast."}],
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerPutus)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        perangkum = PerangkumNotulen(
            dbUji,
            klien,
            lambda: configUji,
            tmp_path / "notes_offline",
            jedaMapReduceDetik=0.0,
            jedaRetryFinalDetik=0.0,
            maksPercobaanFinal=2,
        )
        with pytest.raises(ErrorKoneksiAI):
            await perangkum.buatRangkumanFinal("sesi-putus")
    assert hitungan["gemini"] == 1
    assert hitungan["groq"] == 1

    # uji 401 langsung fail-fast tanpa pindah model
    panggilan401 = {"count": 0}

    def handler401(request: httpx.Request) -> httpx.Response:
        panggilan401["count"] += 1
        return httpx.Response(401, json={"error": "invalid api key"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler401)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        with pytest.raises(ErrorKonfigurasiAI):
            await klien.panggilGemini("sys", "usr")
    assert panggilan401["count"] == 1


@pytest.mark.asyncio
async def test_map_reduce_retry_non_json_reduce(dbUji, configUji, tmp_path: Path):
    dbUji.buatSesi("sesi-nonjson", "Kuliah Parser", "gmeet")
    c1 = dbUji.tambahChunk("sesi-nonjson", 1, "loopback", "a.mp3", 0, 10000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-nonjson",
        c1,
        [{"mulai_ms": 0, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Materi JSON recovery."}],
    )

    state = {"groqCalls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in str(request.url):
            return httpx.Response(503, json={"error": "unavailable"})
        state["groqCalls"] += 1
        if state["groqCalls"] == 1:
            # 1-pass reduce membalas teks polos bukan JSON -> retry 1x penekanan JSON
            return _payloadGroqSukses("Berikut adalah rangkuman tanpa format JSON.")
        return _payloadGroqSukses(_rangkumanJsonContoh("Berhasil setelah retry penekanan JSON"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        perangkum = PerangkumNotulen(
            dbUji,
            klien,
            lambda: configUji,
            tmp_path / "notes_nj",
            jedaMapReduceDetik=0.0,
            jedaRetryFinalDetik=0.0,
            maksPercobaanFinal=2,
        )
        hasil = await perangkum.buatRangkumanFinal("sesi-nonjson")

    assert state["groqCalls"] == 2
    assert "Berhasil setelah retry penekanan JSON" in hasil["markdown"]

    # skenario 2: jika tetap non-JSON di seluruh percobaan -> gagal bersih tanpa merusak data rangkuman
    dbUji.buatSesi("sesi-nonjson-fail", "Kuliah Rusak", "gmeet")
    c2 = dbUji.tambahChunk("sesi-nonjson-fail", 1, "loopback", "b.mp3", 0, 10000, status="done")
    dbUji.tambahSegmenTranskrip(
        "sesi-nonjson-fail",
        c2,
        [{"mulai_ms": 0, "selesai_ms": 5000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Tes selalu non-JSON."}],
    )

    def handlerSelaluPolos(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in str(request.url):
            return httpx.Response(503, json={"error": "unavailable"})
        return _payloadGroqSukses("Balasan teks polos tanpa kurung kurawal sama sekali.")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerSelaluPolos)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        perangkum = PerangkumNotulen(
            dbUji,
            klien,
            lambda: configUji,
            tmp_path / "notes_nj_fail",
            jedaMapReduceDetik=0.0,
            jedaRetryFinalDetik=0.0,
            maksPercobaanFinal=2,
        )
        with pytest.raises(ValueError, match="JSON"):
            await perangkum.buatRangkumanFinal("sesi-nonjson-fail")
    sesiGagal = dbUji.ambilSesi("sesi-nonjson-fail")
    assert sesiGagal is not None
    assert not sesiGagal.get("rangkuman_final_json")


@pytest.mark.asyncio
async def test_groq_fallback_map_reduce_multi_bagian_untuk_transkrip_panjang(
    dbUji, configUji, tmp_path: Path
):
    dbUji.buatSesi("sesi-panjang-mr", "Kuliah Sistem Pakar Panjang", "gmeet")
    c1 = dbUji.tambahChunk("sesi-panjang-mr", 1, "loopback", "a.mp3", 0, 120000, status="done")
    segmenBanyak = [
        {
            "mulai_ms": i * 10000,
            "selesai_ms": (i + 1) * 10000,
            "nama_pembicara": "Dosen" if i % 2 == 0 else "M. Rafly Saputra",
            "sumber_audio": "loopback",
            "teks": f"Penjelasan detail metode fuzzy Mamdani langkah ke-{i} dengan aturan dan defuzifikasi " + ("data panjang " * 15),
        }
        for i in range(40)
    ]
    dbUji.tambahSegmenTranskrip("sesi-panjang-mr", c1, segmenBanyak)

    groqRequests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in str(request.url):
            return httpx.Response(503, json={"error": "unavailable"})
        body = json.loads(request.content.decode("utf-8"))
        groqRequests.append(body)
        pesanUser = body["messages"][-1]["content"]
        if "Bagian 1/" in pesanUser:
            return _payloadGroqSukses("Ringkasan Bagian 1: [00:00] Fuzzy Mamdani awal.")
        if "Bagian 2/" in pesanUser:
            return _payloadGroqSukses("Ringkasan Bagian 2: [04:00] Pengujian defuzifikasi.")
        return _payloadGroqSukses(_rangkumanJsonContoh("Rangkuman multi bagian utuh"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        klien = KlienAI(lambda: configUji, httpClient=hc)
        perangkum = PerangkumNotulen(
            dbUji,
            klien,
            lambda: configUji,
            tmp_path / "notes_mr_multi",
            jedaMapReduceDetik=0.0,
            jedaRetryFinalDetik=0.0,
            maksPercobaanFinal=2,
        )
        hasil = await perangkum.buatRangkumanFinal("sesi-panjang-mr")

    assert len(groqRequests) == 3
    assert "[MM:SS]" in groqRequests[0]["messages"][0]["content"]
    assert "Rangkuman multi bagian utuh" in hasil["markdown"]
