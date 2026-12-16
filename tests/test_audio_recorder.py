from pathlib import Path
import subprocess
import time
import numpy as np

from backend.audio_endpoints import InfoPerangkatAudio
from backend.audio_recorder import (
    PerekamAudio,
    SAMPLE_RATE_TARGET,
    adaAktivitasSuara,
    encodePcmKeMp3,
    gabungSinyalLoopback,
    hitungRms,
    resampleKe16kMono,
    rmsKeLevelMeter,
    tesAudioSingkat,
    tesAudioSingkatAman,
)


def _buatNadaSine(frekuensi: float = 440.0, durasiDetik: float = 2.0, rate: int = 48000, channels: int = 2) -> bytes:
    t = np.linspace(0.0, durasiDetik, int(rate * durasiDetik), endpoint=False)
    sinyal = (0.35 * np.sin(2.0 * np.pi * frekuensi * t) * 32767.0).astype(np.int16)
    if channels > 1:
        sinyal = np.repeat(sinyal[:, None], channels, axis=1).reshape(-1)
    return sinyal.tobytes()


def test_hitung_rms_resample_dan_gabung_tws():
    hening = np.zeros(1600, dtype=np.float32)
    assert hitungRms(hening) == 0.0

    pcmBytes = _buatNadaSine(440.0, 1.0, 48000, 2)
    resampled = resampleKe16kMono(pcmBytes, 48000, 2)
    assert 15900 <= resampled.size <= 16100
    assert hitungRms(resampled) > 0.1

    # kasus TWS: speaker eConsole hening, TWS eCommunications bersuara
    gabung = gabungSinyalLoopback([np.zeros(16000, dtype=np.float32), resampled], ambangHening=0.0025)
    assert hitungRms(gabung) > 0.1


def test_encode_pcm_ke_mp3_nyata(tmp_path: Path):
    pcm = resampleKe16kMono(_buatNadaSine(520.0, 2.0, 16000, 1), 16000, 1)
    targetMp3 = tmp_path / "uji.mp3"
    hasil = encodePcmKeMp3(pcm, targetMp3)
    assert hasil.exists()
    assert hasil.stat().st_size > 1000


class _MockStream:
    def __init__(self, index: int, callback, aktif: bool = True):
        self.index = index
        self.callback = callback
        self._aktif = aktif
        self.ditutup = False

    def start_stream(self):
        pass

    def stop_stream(self):
        self._aktif = False

    def close(self):
        self.ditutup = True

    def is_active(self):
        return self._aktif


class _MockPyAudio:
    def __init__(self):
        self.streamsByIndex: dict[int, list[_MockStream]] = {}
        self.terminated = False

    def open(self, format, channels, rate, input, input_device_index, frames_per_buffer, stream_callback):
        st = _MockStream(input_device_index, stream_callback)
        self.streamsByIndex.setdefault(input_device_index, []).append(st)
        return st

    def terminate(self):
        self.terminated = True


