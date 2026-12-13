from pathlib import Path
import sys
import uvicorn

from backend.main import _siapkanStreamTanpaKonsol
from backend.server import buatApp


def test_pythonw_tanpa_konsol_dan_uvicorn_config(tmp_path: Path):
    stdoutAsli = sys.stdout
    stderrAsli = sys.stderr
    logPath = tmp_path / "app.log"
    try:
        sys.stdout = None
        sys.stderr = None
        _siapkanStreamTanpaKonsol(logPath)
        assert sys.stdout is not None
        assert sys.stderr is not None
        assert sys.stdout.isatty() is False
        assert sys.stderr.isatty() is False

        app = buatApp(
            pathConfig=tmp_path / "config.json",
            pathData=tmp_path / "data",
            mulaiWorker=False,
        )
        cfg = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=8765,
            log_level="warning",
            log_config=None,
            access_log=False,
        )
        cfg.load()
    finally:
        if sys.stdout is not None and sys.stdout is not stdoutAsli:
            sys.stdout.close()
        if sys.stderr is not None and sys.stderr is not stderrAsli and sys.stderr is not sys.stdout:
            sys.stderr.close()
        sys.stdout = stdoutAsli
        sys.stderr = stderrAsli
