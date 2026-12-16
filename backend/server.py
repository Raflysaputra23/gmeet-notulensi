from __future__ import annotations

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from backend.ai_clients import ErrorKoneksiAI, ErrorKonfigurasiAI, ErrorRateLimit, KlienAI
from backend.audio_endpoints import daftarPerangkatAudioAman
from backend.audio_recorder import PerekamAudio, tesAudioSingkatAman
from backend.config import (
    FOLDER_DATA,
    PATH_CONFIG_DEFAULT,
    ROOT_PROJECT,
    muatKonfigurasi,
    perbaruiKonfigurasi,
    samarkanKonfigurasi,
)
from backend.database import DatabaseNotulen
from backend.gdocs_exporter import PengirimGoogleDocs
from backend.session_manager import ErrorKonflikSesi, ManajerSesi
from backend.stt_worker import WorkerTranskrip
from backend.summarizer import PerangkumNotulen

FOLDER_FRONTEND = ROOT_PROJECT / "frontend"
PATH_APPS_SCRIPT = ROOT_PROJECT / "apps_script" / "Code.gs"


class PayloadMeetStart(BaseModel):
    meetingCode: str
    judul: str = ""
    meetUrl: str = ""
    peserta: list[str] = Field(default_factory=list)
    micMuted: bool | None = None
    micTerdeteksi: bool | None = None


class PayloadMeetHeartbeat(BaseModel):
    meetingCode: str
    judul: str = ""
    micMuted: bool = True
    micTerdeteksi: bool | None = None
    peserta: list[str] = Field(default_factory=list)
    speakerEvents: list[dict[str, Any]] = Field(default_factory=list)


class PayloadMeetStop(BaseModel):
    meetingCode: str | None = None
    speakerEvents: list[dict[str, Any]] = Field(default_factory=list)


class PayloadManualStart(BaseModel):
    judul: str = ""


class PayloadModeMic(BaseModel):
    modeMic: str


class PayloadGdocsSync(BaseModel):
    mode: str = "create"


class PayloadTesGdocs(BaseModel):
    buatDokumenTes: bool = False


class PayloadTesAudio(BaseModel):
    preferensiOutput: str = "auto"


class PayloadTanyaNotulen(BaseModel):
    pertanyaan: str = Field(..., min_length=1, max_length=600)


class PayloadCatchupInstan(BaseModel):
    menit: int = Field(default=5, ge=1, le=30)


def _ekstrakIdExtension(origin: str) -> str:
    if not origin.startswith("chrome-extension://"):
        return ""
    sisa = origin[len("chrome-extension://") :]
    return sisa.split("/", 1)[0].strip()


def _hostDiizinkan(hostHeader: str) -> bool:
    hostNama = hostHeader.split(":")[0].strip().lower()
    return hostNama in ("127.0.0.1", "localhost", "testserver", "")


def _asalDiizinkan(origin: str, port: int, allowedExtensionId: str = "") -> bool:
    if not origin:
        return True
    bersih = origin.rstrip("/")
    if bersih in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
        return True
    if bersih.startswith("chrome-extension://"):
        extId = _ekstrakIdExtension(bersih)
        if not extId:
            return False
        if allowedExtensionId and extId != allowedExtensionId:
            return False
        return True
    return False


