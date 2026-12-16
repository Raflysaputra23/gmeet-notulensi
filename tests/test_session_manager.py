import asyncio
from pathlib import Path
import pytest

from backend.audio_recorder import PerekamAudio
from backend.session_manager import ErrorKonflikSesi, ManajerSesi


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


@pytest.mark.asyncio
async def test_progres_sse_realtime_dan_log_error_permanen(
    dbUji, configUji, tmp_path: Path, caplog
):
    import logging

    class _PerangkumProgres:
        def __init__(self):
            self.harusGagal = False

        async def buatLiveCatchup(self, sessionId: str):
            return None

        async def buatRangkumanFinal(self, sessionId: str, onProgres=None):
            if onProgres:
                onProgres(
                    {
                        "tahap": "coba_model",
                        "provider": "gemini",
                        "model": "gemini-3.8-flash",
                        "percobaan": 1,
                        "maksPercobaan": 2,
                        "pesan": "Percobaan 1/2: Mencoba Gemini (gemini-3.8-flash)...",
                    }
                )
            await asyncio.sleep(0.05)
            if self.harusGagal:
                raise RuntimeError("Simulasi semua model gagal")
            if onProgres:
                onProgres(
                    {
                        "tahap": "simpan",
                        "pesan": "Menyimpan hasil rangkuman...",
                    }
                )
            return {
                "sessionId": sessionId,
                "dataRangkuman": {"ringkasanSingkat": "OK"},
                "markdown": "# OK",
                "pathMarkdown": "ok.md",
            }

    perangkum = _PerangkumProgres()
    manajer = ManajerSesi(
        db=dbUji,
        perekam=_MockPerekam(),  # type: ignore[arg-type]
        perangkum=perangkum,  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=20.0,
    )
    manajer.mulaiBackgroundTasks()

    eventSse: list[dict] = []

    async def dengarkan():
        async for ev in manajer.langgananEvent():
            eventSse.append(ev)

    taskSse = asyncio.create_task(dengarkan())
    try:
        await asyncio.sleep(0.02)
        res = await manajer.mulaiManual("Rapat Progres")
        sid = res["sesiId"]
        await manajer.hentikanSesiAktif(dariManual=True)

        # tunggu sampai kembali IDLE setelah finalisasi
        for _ in range(30):
            if manajer.ambilStatusSnapshot()["status"] == "IDLE":
                break
            await asyncio.sleep(0.03)

        assert manajer.ambilStatusSnapshot()["progresFinalisasi"] is None
        eventProgres = [e for e in eventSse if e["tipe"] == "progres_rangkuman"]
        assert any(
            e["data"]["sumber"] == "finalisasi" and "gemini-3.8-flash" in e["data"]["pesan"]
            for e in eventProgres
        )

        # uji regenerate juga mengirim progres_rangkuman
        eventSse.clear()
        await manajer.buatUlangRangkuman(sid)
        await asyncio.sleep(0.05)
        eventRegen = [e for e in eventSse if e["tipe"] == "progres_rangkuman"]
        assert any(e["data"]["sumber"] == "regenerate" for e in eventRegen)

        # uji gagal finalisasi mencatat error permanen di logger dan status FAILED
        perangkum.harusGagal = True
        with caplog.at_level(logging.ERROR):
            resGagal = await manajer.mulaiManual("Rapat Error Log")
            sidGagal = resGagal["sesiId"]
            await manajer.hentikanSesiAktif(dariManual=True)
            for _ in range(30):
                if manajer.ambilStatusSnapshot()["status"] == "IDLE":
                    break
                await asyncio.sleep(0.03)

        sesiGagal = dbUji.ambilSesi(sidGagal)
        assert sesiGagal is not None
        assert sesiGagal["status"] == "FAILED"
        assert "Simulasi semua model gagal" in (sesiGagal.get("error_terakhir") or "")
        assert any("Simulasi semua model gagal" in rec.message for rec in caplog.records)
    finally:
        taskSse.cancel()
        try:
            await taskSse
        except asyncio.CancelledError:
            pass
        await manajer.hentikanBackgroundTasks()