def test_perekam_chunk_overlap_mic_gating_dan_rebind(tmp_path: Path):
    mockPa = _MockPyAudio()
    stateEndpoint = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": "Mic Laptop",
        "consoleInput": "Mic Laptop",
    }

    def mockEnumerator(_pa):
        return {
            "endpoints": dict(stateEndpoint),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True),
                InfoPerangkatAudio(index=2, nama="TWS Hands-Free [Loopback]", channels=1, sampleRate=16000, adalahLoopback=True),
            ],
            "mic": [
                InfoPerangkatAudio(index=10, nama="Mic Laptop", channels=1, sampleRate=16000, adalahLoopback=False),
            ],
        }

    chunksMasuk: list[dict] = []
    statusMasuk: list[dict] = []

    perekam = PerekamAudio(
        pyaudioFactory=lambda: mockPa,
        endpointResolver=lambda: dict(stateEndpoint),
        deviceEnumerator=mockEnumerator,
        durasiChunkDetik=1.2,
        overlapDetik=0.3,
        ambangHening=0.0025,
    )

    perekam.mulai(
        sessionId="sesi-audio",
        folderAudio=tmp_path / "audio",
        preferensiOutput="auto",
        preferensiMic="auto",
        modeMic="auto_gmeet",
        onChunkReady=chunksMasuk.append,
        onStatusAudio=statusMasuk.append,
    )

    try:
        # mic masih muted di GMeet -> frame mic harus dibuang (0% echo)
        nadaLoop = _buatNadaSine(440.0, 0.7, 48000, 2)
        nadaMic = _buatNadaSine(880.0, 0.7, 16000, 1)
        mockPa.streamsByIndex[1][0].callback(nadaLoop, 0, None, 0)
        mockPa.streamsByIndex[10][0].callback(nadaMic, 0, None, 0)
        time.sleep(1.5)

        assert any(c["sumberAudio"] == "loopback" and c["status"] == "pending" for c in chunksMasuk)
        assert not any(c["sumberAudio"] == "mic" for c in chunksMasuk)

        # sekarang unmute di GMeet dan ganti output ke TWS Hands-Free di tengah meeting
        perekam.aturStatusMicGmeet(False)
        stateEndpoint["communicationsOutput"] = "TWS Hands-Free"
        time.sleep(2.2)

        assert 2 in mockPa.streamsByIndex
        mockPa.streamsByIndex[2][-1].callback(_buatNadaSine(500.0, 0.8, 16000, 1), 0, None, 0)
        mockPa.streamsByIndex[10][-1].callback(_buatNadaSine(900.0, 0.8, 16000, 1), 0, None, 0)
        time.sleep(1.5)
    finally:
        perekam.hentikan()

    assert any(c["sumberAudio"] == "mic" and c["status"] == "pending" for c in chunksMasuk)
    loopChunks = [c for c in chunksMasuk if c["sumberAudio"] == "loopback" and c["status"] == "pending"]
    assert len(loopChunks) >= 2
    assert all(Path(c["pathFile"]).exists() for c in loopChunks)


def test_overlap_kosong_direset_meter_turun_dan_reinit_pyaudio(tmp_path: Path, monkeypatch):
    paList: list[_MockPyAudio] = []

    def buatPa():
        pa = _MockPyAudio()
        paList.append(pa)
        return pa

    stateEndpoint = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": "Mic Laptop",
        "consoleInput": "Mic Laptop",
    }

    def mockEnumerator(_pa):
        return {
            "endpoints": dict(stateEndpoint),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True),
                InfoPerangkatAudio(index=2, nama="TWS Baru [Loopback]", channels=1, sampleRate=16000, adalahLoopback=True),
            ],
            "mic": [],
        }

    perekam = PerekamAudio(
        pyaudioFactory=buatPa,
        endpointResolver=lambda: dict(stateEndpoint),
        deviceEnumerator=mockEnumerator,
        durasiChunkDetik=1.0,
        overlapDetik=0.3,
    )
    # pastikan overlap lama dibersihkan saat interval kosong atau hening
    perekam._overlapMic = np.ones(1600, dtype=np.float32) * 0.5
    perekam._akumulasiMic = []
    perekam._flushSumber("mic", 50000)
    assert perekam._overlapMic.size == 0

    perekam._folderAudio = tmp_path / "audio_flush"
    perekam._overlapLoopback = np.ones(1600, dtype=np.float32) * 0.0001
    perekam._akumulasiLoopback = [np.zeros(4000, dtype=np.float32)]
    perekam._flushSumber("loopback", 60000)
    assert perekam._overlapLoopback.size == 0

    # pastikan meter audio kembali ke 0 bila tidak ada frame baru > 1.2 detik
    perekam.mulai("sesi-meter", tmp_path / "audio2", modeMic="off")
    try:
        stAktif = perekam._loopbackStreams[0]
        stAktif.tambahFrame(_buatNadaSine(440.0, 0.2, 48000, 2))
        assert stAktif.ambilLevelTerkini() > 0.0
        stAktif.terakhirFrameTime = time.monotonic() - 2.0
        assert stAktif.ambilLevelTerkini() == 0.0

        # saat perangkat berubah, PyAudio lama diterminate dan dibuat baru
        stateEndpoint["communicationsOutput"] = "TWS Baru"
        perekam._periksaPerubahanPerangkat()
        assert len(paList) >= 2
        assert paList[0].terminated is True
    finally:
        perekam.hentikan()

    # pastikan error encode di _loopRekam tidak menghentikan thread
    monkeypatch.setattr("backend.audio_recorder.encodePcmKeMp3", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("ffmpeg gagal")))
    perekam2 = PerekamAudio(
        pyaudioFactory=buatPa,
        endpointResolver=lambda: dict(stateEndpoint),
        deviceEnumerator=mockEnumerator,
        durasiChunkDetik=0.3,
        overlapDetik=0.1,
    )
    perekam2.mulai("sesi-err", tmp_path / "audio3", modeMic="off")
    try:
        paList[-1].streamsByIndex[1][0].callback(_buatNadaSine(440.0, 0.4, 48000, 2), 0, None, 0)
        time.sleep(0.7)
        assert perekam2._thread is not None and perekam2._thread.is_alive()
    finally:
        perekam2.hentikan()


