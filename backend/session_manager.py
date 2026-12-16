from __future__ import annotations

import asyncio
import inspect
import json
import logging
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Callable

from backend.audio_recorder import PerekamAudio
from backend.config import KonfigurasiApp
from backend.database import DatabaseNotulen, waktuSekarangIso
from backend.gdocs_exporter import PengirimGoogleDocs
from backend.summarizer import PerangkumNotulen

logger = logging.getLogger(__name__)

GRACE_PERIOD_HEARTBEAT_DETIK = 20.0
COOLDOWN_REJOIN_DETIK = 30.0


class ErrorKonflikSesi(Exception):
    pass


class ManajerSesi:
    def __init__(
        self,
        db: DatabaseNotulen,
        perekam: PerekamAudio,
        perangkum: PerangkumNotulen,
        pengirimGdocs: PengirimGoogleDocs,
        ambilConfig: Callable[[], KonfigurasiApp],
        folderAudio: Path,
        gracePeriodDetik: float = GRACE_PERIOD_HEARTBEAT_DETIK,
        onSimpanModeMic: Callable[[str], None] | None = None,
    ) -> None:
        self._db = db
        self._perekam = perekam
        self._perangkum = perangkum
        self._pengirimGdocs = pengirimGdocs
        self._ambilConfig = ambilConfig
        self._folderAudio = Path(folderAudio)
        self._gracePeriodDetik = gracePeriodDetik
        self._onSimpanModeMic = onSimpanModeMic

        self._loop: asyncio.AbstractEventLoop | None = None
        self._status = "IDLE"
        self._sesiAktifId: str | None = None
        self._sumberAktif: str = ""
        self._meetingCodeAktif: str = ""
        self._judulAktif: str = ""
        self._mulaiMonotonic: float = 0.0
        self._mulaiEpochMs: int = 0
        self._terakhirHeartbeat: float = 0.0
        self._terakhirLiveCatchup: float = 0.0
        self._kodeDihentikanManual: set[str] = set()
        self._terakhirSesiBerakhir: tuple[str, float] = ("", 0.0)
        self._sudahLogMicTidakTerdeteksi = False
        self._audioStatusTerakhir: dict[str, Any] = {
            "levelLoopback": 0.0,
            "levelMic": 0.0,
            "perangkatAktif": [],
            "micAktif": False,
            "peringatanHening": False,
        }

        self._pelangganSse: set[asyncio.Queue[dict[str, Any]]] = set()
        self._pendengarNotifikasi: list[Callable[[str, str], None]] = []
        self._progresFinalisasi: dict[str, Any] | None = None
        self._taskFinalisasi: set[asyncio.Task] = set()
        self._sesiSedangFinalisasi: set[str] = set()
        self._taskRegenerate: dict[str, asyncio.Task] = {}
        self._progresRegenerate: dict[str, dict[str, Any]] = {}
        self._taskWatchdog: asyncio.Task | None = None
        self._berjalan = False
        self._lockTransisi = asyncio.Lock()

    def pasangLoop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def pasangNotifikasiDesktop(self, callback: Callable[[str, str], None]) -> None:
        if callback not in self._pendengarNotifikasi:
            self._pendengarNotifikasi.append(callback)

    def lepasNotifikasiDesktop(self, callback: Callable[[str, str], None]) -> None:
        self._pendengarNotifikasi = [cb for cb in self._pendengarNotifikasi if cb is not callback]

    def _kirimNotifikasiDesktop(self, judul: str, pesan: str) -> None:
        for cb in list(self._pendengarNotifikasi):
            try:
                cb(judul, pesan)
            except Exception:
                pass

    def mulaiBackgroundTasks(self) -> None:
        if self._berjalan:
            return
        self._berjalan = True
        self._loop = asyncio.get_running_loop()
        self._taskWatchdog = asyncio.create_task(self._loopWatchdog())

    async def hentikanBackgroundTasks(self) -> None:
        self._berjalan = False
        if self._taskWatchdog is not None:
            self._taskWatchdog.cancel()
            try:
                await self._taskWatchdog
            except asyncio.CancelledError:
                pass
            self._taskWatchdog = None
        if self._status == "RECORDING" and self._sesiAktifId:
            try:
                await asyncio.to_thread(self._perekam.hentikan)
            except Exception:
                pass
        for t in list(self._taskFinalisasi):
            t.cancel()
        for t in list(self._taskRegenerate.values()):
            t.cancel()

    def _kirimEvent(self, tipe: str, data: dict[str, Any]) -> None:
        paket = {"tipe": tipe, "data": data}
        if not self._pelangganSse:
            return
        if self._loop is not None and self._loop.is_running():
            def _taruh():
                for q in list(self._pelangganSse):
                    # sisakan ruang antrean agar event penting tidak terbuang oleh meter audio cepat
                    if tipe == "audio_level" and q.qsize() >= 20:
                        continue
                    try:
                        q.put_nowait(paket)
                    except asyncio.QueueFull:
                        pass
            self._loop.call_soon_threadsafe(_taruh)

    async def langgananEvent(self) -> AsyncGenerator[dict[str, Any], None]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._pelangganSse.add(q)
        try:
            yield {"tipe": "status_berubah", "data": self.ambilStatusSnapshot()}
            while True:
                item = await q.get()
                yield item
        finally:
            self._pelangganSse.discard(q)

    def sedangRegenerate(self, sessionId: str) -> bool:
        task = self._taskRegenerate.get(sessionId)
        return task is not None and not task.done()

    def ambilProgresRegenerate(self, sessionId: str) -> dict[str, Any] | None:
        if not self.sedangRegenerate(sessionId):
            return None
        return self._progresRegenerate.get(sessionId)

    def ambilStatusSnapshot(self) -> dict[str, Any]:
        durasi = (
            int(time.monotonic() - self._mulaiMonotonic)
            if self._status == "RECORDING" and self._mulaiMonotonic > 0
            else 0
        )
        cfg = self._ambilConfig()
        progresRegenAktif = {
            sid: info
            for sid, info in self._progresRegenerate.items()
            if self.sedangRegenerate(sid)
        }
        return {
            "status": self._status,
            "sesiId": self._sesiAktifId,
            "sumber": self._sumberAktif,
            "meetingCode": self._meetingCodeAktif,
            "judul": self._judulAktif,
            "durasiDetik": durasi,
            "modeMic": cfg.modeMic,
            "audio": self._audioStatusTerakhir,
            "progresFinalisasi": self._progresFinalisasi,
            "progresRegenerate": progresRegenAktif,
        }

    def _onChunkDariPerekam(self, info: dict[str, Any]) -> None:
        self._db.tambahChunk(
            sessionId=info["sessionId"],
            nomorUrut=info["nomorUrut"],
            sumberAudio=info["sumberAudio"],
            pathFile=info["pathFile"],
            mulaiMs=info["mulaiMs"],
            selesaiMs=info["selesaiMs"],
            overlapMs=info["overlapMs"],
            status=info["status"],
        )

    def _onStatusDariPerekam(self, statusAudio: dict[str, Any]) -> None:
        self._audioStatusTerakhir = statusAudio
        self._kirimEvent("audio_level", statusAudio)

    async def prosesTranskripBaru(self, sessionId: str, segmenBaru: list[dict[str, Any]]) -> None:
        self._kirimEvent(
            "transkrip_baru",
            {"sessionId": sessionId, "segmen": segmenBaru},
        )

    async def prosesTranskripDihapus(self, sessionId: str, segmenIds: list[int]) -> None:
        if not segmenIds:
            return
        self._kirimEvent(
            "transkrip_dihapus",
            {"sessionId": sessionId, "segmenIds": segmenIds},
        )

    def _buatSessionId(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"sesi_{stamp}_{secrets.token_hex(3)}"

    def _normalisasiSpeakerEvents(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        hasil: list[dict[str, Any]] = []
        for ev in events:
            salinan = dict(ev)
            if (
                "mulaiEpochMs" in salinan
                and "selesaiEpochMs" in salinan
                and self._mulaiEpochMs > 0
            ):
                mulaiMs = max(0, int(salinan["mulaiEpochMs"]) - self._mulaiEpochMs)
                selesaiMs = max(mulaiMs, int(salinan["selesaiEpochMs"]) - self._mulaiEpochMs)
                salinan["mulaiMs"] = mulaiMs
                salinan["selesaiMs"] = selesaiMs
            hasil.append(salinan)
        return hasil

    async def mulaiDariGmeet(
        self,
        meetingCode: str,
        judul: str,
        meetUrl: str = "",
        peserta: list[str] | None = None,
        micMuted: bool | None = None,
        micTerdeteksi: bool | None = None,
    ) -> dict[str, Any]:
        async with self._lockTransisi:
            self._kodeDihentikanManual.discard(meetingCode)
            if self._status == "FINALIZING":
                return {
                    "ok": False,
                    "diabaikan": True,
                    "pesan": "Sedang menyelesaikan rangkuman sesi sebelumnya.",
                    "status": self.ambilStatusSnapshot(),
                }

            # sesi manual tidak boleh tertimpa oleh sinyal auto extension
            if self._status == "RECORDING":
                if self._sumberAktif == "manual":
                    return {
                        "ok": False,
                        "diabaikan": True,
                        "pesan": "Rekaman manual sedang aktif.",
                        "status": self.ambilStatusSnapshot(),
                    }
                if self._meetingCodeAktif == meetingCode:
                    self._terakhirHeartbeat = time.monotonic()
                    if micMuted is not None:
                        self._perekam.aturStatusMicGmeet(micMuted)
                    if micTerdeteksi is False and not self._sudahLogMicTidakTerdeteksi:
                        logger.warning(
                            "Tombol mikrofon Google Meet tidak terdeteksi oleh extension; mic ditahan muted pada mode auto_gmeet."
                        )
                        self._sudahLogMicTidakTerdeteksi = True
                    elif micTerdeteksi is True:
                        self._sudahLogMicTidakTerdeteksi = False
                    if judul and judul != self._judulAktif:
                        self._judulAktif = judul
                        self._db.perbaruiSesi(self._sesiAktifId, judul=judul)  # type: ignore[arg-type]
                    if peserta and self._sesiAktifId:
                        self._db.gabungDaftarPeserta(self._sesiAktifId, peserta)
                    return {"ok": True, "lanjut": True, "status": self.ambilStatusSnapshot()}

            # hentikan sesi GMeet lama jika berbeda kode room
            if self._status == "RECORDING" and self._sesiAktifId:
                await self._hentikanSesiAktifTanpaLock()

            sessionId = self._buatSessionId()
            judulBersih = judul.strip() or f"Google Meet ({meetingCode})"
            self._db.buatSesi(
                sessionId=sessionId,
                judul=judulBersih,
                sumber="gmeet",
                meetingCode=meetingCode,
                meetUrl=meetUrl,
                status="RECORDING",
            )
            if peserta:
                self._db.gabungDaftarPeserta(sessionId, peserta)

            self._aktifkanRekaman(sessionId, judulBersih, "gmeet", meetingCode)
            # atur status mic setelah _aktifkanRekaman karena _perekam.mulai() mereset muted ke True
            if micMuted is not None:
                self._perekam.aturStatusMicGmeet(micMuted)
            if micTerdeteksi is False and not self._sudahLogMicTidakTerdeteksi:
                logger.warning(
                    "Tombol mikrofon Google Meet tidak terdeteksi oleh extension; mic ditahan muted pada mode auto_gmeet."
                )
                self._sudahLogMicTidakTerdeteksi = True
            return {"ok": True, "sesiId": sessionId, "status": self.ambilStatusSnapshot()}

    async def mulaiManual(self, judul: str = "") -> dict[str, Any]:
        async with self._lockTransisi:
            if self._status == "RECORDING":
                return {
                    "ok": False,
                    "pesan": "Sesi rekaman sudah berjalan.",
                    "status": self.ambilStatusSnapshot(),
                }
            if self._status == "FINALIZING":
                return {
                    "ok": False,
                    "pesan": "Sedang menyelesaikan rangkuman sesi sebelumnya.",
                    "status": self.ambilStatusSnapshot(),
                }
            sessionId = self._buatSessionId()
            judulBersih = judul.strip() or f"Rekaman Manual ({datetime.now().strftime('%H:%M')})"
            self._db.buatSesi(
                sessionId=sessionId,
                judul=judulBersih,
                sumber="manual",
                status="RECORDING",
            )
            self._aktifkanRekaman(sessionId, judulBersih, "manual", "")
            return {"ok": True, "sesiId": sessionId, "status": self.ambilStatusSnapshot()}

    def _aktifkanRekaman(
        self, sessionId: str, judul: str, sumber: str, meetingCode: str
    ) -> None:
        cfg = self._ambilConfig()
        self._status = "RECORDING"
        self._sesiAktifId = sessionId
        self._sumberAktif = sumber
        self._meetingCodeAktif = meetingCode
        self._judulAktif = judul
        self._mulaiMonotonic = time.monotonic()
        self._mulaiEpochMs = int(time.time() * 1000)
        self._terakhirHeartbeat = time.monotonic()
        self._terakhirLiveCatchup = time.monotonic()
        self._sudahLogMicTidakTerdeteksi = False

        self._perekam.mulai(
            sessionId=sessionId,
            folderAudio=self._folderAudio / sessionId,
            preferensiOutput=cfg.perangkatOutput,
            preferensiMic=cfg.perangkatMic,
            modeMic=cfg.modeMic,
            onChunkReady=self._onChunkDariPerekam,
            onStatusAudio=self._onStatusDariPerekam,
        )
        self._kirimEvent("status_berubah", self.ambilStatusSnapshot())

    async def terimaHeartbeatGmeet(
        self,
        meetingCode: str,
        judul: str = "",
        micMuted: bool = True,
        micTerdeteksi: bool | None = None,
        peserta: list[str] | None = None,
        speakerEvents: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if self._status == "FINALIZING":
            return {"ok": True, "diabaikan": True, "status": self.ambilStatusSnapshot()}

        if self._status == "IDLE":
            if meetingCode in self._kodeDihentikanManual:
                return {"ok": True, "diabaikan": True, "status": self.ambilStatusSnapshot()}
            kodeTerakhir, waktuAkhir = self._terakhirSesiBerakhir
            if (
                kodeTerakhir == meetingCode
                and time.monotonic() - waktuAkhir < COOLDOWN_REJOIN_DETIK
            ):
                return {"ok": True, "diabaikan": True, "status": self.ambilStatusSnapshot()}
            await self.mulaiDariGmeet(
                meetingCode,
                judul,
                peserta=peserta,
                micMuted=micMuted,
                micTerdeteksi=micTerdeteksi,
            )

        if self._status != "RECORDING" or not self._sesiAktifId:
            return {"ok": True, "status": self.ambilStatusSnapshot()}

        if self._sumberAktif != "gmeet":
            return {"ok": True, "diabaikan": True, "status": self.ambilStatusSnapshot()}

        if self._meetingCodeAktif != meetingCode:
            return {"ok": False, "pesan": "Kode meeting berbeda."}

        self._terakhirHeartbeat = time.monotonic()
        self._perekam.aturStatusMicGmeet(micMuted)
        if micTerdeteksi is False and not self._sudahLogMicTidakTerdeteksi:
            logger.warning(
                "Tombol mikrofon Google Meet tidak terdeteksi oleh extension; mic ditahan muted pada mode auto_gmeet."
            )
            self._sudahLogMicTidakTerdeteksi = True
        elif micTerdeteksi is True:
            self._sudahLogMicTidakTerdeteksi = False

        if judul and self._sumberAktif == "gmeet" and judul != self._judulAktif and "meet.google.com" not in judul.lower():
            self._judulAktif = judul
            self._db.perbaruiSesi(self._sesiAktifId, judul=judul)
        if peserta:
            self._db.gabungDaftarPeserta(self._sesiAktifId, peserta)
        if speakerEvents:
            self._db.tambahSpeakerEvents(
                self._sesiAktifId, self._normalisasiSpeakerEvents(speakerEvents)
            )

        return {"ok": True, "status": self.ambilStatusSnapshot()}

    def aturModeMic(self, modeMic: str, simpanConfig: bool = True) -> dict[str, Any]:
        if (
            simpanConfig
            and modeMic in ("auto_gmeet", "on", "off")
            and self._onSimpanModeMic is not None
        ):
            self._onSimpanModeMic(modeMic)
        self._perekam.aturModeMic(modeMic)
        snapshot = self.ambilStatusSnapshot()
        self._kirimEvent("status_berubah", snapshot)
        return snapshot

    async def _hentikanSesiAktifTanpaLock(
        self,
        meetingCode: str | None = None,
        dariManual: bool = False,
        speakerEvents: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if meetingCode and not dariManual:
            self._kodeDihentikanManual.discard(meetingCode)

        if self._status != "RECORDING" or not self._sesiAktifId:
            return {"ok": False, "pesan": "Tidak ada sesi rekaman yang aktif."}
        if not dariManual and self._sumberAktif != "gmeet":
            return {"ok": False, "diabaikan": True, "pesan": "Sesi manual sedang aktif."}
        if meetingCode and self._sumberAktif == "gmeet" and self._meetingCodeAktif != meetingCode:
            return {"ok": False, "pesan": "Kode meeting tidak cocok."}

        sessionId = self._sesiAktifId
        kodeSebelumnya = self._meetingCodeAktif
        if speakerEvents:
            self._db.tambahSpeakerEvents(
                sessionId, self._normalisasiSpeakerEvents(speakerEvents)
            )
        if dariManual and self._sumberAktif == "gmeet" and kodeSebelumnya:
            self._kodeDihentikanManual.add(kodeSebelumnya)
        if kodeSebelumnya:
            self._terakhirSesiBerakhir = (kodeSebelumnya, time.monotonic())

        durasiDetik = max(1, int(time.monotonic() - self._mulaiMonotonic))
        self._status = "FINALIZING"

        try:
            # hentikan stream audio dan ffmpeg final di thread terpisah agar event loop tetap responsif
            await asyncio.to_thread(self._perekam.hentikan)
        finally:
            self._db.perbaruiSesi(
                sessionId,
                status="FINALIZING",
                selesai_pada=waktuSekarangIso(),
                durasi_detik=durasiDetik,
            )

            self._sesiAktifId = None
            self._sumberAktif = ""
            self._meetingCodeAktif = ""
            self._judulAktif = ""
            self._mulaiMonotonic = 0.0
            self._mulaiEpochMs = 0
            self._kirimEvent("status_berubah", self.ambilStatusSnapshot())

            self._sesiSedangFinalisasi.add(sessionId)
            task = asyncio.create_task(self._finalisasiSesiAsync(sessionId))
            self._taskFinalisasi.add(task)
            task.add_done_callback(self._taskFinalisasi.discard)
        return {"ok": True, "sesiId": sessionId, "status": "FINALIZING"}

    async def hentikanSesiAktif(
        self,
        meetingCode: str | None = None,
        dariManual: bool = False,
        speakerEvents: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        async with self._lockTransisi:
            return await self._hentikanSesiAktifTanpaLock(
                meetingCode=meetingCode,
                dariManual=dariManual,
                speakerEvents=speakerEvents,
            )

    def _kirimProgresRangkuman(
        self, sessionId: str, sumber: str, info: dict[str, Any]
    ) -> None:
        tahap = str(info.get("tahap") or "")
        pesan = str(info.get("pesan") or "").strip()
        paket: dict[str, Any] = {
            "sessionId": sessionId,
            "sumber": sumber,
            "tahap": tahap,
            "provider": str(info.get("provider") or ""),
            "model": str(info.get("model") or ""),
            "percobaan": int(info.get("percobaan") or 0),
            "maksPercobaan": int(info.get("maksPercobaan") or 0),
            "pesan": pesan,
        }
        if sumber == "finalisasi":
            self._progresFinalisasi = paket
        elif sumber == "regenerate":
            self._progresRegenerate[sessionId] = paket
        if tahap in (
            "fallback",
            "fallback_provider",
            "retry_json",
            "retry_rate_limit",
            "retry_putaran",
            "gagal",
        ):
            logger.warning("Progres rangkuman [%s/%s]: %s", sessionId, sumber, pesan)
        elif pesan:
            logger.info("Progres rangkuman [%s/%s]: %s", sessionId, sumber, pesan)
        self._kirimEvent("progres_rangkuman", paket)

    async def _panggilBuatRangkumanFinal(
        self,
        sessionId: str,
        onProgres: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        # jaga kompatibilitas mock pengujian yang tidak mendefinisikan parameter onProgres
        params = inspect.signature(self._perangkum.buatRangkumanFinal).parameters
        menerimaProgres = "onProgres" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if menerimaProgres:
            return await self._perangkum.buatRangkumanFinal(
                sessionId, onProgres=onProgres
            )
        return await self._perangkum.buatRangkumanFinal(sessionId)

    async def _finalisasiSesiAsync(self, sessionId: str) -> None:
        sesiAwal = self._db.ambilSesi(sessionId) or {}
        judulSesi = str(sesiAwal.get("judul") or "Notulen Meeting")
        try:
            # tunggu seluruh chunk antrean sesi selesai ditranskrip maksimal 10 menit
            batas = time.monotonic() + 600.0
            sisaTerakhir = -1
            while time.monotonic() < batas:
                sisa = self._db.hitungChunkBelumSelesai(sessionId)
                if sisa == 0:
                    break
                if sisa != sisaTerakhir:
                    sisaTerakhir = sisa
                    self._kirimProgresRangkuman(
                        sessionId,
                        "finalisasi",
                        {
                            "tahap": "tunggu_transkrip",
                            "pesan": f"Menunggu sisa transkrip selesai diproses ({sisa} potongan tersisa)...",
                        },
                    )
                await asyncio.sleep(1.0)

            hasil = await self._panggilBuatRangkumanFinal(
                sessionId,
                onProgres=lambda info: self._kirimProgresRangkuman(
                    sessionId, "finalisasi", info
                ),
            )
            daftarSegmen = self._db.ambilTranskripSesi(sessionId)

            # lewati auto-upload Google Docs bila sesi kosong tanpa ucapan
            sesiTerkini = self._db.ambilSesi(sessionId)
            if sesiTerkini and sesiTerkini.get("judul"):
                judulSesi = str(sesiTerkini["judul"])
            gdocsStatus = str((sesiTerkini or {}).get("gdocs_status") or "not_configured")
            gdocsUrl = str((sesiTerkini or {}).get("gdocs_url") or "")
            gdocsError = ""

            if sesiTerkini and len(daftarSegmen) == 0:
                gdocsStatus = "skipped_empty"
                self._db.perbaruiSesi(sessionId, gdocs_status=gdocsStatus)
            elif sesiTerkini:
                if self._ambilConfig().gdocsWebhookUrl.strip():
                    self._kirimProgresRangkuman(
                        sessionId,
                        "finalisasi",
                        {
                            "tahap": "kirim_gdocs",
                            "pesan": "Mengirim salinan notulen ke Google Docs...",
                        },
                    )
                resGdocs = await self._pengirimGdocs.kirimKeGoogleDocs(
                    sesiTerkini,
                    hasil["dataRangkuman"],
                    daftarSegmen,
                    mode="create",
                )
                if resGdocs.get("ok"):
                    gdocsStatus = "synced"
                    gdocsUrl = str(resGdocs.get("docUrl") or "")
                    self._db.perbaruiSesi(
                        sessionId,
                        gdocs_doc_id=resGdocs["docId"],
                        gdocs_url=gdocsUrl,
                        gdocs_status="synced",
                        gdocs_revisi=resGdocs["revisi"],
                    )
                else:
                    gdocsStatus = str(resGdocs.get("status") or "failed")
                    gdocsError = str(resGdocs.get("error") or "")
                    self._db.perbaruiSesi(
                        sessionId,
                        gdocs_status=gdocsStatus,
                        error_terakhir=gdocsError or None,
                    )

            self._kirimEvent(
                "sesi_selesai",
                {
                    "sessionId": sessionId,
                    "judul": judulSesi,
                    "gdocsStatus": gdocsStatus,
                    "gdocsUrl": gdocsUrl,
                    "gdocsError": gdocsError,
                },
            )
            if gdocsStatus == "synced":
                self._kirimNotifikasiDesktop(
                    "Rangkuman Selesai",
                    f"{judulSesi} tersimpan lokal dan ke Google Docs.",
                )
            elif gdocsStatus == "skipped_empty":
                self._kirimNotifikasiDesktop(
                    "Sesi Selesai",
                    f"{judulSesi} selesai tanpa ucapan yang terekam.",
                )
            elif gdocsStatus == "failed":
                self._kirimNotifikasiDesktop(
                    "Rangkuman Selesai (Lokal)",
                    f"{judulSesi} tersimpan lokal. Kirim Google Docs gagal: {gdocsError}",
                )
            else:
                self._kirimNotifikasiDesktop(
                    "Rangkuman Selesai",
                    f"{judulSesi} selesai dirangkum dan masuk ke Arsip Notulen.",
                )
        except Exception as exc:
            logger.error("Finalisasi sesi %s (%s) gagal: %s", sessionId, judulSesi, exc)
            self._kirimProgresRangkuman(
                sessionId,
                "finalisasi",
                {
                    "tahap": "gagal",
                    "pesan": f"Rangkuman gagal: {exc}",
                },
            )
            self._db.perbaruiSesi(
                sessionId,
                status="FAILED",
                error_terakhir=str(exc),
            )
            self._kirimEvent(
                "sesi_selesai",
                {"sessionId": sessionId, "judul": judulSesi, "error": str(exc)},
            )
            self._kirimNotifikasiDesktop("Rangkuman Gagal", f"{judulSesi}: {exc}")
        finally:
            self._sesiSedangFinalisasi.discard(sessionId)
            self._progresFinalisasi = None
            if self._status == "FINALIZING" and not self._sesiAktifId:
                self._status = "IDLE"
                self._kirimEvent("status_berubah", self.ambilStatusSnapshot())

    async def _jalankanRegenerateInti(
        self, sessionId: str, sesiAwal: dict[str, Any]
    ) -> dict[str, Any]:
        judulSesi = str(sesiAwal.get("judul") or "Notulen Meeting")
        try:
            hasil = await self._panggilBuatRangkumanFinal(
                sessionId,
                onProgres=lambda info: self._kirimProgresRangkuman(
                    sessionId, "regenerate", info
                ),
            )
        except Exception as exc:
            logger.error("Buat ulang rangkuman sesi %s gagal: %s", sessionId, exc)
            self._kirimProgresRangkuman(
                sessionId,
                "regenerate",
                {
                    "tahap": "gagal",
                    "pesan": f"Gagal menyusun ulang rangkuman: {exc}",
                },
            )
            # jaga rangkuman lama tetap utuh bila status awal sudah COMPLETED
            if str(sesiAwal.get("status") or "").upper() == "FAILED":
                self._db.perbaruiSesi(sessionId, error_terakhir=str(exc))
            self._kirimEvent(
                "sesi_selesai",
                {
                    "sessionId": sessionId,
                    "judul": judulSesi,
                    "regenerated": True,
                    "error": str(exc),
                },
            )
            self._kirimNotifikasiDesktop("Rangkuman Ulang Gagal", f"{judulSesi}: {exc}")
            raise

        # tandai doc lama outdated tanpa menimpa catatan pribadi user
        if sesiAwal.get("gdocs_doc_id"):
            self._db.perbaruiSesi(sessionId, gdocs_status="outdated")
        self._kirimEvent(
            "sesi_selesai",
            {"sessionId": sessionId, "judul": judulSesi, "regenerated": True},
        )
        self._kirimNotifikasiDesktop(
            "Rangkuman Diperbarui",
            f"{judulSesi} berhasil disusun ulang.",
        )
        return self._db.ambilSesi(sessionId) or hasil

    async def mulaiBuatUlangRangkuman(self, sessionId: str) -> dict[str, Any]:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError("Sesi tidak ditemukan.")
        if (
            self._sesiAktifId == sessionId
            or sessionId in self._sesiSedangFinalisasi
        ):
            raise ErrorKonflikSesi(
                "Sesi sedang aktif atau dalam proses finalisasi. Tunggu hingga selesai."
            )
        if self.sedangRegenerate(sessionId):
            return {
                "ok": True,
                "sessionId": sessionId,
                "status": "RUNNING",
                "sudahBerjalan": True,
                "progres": self._progresRegenerate.get(sessionId),
            }
        if self._loop is None:
            self._loop = asyncio.get_running_loop()

        self._kirimProgresRangkuman(
            sessionId,
            "regenerate",
            {
                "tahap": "mulai",
                "pesan": "Menyusun ulang rangkuman dari transkrip penuh...",
            },
        )

        async def _regenerateSesiAsync(sid: str, snapshotSesi: dict[str, Any]) -> None:
            try:
                await self._jalankanRegenerateInti(sid, snapshotSesi)
            except Exception:
                # error sudah dicatat ke log dan dikirim lewat event serta notifikasi
                pass
            finally:
                if self._taskRegenerate.get(sid) is asyncio.current_task():
                    self._taskRegenerate.pop(sid, None)
                self._progresRegenerate.pop(sid, None)

        task = asyncio.create_task(_regenerateSesiAsync(sessionId, dict(sesi)))
        self._taskRegenerate[sessionId] = task
        return {
            "ok": True,
            "sessionId": sessionId,
            "status": "RUNNING",
            "sudahBerjalan": False,
            "progres": self._progresRegenerate.get(sessionId),
        }

    async def buatUlangRangkuman(self, sessionId: str) -> dict[str, Any]:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError("Sesi tidak ditemukan.")
        if (
            self._sesiAktifId == sessionId
            or sessionId in self._sesiSedangFinalisasi
        ):
            raise ErrorKonflikSesi(
                "Sesi sedang aktif atau dalam proses finalisasi. Tunggu hingga selesai."
            )
        try:
            return await self._jalankanRegenerateInti(sessionId, sesi)
        finally:
            self._progresRegenerate.pop(sessionId, None)

    async def sinkronKeGoogleDocs(
        self, sessionId: str, mode: str = "create"
    ) -> dict[str, Any]:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError("Sesi tidak ditemukan.")
        if (
            self._sesiAktifId == sessionId
            or sessionId in self._sesiSedangFinalisasi
            or self.sedangRegenerate(sessionId)
        ):
            raise ErrorKonflikSesi(
                "Sesi sedang aktif, difinalisasi, atau disusun ulang rangkumannya. Tunggu hingga selesai sebelum mengirim ke Google Docs."
            )
        judulSesi = str(sesi.get("judul") or "Notulen Meeting")
        try:
            dataRangkuman = json.loads(sesi.get("rangkuman_final_json") or "{}")
        except json.JSONDecodeError:
            dataRangkuman = {}
        if not dataRangkuman:
            hasil = await self._perangkum.buatRangkumanFinal(sessionId)
            dataRangkuman = hasil["dataRangkuman"]
            sesi = self._db.ambilSesi(sessionId) or sesi

        res = await self._pengirimGdocs.kirimKeGoogleDocs(
            sesi,
            dataRangkuman,
            self._db.ambilTranskripSesi(sessionId),
            mode=mode,
        )
        if res.get("ok"):
            self._db.perbaruiSesi(
                sessionId,
                gdocs_doc_id=res["docId"],
                gdocs_url=res["docUrl"],
                gdocs_status="synced",
                gdocs_revisi=res["revisi"],
                error_terakhir=None,
            )
            self._kirimEvent(
                "gdocs_berubah",
                {"sessionId": sessionId, "judul": judulSesi, **res},
            )
            self._kirimNotifikasiDesktop(
                "Tersimpan ke Google Docs",
                f"{judulSesi} berhasil dikirim ke Google Docs.",
            )
        else:
            self._db.perbaruiSesi(
                sessionId,
                gdocs_status=res.get("status", "failed"),
                error_terakhir=res.get("error"),
            )
            self._kirimNotifikasiDesktop(
                "Gagal Kirim Google Docs",
                f"{judulSesi}: {res.get('error') or 'Terjadi kesalahan.'}",
            )
        return res

    async def tanyaNotulen(self, sessionId: str, pertanyaan: str) -> dict[str, Any]:
        return await self._perangkum.tanyaNotulen(sessionId, pertanyaan)

    async def buatCatchupInstanAktif(self, menit: int = 5) -> dict[str, Any]:
        if self._status != "RECORDING" or not self._sesiAktifId:
            return {
                "ok": False,
                "adaTranskrip": False,
                "menit": menit,
                "rentangWaktu": "-",
                "topik": "",
                "ringkasanSingkat": "",
                "poinUtama": [],
                "infoPenting": [],
                "pesan": "Tidak ada sesi rekaman aktif saat ini.",
            }
        return await self._perangkum.buatCatchupInstan(self._sesiAktifId, menit=menit)

    async def pulihkanSaatMulai(self) -> None:
        daftarTertunda = self._db.pulihkanSesiMenggantung()
        for sid in daftarTertunda:
            self._sesiSedangFinalisasi.add(sid)
            task = asyncio.create_task(self._finalisasiSesiAsync(sid))
            self._taskFinalisasi.add(task)
            task.add_done_callback(self._taskFinalisasi.discard)

    async def _loopWatchdog(self) -> None:
        while self._berjalan:
            try:
                await asyncio.sleep(2.0)
                if self._status != "RECORDING" or not self._sesiAktifId:
                    continue

                sekarang = time.monotonic()
                if (
                    self._sumberAktif == "gmeet"
                    and sekarang - self._terakhirHeartbeat >= self._gracePeriodDetik
                ):
                    await self.hentikanSesiAktif()
                    continue

                cfg = self._ambilConfig()
                if sekarang - self._terakhirLiveCatchup >= cfg.intervalLiveDetik:
                    self._terakhirLiveCatchup = sekarang
                    hasilLive = await self._perangkum.buatLiveCatchup(self._sesiAktifId)
                    if hasilLive:
                        self._kirimEvent("live_summary", hasilLive["liveSummary"])
                        for alert in hasilLive["importantAlerts"]:
                            self._kirimEvent("important_alert", alert)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)
