import json
from pathlib import Path
from fastapi.testclient import TestClient
import httpx

from backend.ai_clients import KlienAI
from backend.config import KonfigurasiApp, simpanKonfigurasi
from backend.gdocs_exporter import PengirimGoogleDocs
from backend.server import buatApp


class _MockPerekamServer:
    def __init__(self):
        self.onChunk = None
        self.aktif = False
        self.riwayatMicMuted: list[bool] = []
        self.micMutedTerakhir: bool = True

    def mulai(self, sessionId, folderAudio, onChunkReady=None, **kwargs):
        self.aktif = True
        self.micMutedTerakhir = True
        self.onChunk = onChunkReady
        Path(folderAudio).mkdir(parents=True, exist_ok=True)
        mp3 = Path(folderAudio) / "loopback_0001.mp3"
        mp3.write_bytes(b"ID3test")
        if onChunkReady:
            onChunkReady(
                {
                    "sessionId": sessionId,
                    "nomorUrut": 1,
                    "sumberAudio": "loopback",
                    "pathFile": str(mp3),
                    "mulaiMs": 0,
                    "selesaiMs": 10000,
                    "overlapMs": 0,
                    "status": "pending",
                }
            )

    def hentikan(self):
        self.aktif = False

    def aturModeMic(self, modeMic: str):
        pass

    def aturStatusMicGmeet(self, micMuted: bool):
        self.micMutedTerakhir = bool(micMuted)
        self.riwayatMicMuted.append(bool(micMuted))


def test_keamanan_origin_token_dan_alur_end_to_end(tmp_path: Path):
    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        gdocsWebhookUrl="https://script.google.com/macros/s/demo/exec",
        gdocsWebhookSecret="rahasia_gdocs",
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)

    def aiHandler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "audio/transcriptions" in url:
            return httpx.Response(
                200,
                json={"segments": [{"start": 0.0, "end": 5.0, "text": "Materi hari ini tentang Kubernetes dan tugas Jumat."}]},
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
                                            "ringkasanSingkat": "Membahas Kubernetes dan tugas Jumat.",
                                            "infoPenting": [{"kategori": "tugas", "waktuLabel": "00:00", "namaPembicara": "Dosen", "isi": "Tugas Kubernetes Jumat"}],
                                            "topikMateri": [{"judul": "Kubernetes", "rentangWaktu": "00:00 - 00:05", "penjelasan": "Orkestrasi container.", "poinKunci": ["Pod dan Service"]}],
                                            "konsepIstilah": [],
                                            "diskusiTanyaJawab": [],
                                            "tindakLanjut": [],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    def gdocsHandler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"ok": True, "docId": "doc_e2e", "docUrl": "https://docs.google.com/document/d/doc_e2e/edit"},
        )

    httpAi = httpx.AsyncClient(transport=httpx.MockTransport(aiHandler))
    httpGdocs = httpx.AsyncClient(transport=httpx.MockTransport(gdocsHandler), follow_redirects=True)
    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=_MockPerekamServer(),  # type: ignore[arg-type]
        klienAIKustom=KlienAI(lambda: cfg, httpClient=httpAi),
        pengirimGdocsKustom=PengirimGoogleDocs(lambda: cfg, httpClient=httpGdocs),
        mulaiWorker=True,
    )

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code in (200, 404)

        # blokir DNS rebinding pada seluruh endpoint sensitif dan root
        for targetUrl in ["/", "/api/bootstrap", "/api/apps-script-code", "/api/sessions"]:
            resRebind = client.get(targetUrl, headers={"Host": "evil.example.com:8765"})
            assert resRebind.status_code == 403

        # tolak origin website asing
        resAsing = client.get("/api/status", headers={"Origin": "https://evil.example.com"})
        assert resAsing.status_code == 403

        # tolak GET sensitif dan POST tanpa X-Local-Token
        assert client.get("/api/apps-script-code").status_code == 401
        assert client.get("/api/sessions").status_code == 401
        assert client.post("/api/meet/start", json={"meetingCode": "abc-defg-hij", "judul": "Tes"}).status_code == 401

        hdr = {"X-Local-Token": "token_rahasia_uji"}

        # auto-pin extension ID pertama dan tolak extension asing lain
        bootExt = client.get("/api/bootstrap", headers={"Origin": "chrome-extension://extmiliksendiri123"})
        assert bootExt.status_code == 200
        assert app.state.ambilConfig().allowedExtensionId == "extmiliksendiri123"
        extAsing = client.get("/api/status", headers={**hdr, "Origin": "chrome-extension://extasing999"})
        assert extAsing.status_code == 403

        # input settings tidak valid harus mengembalikan 422, bukan 500
        assert client.put("/api/settings", headers=hdr, json={"intervalLiveDetik": 5}).status_code == 422
        assert client.put("/api/settings", headers=hdr, json={"gdocsWebhookUrl": "http://127.0.0.1/evil"}).status_code == 422

        # setting selalu disamarkan
        setRes = client.get("/api/settings", headers=hdr).json()
        assert setRes["groqApiKey"] == "****9999"
        assert "localToken" not in setRes

        startRes = client.post(
            "/api/meet/start",
            headers=hdr,
            json={"meetingCode": "abc-defg-hij", "judul": "Kuliah Kubernetes", "peserta": ["Dosen", "M. Rafly Saputra"]},
        )
        assert startRes.status_code == 200
        sesiId = startRes.json()["sesiId"]

        stopRes = client.post("/api/meet/stop", headers=hdr, json={"meetingCode": "abc-defg-hij"})
        assert stopRes.status_code == 200

        # tunggu worker & finalisasi selesai
        import time
        for _ in range(30):
            detail = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
            if detail["sesi"]["status"] == "COMPLETED" and detail["sesi"]["gdocs_status"] == "synced":
                break
            time.sleep(0.1)

        detail = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
        assert detail["sesi"]["status"] == "COMPLETED"
        assert detail["sesi"]["gdocs_status"] == "synced"
        assert detail["sesi"]["gdocs_url"] == "https://docs.google.com/document/d/doc_e2e/edit"
        assert "Kubernetes" in detail["sesi"]["rangkuman_final_md"]

        # regenerate berjalan di background dan menandai doc lama outdated tanpa menghapus link lama
        regenRes = client.post(f"/api/sessions/{sesiId}/regenerate", headers=hdr)
        assert regenRes.status_code == 200
        assert regenRes.json()["status"] == "RUNNING"
        for _ in range(30):
            detail = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
            if not detail["sedangRegenerate"] and detail["sesi"]["gdocs_status"] == "outdated":
                break
            time.sleep(0.05)
        detailAfter = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
        assert detailAfter["sesi"]["gdocs_status"] == "outdated"
        assert detailAfter["sesi"]["gdocs_url"] == "https://docs.google.com/document/d/doc_e2e/edit"