def test_hentikan_tetap_tutup_stream_walau_encode_akhir_gagal(tmp_path: Path, monkeypatch):
    paTerbaru: list[_MockPyAudio] = []

    def buatPa():
        pa = _MockPyAudio()
        paTerbaru.append(pa)
        return pa

    stateEndpoint = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": None,
        "consoleInput": None,
    }

    def mockEnumerator(_pa):
        return {
            "endpoints": dict(stateEndpoint),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True),
            ],
            "mic": [],
        }

    perekam = PerekamAudio(
        pyaudioFactory=buatPa,
        endpointResolver=lambda: dict(stateEndpoint),
        deviceEnumerator=mockEnumerator,
        durasiChunkDetik=60.0,
        overlapDetik=0.2,
    )
    perekam.mulai("sesi-stop-err", tmp_path / "audio_stop_err", modeMic="off")
    paTerbaru[0].streamsByIndex[1][0].callback(_buatNadaSine(440.0, 2.0, 48000, 2), 0, None, 0)
    monkeypatch.setattr(
        "backend.audio_recorder.encodePcmKeMp3",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("ffmpeg putus saat stop")),
    )

    perekam.hentikan()
    assert paTerbaru[0].terminated is True
    assert paTerbaru[0].streamsByIndex[1][0].ditutup is True
    assert perekam._pyaudio is None
    assert perekam._loopbackStreams == []


