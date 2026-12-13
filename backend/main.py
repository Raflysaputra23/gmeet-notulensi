from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
import httpx
import uvicorn

from backend.config import FOLDER_DATA, muatKonfigurasi
from backend.server import buatApp


def _siapkanStreamTanpaKonsol(logPath: Path) -> None:
    # pythonw.exe tidak punya konsol sehingga stdout/stderr bernilai None
    if sys.stdout is not None and sys.stderr is not None:
        return
    logPath.parent.mkdir(parents=True, exist_ok=True)
    logFile = open(logPath, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = logFile
    if sys.stderr is None:
        sys.stderr = logFile


def _layananSudahAktif(port: int) -> bool:
    try:
        resp = httpx.get(
            f"http://127.0.0.1:{port}/api/health",
            timeout=1.5,
            trust_env=False,
        )
        return resp.status_code == 200
    except Exception:
        return False


def main() -> None:
    logPath = FOLDER_DATA / "app.log"
    tanpaKonsol = sys.stdout is None or sys.stderr is None
    _siapkanStreamTanpaKonsol(logPath)
    if tanpaKonsol:
        logging.basicConfig(
            filename=str(logPath),
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )

    parser = argparse.ArgumentParser(description="Layanan Notulen GMeet Lokal")
    parser.add_argument("--no-tray", action="store_true", help="Jalankan tanpa ikon system tray")
    args = parser.parse_args()

    try:
        cfg = muatKonfigurasi()
        if _layananSudahAktif(cfg.port):
            if not args.no_tray:
                webbrowser.open(f"http://127.0.0.1:{cfg.port}")
            sys.exit(0)

        app = buatApp()

        if args.no_tray:
            uvicorn.run(
                app,
                host="127.0.0.1",
                port=cfg.port,
                log_level="info",
                log_config=None if tanpaKonsol else uvicorn.config.LOGGING_CONFIG,
            )
            return

        # matikan log_config bawaan uvicorn karena DefaultFormatter butuh TTY saat tanpa konsol
        configUvicorn = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=cfg.port,
            log_level="warning",
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(configUvicorn)
        loopHolder: dict[str, asyncio.AbstractEventLoop | None] = {"loop": None}
        siapEvent = threading.Event()
        keluarUser = {"status": False}

        def jalankanServer() -> None:
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loopHolder["loop"] = loop
                app.state.manajer.pasangLoop(loop)
                siapEvent.set()
                loop.run_until_complete(server.serve())
            except Exception:
                traceback.print_exc()
                siapEvent.set()

        threadServer = threading.Thread(target=jalankanServer, name="UvicornThread", daemon=True)
        threadServer.start()
        siapEvent.wait(timeout=5.0)
        time.sleep(0.4)

        def hentikanSemua() -> None:
            keluarUser["status"] = True
            server.should_exit = True

        from backend.tray_app import AplikasiTray

        loopAktif = loopHolder["loop"]
        if loopAktif is None:
            sys.exit(1)

        trayBerhasil = False
        for percobaan in range(3):
            try:
                tray = AplikasiTray(
                    manajer=app.state.manajer,
                    loopServer=loopAktif,
                    port=cfg.port,
                    onKeluar=hentikanSemua,
                )
                tray.jalankan()
                trayBerhasil = True
                break
            except Exception:
                traceback.print_exc()
                if percobaan < 2:
                    time.sleep(3.0)

        if keluarUser["status"] or trayBerhasil:
            server.should_exit = True
            threadServer.join(timeout=5.0)
        else:
            # pertahankan server lokal tetap hidup meski tray gagal saat boot Windows awal
            logging.warning("System tray gagal dibuat, server tetap berjalan di latar belakang.")
            while threadServer.is_alive():
                threadServer.join(timeout=1.0)
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