def test_pin_extension_via_post_proteksi_hapus_aktif_dan_code_gs(tmp_path: Path):
    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        gdocsWebhookSecret='rahasia"aman\\uji',
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)

    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=_MockPerekamServer(),  # type: ignore[arg-type]
        mulaiWorker=False,
    )

    with TestClient(app) as client:
        # GET /api/bootstrap tanpa header Origin tidak boleh membatalkan auto-pin pada POST berikutnya
        bootNoOrigin = client.get("/api/bootstrap")
        assert bootNoOrigin.status_code == 200
        assert app.state.ambilConfig().allowedExtensionId == ""

        hdrExt = {
            "X-Local-Token": "token_rahasia_uji",
            "Origin": "chrome-extension://extdipinviaost123",
        }
        startRes = client.post(
            "/api/meet/start",
            headers=hdrExt,
            json={"meetingCode": "abc-defg-hij", "judul": "Rapat Uji"},
        )
        assert startRes.status_code == 200
        sesiId = startRes.json()["sesiId"]
        assert app.state.ambilConfig().allowedExtensionId == "extdipinviaost123"

        # hapus sesi aktif harus ditolak 409 agar tidak memicu FK IntegrityError
        delAktif = client.delete(f"/api/sessions/{sesiId}", headers={"X-Local-Token": "token_rahasia_uji"})
        assert delAktif.status_code == 409

        # setelah diubah menjadi COMPLETED, penghapusan berhasil
        app.state.db.perbaruiSesi(sesiId, status="COMPLETED")
        app.state.manajer._sesiAktifId = None
        app.state.manajer._status = "IDLE"
        delOk = client.delete(f"/api/sessions/{sesiId}", headers={"X-Local-Token": "token_rahasia_uji"})
        assert delOk.status_code == 200

        # Code.gs wajib aman dari secret berkutip dan tidak memanggil method Text di Paragraph
        gsRes = client.get("/api/apps-script-code", headers={"X-Local-Token": "token_rahasia_uji"})
        assert gsRes.status_code == 200
        kode = gsRes.json()["code"]
        assert 'const SECRET_TOKEN = "rahasia\\"aman\\\\uji";' in kode
        assert "pMeta.editAsText().setForegroundColor" in kode
        assert "pHeader.editAsText().setBold" in kode
        assert "pSeg.editAsText().setFontSize(9)" in kode
        assert "asText()" not in kode


