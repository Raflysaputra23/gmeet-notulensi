from __future__ import annotations

import argparse
import collections
import json
import logging
import math
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable
import numpy as np

logger = logging.getLogger(__name__)

from backend.audio_endpoints import (
    InfoPerangkatAudio,
    _cocokkanPerangkat,
    _ekstrakJsonStdout,
    ambilNamaEndpointWindows,
    ambilPythonSubprocess,
    daftarPerangkatAudio,
    pilihTargetLoopback,
    pilihTargetMic,
)

SAMPLE_RATE_TARGET = 16000
_ROOT_PROJECT = Path(__file__).resolve().parent.parent


def hitungRms(pcmFloat32: np.ndarray) -> float:
    if pcmFloat32.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(pcmFloat32.astype(np.float64)))))


def rmsKeLevelMeter(rms: float) -> float:
    # konversi skala linear ke skala logaritmik dB (-55 dB s.d. -3 dB) ala OBS
    if rms <= 1e-6:
        return 0.0
    db = 20.0 * math.log10(rms)
    return max(0.0, min(1.0, (db + 55.0) / 52.0))


def adaAktivitasSuara(
    pcmFloat32: np.ndarray,
    ambangHening: float = 0.0025,
    sampleRate: int = SAMPLE_RATE_TARGET,
) -> bool:
    if pcmFloat32.size == 0:
        return False

    ukuranFrame = max(1, int(round(sampleRate * 0.05)))
    jumlahFrame = pcmFloat32.size // ukuranFrame
    if jumlahFrame < 2:
        return hitungRms(pcmFloat32) >= ambangHening

    potongan = pcmFloat32[: jumlahFrame * ukuranFrame].reshape(jumlahFrame, ukuranFrame)
    frameRms = np.sqrt(np.mean(np.square(potongan.astype(np.float64)), axis=1))
    lantaiNoise = float(np.percentile(frameRms, 20))
    ambangAdaptif = max(ambangHening * 1.2, lantaiNoise * 2.0)
    # butuh minimal beberapa frame aktif di atas noise floor agar ucapan pendek tetap lolos dan desis kipas tersaring
    frameAktif = int(np.sum((frameRms >= 0.012) | (frameRms >= ambangAdaptif)))
    return frameAktif >= min(4, jumlahFrame)


def resampleKe16kMono(
    pcmBytes: bytes, sampleRateAsal: int, channelsAsal: int
) -> np.ndarray:
    if not pcmBytes or sampleRateAsal <= 0 or channelsAsal <= 0:
        return np.zeros(0, dtype=np.float32)

    sisa = len(pcmBytes) % (2 * channelsAsal)
    if sisa:
        pcmBytes = pcmBytes[: len(pcmBytes) - sisa]
    if not pcmBytes:
        return np.zeros(0, dtype=np.float32)

    dataInt16 = np.frombuffer(pcmBytes, dtype=np.int16)
    dataFloat = dataInt16.astype(np.float32) / 32768.0
    if channelsAsal > 1:
        dataMono = dataFloat.reshape(-1, channelsAsal).mean(axis=1)
    else:
        dataMono = dataFloat

    if sampleRateAsal == SAMPLE_RATE_TARGET or dataMono.size == 0:
        return dataMono.astype(np.float32)

    panjangBaru = max(1, int(round(dataMono.size * SAMPLE_RATE_TARGET / sampleRateAsal)))
    xLama = np.linspace(0.0, 1.0, num=dataMono.size, endpoint=False)
    xBaru = np.linspace(0.0, 1.0, num=panjangBaru, endpoint=False)
    return np.interp(xBaru, xLama, dataMono).astype(np.float32)


def gabungSinyalLoopback(
    daftarBuffer: list[np.ndarray], ambangHening: float = 0.0025
) -> np.ndarray:
    valid = [buf for buf in daftarBuffer if buf.size > 0]
    if not valid:
        return np.zeros(0, dtype=np.float32)
    if len(valid) == 1:
        return valid[0].astype(np.float32)

    panjangMaks = max(buf.size for buf in valid)
    terselaras: list[np.ndarray] = []
    for buf in valid:
        if buf.size < panjangMaks:
            pad = np.zeros(panjangMaks - buf.size, dtype=np.float32)
            terselaras.append(np.concatenate([pad, buf]))
        else:
            terselaras.append(buf.astype(np.float32))

    aktif = [buf for buf in terselaras if hitungRms(buf) >= ambangHening]
    if not aktif:
        return terselaras[0]
    if len(aktif) == 1:
        return aktif[0]

    gabungan = np.sum(aktif, axis=0) / float(len(aktif))
    return np.clip(gabungan, -1.0, 1.0).astype(np.float32)


