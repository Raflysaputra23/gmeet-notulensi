from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from backend.ai_clients import ErrorKoneksiAI, ErrorKonfigurasiAI, ErrorRateLimit, KlienAI
from backend.config import KonfigurasiApp
from backend.database import DatabaseNotulen
from backend.speaker_aligner import bersihkanNamaPembicara, prosesSegmenWhisper

JEDA_RETRY_DETIK = [5, 15, 30, 60]
MAKS_PERCOBAAN = 12
POLA_KODE_MEET = re.compile(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$", re.IGNORECASE)


def _potongAkhirBatasKata(teks: str, maksKarakter: int = 180) -> str:
    bersih = re.sub(r"\s+", " ", str(teks or "")).strip()
    if len(bersih) <= maksKarakter:
        return bersih
    potongan = bersih[-maksKarakter:]
    batasSebelum = bersih[len(bersih) - maksKarakter - 1]
    if batasSebelum != " " and " " in potongan:
        potongan = potongan.split(" ", 1)[1]
    return potongan.strip()


def _adalahJudulInformatif(judul: str) -> bool:
    bersih = str(judul or "").strip()
    if not bersih:
        return False
    lower = bersih.lower()
    if lower == "meeting" or POLA_KODE_MEET.match(bersih):
        return False
    if lower.startswith("google meet (") or lower.startswith("rekaman manual ("):
        return False
    return True


class WorkerTranskrip:
    def __init__(
        self,
        db: DatabaseNotulen,
        klienAI: KlienAI,
        ambilConfig: Callable[[], KonfigurasiApp],
        onTranskripBaru: Callable[[str, list[dict[str, Any]]], Awaitable[None] | None] | None = None,
    ) -> None:
        self._db = db
        self._klienAI = klienAI
        self._ambilConfig = ambilConfig
        self._onTranskripBaru = onTranskripBaru
        self._berjalan = False
        self._task: asyncio.Task | None = None

    def _buatPromptKonteks(self, sesi: dict[str, Any], teksSebelum: str) -> str:
        # pada chunk lanjutan kirim ucapan alami sebelumnya tanpa label buatan
        if teksSebelum and teksSebelum.strip():
            return _potongAkhirBatasKata(teksSebelum, 180)

        bagian: list[str] = []
        judul = str(sesi.get("judul") or "").strip()
        if _adalahJudulInformatif(judul):
            bagian.append(judul)

        try:
            peserta = json.loads(sesi.get("daftar_peserta_json") or "[]")
        except json.JSONDecodeError:
            peserta = []

        namaUnik: list[str] = []
        sudahAda: set[str] = set()
        for item in peserta:
            namaBersih = bersihkanNamaPembicara(str(item))
            if namaBersih and namaBersih not in sudahAda:
                sudahAda.add(namaBersih)
                namaUnik.append(namaBersih)
            if len(namaUnik) >= 8:
                break
        if namaUnik:
            bagian.append(", ".join(namaUnik))

        if not bagian:
            return ""
        return ", ".join(bagian)[:200]

    async def prosesSatuChunk(self) -> bool:
        chunk = self._db.ambilChunkSiapProses()
        if chunk is None:
            return False

        chunkId = int(chunk["id"])
        sessionId = str(chunk["session_id"])
        pathFile = Path(str(chunk["path_file"]))
        if not pathFile.exists():
            self._db.perbaruiChunk(
                chunkId,
                status="failed",
                error_terakhir=f"File chunk tidak ditemukan: {pathFile}",
            )
            return True

        self._db.perbaruiChunk(chunkId, status="transcribing")
        sesi = self._db.ambilSesi(sessionId) or {"judul": "Meeting", "daftar_peserta_json": "[]"}
        teksSebelum = self._db.ambilTeksTerakhirChunkSebelum(
            sessionId, str(chunk["sumber_audio"]), int(chunk["mulai_ms"])
        )
        promptKonteks = self._buatPromptKonteks(sesi, teksSebelum)
        cfg = self._ambilConfig()

        try:
            hasilStt = await self._klienAI.transkripGroq(
                pathFile,
                bahasa=cfg.bahasaTranskrip,
                promptKonteks=promptKonteks,
            )
        except (ErrorRateLimit, ErrorKoneksiAI) as exc:
            percobaanBaru = int(chunk["percobaan"]) + 1
            if percobaanBaru >= MAKS_PERCOBAAN:
                self._db.perbaruiChunk(
                    chunkId,
                    status="failed",
                    percobaan=percobaanBaru,
                    error_terakhir=str(exc),
                )
            else:
                indeks = min(percobaanBaru - 1, len(JEDA_RETRY_DETIK) - 1)
                jeda = (
                    exc.retryAfter
                    if isinstance(exc, ErrorRateLimit) and exc.retryAfter
                    else float(JEDA_RETRY_DETIK[indeks])
                )
                self._db.perbaruiChunk(
                    chunkId,
                    status="retry",
                    percobaan=percobaanBaru,
                    retry_setelah=time.time() + jeda,
                    error_terakhir=str(exc),
                )
            return True
        except ErrorKonfigurasiAI as exc:
            self._db.perbaruiChunk(
                chunkId,
                status="failed",
                percobaan=int(chunk["percobaan"]) + 1,
                error_terakhir=str(exc),
            )
            return True
        except Exception as exc:
            percobaanBaru = int(chunk["percobaan"]) + 1
            statusBaru = "failed" if percobaanBaru >= MAKS_PERCOBAAN else "retry"
            self._db.perbaruiChunk(
                chunkId,
                status=statusBaru,
                percobaan=percobaanBaru,
                retry_setelah=time.time() + 15.0,
                error_terakhir=str(exc),
            )
            return True

        speakerEvents = self._db.ambilSpeakerEvents(
            sessionId,
            int(chunk["mulai_ms"]) - 2000,
            int(chunk["selesai_ms"]) + 2000,
        )

        segmenMentah = hasilStt.get("segments") or []
        if not segmenMentah and str(hasilStt.get("text", "")).strip():
            durasiDetik = max(1.0, (int(chunk["selesai_ms"]) - int(chunk["mulai_ms"])) / 1000.0)
            segmenMentah = [
                {"start": 0.0, "end": durasiDetik, "text": str(hasilStt["text"]).strip()}
            ]

        segmenBersih = prosesSegmenWhisper(
            segmenMentah,
            chunkMulaiMs=int(chunk["mulai_ms"]),
            speakerEvents=speakerEvents,
            sumberAudio=str(chunk["sumber_audio"]),
            namaPengguna=cfg.namaPengguna,
            teksSebelumnya=teksSebelum,
        )

        segmenTersimpan = self._db.tambahSegmenTranskrip(sessionId, chunkId, segmenBersih)
        self._db.perbaruiChunk(chunkId, status="done", error_terakhir=None)

        if segmenTersimpan and self._onTranskripBaru is not None:
            res = self._onTranskripBaru(sessionId, segmenTersimpan)
            if asyncio.iscoroutine(res):
                await res

        return True

    async def _loopWorker(self) -> None:
        while self._berjalan:
            try:
                diproses = await self.prosesSatuChunk()
                await asyncio.sleep(0.2 if diproses else 1.5)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)

    def mulai(self) -> None:
        if self._berjalan:
            return
        self._berjalan = True
        self._task = asyncio.create_task(self._loopWorker())

    async def hentikan(self) -> None:
        self._berjalan = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