def test_endpoint_audio_devices_dan_audio_test_aman(tmp_path: Path, monkeypatch):
    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)

    monkeypatch.setattr(
        "backend.server.daftarPerangkatAudioAman",
        lambda: {
            "endpoints": {
                "consoleOutput": "Speaker Laptop",
                "communicationsOutput": "Speaker Laptop",
                "communicationsInput": "Mic Laptop",
                "consoleInput": "Mic Laptop",
            },
            "loopback": [],
            "mic": [],
            "error": "Pembacaan perangkat audio melebihi batas waktu.",
        },
    )
    monkeypatch.setattr(
        "backend.server.tesAudioSingkatAman",
        lambda preferensi, durasi: {
            "ok": False,
            "perangkatTerputus": True,
            "adaSuara": False,
            "peakLevel": 0.0,
            "rmsLevel": 0.0,
            "perangkatDigunakan": [],
            "pesan": f"Perangkat '{preferensi}' terputus.",
        },
    )

    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=_MockPerekamServer(),  # type: ignore[arg-type]
        mulaiWorker=False,
    )

    with TestClient(app) as client:
        hdr = {"X-Local-Token": "token_rahasia_uji"}

        devRes = client.get("/api/audio/devices", headers=hdr)
        assert devRes.status_code == 200
        assert "endpoints" in devRes.json()
        assert devRes.json()["loopback"] == []
        assert "batas waktu" in devRes.json()["error"].lower()

        tesIdle = client.post(
            "/api/audio/test",
            headers=hdr,
            json={"preferensiOutput": "Bluetooth Uji"},
        )
        assert tesIdle.status_code == 200
        assert tesIdle.json()["ok"] is False
        assert tesIdle.json()["perangkatTerputus"] is True

        # saat status RECORDING, tes audio harus ditolak halus tanpa menyentuh perangkat
        mulai = client.post("/api/sessions/manual/start", headers=hdr, json={"judul": "Sesi Uji"})
        assert mulai.status_code == 200
        tesRekam = client.post(
            "/api/audio/test",
            headers=hdr,
            json={"preferensiOutput": "auto"},
        )
        assert tesRekam.status_code == 200
        assert tesRekam.json()["ok"] is False
        assert "rekaman berlangsung" in tesRekam.json()["pesan"].lower()

        client.post("/api/sessions/stop", headers=hdr, json={})