def test_tes_audio_perangkat_tidak_tersambung_gagal_buka_dan_putus_tengah(monkeypatch):
    import pyaudiowpatch as pyaudio

    daftarFake = {
        "endpoints": {
            "consoleOutput": "Speaker Laptop",
            "communicationsOutput": "Speaker Laptop",
            "communicationsInput": None,
            "consoleInput": None,
        },
        "loopback": [
            InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True),
        ],
        "mic": [],
    }
    monkeypatch.setattr("backend.audio_recorder.daftarPerangkatAudio", lambda _p=None: daftarFake)

    class _MockPaTes:
        def __init__(self, mode="ok"):
            self.mode = mode
            self.terminated = False

        def open(self, format, channels, rate, input, input_device_index, frames_per_buffer, stream_callback):
            if self.mode == "gagal_open":
                raise OSError("Device unavailable")
            aktif = self.mode != "putus_tengah"
            return _MockStream(input_device_index, stream_callback, aktif=aktif)

        def terminate(self):
            self.terminated = True

    monkeypatch.setattr(pyaudio, "PyAudio", lambda: _MockPaTes("ok"))
    hasilHilang = tesAudioSingkat("Bluetooth Speaker (Tidak Ada)", durasiDetik=0.5)
    assert hasilHilang["ok"] is False
    assert hasilHilang["perangkatTerputus"] is True

    monkeypatch.setattr(pyaudio, "PyAudio", lambda: _MockPaTes("gagal_open"))
    hasilGagalBuka = tesAudioSingkat("Speaker Laptop", durasiDetik=0.5)
    assert hasilGagalBuka["ok"] is False
    assert hasilGagalBuka["perangkatTerputus"] is True

    monkeypatch.setattr(pyaudio, "PyAudio", lambda: _MockPaTes("putus_tengah"))
    hasilPutusTengah = tesAudioSingkat("Speaker Laptop", durasiDetik=0.5)
    assert hasilPutusTengah["ok"] is False
    assert hasilPutusTengah["perangkatTerputus"] is True


def test_tes_audio_singkat_aman_subprocess_crash_timeout_dan_nyata(monkeypatch):
    def mockCrash(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], -1073741819, stdout="", stderr="Native PortAudio crash")

    monkeypatch.setattr("backend.audio_recorder.subprocess.run", mockCrash)
    hasilCrash = tesAudioSingkatAman("Bluetooth Speaker", durasiDetik=1.0)
    assert hasilCrash["ok"] is False
    assert hasilCrash["perangkatTerputus"] is True
    assert "layanan tetap aman" in hasilCrash["pesan"].lower()

    def mockTimeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=5.0)

    monkeypatch.setattr("backend.audio_recorder.subprocess.run", mockTimeout)
    hasilTimeout = tesAudioSingkatAman("Bluetooth Speaker", durasiDetik=1.0)
    assert hasilTimeout["ok"] is False
    assert hasilTimeout["perangkatTerputus"] is True
    assert "batas waktu" in hasilTimeout["pesan"].lower()

    monkeypatch.undo()
    hasilNyata = tesAudioSingkatAman("Bluetooth Tidak Tersambung Uji", durasiDetik=0.5)
    assert hasilNyata["ok"] is False
    assert hasilNyata["perangkatTerputus"] is True

    # BUG-3b: nama perangkat diawali tanda '-' tidak boleh membuat argparse gagal
    hasilMinus = tesAudioSingkatAman("-PerangkatMinusUji", durasiDetik=0.5)
    assert hasilMinus["ok"] is False
    assert hasilMinus["perangkatTerputus"] is True
    assert "-PerangkatMinusUji" in hasilMinus["pesan"]


