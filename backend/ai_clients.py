from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable
import httpx

from backend.config import KonfigurasiApp


class ErrorKonfigurasiAI(Exception):
    pass


class ErrorRateLimit(Exception):
    def __init__(self, pesan: str, retryAfter: float | None = None) -> None:
        super().__init__(pesan)
        self.retryAfter = retryAfter


class ErrorKoneksiAI(Exception):
    pass


def _parseRetryAfter(headers: httpx.Headers) -> float | None:
    nilai = headers.get("retry-after")
    if not nilai:
        return None
    try:
        return max(1.0, float(nilai))
    except ValueError:
        return None


class KlienAI:
    def __init__(
        self,
        ambilConfig: Callable[[], KonfigurasiApp],
        httpClient: httpx.AsyncClient | None = None,
    ) -> None:
        self._ambilConfig = ambilConfig
        self._httpClientEksternal = httpClient

    def _buatClient(self, timeoutDetik: float = 90.0) -> httpx.AsyncClient:
        if self._httpClientEksternal is not None:
            return self._httpClientEksternal
        return httpx.AsyncClient(timeout=timeoutDetik)

    async def transkripGroq(
        self,
        pathMp3: Path,
        bahasa: str = "id",
        promptKonteks: str = "",
    ) -> dict[str, Any]:
        cfg = self._ambilConfig()
        apiKey = cfg.groqApiKey.strip()
        if not apiKey:
            raise ErrorKonfigurasiAI("Groq API key belum diisi di Pengaturan.")
        if not Path(pathMp3).exists():
            raise FileNotFoundError(f"File audio tidak ditemukan: {pathMp3}")

        dataForm: dict[str, str] = {
            "model": cfg.groqSttModel or "whisper-large-v3-turbo",
            "response_format": "verbose_json",
            "timestamp_granularities[]": "segment",
            "temperature": "0",
        }
        if bahasa and bahasa != "auto":
            dataForm["language"] = bahasa
        if promptKonteks.strip():
            dataForm["prompt"] = promptKonteks.strip()[:220]

        fileBytes = Path(pathMp3).read_bytes()
        tutupClient = self._httpClientEksternal is None
        client = self._buatClient(timeoutDetik=90.0)
        try:
            resp = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {apiKey}"},
                data=dataForm,
                files={"file": (Path(pathMp3).name, fileBytes, "audio/mpeg")},
            )
        except httpx.HTTPError as exc:
            raise ErrorKoneksiAI(f"Gagal terhubung ke Groq STT: {exc}") from exc
        finally:
            if tutupClient:
                await client.aclose()

        if resp.status_code == 429:
            raise ErrorRateLimit(
                "Groq STT rate limit tercapai.",
                retryAfter=_parseRetryAfter(resp.headers),
            )
        if resp.status_code in (401, 403):
            raise ErrorKonfigurasiAI("Groq API key tidak valid atau ditolak (401/403).")
        if resp.status_code >= 500:
            raise ErrorKoneksiAI(f"Server Groq STT bermasalah ({resp.status_code}).")
        if resp.status_code >= 400:
            raise ErrorKonfigurasiAI(f"Request Groq STT ditolak ({resp.status_code}): {resp.text[:250]}")

        return resp.json()

    async def panggilGroqChat(
        self,
        systemPrompt: str,
        userPrompt: str,
        jsonMode: bool = False,
        temperature: float = 0.2,
    ) -> str:
        cfg = self._ambilConfig()
        apiKey = cfg.groqApiKey.strip()
        if not apiKey:
            raise ErrorKonfigurasiAI("Groq API key belum diisi di Pengaturan.")

        kandidatModel = list(
            dict.fromkeys(
                [
                    cfg.groqLiveModel or "llama-3.3-70b-versatile",
                    "llama-3.3-70b-versatile",
                    "openai/gpt-oss-20b",
                    "llama-3.1-8b-instant",
                ]
            )
        )

        tutupClient = self._httpClientEksternal is None
        client = self._buatClient(timeoutDetik=90.0)
        errorTerakhir: Exception | None = None
        try:
            for model in kandidatModel:
                payload: dict[str, Any] = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": systemPrompt},
                        {"role": "user", "content": userPrompt},
                    ],
                    "temperature": temperature,
                }
                if jsonMode:
                    payload["response_format"] = {"type": "json_object"}

                try:
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {apiKey}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                except httpx.HTTPError as exc:
                    raise ErrorKoneksiAI(f"Gagal terhubung ke Groq LLM: {exc}") from exc

                if resp.status_code == 404:
                    errorTerakhir = ErrorKonfigurasiAI(f"Model Groq {model} tidak tersedia.")
                    continue
                if resp.status_code == 429:
                    raise ErrorRateLimit(
                        "Groq LLM rate limit tercapai.",
                        retryAfter=_parseRetryAfter(resp.headers),
                    )
                if resp.status_code in (401, 403):
                    raise ErrorKonfigurasiAI("Groq API key tidak valid.")
                if resp.status_code >= 500:
                    raise ErrorKoneksiAI(f"Server Groq LLM error ({resp.status_code}).")
                if resp.status_code >= 400:
                    if jsonMode and "response_format" in resp.text:
                        payload.pop("response_format", None)
                        resp = await client.post(
                            "https://api.groq.com/openai/v1/chat/completions",
                            headers={
                                "Authorization": f"Bearer {apiKey}",
                                "Content-Type": "application/json",
                            },
                            json=payload,
                        )
                        if resp.status_code < 400:
                            data = resp.json()
                            return data["choices"][0]["message"]["content"]
                    raise ErrorKoneksiAI(f"Groq LLM error ({resp.status_code}): {resp.text[:250]}")

                data = resp.json()
                return data["choices"][0]["message"]["content"]
        finally:
            if tutupClient:
                await client.aclose()

        raise errorTerakhir or ErrorKonfigurasiAI("Tidak ada model Groq LLM yang tersedia.")

    async def panggilGemini(
        self,
        systemPrompt: str,
        userPrompt: str,
        jsonMode: bool = False,
        temperature: float = 0.2,
    ) -> str:
        cfg = self._ambilConfig()
        apiKey = cfg.geminiApiKey.strip()
        if not apiKey:
            raise ErrorKonfigurasiAI("Gemini API key belum diisi di Pengaturan.")

        kandidatModel = list(
            dict.fromkeys(
                [
                    cfg.geminiFinalModel or "gemini-3.8-flash",
                    "gemini-3.8-flash",
                    "gemini-2.5-flash",
                    "gemini-2.5-flash-lite",
                ]
            )
        )

        tutupClient = self._httpClientEksternal is None
        client = self._buatClient(timeoutDetik=150.0)
        errorTerakhir: Exception | None = None
        try:
            for model in kandidatModel:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                genConfig: dict[str, Any] = {"temperature": temperature}
                if jsonMode:
                    genConfig["responseMimeType"] = "application/json"

                payload = {
                    "systemInstruction": {"parts": [{"text": systemPrompt}]},
                    "contents": [{"role": "user", "parts": [{"text": userPrompt}]}],
                    "generationConfig": genConfig,
                }
                try:
                    # kirim api key lewat header agar tidak pernah muncul di URL log
                    resp = await client.post(
                        url,
                        headers={
                            "x-goog-api-key": apiKey,
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                except httpx.HTTPError as exc:
                    raise ErrorKoneksiAI(f"Gagal terhubung ke Gemini API: {exc}") from exc

                if resp.status_code == 404:
                    errorTerakhir = ErrorKonfigurasiAI(f"Model Gemini {model} tidak ditemukan.")
                    continue
                if resp.status_code == 429:
                    raise ErrorRateLimit(
                        "Gemini API rate limit tercapai.",
                        retryAfter=_parseRetryAfter(resp.headers),
                    )
                if resp.status_code in (401, 403):
                    raise ErrorKonfigurasiAI("Gemini API key tidak valid atau akses ditolak.")
                if resp.status_code >= 500:
                    raise ErrorKoneksiAI(f"Server Gemini API error ({resp.status_code}).")
                if resp.status_code >= 400:
                    raise ErrorKoneksiAI(f"Gemini API error ({resp.status_code}): {resp.text[:250]}")

                data = resp.json()
                kandidat = data.get("candidates") or []
                if not kandidat:
                    raise ErrorKoneksiAI("Gemini tidak mengembalikan jawaban.")
                bagian = kandidat[0].get("content", {}).get("parts", [])
                teks = "".join(str(p.get("text", "")) for p in bagian).strip()
                if not teks:
                    raise ErrorKoneksiAI("Jawaban Gemini kosong.")
                return teks
        finally:
            if tutupClient:
                await client.aclose()

        raise errorTerakhir or ErrorKonfigurasiAI("Tidak ada model Gemini yang tersedia.")

    async def tesKoneksiGroq(self) -> dict[str, Any]:
        cfg = self._ambilConfig()
        apiKey = cfg.groqApiKey.strip()
        if not apiKey:
            return {"ok": False, "pesan": "Groq API key masih kosong."}
        try:
            teks = await self.panggilGroqChat(
                "Jawab singkat.",
                "Balas dengan kata: OK",
                jsonMode=False,
                temperature=0.0,
            )
            return {
                "ok": True,
                "pesan": f"Koneksi Groq aktif (STT: {cfg.groqSttModel}, Live LLM: {cfg.groqLiveModel}).",
                "respon": teks[:40],
            }
        except Exception as exc:
            return {"ok": False, "pesan": str(exc)}

    async def tesKoneksiGemini(self) -> dict[str, Any]:
        cfg = self._ambilConfig()
        apiKey = cfg.geminiApiKey.strip()
        if not apiKey:
            return {"ok": False, "pesan": "Gemini API key masih kosong."}
        try:
            teks = await self.panggilGemini(
                "Jawab singkat.",
                "Balas dengan kata: OK",
                jsonMode=False,
                temperature=0.0,
            )
            return {
                "ok": True,
                "pesan": f"Koneksi Gemini aktif (Model: {cfg.geminiFinalModel}).",
                "respon": teks[:40],
            }
        except Exception as exc:
            return {"ok": False, "pesan": str(exc)}