@pytest.mark.asyncio
async def test_regenerate_background_idempoten_proteksi_status_dan_tahan_gagal(
    dbUji, configUji, tmp_path: Path
):
    gateMulai = asyncio.Event()
    gateLanjut = asyncio.Event()

    class _PerangkumTerkendali:
        def __init__(self):
            self.panggilan = 0
            self.harusGagal = False

        async def buatLiveCatchup(self, sessionId: str):
            return None

        async def buatRangkumanFinal(self, sessionId: str, onProgres=None):
            self.panggilan += 1
            if onProgres:
                onProgres(
                    {
                        "tahap": "coba_model",
                        "provider": "gemini",
                        "model": "gemini-3.8-flash",
                        "pesan": "Percobaan 1/2: Mencoba Gemini (gemini-3.8-flash)...",
                    }
                )
            gateMulai.set()
            await gateLanjut.wait()
            if self.harusGagal:
                raise RuntimeError("AI gagal di background")
            return {
                "sessionId": sessionId,
                "dataRangkuman": {"ringkasanSingkat": "Baru"},
                "markdown": "# Rangkuman Baru",
                "pathMarkdown": "baru.md",
            }

    perangkum = _PerangkumTerkendali()
    manajer = ManajerSesi(
        db=dbUji,
        perekam=_MockPerekam(),  # type: ignore[arg-type]
        perangkum=perangkum,  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
        gracePeriodDetik=20.0,
    )
    notifikasiMasuk: list[tuple[str, str]] = []
    eventSse: list[dict] = []
    manajer.pasangNotifikasiDesktop(lambda j, p: notifikasiMasuk.append((j, p)))
    manajer.mulaiBackgroundTasks()

    async def dengarkan():
        async for ev in manajer.langgananEvent():
            eventSse.append(ev)

    taskSse = asyncio.create_task(dengarkan())
    try:
        await asyncio.sleep(0.02)
        dbUji.buatSesi("sesi-done", "Sesi Selesai Lama", "manual", status="COMPLETED")
        dbUji.perbaruiSesi("sesi-done", rangkuman_final_md="# Rangkuman Lama Aman")

        # mulai regenerate background: status global tetap IDLE
        res1 = await manajer.mulaiBuatUlangRangkuman("sesi-done")
        assert res1["ok"] is True
        assert res1["status"] == "RUNNING"
        assert res1["sudahBerjalan"] is False
        await gateMulai.wait()

        snap = manajer.ambilStatusSnapshot()
        assert snap["status"] == "IDLE"
        assert manajer.sedangRegenerate("sesi-done") is True
        assert "sesi-done" in snap["progresRegenerate"]

        # klik ganda saat masih berjalan -> idempoten (tidak bikin task ke-2)
        res2 = await manajer.mulaiBuatUlangRangkuman("sesi-done")
        assert res2["sudahBerjalan"] is True
        assert perangkum.panggilan == 1

        # saat gagal pada sesi COMPLETED, rangkuman lama & status COMPLETED tidak boleh tertimpa FAILED
        perangkum.harusGagal = True
        gateLanjut.set()
        for _ in range(30):
            if not manajer.sedangRegenerate("sesi-done"):
                break
            await asyncio.sleep(0.02)

        sesiTetapAman = dbUji.ambilSesi("sesi-done")
        assert sesiTetapAman is not None
        assert sesiTetapAman["status"] == "COMPLETED"
        assert sesiTetapAman["rangkuman_final_md"] == "# Rangkuman Lama Aman"
        assert manajer.ambilProgresRegenerate("sesi-done") is None
        assert any(
            e["tipe"] == "sesi_selesai"
            and e["data"].get("regenerated") is True
            and "AI gagal di background" in str(e["data"].get("error") or "")
            for e in eventSse
        )
        assert any("Rangkuman Ulang Gagal" in j for j, _ in notifikasiMasuk)

        # gagal pada sesi FAILED harus memperbarui error_terakhir
        dbUji.buatSesi("sesi-gagal-awal", "Sesi Gagal Awal", "manual", status="FAILED")
        gateMulai.clear()
        await manajer.mulaiBuatUlangRangkuman("sesi-gagal-awal")
        for _ in range(30):
            if not manajer.sedangRegenerate("sesi-gagal-awal"):
                break
            await asyncio.sleep(0.02)
        sesiGagalUpdate = dbUji.ambilSesi("sesi-gagal-awal")
        assert sesiGagalUpdate is not None
        assert sesiGagalUpdate["status"] == "FAILED"
        assert "AI gagal di background" in (sesiGagalUpdate.get("error_terakhir") or "")

        # saat regenerate berlangsung, sinkronKeGoogleDocs wajib menolak dengan ErrorKonflikSesi
        dbUji.buatSesi("sesi-konflik-gdocs", "Uji Konflik GDocs", "manual", status="COMPLETED")
        gateMulai.clear()
        gateLanjut.clear()
        perangkum.harusGagal = False
        await manajer.mulaiBuatUlangRangkuman("sesi-konflik-gdocs")
        await gateMulai.wait()
        with pytest.raises(ErrorKonflikSesi):
            await manajer.sinkronKeGoogleDocs("sesi-konflik-gdocs")
        gateLanjut.set()
        for _ in range(30):
            if not manajer.sedangRegenerate("sesi-konflik-gdocs"):
                break
            await asyncio.sleep(0.02)

        # sesi hasil pulihkanSaatMulai wajib menolak regenerate hingga pemulihan selesai
        dbUji.buatSesi("sesi-pulih", "Sesi Pulih Crash", "gmeet", status="RECORDING")
        gateMulai.clear()
        gateLanjut.clear()
        await manajer.pulihkanSaatMulai()
        await gateMulai.wait()
        assert "sesi-pulih" in manajer._sesiSedangFinalisasi
        with pytest.raises(ErrorKonflikSesi):
            await manajer.mulaiBuatUlangRangkuman("sesi-pulih")
        gateLanjut.set()
        for _ in range(30):
            if "sesi-pulih" not in manajer._sesiSedangFinalisasi:
                break
            await asyncio.sleep(0.02)

        # sesi yang sedang RECORDING wajib menolak regenerate dengan ErrorKonflikSesi
        rec = await manajer.mulaiManual("Sesi Sedang Rekam")
        with pytest.raises(ErrorKonflikSesi):
            await manajer.mulaiBuatUlangRangkuman(rec["sesiId"])
        await manajer.hentikanSesiAktif(dariManual=True)
        await asyncio.sleep(0.1)
    finally:
        gateLanjut.set()
        taskSse.cancel()
        try:
            await taskSse
        except asyncio.CancelledError:
            pass
        await manajer.hentikanBackgroundTasks()