def test_tes_audio_is_active_error_dan_rebind_mic_putus(tmp_path: Path, monkeypatch):
    import pyaudiowpatch as pyaudio

    # BUG-3a: is_active() yang melempar exception saat putus harus tetap mengembalikan status terputus
    class _MockStreamErrorIsActive(_MockStream):
        def is_active(self):
            raise OSError("Stream terputus")

    class _MockPaIsActiveErr:
        def open(self, format, channels, rate, input, input_device_index, frames_per_buffer, stream_callback):
            return _MockStreamErrorIsActive(input_device_index, stream_callback)

        def terminate(self):
            pass

    monkeypatch.setattr(
        "backend.audio_recorder.daftarPerangkatAudio",
        lambda _p=None: {
            "endpoints": {"consoleOutput": "Speaker Laptop", "communicationsOutput": "Speaker Laptop"},
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True)
            ],
            "mic": [],
        },
    )
    monkeypatch.setattr(pyaudio, "PyAudio", lambda: _MockPaIsActiveErr())
    hasilErr = tesAudioSingkat("Speaker Laptop", durasiDetik=0.5)
    assert hasilErr["ok"] is False
    assert hasilErr["perangkatTerputus"] is True
    assert "terputus di tengah" in hasilErr["pesan"].lower()

    # BUG-4: mic stream yang mati dengan preferensi manual harus memicu rebind walau loopback masih aktif
    monkeypatch.undo()
    paList: list[_MockPyAudio] = []

    def buatPa():
        pa = _MockPyAudio()
        paList.append(pa)
        return pa

    endpoints = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": "Mic Laptop",
        "consoleInput": "Mic Laptop",
    }

    perekam = PerekamAudio(
        pyaudioFactory=buatPa,
        endpointResolver=lambda: dict(endpoints),
        deviceEnumerator=lambda _pa: {
            "endpoints": dict(endpoints),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True)
            ],
            "mic": [
                InfoPerangkatAudio(index=10, nama="Mic Laptop", channels=1, sampleRate=16000, adalahLoopback=False)
            ],
        },
    )
    perekam.mulai(
        "sesi-mic-rebind",
        tmp_path / "audio_mic_rebind",
        preferensiOutput="Speaker Laptop",
        preferensiMic="Mic Laptop",
        modeMic="on",
    )
    try:
        assert perekam._micStream is not None
        perekam._micStream.stream._aktif = False
        perekam._periksaPerubahanPerangkat()
        assert len(paList) >= 2
        assert paList[0].terminated is True
    finally:
        perekam.hentikan()


def test_vad_ringan_dan_auto_flush_mic_saat_mute(tmp_path: Path):
    # noise kipas datar di atas 0.0025 harus dianggap hening oleh VAD frame
    rng = np.random.default_rng(42)
    noiseDatar = (rng.normal(0.0, 0.0038, size=SAMPLE_RATE_TARGET * 10)).astype(np.float32)
    assert hitungRms(noiseDatar) >= 0.0025
    assert adaAktivitasSuara(noiseDatar, ambangHening=0.0025) is False

    # suara manusia lembut (0.0045) di lantai noise hening wajib lolos
    lantaiHening = np.zeros(SAMPLE_RATE_TARGET * 5, dtype=np.float32)
    tUcapan = np.linspace(0.0, 0.6, int(SAMPLE_RATE_TARGET * 0.6), endpoint=False)
    ucapanLembut = (0.0065 * np.sin(2.0 * np.pi * 220.0 * tUcapan)).astype(np.float32)
    gabungLembut = np.concatenate([lantaiHening, ucapanLembut, lantaiHening])
    assert adaAktivitasSuara(gabungLembut, ambangHening=0.0025) is True

    # suara pendek 0.35 detik berenergi jelas di chunk 10 detik juga wajib lolos
    ucapanSingkat = (0.08 * np.sin(2.0 * np.pi * 440.0 * tUcapan[: int(SAMPLE_RATE_TARGET * 0.35)])).astype(np.float32)
    gabungSingkat = np.concatenate([lantaiHening, ucapanSingkat, lantaiHening])
    assert adaAktivitasSuara(gabungSingkat, ambangHening=0.0025) is True

    # transisi mic aktif -> muted wajib memicu flush otomatis dengan timestamp akurat
    mockPa = _MockPyAudio()
    endpoints = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": "Mic Laptop",
        "consoleInput": "Mic Laptop",
    }
    chunksMasuk: list[dict] = []
    perekam = PerekamAudio(
        pyaudioFactory=lambda: mockPa,
        endpointResolver=lambda: dict(endpoints),
        deviceEnumerator=lambda _pa: {
            "endpoints": dict(endpoints),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True)
            ],
            "mic": [
                InfoPerangkatAudio(index=10, nama="Mic Laptop", channels=1, sampleRate=16000, adalahLoopback=False)
            ],
        },
        durasiChunkDetik=45.0,
        overlapDetik=0.5,
    )
    perekam.mulai(
        sessionId="sesi-flush-mic",
        folderAudio=tmp_path / "audio_flush_mic",
        modeMic="auto_gmeet",
        onChunkReady=chunksMasuk.append,
    )
    try:
        # aktifkan mic, kirim audio 1.1 detik setelah >1.4 detik sesi berjalan, tunggu tertarik ke akumulasi, lalu mute
        perekam.aturStatusMicGmeet(False)
        time.sleep(1.5)
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(440.0, 1.1, 16000, 1), 0, None, 0)
        time.sleep(0.45)
        perekam.aturStatusMicGmeet(True)
        time.sleep(0.55)

        micChunks = [c for c in chunksMasuk if c["sumberAudio"] == "mic"]
        assert len(micChunks) == 1
        assert micChunks[0]["status"] == "pending"
        assert micChunks[0]["mulaiMs"] >= 200

        # klik mic sangat singkat (<0.8 detik) saat mute tidak boleh membuat chunk sampah
        perekam.aturStatusMicGmeet(False)
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(440.0, 0.3, 16000, 1), 0, None, 0)
        time.sleep(0.35)
        perekam.aturStatusMicGmeet(True)
        time.sleep(0.45)
        micChunksSetelahPendek = [c for c in chunksMasuk if c["sumberAudio"] == "mic"]
        assert len(micChunksSetelahPendek) == 1

        # transisi mode manual "on" -> "off" wajib memicu auto-flush mic
        perekam.aturModeMic("on")
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(480.0, 1.1, 16000, 1), 0, None, 0)
        time.sleep(0.45)
        perekam.aturModeMic("off")
        time.sleep(0.55)
        micChunksSetelahOff = [c for c in chunksMasuk if c["sumberAudio"] == "mic"]
        assert len(micChunksSetelahOff) == 2
        assert micChunksSetelahOff[1]["status"] == "pending"
    finally:
        perekam.hentikan()