def encodePcmKeMp3(
    pcm16kMono: np.ndarray, outputPath: Path, ffmpegBin: str = "ffmpeg"
) -> Path:
    outputPath = Path(outputPath)
    outputPath.parent.mkdir(parents=True, exist_ok=True)
    pcmClamped = np.clip(pcm16kMono, -1.0, 1.0)
    pcmInt16 = (pcmClamped * 32767.0).astype(np.int16)

    perintah = [
        ffmpegBin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE_TARGET),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-codec:a",
        "libmp3lame",
        "-b:a",
        "32k",
        str(outputPath),
    ]
    # sembunyikan jendela konsol ffmpeg saat aplikasi jalan lewat pythonw.exe
    proc = subprocess.run(
        perintah,
        input=pcmInt16.tobytes(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if proc.returncode != 0:
        errMsg = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Gagal encode MP3 dengan FFmpeg: {errMsg}")
    return outputPath


class _StreamAktif:
    def __init__(
        self,
        perangkat: InfoPerangkatAudio,
        stream: Any,
        sumber: str,
    ) -> None:
        self.perangkat = perangkat
        self.stream = stream
        self.sumber = sumber
        self.ring: collections.deque[np.ndarray] = collections.deque(maxlen=3000)
        self.lock = threading.Lock()
        self.levelTerkini = 0.0
        self.terakhirFrameTime = 0.0

    def tambahFrame(self, inData: bytes) -> None:
        pcm = resampleKe16kMono(
            inData, self.perangkat.sampleRate, self.perangkat.channels
        )
        if pcm.size == 0:
            return
        rms = hitungRms(pcm)
        with self.lock:
            self.ring.append(pcm)
            self.levelTerkini = rmsKeLevelMeter(rms)
            self.terakhirFrameTime = time.monotonic()

    def ambilLevelTerkini(self) -> float:
        with self.lock:
            if time.monotonic() - self.terakhirFrameTime > 0.35:
                self.levelTerkini = 0.0
            return self.levelTerkini

    def ambilSemua(self) -> np.ndarray:
        with self.lock:
            if not self.ring:
                return np.zeros(0, dtype=np.float32)
            potongan = list(self.ring)
            self.ring.clear()
        return np.concatenate(potongan)

    def tutup(self) -> None:
        try:
            # hindari memanggil stop_stream pada stream yang sudah aborted akibat perangkat terputus
            if not hasattr(self.stream, "is_active") or self.stream.is_active():
                self.stream.stop_stream()
        except Exception:
            pass
        try:
            self.stream.close()
        except Exception:
            pass


class PerekamAudio:
    def __init__(
        self,
        pyaudioFactory: Callable[[], Any] | None = None,
        endpointResolver: Callable[[], dict[str, str | None]] | None = None,
        deviceEnumerator: Callable[[Any], dict[str, Any]] | None = None,
        ffmpegBin: str = "ffmpeg",
        durasiChunkDetik: float = 45.0,
        overlapDetik: float = 2.0,
        ambangHening: float = 0.0025,
    ) -> None:
        self._pyaudioFactory = pyaudioFactory
        self._endpointResolver = endpointResolver or ambilNamaEndpointWindows
        self._deviceEnumerator = deviceEnumerator or daftarPerangkatAudio
        self._ffmpegBin = ffmpegBin
        self.durasiChunkDetik = durasiChunkDetik
        self.overlapDetik = overlapDetik
        self.ambangHening = ambangHening

        self._lock = threading.RLock()
        self._sedangBerjalan = False
        self._thread: threading.Thread | None = None
        self._pyaudio: Any = None
        self._loopbackStreams: list[_StreamAktif] = []
        self._micStream: _StreamAktif | None = None

        self._sessionId = ""
        self._folderAudio = Path(".")
        self._preferensiOutput = "auto"
        self._preferensiMic = "auto"
        self._modeMic = "auto_gmeet"
        self._micMutedGmeet = True
        self._onChunkReady: Callable[[dict[str, Any]], None] | None = None
        self._onStatusAudio: Callable[[dict[str, Any]], None] | None = None

        self._mulaiSesiTime = 0.0
        self._sudahAdaSuaraLoopback = False
        self._endpointTerakhir: dict[str, str | None] = {}

        # simpan overlap 2 detik terakhir secara terpisah untuk loopback dan mic
        self._overlapLoopback = np.zeros(0, dtype=np.float32)
        self._overlapMic = np.zeros(0, dtype=np.float32)
        self._akumulasiLoopback: list[np.ndarray] = []
        self._akumulasiMic: list[np.ndarray] = []
        self._mulaiChunkLoopbackMs = 0
        self._mulaiChunkMicMs = 0
        self._urutanLoopback = 0
        self._urutanMic = 0
        self._perluFlushMic = False
        self._punyaMulaiChunkMic = False
        self._punyaMulaiChunkLoopback = False
        self._terakhirFrameLoopbackMs = -1
        self._kunciStatusAudioTerakhir: tuple[Any, ...] | None = None

    def micSedangAktif(self) -> bool:
        with self._lock:
            if self._modeMic == "on":
                return True
            if self._modeMic == "off":
                return False
            return not self._micMutedGmeet

    def aturModeMic(self, modeMic: str) -> None:
        with self._lock:
            if modeMic in ("auto_gmeet", "on", "off"):
                aktifSebelum = self.micSedangAktif()
                self._modeMic = modeMic
                aktifSesudah = self.micSedangAktif()
                if aktifSebelum and not aktifSesudah:
                    self._perluFlushMic = True

    def aturStatusMicGmeet(self, micMuted: bool) -> None:
        with self._lock:
            aktifSebelum = self.micSedangAktif()
            baruMuted = bool(micMuted)
            berubah = baruMuted != self._micMutedGmeet
            self._micMutedGmeet = baruMuted
            aktifSesudah = self.micSedangAktif()
            if aktifSebelum and not aktifSesudah:
                self._perluFlushMic = True
        if berubah:
            logger.info("Status mic GMeet berubah: %s", "muted" if baruMuted else "aktif")

    def _buatPyAudio(self) -> Any:
        if self._pyaudioFactory is not None:
            return self._pyaudioFactory()
        import pyaudiowpatch as pyaudio

        return pyaudio.PyAudio()

    def _bukaStreamCallback(
        self, perangkat: InfoPerangkatAudio, sumber: str
    ) -> _StreamAktif | None:
        if self._pyaudio is None:
            return None
        holder: dict[str, _StreamAktif | None] = {"obj": None}

        def callback(inData, frameCount, timeInfo, statusFlags):
            obj = holder["obj"]
            if obj is not None and inData:
                if sumber == "mic" and not self.micSedangAktif():
                    with obj.lock:
                        obj.levelTerkini = 0.0
                else:
                    obj.tambahFrame(inData)
            return (None, 0)

        try:
            stream = self._pyaudio.open(
                format=8,  # paInt16 = 8
                channels=perangkat.channels,
                rate=perangkat.sampleRate,
                input=True,
                input_device_index=perangkat.index,
                frames_per_buffer=1024,
                stream_callback=callback,
            )
            aktif = _StreamAktif(perangkat, stream, sumber)
            holder["obj"] = aktif
            if hasattr(stream, "start_stream"):
                stream.start_stream()
            return aktif
        except Exception as exc:
            logger.warning("Gagal membuka stream %s (%s): %s", sumber, perangkat.nama, exc)
            return None

    def _pasangPerangkatAudio(self, reinitPyAudio: bool = False) -> None:
        for item in self._loopbackStreams:
            item.tutup()
        self._loopbackStreams = []
        if self._micStream is not None:
            self._micStream.tutup()
            self._micStream = None

        # buat ulang instance PyAudio saat re-bind agar TWS/headset baru terbaca
        if reinitPyAudio and self._pyaudio is not None:
            try:
                self._pyaudio.terminate()
            except Exception:
                pass
            self._pyaudio = self._buatPyAudio()

        infoDev = self._deviceEnumerator(self._pyaudio)
        endpoints = infoDev.get("endpoints") or self._endpointResolver()
        self._endpointTerakhir = dict(endpoints)

        targetLoopback = pilihTargetLoopback(
            infoDev.get("loopback", []), endpoints, self._preferensiOutput
        )
        for dev in targetLoopback:
            st = self._bukaStreamCallback(dev, "loopback")
            if st is not None:
                self._loopbackStreams.append(st)

        targetMic = pilihTargetMic(
            infoDev.get("mic", []), endpoints, self._preferensiMic
        )
        if targetMic is not None:
            self._micStream = self._bukaStreamCallback(targetMic, "mic")
            if self._micStream is None:
                logger.warning("Perangkat mic %s terdeteksi tetapi gagal dibuka.", targetMic.nama)

        logger.info(
            "Perangkat audio aktif -> loopback=%s, mic=%s",
            [st.perangkat.nama for st in self._loopbackStreams],
            self._micStream.perangkat.nama if self._micStream is not None else None,
        )

    def _periksaPerubahanPerangkat(self) -> None:
        endpointsBaru = self._endpointResolver()
        perluRebind = False

        if self._preferensiOutput == "auto" and (
            endpointsBaru.get("consoleOutput") != self._endpointTerakhir.get("consoleOutput")
            or endpointsBaru.get("communicationsOutput")
            != self._endpointTerakhir.get("communicationsOutput")
        ):
            perluRebind = True

        if self._preferensiMic == "auto" and (
            endpointsBaru.get("communicationsInput")
            != self._endpointTerakhir.get("communicationsInput")
            or endpointsBaru.get("consoleInput")
            != self._endpointTerakhir.get("consoleInput")
        ):
            perluRebind = True

        for st in self._loopbackStreams:
            try:
                if hasattr(st.stream, "is_active") and not st.stream.is_active():
                    perluRebind = True
                    break
            except Exception:
                perluRebind = True
                break

        if self._micStream is not None and not perluRebind:
            try:
                if (
                    hasattr(self._micStream.stream, "is_active")
                    and not self._micStream.stream.is_active()
                ):
                    perluRebind = True
            except Exception:
                perluRebind = True

        if not self._loopbackStreams:
            perluRebind = True

        if perluRebind:
            self._tarikBufferKeAkumulasi()
            self._pasangPerangkatAudio(reinitPyAudio=True)

    def _tarikBufferKeAkumulasi(self, sekarangMs: int | None = None) -> None:
        if sekarangMs is None:
            sekarangMs = (
                int((time.monotonic() - self._mulaiSesiTime) * 1000)
                if self._mulaiSesiTime > 0
                else 0
            )
        if self._loopbackStreams:
            daftarBuf = [st.ambilSemua() for st in self._loopbackStreams]
            gabung = gabungSinyalLoopback(daftarBuf, self.ambangHening)
            if gabung.size > 0:
                if not self._akumulasiLoopback and not self._punyaMulaiChunkLoopback:
                    durasiBufMs = int(round((gabung.size / SAMPLE_RATE_TARGET) * 1000))
                    self._mulaiChunkLoopbackMs = max(0, sekarangMs - durasiBufMs)
                    self._punyaMulaiChunkLoopback = True
                self._terakhirFrameLoopbackMs = sekarangMs
                self._akumulasiLoopback.append(gabung)

        if self._micStream is not None:
            bufMic = self._micStream.ambilSemua()
            if bufMic.size > 0:
                if not self._akumulasiMic and not self._punyaMulaiChunkMic:
                    durasiBufMs = int(round((bufMic.size / SAMPLE_RATE_TARGET) * 1000))
                    self._mulaiChunkMicMs = max(0, sekarangMs - durasiBufMs)
                    self._punyaMulaiChunkMic = True
                self._akumulasiMic.append(bufMic)

    def _flushSumber(
        self,
        sumber: str,
        sekarangMs: int,
        paksaAkhir: bool = False,
        minDurasiDetik: float | None = None,
        resetOverlap: bool = False,
    ) -> None:
        if sumber == "loopback":
            daftar = self._akumulasiLoopback
            overlapSebelumnya = self._overlapLoopback
            mulaiMs = self._mulaiChunkLoopbackMs
        else:
            daftar = self._akumulasiMic
            overlapSebelumnya = self._overlapMic
            mulaiMs = self._mulaiChunkMicMs

        if not daftar:
            if sumber == "loopback":
                self._overlapLoopback = np.zeros(0, dtype=np.float32)
                self._mulaiChunkLoopbackMs = sekarangMs
                self._punyaMulaiChunkLoopback = False
            else:
                self._overlapMic = np.zeros(0, dtype=np.float32)
                self._mulaiChunkMicMs = sekarangMs
                self._punyaMulaiChunkMic = False
            return

        baru = np.concatenate(daftar)
        daftar.clear()

        if minDurasiDetik is not None and baru.size < int(minDurasiDetik * SAMPLE_RATE_TARGET):
            if sumber == "mic":
                self._overlapMic = np.zeros(0, dtype=np.float32)
                self._mulaiChunkMicMs = sekarangMs
                self._punyaMulaiChunkMic = False
            return

        minimalAkhirSampel = int(1.5 * SAMPLE_RATE_TARGET)
        if paksaAkhir and baru.size < minimalAkhirSampel:
            if sumber == "loopback":
                self._punyaMulaiChunkLoopback = False
            else:
                self._punyaMulaiChunkMic = False
            return

        pcmGabung = (
            np.concatenate([overlapSebelumnya, baru])
            if overlapSebelumnya.size > 0
            else baru
        )
        overlapSampel = int(round(self.overlapDetik * SAMPLE_RATE_TARGET))
        overlapBerikutnya = (
            baru[-overlapSampel:].copy()
            if overlapSampel > 0 and baru.size >= overlapSampel
            else baru.copy()
        )

        statusChunk = "pending"
        pathStr = ""
        if not adaAktivitasSuara(pcmGabung, self.ambangHening):
            statusChunk = "skipped_silence"
            if sumber == "loopback":
                self._overlapLoopback = np.zeros(0, dtype=np.float32)
                self._punyaMulaiChunkLoopback = False
            else:
                self._overlapMic = np.zeros(0, dtype=np.float32)
                self._punyaMulaiChunkMic = False

        if sumber == "loopback":
            self._urutanLoopback += 1
            urutan = self._urutanLoopback
            loopbackMasihAktif = (not resetOverlap) and (
                self._terakhirFrameLoopbackMs < 0
                or (sekarangMs - self._terakhirFrameLoopbackMs) <= 2500
            )
            if statusChunk != "skipped_silence" and loopbackMasihAktif:
                self._overlapLoopback = overlapBerikutnya
                self._mulaiChunkLoopbackMs = max(
                    0, sekarangMs - int(self.overlapDetik * 1000)
                )
                self._punyaMulaiChunkLoopback = True
            else:
                # reset penanda saat WASAPI loopback berhenti lama seperti video di-pause
                self._overlapLoopback = np.zeros(0, dtype=np.float32)
                self._mulaiChunkLoopbackMs = sekarangMs
                self._punyaMulaiChunkLoopback = False
        else:
            self._urutanMic += 1
            urutan = self._urutanMic
            if minDurasiDetik is not None:
                # reset penanda mic setelah flush transisi unmute -> mute
                self._overlapMic = np.zeros(0, dtype=np.float32)
                self._mulaiChunkMicMs = sekarangMs
                self._punyaMulaiChunkMic = False
            elif statusChunk != "skipped_silence":
                self._overlapMic = overlapBerikutnya
                self._mulaiChunkMicMs = max(0, sekarangMs - int(self.overlapDetik * 1000))
                self._punyaMulaiChunkMic = self.micSedangAktif()
            else:
                self._mulaiChunkMicMs = sekarangMs
                self._punyaMulaiChunkMic = False

        if statusChunk != "skipped_silence":
            if sumber == "loopback":
                self._sudahAdaSuaraLoopback = True
            namaFile = f"{sumber}_{urutan:04d}.mp3"
            pathMp3 = self._folderAudio / namaFile
            encodePcmKeMp3(pcmGabung, pathMp3, self._ffmpegBin)
            pathStr = str(pathMp3)

        if self._onChunkReady is not None:
            self._onChunkReady(
                {
                    "sessionId": self._sessionId,
                    "nomorUrut": urutan,
                    "sumberAudio": sumber,
                    "pathFile": pathStr,
                    "mulaiMs": mulaiMs,
                    "selesaiMs": sekarangMs,
                    "overlapMs": int(self.overlapDetik * 1000)
                    if overlapSebelumnya.size > 0
                    else 0,
                    "status": statusChunk,
                }
            )

    def _kirimStatusAudio(self, sekarangMs: int, paksa: bool = False) -> None:
        if self._onStatusAudio is None:
            return
        levelLoopback = round(
            max((st.ambilLevelTerkini() for st in self._loopbackStreams), default=0.0), 3
        )
        levelMic = round(
            self._micStream.ambilLevelTerkini()
            if (self._micStream and self.micSedangAktif())
            else 0.0,
            3,
        )
        perangkatAktif = [st.perangkat.nama for st in self._loopbackStreams]
        micAktif = self.micSedangAktif()
        peringatanHening = (
            sekarangMs >= 90_000 and not self._sudahAdaSuaraLoopback
        )
        kunci = (
            levelLoopback,
            levelMic,
            tuple(perangkatAktif),
            micAktif,
            peringatanHening,
        )
        if not paksa and kunci == self._kunciStatusAudioTerakhir:
            return
        self._kunciStatusAudioTerakhir = kunci
        self._onStatusAudio(
            {
                "levelLoopback": levelLoopback,
                "levelMic": levelMic,
                "perangkatAktif": perangkatAktif,
                "micAktif": micAktif,
                "peringatanHening": peringatanHening,
            }
        )

    def mulai(
        self,
        sessionId: str,
        folderAudio: Path,
        preferensiOutput: str = "auto",
        preferensiMic: str = "auto",
        modeMic: str = "auto_gmeet",
        onChunkReady: Callable[[dict[str, Any]], None] | None = None,
        onStatusAudio: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        with self._lock:
            if self._sedangBerjalan:
                return
            self._sessionId = sessionId
            self._folderAudio = Path(folderAudio)
            self._folderAudio.mkdir(parents=True, exist_ok=True)
            self._preferensiOutput = preferensiOutput
            self._preferensiMic = preferensiMic
            self._modeMic = modeMic
            self._micMutedGmeet = True
            self._onChunkReady = onChunkReady
            self._onStatusAudio = onStatusAudio

            self._mulaiSesiTime = time.monotonic()
            self._sudahAdaSuaraLoopback = False
            self._overlapLoopback = np.zeros(0, dtype=np.float32)
            self._overlapMic = np.zeros(0, dtype=np.float32)
            self._akumulasiLoopback = []
            self._akumulasiMic = []
            self._mulaiChunkLoopbackMs = 0
            self._mulaiChunkMicMs = 0
            self._urutanLoopback = 0
            self._urutanMic = 0
            self._perluFlushMic = False
            self._punyaMulaiChunkMic = False
            self._punyaMulaiChunkLoopback = False
            self._terakhirFrameLoopbackMs = -1
            self._kunciStatusAudioTerakhir = None

            self._pyaudio = self._buatPyAudio()
            self._pasangPerangkatAudio()
            self._sedangBerjalan = True
            self._thread = threading.Thread(
                target=self._loopRekam, name="AudioRecorderLoop", daemon=True
            )
            self._thread.start()

    def _loopRekam(self) -> None:
        terakhirTarik = time.monotonic()
        terakhirChunk = time.monotonic()
        terakhirWatchdog = time.monotonic()
        terakhirStatusPaksa = 0.0

        while self._sedangBerjalan:
            time.sleep(0.07)
            sekarang = time.monotonic()
            sekarangMs = int((sekarang - self._mulaiSesiTime) * 1000)

            # pertahankan ritme tarik buffer 0.25 detik agar alur rekaman dan timestamp tidak berubah
            if sekarang - terakhirTarik >= 0.25:
                terakhirTarik = sekarang
                try:
                    self._tarikBufferKeAkumulasi(sekarangMs)
                except Exception:
                    traceback.print_exc()

            with self._lock:
                perluFlushMic = self._perluFlushMic
                self._perluFlushMic = False
            if perluFlushMic:
                # tarik sisa ring sebelum flush agar akhir ucapan mic tidak terpotong atau tertinggal
                terakhirTarik = sekarang
                try:
                    self._tarikBufferKeAkumulasi(sekarangMs)
                except Exception:
                    traceback.print_exc()
                try:
                    self._flushSumber("mic", sekarangMs, paksaAkhir=False, minDurasiDetik=0.8)
                except Exception:
                    traceback.print_exc()

            # flush akumulasi loopback bila WASAPI berhenti mengirim frame >= 10 detik akibat audio di-pause
            if (
                self._akumulasiLoopback
                and self._terakhirFrameLoopbackMs >= 0
                and (sekarangMs - self._terakhirFrameLoopbackMs) >= 10_000
            ):
                try:
                    self._flushSumber(
                        "loopback",
                        self._terakhirFrameLoopbackMs,
                        paksaAkhir=False,
                        resetOverlap=True,
                    )
                except Exception:
                    traceback.print_exc()

            if sekarang - terakhirWatchdog >= 2.0:
                terakhirWatchdog = sekarang
                try:
                    self._periksaPerubahanPerangkat()
                except Exception:
                    traceback.print_exc()

            paksaStatus = sekarang - terakhirStatusPaksa >= 1.0
            try:
                self._kirimStatusAudio(sekarangMs, paksa=paksaStatus)
                if paksaStatus:
                    terakhirStatusPaksa = sekarang
            except Exception:
                pass

            if sekarang - terakhirChunk >= self.durasiChunkDetik:
                terakhirChunk = sekarang
                terakhirTarik = sekarang
                try:
                    self._tarikBufferKeAkumulasi(sekarangMs)
                except Exception:
                    traceback.print_exc()
                try:
                    self._flushSumber("loopback", sekarangMs, paksaAkhir=False)
                except Exception:
                    traceback.print_exc()
                try:
                    self._flushSumber("mic", sekarangMs, paksaAkhir=False)
                except Exception:
                    traceback.print_exc()

    def hentikan(self) -> None:
        with self._lock:
            if not self._sedangBerjalan:
                return
            self._sedangBerjalan = False
            threadAktif = self._thread
            self._thread = None

        if threadAktif is not None:
            threadAktif.join(timeout=10.0)

        sekarangMs = int((time.monotonic() - self._mulaiSesiTime) * 1000)
        try:
            try:
                self._tarikBufferKeAkumulasi(sekarangMs)
            except Exception:
                traceback.print_exc()
            try:
                self._flushSumber("loopback", sekarangMs, paksaAkhir=True)
            except Exception:
                traceback.print_exc()
            try:
                self._flushSumber("mic", sekarangMs, paksaAkhir=True)
            except Exception:
                traceback.print_exc()
        finally:
            for st in self._loopbackStreams:
                st.tutup()
            self._loopbackStreams = []
            if self._micStream is not None:
                self._micStream.tutup()
                self._micStream = None
            if self._pyaudio is not None:
                try:
                    self._pyaudio.terminate()
                except Exception:
                    pass
                self._pyaudio = None


def tesAudioSingkat(
    preferensiOutput: str = "auto", durasiDetik: float = 3.0
) -> dict[str, Any]:
    import pyaudiowpatch as pyaudio

    p = pyaudio.PyAudio()
    streams: list[_StreamAktif] = []
    try:
        infoDev = daftarPerangkatAudio(p)
        daftarLoopback = infoDev.get("loopback", [])
        preferensiBersih = str(preferensiOutput or "auto").strip()

        if preferensiBersih and preferensiBersih != "auto":
            cocok = _cocokkanPerangkat(preferensiBersih, daftarLoopback)
            if cocok is None:
                for item in daftarLoopback:
                    if str(item.index) == preferensiBersih:
                        cocok = item
                        break
            if cocok is None:
                return {
                    "ok": False,
                    "perangkatTerputus": True,
                    "adaSuara": False,
                    "peakLevel": 0.0,
                    "rmsLevel": 0.0,
                    "perangkatDigunakan": [],
                    "pesan": f"Perangkat '{preferensiBersih}' sedang tidak tersambung. Klik Muat Ulang Perangkat atau pilih Otomatis.",
                }
            targets = [cocok]
        else:
            targets = pilihTargetLoopback(
                daftarLoopback, infoDev.get("endpoints", {}), "auto"
            )

        if not targets:
            return {
                "ok": False,
                "perangkatTerputus": True,
                "adaSuara": False,
                "peakLevel": 0.0,
                "rmsLevel": 0.0,
                "perangkatDigunakan": [],
                "pesan": "Tidak ada perangkat audio output WASAPI yang ditemukan.",
            }

        for dev in targets:
            holder: dict[str, _StreamAktif | None] = {"obj": None}

            def cb(inData, frameCount, timeInfo, statusFlags, _holder=holder):
                if _holder["obj"] is not None and inData:
                    _holder["obj"].tambahFrame(inData)
                return (None, 0)

            try:
                st = p.open(
                    format=8,
                    channels=dev.channels,
                    rate=dev.sampleRate,
                    input=True,
                    input_device_index=dev.index,
                    frames_per_buffer=1024,
                    stream_callback=cb,
                )
                obj = _StreamAktif(dev, st, "loopback")
                holder["obj"] = obj
                if hasattr(st, "start_stream"):
                    st.start_stream()
                streams.append(obj)
            except Exception:
                continue

        if not streams:
            return {
                "ok": False,
                "perangkatTerputus": True,
                "adaSuara": False,
                "peakLevel": 0.0,
                "rmsLevel": 0.0,
                "perangkatDigunakan": [],
                "pesan": "Gagal membuka perangkat audio karena perangkat tidak aktif atau baru saja terputus. Klik Muat Ulang Perangkat lalu coba lagi.",
            }

        def _streamMasihAktif(st: _StreamAktif) -> bool:
            try:
                return not hasattr(st.stream, "is_active") or bool(st.stream.is_active())
            except Exception:
                return False

        batas = time.monotonic() + max(0.5, durasiDetik)
        terputusDiTengah = False
        while time.monotonic() < batas:
            time.sleep(min(0.2, max(0.05, batas - time.monotonic())))
            if all(not _streamMasihAktif(s) for s in streams):
                terputusDiTengah = True
                break

        namaDipakai = [s.perangkat.nama for s in streams]
        if terputusDiTengah:
            return {
                "ok": False,
                "perangkatTerputus": True,
                "adaSuara": False,
                "peakLevel": 0.0,
                "rmsLevel": 0.0,
                "perangkatDigunakan": namaDipakai,
                "pesan": "Perangkat audio terputus di tengah pengujian. Pastikan perangkat tersambung lalu klik Muat Ulang Perangkat.",
            }

        daftarBuf = [s.ambilSemua() for s in streams]
        gabung = gabungSinyalLoopback(daftarBuf)
        rms = hitungRms(gabung)
        peak = float(np.max(np.abs(gabung))) if gabung.size > 0 else 0.0
        adaSuara = rms >= 0.0025
        return {
            "ok": True,
            "perangkatTerputus": False,
            "adaSuara": adaSuara,
            "peakLevel": round(peak, 4),
            "rmsLevel": round(rms, 4),
            "perangkatDigunakan": namaDipakai,
            "pesan": (
                "Suara audio terdeteksi normal."
                if adaSuara
                else "Perangkat siap, namun belum ada suara yang diputar selama 3 detik tes."
            ),
        }
    finally:
        for s in streams:
            s.tutup()
        try:
            p.terminate()
        except Exception:
            pass


def tesAudioSingkatAman(
    preferensiOutput: str = "auto",
    durasiDetik: float = 3.0,
    timeoutDetik: float = 12.0,
) -> dict[str, Any]:
    gagalDefault: dict[str, Any] = {
        "ok": False,
        "perangkatTerputus": True,
        "adaSuara": False,
        "peakLevel": 0.0,
        "rmsLevel": 0.0,
        "perangkatDigunakan": [],
        "pesan": "Perangkat audio terputus atau mengalami gangguan saat pengujian. Layanan tetap aman, silakan klik Muat Ulang Perangkat.",
    }
    kwargs: dict[str, Any] = {
        "cwd": str(_ROOT_PROJECT),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": max(timeoutDetik, durasiDetik + 8.0),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        # jalankan pengujian PortAudio di subprocess terpisah agar crash driver C tidak mematikan layanan
        proc = subprocess.run(
            [
                ambilPythonSubprocess(),
                "-m",
                "backend.audio_recorder",
                "--tes-audio",
                f"--preferensi={str(preferensiOutput or 'auto')}",
                f"--durasi={durasiDetik}",
            ],
            **kwargs,
        )
        if proc.returncode != 0:
            return dict(gagalDefault)
        hasil = _ekstrakJsonStdout(proc.stdout)
        return hasil
    except subprocess.TimeoutExpired:
        resp = dict(gagalDefault)
        resp["pesan"] = (
            "Pengujian audio melebihi batas waktu karena perangkat tidak merespons. "
            "Layanan tetap aman, silakan klik Muat Ulang Perangkat."
        )
        return resp
    except Exception:
        return dict(gagalDefault)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Utilitas pengujian audio WASAPI")
    parser.add_argument("--tes-audio", action="store_true")
    parser.add_argument("--preferensi", default="auto")
    parser.add_argument("--durasi", type=float, default=3.0)
    args = parser.parse_args()
    if args.tes_audio:
        hasil = tesAudioSingkat(args.preferensi, args.durasi)
        print(json.dumps(hasil, ensure_ascii=False))
    sys.exit(0)
