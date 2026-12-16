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
from backend.speaker_aligner import (
    adalahEchoSpeakerKeMic,
    bersihkanNamaPembicara,
    normalisasiTeks,
    prosesSegmenWhisper,
)

JEDA_RETRY_DETIK = [5, 15, 30, 60]
MAKS_PERCOBAAN = 12
POLA_KODE_MEET = re.compile(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$", re.IGNORECASE)
POLA_HAPUS_HALUSINASI_PROMPT = re.compile(
    r"\b(?:terima kasih(?:\s+(?:banyak|semuanya))?|tertima kasih|terserah|sampai jumpa)\b",
    re.IGNORECASE,
)


def _layakUntukPromptWhisper(teks: str) -> bool:
    norm = normalisasiTeks(teks)
    if not norm:
        return False
    kata = norm.split()
    if len(kata) < 6:
        return False
    kataUnik = set(kata)
    if len(kataUnik) < 4 or (len(kataUnik) / len(kata)) < 0.45:
        return False
    tanpaRawan = normalisasiTeks(POLA_HAPUS_HALUSINASI_PROMPT.sub(" ", norm))
    return len(tanpaRawan.split()) >= 5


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
        onTranskripDihapus: Callable[[str, list[int]], Awaitable[None] | None] | None = None,
    ) -> None:
        self._db = db
        self._klienAI = klienAI
        self._ambilConfig = ambilConfig
        self._onTranskripBaru = onTranskripBaru
        self._onTranskripDihapus = onTranskripDihapus
        self._berjalan = False
        self._task: asyncio.Task | None = None

    def _buatPromptKonteks(
        self, sesi: dict[str, Any], teksSebelum: str, chunkPertama: bool = True
    ) -> str:
        if teksSebelum and teksSebelum.strip():
            # tolak potongan pendek atau repetitif agar tidak memicu bola salju halusinasi
            if not _layakUntukPromptWhisper(teksSebelum):
                return ""
            return _potongAkhirBatasKata(teksSebelum, 180)

        if not chunkPertama:
            return ""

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
        sumberAudio = str(chunk["sumber_audio"])
        mulaiMsChunk = int(chunk["mulai_ms"])
        teksPrompt = self._db.ambilTeksTerakhirChunkSebelum(
            sessionId, sumberAudio, mulaiMsChunk, maksJarakMs=90_000
        )
        teksOverlap = self._db.ambilTeksTerakhirChunkSebelum(
            sessionId, sumberAudio, mulaiMsChunk, maksJarakMs=15_000
        )
        chunkPertama = int(chunk.get("nomor_urut", 1)) <= 1
        promptKonteks = self._buatPromptKonteks(
            sesi, teksPrompt, chunkPertama=chunkPertama
        )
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
            chunkMulaiMs=mulaiMsChunk,
            speakerEvents=speakerEvents,
            sumberAudio=sumberAudio,
            namaPengguna=cfg.namaPengguna,
            teksSebelumnya=teksOverlap,
        )

        # arah 1: saring segmen mic yang merupakan pantulan suara speaker (loopback) di jendela +-10 detik
        if sumberAudio == "mic" and segmenBersih:
            minMulai = min(int(s["mulai_ms"]) for s in segmenBersih)
            maxSelesai = max(int(s["selesai_ms"]) for s in segmenBersih)
            segLoopback = self._db.ambilSegmenSumberRentang(
                sessionId, "loopback", minMulai - 10_000, maxSelesai + 10_000
            )
            if segLoopback:
                segmenBersih = [
                    seg
                    for seg in segmenBersih
                    if not self._cocokDenganLoopback(seg, segLoopback)
                ]

        segmenTersimpan = self._db.tambahSegmenTranskrip(sessionId, chunkId, segmenBersih)
        self._db.perbaruiChunk(chunkId, status="done", error_terakhir=None)

        if segmenTersimpan and self._onTranskripBaru is not None:
            res = self._onTranskripBaru(sessionId, segmenTersimpan)
            if asyncio.iscoroutine(res):
                await res

        # arah 2: bila loopback datang lebih belakangan, bersihkan echo mic yang sempat tersimpan
        if sumberAudio == "loopback" and segmenTersimpan:
            minMulai = min(int(s["mulai_ms"]) for s in segmenTersimpan)
            maxSelesai = max(int(s["selesai_ms"]) for s in segmenTersimpan)
            segMicLama = self._db.ambilSegmenSumberRentang(
                sessionId, "mic", minMulai - 10_000, maxSelesai + 10_000
            )
            if segMicLama:
                minMic = min(int(s["mulai_ms"]) for s in segMicLama)
                maxMic = max(int(s["selesai_ms"]) for s in segMicLama)
                segLoopLuas = self._db.ambilSegmenSumberRentang(
                    sessionId, "loopback", minMic - 10_000, maxMic + 10_000
                )
                idsEcho = [
                    int(micSeg["id"])
                    for micSeg in segMicLama
                    if self._cocokDenganLoopback(micSeg, segLoopLuas)
                ]
                if idsEcho:
                    terhapus = self._db.hapusSegmenTranskripByIds(sessionId, idsEcho)
                    if terhapus and self._onTranskripDihapus is not None:
                        resHapus = self._onTranskripDihapus(sessionId, terhapus)
                        if asyncio.iscoroutine(resHapus):
                            await resHapus

        return True

    @staticmethod
    def _cocokDenganLoopback(
        segMic: dict[str, Any], daftarLoopback: list[dict[str, Any]]
    ) -> bool:
        mulaiMic = int(segMic["mulai_ms"])
        selesaiMic = int(segMic["selesai_ms"])
        teksMic = str(segMic.get("teks", ""))
        teksDekat: list[str] = []
        for loopSeg in daftarLoopback:
            if int(loopSeg["mulai_ms"]) <= selesaiMic + 10_000 and int(loopSeg["selesai_ms"]) >= mulaiMic - 10_000:
                teksLoop = str(loopSeg.get("teks", ""))
                if adalahEchoSpeakerKeMic(teksMic, teksLoop):
                    return True
                teksDekat.append(teksLoop)
        if len(teksDekat) > 1 and adalahEchoSpeakerKeMic(teksMic, " ".join(teksDekat)):
            return True
        return False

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
