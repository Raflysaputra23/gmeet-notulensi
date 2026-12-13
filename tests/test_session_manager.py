import asyncio
from pathlib import Path
import pytest

from backend.audio_recorder import PerekamAudio
from backend.session_manager import ManajerSesi


class _MockPerekam:
    def __init__(self):
        self.aktif = False
        self.modeMic = "auto_gmeet"
        self.micMuted = True
        self.jumlahMulai = 0

    def mulai(self, **kwargs):
        self.aktif = True
        self.jumlahMulai += 1

    def hentikan(self):
        self.aktif = False

    def aturModeMic(self, modeMic: str):
        self.modeMic = modeMic

    def aturStatusMicGmeet(self, micMuted: bool):
        self.micMuted = micMuted


class _MockPerangkum:
    async def buatLiveCatchup(self, sessionId: str):
        return None

    async def buatRangkumanFinal(self, sessionId: str):
        return {
            "sessionId": sessionId,
            "dataRangkuman": {"ringkasanSingkat": "OK"},
            "markdown": "# OK",
            "pathMarkdown": "ok.md",
        }


class _MockGdocs:
    async def kirimKeGoogleDocs(self, sesi, dataRangkuman, daftarSegmen, mode="create"):
        return {
            "ok": True,
            "status": "synced",
            "docId": "doc_1",
            "docUrl": "https://docs.google.com/document/d/doc_1/edit",
            "revisi": 1,
        }


@pytest.mark.asyncio
async def test_grace_period_reconnect_dan_proteksi_manual(dbUji, configUji, tmp_path: Path):
    perekam = _MockPerekam()
    manajer = ManajerSesi(
        db=dbUji,
        perekam=perekam,  # type: ignore[arg-type]
        perangkum=_MockPerangkum(),  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=0.35,
    )
    manajer.mulaiBackgroundTasks()
    try:
        res1 = await manajer.mulaiDariGmeet("abc-defg-hij", "Kuliah AI")
        assert res1["ok"] is True
        sesiId = res1["sesiId"]

        # reconnect tab yang sama sebelum grace period -> tidak membuat sesi baru
        await asyncio.sleep(0.15)
        res2 = await manajer.mulaiDariGmeet("abc-defg-hij", "Kuliah AI")
        assert res2.get("lanjut") is True
        assert perekam.jumlahMulai == 1

        # lewati grace period -> otomatis berhenti & finalisasi + sync gdocs
        await asyncio.sleep(2.4)
        sesi = dbUji.ambilSesi(sesiId)
        assert sesi is not None
        assert sesi["status"] in ("FINALIZING", "COMPLETED")
        assert manajer.ambilStatusSnapshot()["status"] in ("FINALIZING", "IDLE")

        # sesi manual tidak boleh tertimpa auto-start GMeet
        resManual = await manajer.mulaiManual("Rekaman YouTube")
        assert resManual["ok"] is True
        resAuto = await manajer.mulaiDariGmeet("xyz-abcd-efg", "Meeting Lain")
        assert resAuto["ok"] is False
        assert resAuto["diabaikan"] is True
        await manajer.hentikanSesiAktif(dariManual=True)
        await asyncio.sleep(0.2)
    finally:
        await manajer.hentikanBackgroundTasks()