@pytest.mark.asyncio
async def test_guard_antrean_sse_lindung_event_penting_dari_meter_audio(dbUji, configUji, tmp_path: Path):
    manajer = ManajerSesi(
        db=dbUji,
        perekam=_MockPerekam(),  # type: ignore[arg-type]
        perangkum=_MockPerangkum(),  # type: ignore[arg-type]
        pengirimGdocs=_MockGdocs(),  # type: ignore[arg-type]
        ambilConfig=lambda: configUji,
        folderAudio=tmp_path / "audio",
    )
    manajer.pasangLoop(asyncio.get_running_loop())

    q: asyncio.Queue[dict] = asyncio.Queue(maxsize=100)
    manajer._pelangganSse.add(q)
    try:
        # isi 20 event terlebih dulu agar batas audio_level tercapai
        for i in range(20):
            q.put_nowait({"tipe": "dummy", "data": {"i": i}})
        manajer._kirimEvent("audio_level", {"levelLoopback": 0.5, "levelMic": 0.0})
        await asyncio.sleep(0.02)
        assert q.qsize() == 20

        # event penting seperti transkrip_baru wajib tetap lolos
        manajer._kirimEvent("transkrip_baru", {"sessionId": "s1", "segmen": []})
        await asyncio.sleep(0.02)
        assert q.qsize() == 21
    finally:
        manajer._pelangganSse.discard(q)