def test_api_tanya_notulen_live_dan_arsip_serta_catchup_instan(tmp_path: Path):
    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)

    def aiHandler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.groq.com" in url:
            body = json.loads(request.content.decode("utf-8"))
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
                                            "topik": "Diskusi Docker Compose",
                                            "ringkasanSingkat": "Membahas volume bind dan jaringan container.",
                                            "poinUtama": ["Gunakan named volume untuk data persisten."],
                                            "infoPenting": ["Praktikum Docker dikumpulkan Senin"],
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
                                        "jawaban": "Praktikum Docker dikumpulkan hari Senin.",
                                        "rujukan": [
                                            {
                                                "waktu": "00:10",
                                                "pembicara": "Pemateri",
                                                "kutipan": "Praktikum Docker dikumpulkan hari Senin",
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
                                            "ringkasanSingkat": "Ringkasan sesi Docker Compose.",
                                            "infoPenting": [],
                                            "topikMateri": [],
                                            "konsepIstilah": [],
                                            "diskusiTanyaJawab": [],
                                            "tindakLanjut": [],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    httpAi = httpx.AsyncClient(transport=httpx.MockTransport(aiHandler))
    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=_MockPerekamServer(),  # type: ignore[arg-type]
        klienAIKustom=KlienAI(lambda: cfg, httpClient=httpAi),
        mulaiWorker=False,
    )

    with TestClient(app) as client:
        hdr = {"X-Local-Token": "token_rahasia_uji"}

        # tolak akses tanpa token
        assert client.post("/api/live/catchup-instant", json={"menit": 5}).status_code == 401
        assert client.post("/api/sessions/sesi-x/ask", json={"pertanyaan": "Apa?"}).status_code == 401

        # saat IDLE, catch-up instan mengembalikan ok False
        idleRes = client.post("/api/live/catchup-instant", headers=hdr, json={"menit": 5})
        assert idleRes.status_code == 200
        assert idleRes.json()["ok"] is False

        # mulai sesi manual & isi transkrip simulasi
        mulai = client.post("/api/sessions/manual/start", headers=hdr, json={"judul": "Kelas Docker"})
        assert mulai.status_code == 200
        sesiId = mulai.json()["sesiId"]
        chunkId = app.state.db.daftarChunkSesi(sesiId)[0]["id"]
        app.state.db.tambahSegmenTranskrip(
            sesiId,
            chunkId,
            [
                {
                    "mulai_ms": 10000,
                    "selesai_ms": 22000,
                    "nama_pembicara": "Pemateri",
                    "sumber_audio": "loopback",
                    "teks": "Gunakan named volume agar database tidak hilang dan praktikum Docker dikumpulkan hari Senin.",
                }
            ],
        )

        # catch-up instan saat RECORDING
        catchRes = client.post("/api/live/catchup-instant", headers=hdr, json={"menit": 10})
        assert catchRes.status_code == 200
        assert catchRes.json()["ok"] is True
        assert "Docker Compose" in catchRes.json()["topik"]

        # tanya saat LIVE & pastikan /api/status memuat qaHistory
        askLive = client.post(
            f"/api/sessions/{sesiId}/ask",
            headers=hdr,
            json={"pertanyaan": "Kapan praktikum Docker dikumpulkan?"},
        )
        assert askLive.status_code == 200
        assert "Senin" in askLive.json()["item"]["jawaban"]
        statusLive = client.get("/api/status", headers=hdr).json()
        assert len(statusLive["qaHistory"]) == 1

        # hentikan sesi lalu cek di detail arsip dan hapus riwayat
        app.state.db.perbaruiChunk(chunkId, status="done")
        stopRes = client.post("/api/sessions/stop", headers=hdr, json={})
        assert stopRes.status_code == 200

        import time
        for _ in range(30):
            detail = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
            if detail["sesi"]["status"] == "COMPLETED":
                break
            time.sleep(0.1)

        detail = client.get(f"/api/sessions/{sesiId}", headers=hdr).json()
        assert len(detail["qaHistory"]) == 1

        delQa = client.delete(f"/api/sessions/{sesiId}/qa", headers=hdr)
        assert delQa.status_code == 200
        assert delQa.json()["terhapus"] == 1
        assert client.get(f"/api/sessions/{sesiId}", headers=hdr).json()["qaHistory"] == []


def test_regenerate_background_proteksi_hapus_antiduplikat_dan_tahan_gagal(tmp_path: Path):
    import asyncio
    import threading
    import time

    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)

    izinSelesai = threading.Event()
    panggilanMasuk = threading.Event()

    async def aiHandlerTerkendali(request: httpx.Request) -> httpx.Response:
        panggilanMasuk.set()
        while not izinSelesai.is_set():
            await asyncio.sleep(0.02)
        if "generativelanguage.googleapis.com" in str(request.url):
            raise httpx.ConnectError("gemini offline", request=request)
        raise httpx.ConnectError("groq offline", request=request)

    httpAi = httpx.AsyncClient(transport=httpx.MockTransport(aiHandlerTerkendali))
    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=_MockPerekamServer(),  # type: ignore[arg-type]
        klienAIKustom=KlienAI(lambda: cfg, httpClient=httpAi),
        mulaiWorker=False,
    )

    with TestClient(app) as client:
        hdr = {"X-Local-Token": "token_rahasia_uji"}
        app.state.db.buatSesi("sesi-done-bg", "Uji Background Regenerate", "manual", status="COMPLETED")
        c1 = app.state.db.tambahChunk("sesi-done-bg", 1, "loopback", "a.mp3", 0, 5000, status="done")
        app.state.db.tambahSegmenTranskrip(
            "sesi-done-bg",
            c1,
            [{"mulai_ms": 0, "selesai_ms": 3000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Tes background."}],
        )
        app.state.db.perbaruiSesi("sesi-done-bg", rangkuman_final_md="# Rangkuman Awal Aman")

        res1 = client.post("/api/sessions/sesi-done-bg/regenerate", headers=hdr)
        assert res1.status_code == 200
        assert res1.json()["status"] == "RUNNING"
        assert res1.json()["sudahBerjalan"] is False
        assert panggilanMasuk.wait(timeout=3.0)

        # klik ganda saat proses berjalan harus idempoten
        res2 = client.post("/api/sessions/sesi-done-bg/regenerate", headers=hdr)
        assert res2.status_code == 200
        assert res2.json()["sudahBerjalan"] is True

        # endpoint detail wajib melaporkan sedangRegenerate=True dan progres terakhir untuk sync refresh
        detailSedang = client.get("/api/sessions/sesi-done-bg", headers=hdr).json()
        assert detailSedang["sedangRegenerate"] is True
        assert detailSedang["progresRegenerate"] is not None

        # hapus sesi saat background regenerate berlangsung harus ditolak 409
        delSaatRegen = client.delete("/api/sessions/sesi-done-bg", headers=hdr)
        assert delSaatRegen.status_code == 409

        # kirim Google Docs saat background regenerate berlangsung harus ditolak 409
        gdocsSaatRegen = client.post(
            "/api/sessions/sesi-done-bg/gdocs", headers=hdr, json={"mode": "create"}
        )
        assert gdocsSaatRegen.status_code == 409

        # lepaskan AI agar gagal -> status COMPLETED dan rangkuman lama tetap utuh
        izinSelesai.set()
        for _ in range(40):
            d = client.get("/api/sessions/sesi-done-bg", headers=hdr).json()
            if not d["sedangRegenerate"]:
                break
            time.sleep(0.05)

        detailAkhir = client.get("/api/sessions/sesi-done-bg", headers=hdr).json()
        assert detailAkhir["sedangRegenerate"] is False
        assert detailAkhir["sesi"]["status"] == "COMPLETED"
        assert detailAkhir["sesi"]["rangkuman_final_md"] == "# Rangkuman Awal Aman"

        # hapus sesi sekarang berhasil setelah background regenerate selesai
        assert client.delete("/api/sessions/sesi-done-bg", headers=hdr).status_code == 200

        # sesi FAILED yang gagal saat regenerate tetap FAILED dengan error_terakhir terbaru
        app.state.db.buatSesi("sesi-fail-bg", "Uji Fail Background", "manual", status="FAILED")
        c2 = app.state.db.tambahChunk("sesi-fail-bg", 1, "loopback", "b.mp3", 0, 5000, status="done")
        app.state.db.tambahSegmenTranskrip(
            "sesi-fail-bg",
            c2,
            [{"mulai_ms": 0, "selesai_ms": 3000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Tes fail."}],
        )
        assert client.post("/api/sessions/sesi-fail-bg/regenerate", headers=hdr).status_code == 200
        for _ in range(40):
            dFail = client.get("/api/sessions/sesi-fail-bg", headers=hdr).json()
            if not dFail["sedangRegenerate"]:
                break
            time.sleep(0.05)
        sesiFail = client.get("/api/sessions/sesi-fail-bg", headers=hdr).json()["sesi"]
        assert sesiFail["status"] == "FAILED"
        assert "Gagal terhubung" in (sesiFail.get("error_terakhir") or "")

        # kirim Google Docs pada sesi FAILED (tanpa rangkuman) saat AI offline mengembalikan 502 informatif
        gdocsFail = client.post(
            "/api/sessions/sesi-fail-bg/gdocs", headers=hdr, json={"mode": "create"}
        )
        assert gdocsFail.status_code == 502
        assert "Gagal terhubung" in gdocsFail.json()["detail"]


def test_meet_start_kirim_status_mic_awal_dan_log_mic_tidak_terdeteksi(tmp_path: Path, caplog):
    pathCfg = tmp_path / "data" / "config.json"
    cfg = KonfigurasiApp(
        groqApiKey="gsk_uji_9999",
        geminiApiKey="AIza_uji_8888",
        localToken="token_rahasia_uji",
    )
    simpanKonfigurasi(cfg, pathCfg)
    mockPerekam = _MockPerekamServer()

    app = buatApp(
        pathConfig=pathCfg,
        pathData=tmp_path / "data",
        perekamKustom=mockPerekam,  # type: ignore[arg-type]
        klienAIKustom=KlienAI(lambda: cfg),
        mulaiWorker=False,
    )

    with TestClient(app) as client:
        hdr = {"X-Local-Token": "token_rahasia_uji"}
        with caplog.at_level("WARNING"):
            resStart = client.post(
                "/api/meet/start",
                headers=hdr,
                json={
                    "meetingCode": "abc-defg-hij",
                    "judul": "Presentasi",
                    "micMuted": False,
                    "micTerdeteksi": True,
                },
            )
            assert resStart.status_code == 200
            assert mockPerekam.micMutedTerakhir is False

            resHb = client.post(
                "/api/meet/heartbeat",
                headers=hdr,
                json={
                    "meetingCode": "abc-defg-hij",
                    "judul": "Presentasi",
                    "micMuted": True,
                    "micTerdeteksi": False,
                },
            )
            assert resHb.status_code == 200
            assert mockPerekam.micMutedTerakhir is True
            assert any("tidak terdeteksi" in r.message.lower() for r in caplog.records)

        client.post("/api/meet/stop", headers=hdr, json={"meetingCode": "abc-defg-hij"})
