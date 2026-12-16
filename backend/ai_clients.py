from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Callable
import httpx

from backend.config import KonfigurasiApp

logger = logging.getLogger(__name__)


class ErrorKonfigurasiAI(Exception):
    pass


class ErrorRateLimit(Exception):
    def __init__(self, pesan: str, retryAfter: float | None = None) -> None:
        super().__init__(pesan)
        self.retryAfter = retryAfter


class ErrorKoneksiAI(Exception):
    def __init__(self, pesan: str, jaringanPutus: bool = False) -> None:
        super().__init__(pesan)
        self.jaringanPutus = jaringanPutus


def _kirimProgres(
    onProgres: Callable[[dict[str, Any]], None] | None,
    **info: Any,
) -> None:
    if onProgres is None:
        return
    try:
        onProgres(dict(info))
    except Exception:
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
        timeoutDetik: float = 60.0,
        onProgres: Callable[[dict[str, Any]], None] | None = None,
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
        client = self._buatClient(timeoutDetik=timeoutDetik)
        errorTerakhir: Exception | None = None
        errorRateLimit: ErrorRateLimit | None = None
        adaNonRateLimitError = False

        def ekstrakTeksGroq(respObj: httpx.Response) -> str:
            try:
                data = respObj.json()
                return str(data["choices"][0]["message"]["content"] or "").strip()
            except (ValueError, KeyError, IndexError, TypeError):
                return ""

        async def kirimRequestGroq(model: str, body: dict[str, Any]) -> httpx.Response | None:
            nonlocal errorTerakhir, adaNonRateLimitError
            try:
                return await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {apiKey}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                logger.warning("Koneksi Groq (%s) putus: %s", model, exc)
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="groq",
                    model=model,
                    pesan=f"Koneksi ke Groq ({model}) terputus.",
                )
                raise ErrorKoneksiAI(
                    f"Gagal terhubung ke Groq LLM ({model}): {exc}",
                    jaringanPutus=True,
                ) from exc
            except httpx.TimeoutException:
                logger.warning("Groq (%s) timeout setelah %d detik.", model, int(timeoutDetik))
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="groq",
                    model=model,
                    pesan=f"Groq ({model}) timeout setelah {int(timeoutDetik)} detik, mencoba model cadangan...",
                )
                errorTerakhir = ErrorKoneksiAI(
                    f"Groq ({model}) timeout setelah {int(timeoutDetik)} detik."
                )
                adaNonRateLimitError = True
                return None
            except httpx.HTTPError as exc:
                logger.warning("Error HTTP Groq (%s): %s", model, exc)
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="groq",
                    model=model,
                    pesan=f"Groq ({model}) gagal terhubung, mencoba model cadangan...",
                )
                errorTerakhir = ErrorKoneksiAI(f"Gagal terhubung ke Groq LLM ({model}): {exc}")
                adaNonRateLimitError = True
                return None

        try:
            for model in kandidatModel:
                _kirimProgres(
                    onProgres,
                    tahap="coba_model",
                    provider="groq",
                    model=model,
                    pesan=f"Mencoba Groq ({model})...",
                )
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

                resp = await kirimRequestGroq(model, payload)
                if resp is None:
                    continue

                if resp.status_code in (401, 403):
                    raise ErrorKonfigurasiAI("Groq API key tidak valid.")

                if resp.status_code == 400 and jsonMode:
                    # lepas response_format untuk semua 400 agar json_validate_failed ikut tertangani
                    logger.warning("Groq (%s) menolak mode JSON (400), mencoba ulang tanpa mode JSON ketat.", model)
                    _kirimProgres(
                        onProgres,
                        tahap="retry_json",
                        provider="groq",
                        model=model,
                        pesan=f"Groq ({model}) menolak mode JSON (400), mencoba ulang tanpa mode JSON ketat...",
                    )
                    payload.pop("response_format", None)
                    respRetry = await kirimRequestGroq(model, payload)
                    if respRetry is None:
                        continue
                    resp = respRetry
                    if resp.status_code in (401, 403):
                        raise ErrorKonfigurasiAI("Groq API key tidak valid.")

                if resp.status_code == 404:
                    logger.info("Model Groq %s tidak tersedia (404).", model)
                    errorTerakhir = ErrorKonfigurasiAI(f"Model Groq {model} tidak tersedia.")
                    continue
                if resp.status_code == 429:
                    retryAfter = _parseRetryAfter(resp.headers)
                    err429 = ErrorRateLimit(
                        f"Groq LLM ({model}) rate limit tercapai.",
                        retryAfter=retryAfter,
                    )
                    logger.warning("Groq (%s) rate limit (429).", model)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="groq",
                        model=model,
                        pesan=f"Groq ({model}) mencapai batas rate limit (429), mencoba model cadangan...",
                    )
                    if errorRateLimit is None or (
                        retryAfter is not None
                        and (errorRateLimit.retryAfter is None or retryAfter < errorRateLimit.retryAfter)
                    ):
                        errorRateLimit = err429
                    errorTerakhir = err429
                    continue
                if resp.status_code >= 500:
                    logger.warning("Server Groq (%s) bermasalah (%d).", model, resp.status_code)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="groq",
                        model=model,
                        pesan=f"Groq ({model}) gagal ({resp.status_code}), mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(
                        f"Server Groq ({model}) bermasalah ({resp.status_code})."
                    )
                    adaNonRateLimitError = True
                    continue
                if resp.status_code >= 400:
                    logger.warning("Groq (%s) error %d: %s", model, resp.status_code, resp.text[:200])
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="groq",
                        model=model,
                        pesan=f"Groq ({model}) gagal ({resp.status_code}), mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(
                        f"Groq ({model}) error ({resp.status_code}): {resp.text[:250]}"
                    )
                    adaNonRateLimitError = True
                    continue

                teks = ekstrakTeksGroq(resp)
                if not teks:
                    logger.warning("Jawaban Groq (%s) kosong atau tidak valid.", model)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="groq",
                        model=model,
                        pesan=f"Jawaban Groq ({model}) kosong, mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(
                        f"Jawaban Groq ({model}) kosong atau tidak valid."
                    )
                    adaNonRateLimitError = True
                    continue
                return teks
        finally:
            if tutupClient:
                await client.aclose()

        if errorRateLimit is not None and not adaNonRateLimitError:
            raise errorRateLimit
        raise errorTerakhir or ErrorKonfigurasiAI("Tidak ada model Groq LLM yang tersedia.")

    async def panggilGemini(
        self,
        systemPrompt: str,
        userPrompt: str,
        jsonMode: bool = False,
        temperature: float = 0.2,
        timeoutDetik: float = 60.0,
        onProgres: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        cfg = self._ambilConfig()
        apiKey = cfg.geminiApiKey.strip()
        if not apiKey:
            raise ErrorKonfigurasiAI("Gemini API key belum diisi di Pengaturan.")

        kandidatModel = list(
            dict.fromkeys(
                [
                    cfg.geminiFinalModel or "gemini-3.8-flash",
                    "gemini-4-hydrogen",
                    "gemini-3.5-flash-lite",
                    "gemini-3.1-flash-lite",
                ]
            )
        )

        tutupClient = self._httpClientEksternal is None
        client = self._buatClient(timeoutDetik=timeoutDetik)
        errorTerakhir: Exception | None = None
        errorRateLimit: ErrorRateLimit | None = None
        adaNonRateLimitError = False

        def ekstrakTeksGemini(respObj: httpx.Response) -> str:
            try:
                data = respObj.json()
                kandidat = data.get("candidates") or []
                if not kandidat:
                    return ""
                bagian = kandidat[0].get("content", {}).get("parts", [])
                return "".join(str(p.get("text", "")) for p in bagian).strip()
            except (ValueError, KeyError, IndexError, TypeError):
                return ""

        async def kirimRequestGemini(model: str, url: str, body: dict[str, Any]) -> httpx.Response | None:
            nonlocal errorTerakhir, adaNonRateLimitError
            try:
                # kirim api key lewat header agar tidak pernah muncul di URL log
                return await client.post(
                    url,
                    headers={
                        "x-goog-api-key": apiKey,
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                logger.warning("Koneksi Gemini (%s) putus: %s", model, exc)
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="gemini",
                    model=model,
                    pesan=f"Koneksi ke Gemini ({model}) terputus.",
                )
                raise ErrorKoneksiAI(
                    f"Gagal terhubung ke Gemini API ({model}): {exc}",
                    jaringanPutus=True,
                ) from exc
            except httpx.TimeoutException:
                logger.warning("Gemini (%s) timeout setelah %d detik.", model, int(timeoutDetik))
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="gemini",
                    model=model,
                    pesan=f"Gemini ({model}) timeout setelah {int(timeoutDetik)} detik, mencoba model cadangan...",
                )
                errorTerakhir = ErrorKoneksiAI(
                    f"Gemini ({model}) timeout setelah {int(timeoutDetik)} detik."
                )
                adaNonRateLimitError = True
                return None
            except httpx.HTTPError as exc:
                logger.warning("Error HTTP Gemini (%s): %s", model, exc)
                _kirimProgres(
                    onProgres,
                    tahap="fallback",
                    provider="gemini",
                    model=model,
                    pesan=f"Gemini ({model}) gagal terhubung, mencoba model cadangan...",
                )
                errorTerakhir = ErrorKoneksiAI(f"Gagal terhubung ke Gemini API ({model}): {exc}")
                adaNonRateLimitError = True
                return None

        try:
            for model in kandidatModel:
                _kirimProgres(
                    onProgres,
                    tahap="coba_model",
                    provider="gemini",
                    model=model,
                    pesan=f"Mencoba Gemini ({model})...",
                )
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                genConfig: dict[str, Any] = {"temperature": temperature}
                if jsonMode:
                    genConfig["responseMimeType"] = "application/json"

                payload = {
                    "systemInstruction": {"parts": [{"text": systemPrompt}]},
                    "contents": [{"role": "user", "parts": [{"text": userPrompt}]}],
                    "generationConfig": genConfig,
                }

                resp = await kirimRequestGemini(model, url, payload)
                if resp is None:
                    continue

                if resp.status_code in (401, 403):
                    raise ErrorKonfigurasiAI("Gemini API key tidak valid atau akses ditolak.")

                if resp.status_code == 400 and jsonMode:
                    logger.warning("Gemini (%s) menolak mode JSON (400), mencoba ulang tanpa mode JSON ketat.", model)
                    _kirimProgres(
                        onProgres,
                        tahap="retry_json",
                        provider="gemini",
                        model=model,
                        pesan=f"Gemini ({model}) menolak mode JSON (400), mencoba ulang tanpa mode JSON ketat...",
                    )
                    genConfig.pop("responseMimeType", None)
                    respRetry = await kirimRequestGemini(model, url, payload)
                    if respRetry is None:
                        continue
                    resp = respRetry
                    if resp.status_code in (401, 403):
                        raise ErrorKonfigurasiAI("Gemini API key tidak valid atau akses ditolak.")

                if resp.status_code == 404:
                    logger.info("Model Gemini %s tidak ditemukan (404).", model)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="gemini",
                        model=model,
                        pesan=f"Model Gemini ({model}) tidak ditemukan (404), mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKonfigurasiAI(f"Model Gemini {model} tidak ditemukan.")
                    continue
                if resp.status_code == 429:
                    retryAfter = _parseRetryAfter(resp.headers)
                    err429 = ErrorRateLimit(
                        f"Gemini API ({model}) rate limit tercapai.",
                        retryAfter=retryAfter,
                    )
                    logger.warning("Gemini (%s) rate limit (429).", model)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="gemini",
                        model=model,
                        pesan=f"Gemini ({model}) mencapai batas rate limit (429), mencoba model cadangan...",
                    )
                    if errorRateLimit is None or (
                        retryAfter is not None
                        and (errorRateLimit.retryAfter is None or retryAfter < errorRateLimit.retryAfter)
                    ):
                        errorRateLimit = err429
                    errorTerakhir = err429
                    continue
                if resp.status_code >= 500:
                    logger.warning("Server Gemini (%s) bermasalah (%d).", model, resp.status_code)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="gemini",
                        model=model,
                        pesan=f"Gemini ({model}) gagal ({resp.status_code}), mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(
                        f"Server Gemini ({model}) bermasalah ({resp.status_code})."
                    )
                    adaNonRateLimitError = True
                    continue
                if resp.status_code >= 400:
                    logger.warning("Gemini (%s) error %d: %s", model, resp.status_code, resp.text[:200])
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="gemini",
                        model=model,
                        pesan=f"Gemini ({model}) gagal ({resp.status_code}), mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(
                        f"Gemini ({model}) error ({resp.status_code}): {resp.text[:250]}"
                    )
                    adaNonRateLimitError = True
                    continue

                teks = ekstrakTeksGemini(resp)
                if not teks:
                    logger.warning("Jawaban Gemini (%s) kosong atau kandidat tidak ada.", model)
                    _kirimProgres(
                        onProgres,
                        tahap="fallback",
                        provider="gemini",
                        model=model,
                        pesan=f"Jawaban Gemini ({model}) kosong, mencoba model cadangan...",
                    )
                    errorTerakhir = ErrorKoneksiAI(f"Jawaban Gemini ({model}) kosong.")
                    adaNonRateLimitError = True
                    continue
                return teks
        finally:
            if tutupClient:
                await client.aclose()

        if errorRateLimit is not None and not adaNonRateLimitError:
            raise errorRateLimit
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
