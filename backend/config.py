from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from pydantic import BaseModel, Field, field_validator

ROOT_PROJECT = Path(__file__).resolve().parent.parent
FOLDER_DATA = ROOT_PROJECT / "data"
PATH_CONFIG_DEFAULT = FOLDER_DATA / "config.json"


def validasiUrlWebhookGdocs(url: str) -> str:
    bersih = str(url or "").strip()
    if not bersih:
        return ""
    parsed = urlparse(bersih)
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != "script.google.com"
        or not parsed.path.startswith("/macros/s/")
    ):
        raise ValueError(
            "URL Google Apps Script harus berformat https://script.google.com/macros/s/..."
        )
    return bersih


class KonfigurasiApp(BaseModel):
    groqApiKey: str = ""
    geminiApiKey: str = ""
    groqSttModel: str = "whisper-large-v3-turbo"
    groqLiveModel: str = "llama-3.3-70b-versatile"
    geminiFinalModel: str = "gemini-3.8-flash"
    gdocsWebhookUrl: str = ""
    gdocsWebhookSecret: str = ""
    localToken: str = ""
    allowedExtensionId: str = ""
    bahasaTranskrip: Literal["id", "en", "auto"] = "id"
    namaPengguna: str = "Anda"
    modeMic: Literal["auto_gmeet", "on", "off"] = "auto_gmeet"
    perangkatOutput: str = "auto"
    perangkatMic: str = "auto"
    hapusAudioSetelahSelesai: bool = True
    intervalLiveDetik: int = Field(default=180, ge=30, le=900)
    port: int = Field(default=8765, ge=1024, le=65535)

    @field_validator("gdocsWebhookUrl")
    @classmethod
    def _cekUrlGdocs(cls, v: str) -> str:
        return validasiUrlWebhookGdocs(v)


def _samarkanTeks(nilai: str) -> str:
    if not nilai:
        return ""
    if len(nilai) <= 4:
        return "****"
    return f"****{nilai[-4:]}"


def _adalahNilaiTersamar(nilai: str) -> bool:
    return nilai.startswith("****")


def muatKonfigurasi(pathConfig: Path | None = None) -> KonfigurasiApp:
    targetPath = pathConfig or PATH_CONFIG_DEFAULT
    dataMentah: dict = {}
    if targetPath.exists():
        try:
            dataMentah = json.loads(targetPath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            dataMentah = {}

    config = KonfigurasiApp(**dataMentah)
    perluSimpan = False

    # buat token keamanan lokal otomatis jika belum ada
    if not config.localToken:
        config.localToken = secrets.token_urlsafe(24)
        perluSimpan = True
    if not config.gdocsWebhookSecret:
        config.gdocsWebhookSecret = secrets.token_urlsafe(24)
        perluSimpan = True

    if perluSimpan or not targetPath.exists():
        simpanKonfigurasi(config, targetPath)

    return config


def simpanKonfigurasi(config: KonfigurasiApp, pathConfig: Path | None = None) -> None:
    targetPath = pathConfig or PATH_CONFIG_DEFAULT
    targetPath.parent.mkdir(parents=True, exist_ok=True)
    targetPath.write_text(
        json.dumps(config.model_dump(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def perbaruiKonfigurasi(
    configLama: KonfigurasiApp,
    dataBaru: dict,
    pathConfig: Path | None = None,
) -> KonfigurasiApp:
    dataGabungan = configLama.model_dump()
    fieldRahasia = {"groqApiKey", "geminiApiKey", "gdocsWebhookSecret"}
    fieldTerkunci = {"localToken", "port"}

    for kunci, nilai in dataBaru.items():
        if kunci not in dataGabungan or kunci in fieldTerkunci:
            continue
        if kunci in fieldRahasia:
            if nilai is None or (isinstance(nilai, str) and _adalahNilaiTersamar(nilai)):
                continue
        dataGabungan[kunci] = nilai

    configBaru = KonfigurasiApp(**dataGabungan)
    simpanKonfigurasi(configBaru, pathConfig)
    return configBaru


def samarkanKonfigurasi(config: KonfigurasiApp) -> dict:
    hasil = config.model_dump()
    hasil["groqTersedia"] = bool(config.groqApiKey.strip())
    hasil["geminiTersedia"] = bool(config.geminiApiKey.strip())
    hasil["gdocsTersedia"] = bool(
        config.gdocsWebhookUrl.strip() and config.gdocsWebhookSecret.strip()
    )
    hasil["groqApiKey"] = _samarkanTeks(config.groqApiKey)
    hasil["geminiApiKey"] = _samarkanTeks(config.geminiApiKey)
    hasil["gdocsWebhookSecret"] = _samarkanTeks(config.gdocsWebhookSecret)
    hasil.pop("localToken", None)
    return hasil
