import json
import httpx
import pytest

from backend.gdocs_exporter import PengirimGoogleDocs, _validasiDocUrl


@pytest.mark.asyncio
async def test_kirim_google_docs_dengan_302_redirect_dan_revisi(configUji):
    payloadDiterima: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            nonlocal payloadDiterima
            payloadDiterima = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                302,
                headers={"Location": "https://script.googleusercontent.com/macros/echo?user=1"},
            )
        return httpx.Response(
            200,
            json={
                "ok": True,
                "docId": "doc_12345",
                "docUrl": "https://docs.google.com/document/d/doc_12345/edit",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        exporter = PengirimGoogleDocs(lambda: configUji, httpClient=client)
        hasil = await exporter.kirimKeGoogleDocs(
            sesi={
                "judul": "Kuliah Basis Data",
                "mulai_pada": "2026-12-13T09:00:00+07:00",
                "durasi_detik": 3600,
                "daftar_peserta_json": '["Dosen", "M. Rafly Saputra"]',
                "meet_url": "https://meet.google.com/abc-defg-hij",
                "gdocs_revisi": 1,
            },
            dataRangkuman={"ringkasanSingkat": "Membahas normalisasi BCNF."},
            daftarSegmen=[{"mulai_ms": 1000, "nama_pembicara": "Dosen", "teks": "BCNF mencegah anomali."}],
            mode="create",
        )

    assert hasil["ok"] is True
    assert hasil["docId"] == "doc_12345"
    assert "(Revisi 2)" in payloadDiterima["namaFile"]
    assert payloadDiterima["secret"] == configUji.gdocsWebhookSecret


@pytest.mark.asyncio
async def test_gagal_html_atau_secret_salah(configUji):
    def handlerHtml(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>Sign in</body></html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerHtml), follow_redirects=False) as client:
        exporter = PengirimGoogleDocs(lambda: configUji, httpClient=client)
        hasil = await exporter.tesKoneksiGoogleDocs()
        assert hasil["ok"] is False
        assert "Anyone" in hasil["pesan"]


@pytest.mark.asyncio
async def test_blokir_ssrf_redirect_asing_dan_javascript_doc_url(configUji):
    cfgBuruk = configUji.model_construct(
        gdocsWebhookUrl="http://127.0.0.1:8765/api/health",
        gdocsWebhookSecret="rahasia",
    )
    exporterBuruk = PengirimGoogleDocs(lambda: cfgBuruk)
    resSsrf = await exporterBuruk.tesKoneksiGoogleDocs()
    assert resSsrf["ok"] is False
    assert "script.google.com" in resSsrf["pesan"]

    def handlerRedirectAsing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerRedirectAsing), follow_redirects=False) as client:
        expRedir = PengirimGoogleDocs(lambda: configUji, httpClient=client)
        resRedir = await expRedir.tesKoneksiGoogleDocs()
        assert resRedir["ok"] is False
        assert "domain tidak tepercaya" in resRedir["pesan"]

    def handlerXssDocUrl(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "docId": "x", "docUrl": "javascript:alert(1)"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handlerXssDocUrl), follow_redirects=False) as client:
        expXss = PengirimGoogleDocs(lambda: configUji, httpClient=client)
        resXss = await expXss.tesKoneksiGoogleDocs(buatDokumenTes=True)
        assert resXss["ok"] is False
        assert "tidak valid" in resXss["pesan"]


def test_validasi_doc_url_tolak_breakout_dan_spasi():
    urlSah = "https://docs.google.com/document/d/doc_12345/edit"
    assert _validasiDocUrl(urlSah) == urlSah
    assert _validasiDocUrl("") == ""

    for buruk in (
        'https://docs.google.com/document/d/x" onclick="alert(1)',
        "https://docs.google.com/document/d/x' onmouseover='alert(1)",
        "https://docs.google.com/document/d/x <script>",
        "https://docs.google.com/document/d/x y",
    ):
        with pytest.raises(ValueError):
            _validasiDocUrl(buruk)
