from __future__ import annotations

import asyncio
import threading
import time
import webbrowser
from typing import Any
from PIL import Image, ImageDraw
import pystray

from backend.session_manager import ManajerSesi

WARNA_STATUS = {
    "IDLE": "#64748B",
    "RECORDING": "#DC2626",
    "FINALIZING": "#D97706",
}


def buatGambarIkon(status: str) -> Image.Image:
    ukuran = 64
    gambar = Image.new("RGBA", (ukuran, ukuran), (0, 0, 0, 0))
    kanvas = ImageDraw.Draw(gambar)
    warna = WARNA_STATUS.get(status, "#64748B")
    kanvas.ellipse((6, 6, ukuran - 6, ukuran - 6), fill=warna, outline="#FFFFFF", width=4)
    return gambar


class AplikasiTray:
    def __init__(
        self,
        manajer: ManajerSesi,
        loopServer: asyncio.AbstractEventLoop,
        port: int,
        onKeluar: Any,
    ) -> None:
        self._manajer = manajer
        self._loopServer = loopServer
        self._urlDashboard = f"http://127.0.0.1:{port}"
        self._onKeluar = onKeluar
        self._ikon: pystray.Icon | None = None
        self._berjalan = False

    def _bukaDashboard(self, icon=None, item=None) -> None:
        webbrowser.open(self._urlDashboard)

    def _toggleRekamManual(self, icon=None, item=None) -> None:
        st = self._manajer.ambilStatusSnapshot()["status"]
        if st == "RECORDING":
            asyncio.run_coroutine_threadsafe(
                self._manajer.hentikanSesiAktif(dariManual=True), self._loopServer
            )
        elif st == "IDLE":
            asyncio.run_coroutine_threadsafe(
                self._manajer.mulaiManual(), self._loopServer
            )

    def _aturMic(self, mode: str) -> None:
        self._manajer.aturModeMic(mode)

    def _keluar(self, icon=None, item=None) -> None:
        self._berjalan = False
        if self._ikon is not None:
            self._ikon.stop()
        if self._onKeluar:
            self._onKeluar()

    def _buatMenu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem("Buka Dashboard Notulen", self._bukaDashboard, default=True),
            pystray.MenuItem(
                lambda item: (
                    "Hentikan Rekaman"
                    if self._manajer.ambilStatusSnapshot()["status"] == "RECORDING"
                    else "Mulai Rekaman Manual"
                ),
                self._toggleRekamManual,
            ),
            pystray.MenuItem(
                "Mode Mikrofon",
                pystray.Menu(
                    pystray.MenuItem("Auto ikut GMeet", lambda i, it: self._aturMic("auto_gmeet")),
                    pystray.MenuItem("Selalu Aktif", lambda i, it: self._aturMic("on")),
                    pystray.MenuItem("Mati (Fokus Pemateri)", lambda i, it: self._aturMic("off")),
                ),
            ),
            pystray.MenuItem("Keluar", self._keluar),
        )

    def _loopPemantauStatus(self) -> None:
        statusSebelumnya = ""
        while self._berjalan and self._ikon is not None:
            try:
                snap = self._manajer.ambilStatusSnapshot()
                st = snap["status"]
                if st != statusSebelumnya:
                    statusSebelumnya = st
                    self._ikon.icon = buatGambarIkon(st)
                    self._ikon.title = f"Notulen GMeet ({st})"
                    self._ikon.update_menu()
            except Exception:
                pass
            time.sleep(1.5)

    def kirimNotifikasi(self, judul: str, pesan: str) -> None:
        if (
            not self._berjalan
            or self._ikon is None
            or not getattr(self._ikon, "HAS_NOTIFICATION", False)
        ):
            return
        # batasi panjang teks sesuai struktur win32 NOTIFYICONDATAW
        judulBersih = str(judul or "Notulen GMeet").strip()[:60]
        pesanBersih = str(pesan or "").strip()[:240]
        if not pesanBersih:
            return
        try:
            self._ikon.notify(pesanBersih, judulBersih)
        except Exception:
            pass

    def jalankan(self) -> None:
        self._berjalan = True
        self._ikon = pystray.Icon(
            "GMeetNotulen",
            buatGambarIkon("IDLE"),
            "Notulen GMeet (IDLE)",
            menu=self._buatMenu(),
        )
        self._manajer.pasangNotifikasiDesktop(self.kirimNotifikasi)
        t = threading.Thread(target=self._loopPemantauStatus, daemon=True)
        t.start()
        try:
            self._ikon.run()
        finally:
            self._berjalan = False
            self._manajer.lepasNotifikasiDesktop(self.kirimNotifikasi)