@pytest.mark.asyncio
async def test_stop_manual_tidak_auto_restart_speaker_epoch_dan_tray_mode(dbUji, configUji, tmp_path: Path):
    perekam = _MockPerekam()
    modeTersimpan: list[str] = []
    manajer = ManajerSesi(
        db=dbUji,
        perekam=perekam,  # type: ignore[arg-type]
        perangkum=_MockPerangkum(),  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=20.0,
        onSimpanModeMic=modeTersimpan.append,
    )
    manajer.mulaiBackgroundTasks()
    try:
        res = await manajer.mulaiDariGmeet("bbb-cccc-ddd", "Rapat Proyek")
        sesiId = res["sesiId"]
        epochMulai = manajer._mulaiEpochMs

        # heartbeat dengan epoch timestamp tetap ter-align walau tab sempat refresh
        hb = await manajer.terimaHeartbeatGmeet(
            "bbb-cccc-ddd",
            speakerEvents=[
                {
                    "mulaiEpochMs": epochMulai + 4000,
                    "selesaiEpochMs": epochMulai + 9500,
                    "namaPembicara": "Pak Joko",
                    "sumberSinyal": "caption",
                    "confidence": 2.0,
                }
            ],
        )
        assert hb["ok"] is True

        # stop manual saat masih di call + trailing speakerEvents
        await manajer.hentikanSesiAktif(
            dariManual=True,
            speakerEvents=[
                {
                    "mulaiEpochMs": epochMulai + 10000,
                    "selesaiEpochMs": epochMulai + 12500,
                    "namaPembicara": "Bu Dina",
                    "sumberSinyal": "tile",
                    "confidence": 1.0,
                }
            ],
        )
        await asyncio.sleep(0.2)

        # heartbeat berikutnya dari room yang sama TIDAK boleh auto-start ulang
        hbSetelahStop = await manajer.terimaHeartbeatGmeet("bbb-cccc-ddd")
        assert hbSetelahStop.get("diabaikan") is True
        assert manajer.ambilStatusSnapshot()["status"] == "IDLE"

        # sesi kosong (0 transkrip) tidak auto-upload ke Google Docs
        sesi = dbUji.ambilSesi(sesiId)
        assert sesi is not None
        assert sesi["gdocs_status"] == "skipped_empty"

        events = dbUji.ambilSpeakerEvents(sesiId)
        assert len(events) == 2
        assert events[0]["mulai_ms"] == 4000
        assert events[1]["nama_pembicara"] == "Bu Dina"

        # ubah mode mic dari tray harus memanggil callback simpan
        manajer.aturModeMic("on")
        assert modeTersimpan == ["on"]
    finally:
        await manajer.hentikanBackgroundTasks()


@pytest.mark.asyncio
async def test_proteksi_sesi_manual_lock_finalizing_dan_tray_stop(dbUji, configUji, tmp_path: Path):
    perekam = _MockPerekam()
    manajer = ManajerSesi(
        db=dbUji,
        perekam=perekam,  # type: ignore[arg-type]
        perangkum=_MockPerangkum(),  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=20.0,
    )
    manajer.mulaiBackgroundTasks()
    try:
        resManual = await manajer.mulaiManual("Rapat Zoom")
        sesiManualId = resManual["sesiId"]

        # heartbeat atau stop dari tab gmeet tidak boleh mencemari atau memutus sesi manual
        hbGmeet = await manajer.terimaHeartbeatGmeet(
            "zzz-yyyy-xxx",
            peserta=["Orang Asing"],
            speakerEvents=[
                {
                    "mulaiMs": 1000,
                    "selesaiMs": 3000,
                    "namaPembicara": "Orang Asing",
                    "sumberSinyal": "caption",
                    "confidence": 2.0,
                }
            ],
        )
        assert hbGmeet.get("diabaikan") is True
        assert dbUji.ambilSpeakerEvents(sesiManualId) == []

        stopDariTabGmeet = await manajer.hentikanSesiAktif(meetingCode="zzz-yyyy-xxx", dariManual=False)
        assert stopDariTabGmeet.get("diabaikan") is True
        assert manajer.ambilStatusSnapshot()["status"] == "RECORDING"

        # saat FINALIZING, mulaiManual harus ditolak bersih
        manajer._status = "FINALIZING"
        ditolakFinal = await manajer.mulaiManual("Sesi Terburu-buru")
        assert ditolakFinal["ok"] is False
        assert "rangkuman" in ditolakFinal["pesan"].lower()
        manajer._status = "RECORDING"

        # stop melalui tray harus mengirim dariManual=True agar room GMeet ikut terkunci
        await manajer.hentikanSesiAktif(dariManual=True)
        await asyncio.sleep(0.2)

        from backend.tray_app import AplikasiTray

        class _LoopDummy:
            def __init__(self, loopAsli):
                self.loopAsli = loopAsli
                self.fut = None

        panggilanStop: list[dict] = []

        class _ManajerDummy:
            def ambilStatusSnapshot(self):
                return {"status": "RECORDING"}

            async def hentikanSesiAktif(self, **kwargs):
                panggilanStop.append(kwargs)
                return {"ok": True}

        tray = AplikasiTray(
            manajer=_ManajerDummy(),  # type: ignore[arg-type]
            loopServer=asyncio.get_running_loop(),
            port=8765,
            onKeluar=lambda: None,
        )
        tray._toggleRekamManual()
        await asyncio.sleep(0.05)
        assert panggilanStop == [{"dariManual": True}]
    finally:
        await manajer.hentikanBackgroundTasks()