def buatApp(
    pathConfig: Path | None = None,
    pathData: Path | None = None,
    perekamKustom: PerekamAudio | None = None,
    klienAIKustom: KlienAI | None = None,
    pengirimGdocsKustom: PengirimGoogleDocs | None = None,
    mulaiWorker: bool = True,
) -> FastAPI:
    targetConfigPath = pathConfig or PATH_CONFIG_DEFAULT
    targetDataDir = pathData or FOLDER_DATA
    targetDataDir.mkdir(parents=True, exist_ok=True)

    stateConfig = {"cfg": muatKonfigurasi(targetConfigPath)}
    ambilConfig = lambda: stateConfig["cfg"]

    def simpanModeMicDariTray(modeMic: str) -> None:
        stateConfig["cfg"] = perbaruiKonfigurasi(
            ambilConfig(), {"modeMic": modeMic}, targetConfigPath
        )

    db = DatabaseNotulen(targetDataDir / "notulen.db")
    klienAI = klienAIKustom or KlienAI(ambilConfig)
    pengirimGdocs = pengirimGdocsKustom or PengirimGoogleDocs(ambilConfig)
    perangkum = PerangkumNotulen(db, klienAI, ambilConfig, targetDataDir / "notes")
    perekam = perekamKustom or PerekamAudio()

    manajer = ManajerSesi(
        db=db,
        perekam=perekam,
        perangkum=perangkum,
        pengirimGdocs=pengirimGdocs,
        ambilConfig=ambilConfig,
        folderAudio=targetDataDir / "audio",
        onSimpanModeMic=simpanModeMicDariTray,
    )
    worker = WorkerTranskrip(
        db=db,
        klienAI=klienAI,
        ambilConfig=ambilConfig,
        onTranskripBaru=manajer.prosesTranskripBaru,
        onTranskripDihapus=manajer.prosesTranskripDihapus,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        manajer.mulaiBackgroundTasks()
        if mulaiWorker:
            worker.mulai()
        await manajer.pulihkanSaatMulai()
        try:
            yield
        finally:
            await worker.hentikan()
            await manajer.hentikanBackgroundTasks()
            db.tutup()

    app = FastAPI(title="GMeet Notulen Lokal", lifespan=lifespan)
    app.state.manajer = manajer
    app.state.db = db
    app.state.ambilConfig = ambilConfig

    def _pinExtensionJikaPerlu(origin: str) -> None:
        cfgSekarang = ambilConfig()
        if origin.startswith("chrome-extension://") and not cfgSekarang.allowedExtensionId:
            extId = _ekstrakIdExtension(origin)
            if extId:
                stateConfig["cfg"] = perbaruiKonfigurasi(
                    cfgSekarang, {"allowedExtensionId": extId}, targetConfigPath
                )

    # middleware keamanan: blokir DNS rebinding, situs asing, dan wajibkan token pada endpoint sensitif
    @app.middleware("http")
    async def guardKeamananLokal(request: Request, call_next):
        hostHeader = request.headers.get("host", "")
        if not _hostDiizinkan(hostHeader):
            return JSONResponse(
                status_code=403,
                content={"detail": "Host tidak diizinkan."},
            )

        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)

        cfg = ambilConfig()
        origin = request.headers.get("origin", "")
        if origin and not _asalDiizinkan(origin, cfg.port, cfg.allowedExtensionId):
            return JSONResponse(
                status_code=403,
                content={"detail": "Origin tidak diizinkan."},
            )

        if path not in ("/api/health", "/api/bootstrap"):
            token = request.headers.get("x-local-token", "") or request.query_params.get("token", "")
            if not secrets.compare_digest(token, cfg.localToken):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "X-Local-Token tidak valid atau tidak ada."},
                )
            _pinExtensionJikaPerlu(origin)

        return await call_next(request)

    if FOLDER_FRONTEND.exists():
        app.mount("/static", StaticFiles(directory=str(FOLDER_FRONTEND)), name="static")

    @app.get("/")
    async def halamanUtama():
        indexFile = FOLDER_FRONTEND / "index.html"
        if not indexFile.exists():
            return PlainTextResponse("Dashboard belum tersedia.", status_code=404)
        return FileResponse(str(indexFile))

    @app.get("/api/health")
    async def apiHealth():
        return {"ok": True, "status": manajer.ambilStatusSnapshot()["status"]}

    @app.get("/api/bootstrap")
    async def apiBootstrap(request: Request):
        origin = request.headers.get("origin", "")
        _pinExtensionJikaPerlu(origin)
        cfg = ambilConfig()
        return {"localToken": cfg.localToken, "port": cfg.port}

    @app.get("/api/status")
    async def apiStatus():
        status = manajer.ambilStatusSnapshot()
        sesiId = status.get("sesiId")
        if sesiId:
            status["transkrip"] = db.ambilTranskripSesi(sesiId)
            status["liveSummaries"] = db.ambilLiveSummaries(sesiId)
            status["importantAlerts"] = db.ambilImportantAlerts(sesiId)
            status["qaHistory"] = db.ambilRiwayatTanya(sesiId)
        else:
            status["transkrip"] = []
            status["liveSummaries"] = []
            status["importantAlerts"] = []
            status["qaHistory"] = []
        return status

    @app.get("/api/events")
    async def apiEvents(request: Request):
        async def generator():
            async for ev in manajer.langgananEvent():
                if await request.is_disconnected():
                    break
                payload = json.dumps(ev["data"], ensure_ascii=False)
                yield f"event: {ev['tipe']}\ndata: {payload}\n\n"

        return StreamingResponse(generator(), media_type="text/event-stream")

    @app.post("/api/meet/start")
    async def apiMeetStart(payload: PayloadMeetStart):
        return await manajer.mulaiDariGmeet(
            meetingCode=payload.meetingCode,
            judul=payload.judul,
            meetUrl=payload.meetUrl,
            peserta=payload.peserta,
            micMuted=payload.micMuted,
            micTerdeteksi=payload.micTerdeteksi,
        )

    @app.post("/api/meet/heartbeat")
    async def apiMeetHeartbeat(payload: PayloadMeetHeartbeat):
        return await manajer.terimaHeartbeatGmeet(
            meetingCode=payload.meetingCode,
            judul=payload.judul,
            micMuted=payload.micMuted,
            micTerdeteksi=payload.micTerdeteksi,
            peserta=payload.peserta,
            speakerEvents=payload.speakerEvents,
        )

    @app.post("/api/meet/stop")
    async def apiMeetStop(payload: PayloadMeetStop | None = None):
        kode = payload.meetingCode if payload else None
        events = payload.speakerEvents if payload else None
        return await manajer.hentikanSesiAktif(
            meetingCode=kode, dariManual=False, speakerEvents=events
        )

    @app.post("/api/sessions/manual/start")
    async def apiManualStart(payload: PayloadManualStart):
        return await manajer.mulaiManual(judul=payload.judul)

    @app.post("/api/sessions/stop")
    async def apiSessionStop():
        return await manajer.hentikanSesiAktif(dariManual=True)

    @app.post("/api/sessions/mic-mode")
    async def apiModeMic(payload: PayloadModeMic):
        try:
            cfgBaru = perbaruiKonfigurasi(
                ambilConfig(), {"modeMic": payload.modeMic}, targetConfigPath
            )
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        stateConfig["cfg"] = cfgBaru
        return manajer.aturModeMic(cfgBaru.modeMic, simpanConfig=False)

    @app.get("/api/sessions")
    async def apiDaftarSesi(q: str = ""):
        return {"items": db.daftarSesi(cari=q)}

    @app.get("/api/sessions/{sessionId}")
    async def apiDetailSesi(sessionId: str):
        sesi = db.ambilSesi(sessionId)
        if not sesi:
            raise HTTPException(status_code=404, detail="Sesi tidak ditemukan.")
        return {
            "sesi": sesi,
            "transkrip": db.ambilTranskripSesi(sessionId),
            "liveSummaries": db.ambilLiveSummaries(sessionId),
            "importantAlerts": db.ambilImportantAlerts(sessionId),
            "chunks": db.daftarChunkSesi(sessionId),
            "qaHistory": db.ambilRiwayatTanya(sessionId),
            "sedangRegenerate": manajer.sedangRegenerate(sessionId),
            "progresRegenerate": manajer.ambilProgresRegenerate(sessionId),
        }

    @app.get("/api/sessions/{sessionId}/markdown")
    async def apiDownloadMarkdown(sessionId: str):
        sesi = db.ambilSesi(sessionId)
        if not sesi:
            raise HTTPException(status_code=404, detail="Sesi tidak ditemukan.")
        isi = str(sesi.get("rangkuman_final_md") or "")
        return PlainTextResponse(
            isi,
            headers={
                "Content-Disposition": f'attachment; filename="{sessionId}.md"'
            },
        )

    @app.post("/api/sessions/{sessionId}/regenerate")
    async def apiRegenerate(sessionId: str):
        try:
            return await manajer.mulaiBuatUlangRangkuman(sessionId)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ErrorKonflikSesi as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/sessions/{sessionId}/gdocs")
    async def apiSyncGdocs(sessionId: str, payload: PayloadGdocsSync):
        try:
            res = await manajer.sinkronKeGoogleDocs(sessionId, mode=payload.mode)
            return res
        except ValueError as exc:
            kode = 404 if "tidak ditemukan" in str(exc).lower() else 502
            raise HTTPException(status_code=kode, detail=str(exc)) from exc
        except ErrorKonflikSesi as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (ErrorKonfigurasiAI, ErrorRateLimit, ErrorKoneksiAI) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/sessions/{sessionId}/ask")
    async def apiTanyaNotulen(sessionId: str, payload: PayloadTanyaNotulen):
        try:
            item = await manajer.tanyaNotulen(sessionId, payload.pertanyaan)
            return {"ok": True, "item": item}
        except ValueError as exc:
            kode = 404 if "tidak ditemukan" in str(exc).lower() else 400
            raise HTTPException(status_code=kode, detail=str(exc)) from exc
        except (ErrorKonfigurasiAI, ErrorRateLimit, ErrorKoneksiAI) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.delete("/api/sessions/{sessionId}/qa")
    async def apiHapusQaNotulen(sessionId: str):
        sesi = db.ambilSesi(sessionId)
        if not sesi:
            raise HTTPException(status_code=404, detail="Sesi tidak ditemukan.")
        terhapus = db.hapusRiwayatTanya(sessionId)
        return {"ok": True, "terhapus": terhapus}

    @app.post("/api/live/catchup-instant")
    async def apiCatchupInstan(payload: PayloadCatchupInstan):
        try:
            return await manajer.buatCatchupInstanAktif(menit=payload.menit)
        except (ErrorKonfigurasiAI, ErrorRateLimit, ErrorKoneksiAI) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.delete("/api/sessions/{sessionId}")
    async def apiHapusSesi(sessionId: str):
        sesi = db.ambilSesi(sessionId)
        if not sesi:
            raise HTTPException(status_code=404, detail="Sesi tidak ditemukan.")
        if (
            sesi.get("status") in ("RECORDING", "FINALIZING")
            or manajer.ambilStatusSnapshot().get("sesiId") == sessionId
            or manajer.sedangRegenerate(sessionId)
        ):
            raise HTTPException(
                status_code=409,
                detail="Sesi sedang aktif, diproses, atau disusun ulang rangkumannya. Tunggu hingga selesai sebelum menghapus.",
            )
        db.hapusSesi(sessionId)
        return {"ok": True}

    @app.get("/api/settings")
    async def apiAmbilSettings():
        return samarkanKonfigurasi(ambilConfig())

    @app.put("/api/settings")
    async def apiSimpanSettings(payload: dict[str, Any]):
        try:
            cfgBaru = perbaruiKonfigurasi(ambilConfig(), payload, targetConfigPath)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        stateConfig["cfg"] = cfgBaru
        manajer.aturModeMic(cfgBaru.modeMic, simpanConfig=False)
        return samarkanKonfigurasi(cfgBaru)

    @app.get("/api/apps-script-code")
    async def apiAppsScriptCode():
        if not PATH_APPS_SCRIPT.exists():
            raise HTTPException(status_code=404, detail="Template Code.gs tidak ditemukan.")
        secret = ambilConfig().gdocsWebhookSecret
        isi = PATH_APPS_SCRIPT.read_text(encoding="utf-8")
        isi = isi.replace('"__GANTI_DENGAN_SECRET_DARI_DASHBOARD__"', json.dumps(secret))
        return {"code": isi, "secret": secret}

    @app.get("/api/audio/devices")
    async def apiDaftarPerangkatAudio():
        data = await asyncio.to_thread(daftarPerangkatAudioAman)
        hasil: dict[str, Any] = {
            "endpoints": data["endpoints"],
            "loopback": [item.model_dump() for item in data["loopback"]],
            "mic": [item.model_dump() for item in data["mic"]],
        }
        if data.get("error"):
            hasil["error"] = str(data["error"])
        return hasil

    @app.post("/api/audio/test")
    async def apiTesAudio(payload: PayloadTesAudio):
        if manajer.ambilStatusSnapshot().get("status") == "RECORDING":
            return {
                "ok": False,
                "adaSuara": False,
                "peakLevel": 0.0,
                "rmsLevel": 0.0,
                "perangkatDigunakan": [],
                "pesan": "Tidak dapat menjalankan Tes Audio saat sesi rekaman berlangsung. Hentikan rekaman terlebih dahulu.",
            }
        return await asyncio.to_thread(
            tesAudioSingkatAman, payload.preferensiOutput, 3.0
        )

    @app.post("/api/test/groq")
    async def apiTesGroq():
        return await klienAI.tesKoneksiGroq()

    @app.post("/api/test/gemini")
    async def apiTesGemini():
        return await klienAI.tesKoneksiGemini()

    @app.post("/api/test/gdocs")
    async def apiTesGdocs(payload: PayloadTesGdocs):
        return await pengirimGdocs.tesKoneksiGoogleDocs(
            buatDokumenTes=payload.buatDokumenTes
        )

    return app
