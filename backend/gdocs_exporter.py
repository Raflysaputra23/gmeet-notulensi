from __future__ import annotations

import json
import re
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
import httpx

from backend.config import KonfigurasiApp, validasiUrlWebhookGdocs
from backend.summarizer import formatTimestamp

HOST_REDIRECT_DIIZINKAN = {"script.google.com", "script.googleusercontent.com"}


def _validasiUrlRedirect(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() in HOST_REDIRECT_DIIZINKAN
    )


def _validasiDocUrl(url: str) -> str:
    bersih = str(url or "").strip()
    if not bersih:
        return ""
    if not re.fullmatch(r'https://docs\.google\.com/[^\s"\'<>\x00-\x1f\x7f]+', bersih):
        raise ValueError("URL Google Docs dari webhook tidak valid.")
    return bersih


class PengirimGoogleDocs:
    def __init__(
        self,
        ambilConfig: Callable[[], KonfigurasiApp],
        httpClient: httpx.AsyncClient | None = None,
    ) -> None:
        self._ambilConfig = ambilConfig
        self._httpClientEksternal = httpClient

    def _buatClient(self) -> httpx.AsyncClient:
        if self._httpClientEksternal is not None:
            return self._httpClientEksternal
        return httpx.AsyncClient(timeout=45.0, follow_redirects=False)

    async def _kirimPayload(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = self._ambilConfig()
        url = cfg.gdocsWebhookUrl.strip()
        secret = cfg.gdocsWebhookSecret.strip()
        if not url or not secret:
            return {
                "ok": False,
                "status": "not_configured",
                "error": "URL atau Secret Google Apps Script belum diisi.",
            }

        try:
            url = validasiUrlWebhookGdocs(url)
        except ValueError as exc:
            return {
                "ok": False,
                "status": "failed",
                "error": str(exc),
            }

        payload["secret"] = secret
        tutupClient = self._httpClientEksternal is None
        client = self._buatClient()
        try:
            # tangani redirect 302 Google Apps Script secara aman dengan daftar host terbatas
            resp = await client.post(
                url,
                headers={"Content-Type": "application/json"},
                json=payload,
                follow_redirects=False,
            )
            urlSaatIni = url
            for _ in range(3):
                if resp.status_code not in (301, 302, 303, 307, 308):
                    break
                lokasi = resp.headers.get("location", "").strip()
                if not lokasi:
                    break
                tujuan = urljoin(urlSaatIni, lokasi)
                if not _validasiUrlRedirect(tujuan):
                    return {
                        "ok": False,
                        "status": "failed",
                        "error": "Redirect Google Apps Script mengarah ke domain tidak tepercaya.",
                    }
                urlSaatIni = tujuan
                if resp.status_code in (307, 308):
                    resp = await client.post(
                        tujuan,
                        headers={"Content-Type": "application/json"},
                        json=payload,
                        follow_redirects=False,
                    )
                else:
                    resp = await client.get(tujuan, follow_redirects=False)
        except httpx.HTTPError as exc:
            return {
                "ok": False,
                "status": "failed",
                "error": f"Gagal terhubung ke Google Apps Script: {exc}",
            }
        finally:
            if tutupClient:
                await client.aclose()

        isiTeks = resp.text.strip()
        if resp.status_code >= 400:
            return {
                "ok": False,
                "status": "failed",
                "error": f"Google Apps Script error ({resp.status_code}).",
            }
        if isiTeks.startswith("<"):
            return {
                "ok": False,
                "status": "failed",
                "error": "Respon berupa halaman HTML. Pastikan akses Web App Apps Script disetel ke 'Anyone'.",
            }

        try:
            data = resp.json()
        except ValueError:
            return {
                "ok": False,
                "status": "failed",
                "error": "Respon Google Apps Script bukan JSON valid.",
            }

        if not data.get("ok"):
            return {
                "ok": False,
                "status": "failed",
                "error": str(data.get("error") or "Gagal menyimpan ke Google Docs."),
            }

        if data.get("docUrl"):
            try:
                data["docUrl"] = _validasiDocUrl(str(data["docUrl"]))
            except ValueError as exc:
                return {
                    "ok": False,
                    "status": "failed",
                    "error": str(exc),
                }

        return data

    async def kirimKeGoogleDocs(
        self,
        sesi: dict[str, Any],
        dataRangkuman: dict[str, Any],
        daftarSegmen: list[dict[str, Any]],
        mode: str = "create",
    ) -> dict[str, Any]:
        tanggal = str(sesi.get("mulai_pada") or "")[:10] or "Notulen"
        judul = str(sesi.get("judul") or "Meeting")
        revisiBerikutnya = int(sesi.get("gdocs_revisi") or 0) + 1
        namaFile = f"[{tanggal}] {judul}"
        if mode == "create" and revisiBerikutnya > 1:
            namaFile = f"{namaFile} (Revisi {revisiBerikutnya})"

        try:
            peserta = json.loads(sesi.get("daftar_peserta_json") or "[]")
        except json.JSONDecodeError:
            peserta = []

        durasiDetik = int(sesi.get("durasi_detik") or 0)
        payload = {
            "action": "save",
            "mode": mode,
            "docId": sesi.get("gdocs_doc_id") if mode == "overwrite" else None,
            "namaFile": namaFile,
            "judul": judul,
            "metadata": {
                "mulaiPada": sesi.get("mulai_pada"),
                "durasiMenit": max(1, round(durasiDetik / 60)) if durasiDetik else 0,
                "peserta": peserta,
                "meetUrl": sesi.get("meet_url") or "",
            },
            "rangkuman": dataRangkuman,
            "transkrip": [
                {
                    "waktu": formatTimestamp(int(s.get("mulai_ms") or 0)),
                    "pembicara": str(s.get("nama_pembicara") or "Pembicara"),
                    "teks": str(s.get("teks") or ""),
                }
                for s in daftarSegmen
            ],
        }

        hasil = await self._kirimPayload(payload)
        if not hasil.get("ok"):
            return hasil

        return {
            "ok": True,
            "status": "synced",
            "docId": str(hasil.get("docId") or ""),
            "docUrl": str(hasil.get("docUrl") or ""),
            "revisi": revisiBerikutnya if mode == "create" else max(1, int(sesi.get("gdocs_revisi") or 1)),
        }

    async def tesKoneksiGoogleDocs(self, buatDokumenTes: bool = False) -> dict[str, Any]:
        hasil = await self._kirimPayload(
            {"action": "test", "buatDokumenTes": buatDokumenTes}
        )
        if not hasil.get("ok"):
            return {"ok": False, "pesan": hasil.get("error", "Tes Google Docs gagal.")}
        return {
            "ok": True,
            "pesan": "Koneksi Google Apps Script aktif dan siap menyimpan ke folder Notulen GMeet.",
            "docUrl": hasil.get("docUrl", ""),
        }