@pytest.mark.asyncio
async def test_notifikasi_desktop_dan_payload_sse_selesai(dbUji, configUji, tmp_path: Path):
    perekam = _MockPerekam()

    class _MockGdocsToggle:
        def __init__(self):
            self.gagal = False

        async def kirimKeGoogleDocs(self, sesi, dataRangkuman, daftarSegmen, mode="create"):
            if self.gagal:
                return {"ok": False, "status": "failed", "error": "Timeout webhook"}
            return {
                "ok": True,
                "status": "synced",
                "docId": "doc_notif",
                "docUrl": "https://docs.google.com/document/d/doc_notif/edit",
                "revisi": 1,
            }

    gdocs = _MockGdocsToggle()
    manajer = ManajerSesi(
        db=dbUji,
        perekam=perekam,  # type: ignore[arg-type]
        perangkum=_MockPerangkum(),  # type: ignore[arg-type]
        pengirimGdocs=gdocs,  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=20.0,
    )
    notifikasiMasuk: list[tuple[str, str]] = []

    def listenerRusak(judul: str, pesan: str):
        raise RuntimeError("error listener harus diabaikan")

    manajer.pasangNotifikasiDesktop(listenerRusak)
    manajer.pasangNotifikasiDesktop(lambda j, p: notifikasiMasuk.append((j, p)))

    manajer.mulaiBackgroundTasks()
    try:
        # skenario 1: sesi selesai dengan transkrip dan gdocs sukses
        res1 = await manajer.mulaiManual("Kuliah Jaringan")
        sid1 = res1["sesiId"]
        c1 = dbUji.tambahChunk(sid1, 1, "loopback", "a.mp3", 0, 5000, status="done")
        dbUji.tambahSegmenTranskrip(
            sid1,
            c1,
            [{"mulai_ms": 0, "selesai_ms": 4000, "nama_pembicara": "Dosen", "sumber_audio": "loopback", "teks": "Bahas TCP"}],
        )
        await manajer.hentikanSesiAktif(dariManual=True)
        await asyncio.sleep(0.25)
        assert any("Rangkuman Selesai" in j and "Google Docs" in p for j, p in notifikasiMasuk)

        # skenario 2: sinkron manual gdocs sukses & gagal
        notifikasiMasuk.clear()
        await manajer.sinkronKeGoogleDocs(sid1, mode="create")
        assert any("Tersimpan ke Google Docs" in j for j, _ in notifikasiMasuk)

        notifikasiMasuk.clear()
        gdocs.gagal = True
        await manajer.sinkronKeGoogleDocs(sid1, mode="create")
        assert any("Gagal Kirim Google Docs" in j and "Timeout webhook" in p for j, p in notifikasiMasuk)

        # skenario 3: buat ulang rangkuman
        notifikasiMasuk.clear()
        await manajer.buatUlangRangkuman(sid1)
        assert any("Rangkuman Diperbarui" in j for j, _ in notifikasiMasuk)

        # skenario 4: sesi selesai tanpa ucapan
        notifikasiMasuk.clear()
        await manajer.mulaiManual("Sesi Hening")
        await manajer.hentikanSesiAktif(dariManual=True)
        await asyncio.sleep(0.25)
        assert any("Sesi Selesai" in j for j, _ in notifikasiMasuk)

        # uji AplikasiTray.kirimNotifikasi membatasi panjang sesuai limit struct Win32
        from backend.tray_app import AplikasiTray

        notifikasiIkon: list[tuple[str, str]] = []

        class _IkonDummy:
            HAS_NOTIFICATION = True

            def notify(self, message, title=None):
                notifikasiIkon.append((title or "", message))

        tray = AplikasiTray(
            manajer=manajer,
            loopServer=asyncio.get_running_loop(),
            port=8765,
            onKeluar=lambda: None,
        )
        tray._berjalan = True
        tray._ikon = _IkonDummy()  # type: ignore[assignment]
        tray.kirimNotifikasi("J" * 100, "P" * 350)
        assert len(notifikasiIkon) == 1
        assert len(notifikasiIkon[0][0]) <= 60
        assert len(notifikasiIkon[0][1]) <= 240
    finally:
        await manajer.hentikanBackgroundTasks()
