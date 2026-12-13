from pathlib import Path
import sys
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import KonfigurasiApp
from backend.database import DatabaseNotulen


@pytest.fixture
def dbUji(tmp_path: Path):
    db = DatabaseNotulen(tmp_path / "notulen_test.db")
    yield db
    db.tutup()


@pytest.fixture
def configUji() -> KonfigurasiApp:
    return KonfigurasiApp(
        groqApiKey="gsk_test_1234567890",
        geminiApiKey="AIzaSyTest1234567890",
        gdocsWebhookUrl="https://script.google.com/macros/s/abc/exec",
        gdocsWebhookSecret="rahasia_test_1234",
        localToken="token_lokal_test",
        namaPengguna="M. Rafly Saputra",
    )