def test_timestamp_loopback_presisi_setelah_jeda_wasapi(tmp_path: Path):
    mockPa = _MockPyAudio()
    endpoints = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": None,
        "consoleInput": None,
    }
    chunksMasuk: list[dict] = []
    perekam = PerekamAudio(
        pyaudioFactory=lambda: mockPa,
        endpointResolver=lambda: dict(endpoints),
        deviceEnumerator=lambda _pa: {
            "endpoints": dict(endpoints),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True)
            ],
            "mic": [],
        },
        durasiChunkDetik=45.0,
        overlapDetik=0.5,
    )
    perekam.mulai(
        sessionId="sesi-loopback-ts",
        folderAudio=tmp_path / "audio_loopback_ts",
        modeMic="off",
        onChunkReady=chunksMasuk.append,
    )
    try:
        # 2 detik awal hening total (WASAPI tidak kirim frame); audio baru mulai di detik ke-2
        time.sleep(2.1)
        mockPa.streamsByIndex[1][0].callback(_buatNadaSine(440.0, 1.6, 48000, 2), 0, None, 0)
        time.sleep(0.5)
    finally:
        perekam.hentikan()

    loopChunks = [c for c in chunksMasuk if c["sumberAudio"] == "loopback" and c["status"] == "pending"]
    assert len(loopChunks) == 1
    assert loopChunks[0]["mulaiMs"] >= 300

    # jika pause > 10 detik tanpa frame, overlap lama harus ter-reset
    perekam._overlapLoopback = np.ones(1600, dtype=np.float32) * 0.2
    perekam._punyaMulaiChunkLoopback = True
    perekam._terakhirFrameLoopbackMs = 5000
    perekam._akumulasiLoopback = [np.frombuffer(resampleKe16kMono(_buatNadaSine(440.0, 1.0, 48000, 2), 48000, 2).tobytes(), dtype=np.float32)]
    perekam._flushSumber("loopback", 20000, paksaAkhir=False, resetOverlap=True)
    assert perekam._overlapLoopback.size == 0
    assert perekam._punyaMulaiChunkLoopback is False


