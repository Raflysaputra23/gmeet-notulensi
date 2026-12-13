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

    def mulai(self, sessionId, folderAudio, onChunkReady=None, **kwargs):
        self.aktif = True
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
        pass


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

        # regenerate menandai doc lama outdated tanpa menghapus link lama
        regenRes = client.post(f"/api/sessions/{sesiId}/regenerate", headers=hdr)
        assert regenRes.status_code == 200
        assert regenRes.json()["sesi"]["gdocs_status"] == "outdated"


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