def test_skala_db_meter_audio_dan_anti_spam():
    assert rmsKeLevelMeter(0.0) == 0.0
    assert rmsKeLevelMeter(1e-7) == 0.0
    levelLembut = rmsKeLevelMeter(0.005)
    levelNormal = rmsKeLevelMeter(0.05)
    levelKeras = rmsKeLevelMeter(0.95)
    assert 0.0 < levelLembut < levelNormal < levelKeras <= 1.0
    assert rmsKeLevelMeter(2.0) == 1.0

    perekam = PerekamAudio()
    statusMasuk: list[dict] = []
    perekam._onStatusAudio = statusMasuk.append
    perekam._kirimStatusAudio(1000, paksa=False)
    perekam._kirimStatusAudio(1100, paksa=False)
    assert len(statusMasuk) == 1

    perekam._kirimStatusAudio(2000, paksa=True)
    assert len(statusMasuk) == 2

    perekam.aturModeMic("on")
    perekam._kirimStatusAudio(2100, paksa=False)
    assert len(statusMasuk) == 3
    assert statusMasuk[-1]["micAktif"] is True


def test_flush_mic_cepat_tarik_sisa_ring_tanpa_tertinggal(tmp_path: Path):
    mockPa = _MockPyAudio()
    endpoints = {
        "consoleOutput": "Speaker Laptop",
        "communicationsOutput": "Speaker Laptop",
        "communicationsInput": "Mic Laptop",
        "consoleInput": "Mic Laptop",
    }
    chunksMasuk: list[dict] = []
    perekam = PerekamAudio(
        pyaudioFactory=lambda: mockPa,
        endpointResolver=lambda: dict(endpoints),
        deviceEnumerator=lambda _pa: {
            "endpoints": dict(endpoints),
            "loopback": [
                InfoPerangkatAudio(index=1, nama="Speaker Laptop [Loopback]", channels=2, sampleRate=48000, adalahLoopback=True)
            ],
            "mic": [
                InfoPerangkatAudio(index=10, nama="Mic Laptop", channels=1, sampleRate=16000, adalahLoopback=False)
            ],
        },
        durasiChunkDetik=45.0,
        overlapDetik=0.5,
    )
    perekam.mulai(
        sessionId="sesi-flush-mic-cepat",
        folderAudio=tmp_path / "audio_flush_mic_cepat",
        modeMic="auto_gmeet",
        onChunkReady=chunksMasuk.append,
    )
    try:
        # skenario mute instan (< 0.25 detik) sesudah ucapan masuk ke ring
        perekam.aturStatusMicGmeet(False)
        time.sleep(0.30)
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(440.0, 1.0, 16000, 1), 0, None, 0)
        perekam.aturStatusMicGmeet(True)
        time.sleep(0.40)

        micChunks = [c for c in chunksMasuk if c["sumberAudio"] == "mic"]
        assert len(micChunks) == 1
        assert micChunks[0]["status"] == "pending"
        assert perekam._akumulasiMic == []
        assert perekam._punyaMulaiChunkMic is False

        # skenario ucapan awal sudah di akumulasi lalu ekor di ring sebelum langsung mute
        perekam.aturStatusMicGmeet(False)
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(440.0, 0.6, 16000, 1), 0, None, 0)
        time.sleep(0.32)
        mockPa.streamsByIndex[10][0].callback(_buatNadaSine(440.0, 0.4, 16000, 1), 0, None, 0)
        perekam.aturStatusMicGmeet(True)
        time.sleep(0.40)

        micChunksAkhir = [c for c in chunksMasuk if c["sumberAudio"] == "mic"]
        assert len(micChunksAkhir) == 2
        assert micChunksAkhir[1]["status"] == "pending"
        assert perekam._akumulasiMic == []
        assert perekam._punyaMulaiChunkMic is False
    finally:
        perekam.hentikan()
