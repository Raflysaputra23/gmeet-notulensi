from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from backend.ai_clients import (
    ErrorKoneksiAI,
    ErrorKonfigurasiAI,
    ErrorRateLimit,
    KlienAI,
)
from backend.config import KonfigurasiApp
from backend.database import DatabaseNotulen, waktuSekarangIso

logger = logging.getLogger(__name__)


def _adalahErrorFatalTanpaUlang(exc: Exception) -> bool:
    return isinstance(exc, ErrorKonfigurasiAI) or (
        isinstance(exc, ErrorKoneksiAI) and bool(getattr(exc, "jaringanPutus", False))
    )


def _kirimProgresAman(
    onProgres: Callable[[dict[str, Any]], None] | None,
    info: dict[str, Any],
) -> None:
    if onProgres is None:
        return
    try:
        onProgres(dict(info))
    except Exception:
        pass


def formatTimestamp(ms: int) -> str:
    totalDetik = max(0, int(ms // 1000))
    jam = totalDetik // 3600
    menit = (totalDetik % 3600) // 60
    detik = totalDetik % 60
    if jam > 0:
        return f"{jam:02d}:{menit:02d}:{detik:02d}"
    return f"{menit:02d}:{detik:02d}"


def ekstrakJsonDariTeks(teks: str) -> dict[str, Any]:
    bersih = teks.strip()
    if bersih.startswith("```"):
        bersih = re.sub(r"^```(?:json)?\s*", "", bersih)
        bersih = re.sub(r"\s*```$", "", bersih).strip()
    try:
        data = json.loads(bersih)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    awal = bersih.find("{")
    akhir = bersih.rfind("}")
    if awal != -1 and akhir > awal:
        try:
            data = json.loads(bersih[awal : akhir + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    raise ValueError("Respon AI tidak berisi objek JSON yang valid.")


def _buatSlugAman(judul: str) -> str:
    teks = re.sub(r"[^a-zA-Z0-9]+", "-", judul.lower()).strip("-")
    return (teks[:50] or "meeting")


def renderMarkdownNotulen(
    sesi: dict[str, Any],
    dataRangkuman: dict[str, Any],
    daftarSegmen: list[dict[str, Any]],
) -> str:
    judul = str(sesi.get("judul") or "Notulen Meeting")
    mulaiPada = str(sesi.get("mulai_pada") or "-")
    durasiDetik = int(sesi.get("durasi_detik") or 0)
    menitDurasi = max(1, round(durasiDetik / 60)) if durasiDetik > 0 else 0
    meetUrl = str(sesi.get("meet_url") or "-")
    try:
        peserta = json.loads(sesi.get("daftar_peserta_json") or "[]")
    except json.JSONDecodeError:
        peserta = []

    baris: list[str] = [
        f"# {judul}",
        "",
        f"- **Waktu Mulai:** {mulaiPada}",
        f"- **Durasi:** {menitDurasi} menit ({durasiDetik} detik)" if durasiDetik else "- **Durasi:** -",
        f"- **Peserta Terdeteksi:** {', '.join(peserta) if peserta else '-'}",
        f"- **Tautan Meeting:** {meetUrl}",
        "",
        "## Ringkasan Singkat (TL;DR)",
        str(dataRangkuman.get("ringkasanSingkat") or "Belum ada ringkasan."),
        "",
        "## Info Penting, Tugas & Deadline",
    ]

    infoPenting = dataRangkuman.get("infoPenting") or []
    if infoPenting:
        for item in infoPenting:
            if not isinstance(item, dict):
                teks = str(item or "").strip()
                if teks:
                    baris.append(f"- {teks}")
                continue
            kategori = str(item.get("kategori") or "penting").upper()
            waktu = str(item.get("waktuLabel") or "00:00")
            pembicara = str(item.get("namaPembicara") or "Pembicara")
            isi = str(item.get("isi") or "").strip()
            if isi:
                baris.append(f"- **[{kategori}] ({waktu}, {pembicara}):** {isi}")
    else:
        baris.append("- Tidak ada tugas atau pengumuman khusus yang terdeteksi.")

    baris.extend(["", "## Rangkuman Materi Lengkap per Topik"])
    topikList = dataRangkuman.get("topikMateri") or []
    if topikList:
        for idx, topik in enumerate(topikList, start=1):
            if not isinstance(topik, dict):
                teks = str(topik or "").strip()
                if teks:
                    baris.append(f"### {idx}. {teks}")
                    baris.append("")
                continue
            judulTopik = str(topik.get("judul") or f"Topik {idx}")
            rentang = str(topik.get("rentangWaktu") or "-")
            baris.append(f"### {idx}. {judulTopik} ({rentang})")
            penjelasan = str(topik.get("penjelasan") or "").strip()
            if penjelasan:
                baris.append(penjelasan)
            for poin in topik.get("poinKunci") or []:
                baris.append(f"- {poin}")
            baris.append("")
    else:
        baris.append("- Tidak ada topik materi yang terekam.")
        baris.append("")

    baris.append("## Konsep, Istilah & Contoh Penting")
    konsepList = dataRangkuman.get("konsepIstilah") or []
    if konsepList:
        for item in konsepList:
            if not isinstance(item, dict):
                teks = str(item or "").strip()
                if teks:
                    baris.append(f"- {teks}")
                continue
            istilah = str(item.get("istilah") or "").strip()
            penjelasan = str(item.get("penjelasan") or "").strip()
            if istilah:
                baris.append(f"- **{istilah}:** {penjelasan}")
    else:
        baris.append("- Tidak ada istilah khusus yang dicatat.")

    baris.extend(["", "## Tanya Jawab & Diskusi Penting"])
    diskusiList = dataRangkuman.get("diskusiTanyaJawab") or []
    if diskusiList:
        for item in diskusiList:
            if not isinstance(item, dict):
                teks = str(item or "").strip()
                if teks:
                    baris.append(f"- {teks}")
                continue
            penanya = str(item.get("penanya") or "Peserta")
            penjawab = str(item.get("penjawab") or "Pemateri")
            waktu = str(item.get("waktu") or "-")
            pertanyaan = str(item.get("pertanyaan") or "").strip()
            jawaban = str(item.get("jawaban") or "").strip()
            baris.append(f"- **[{waktu}] {penanya} -> {penjawab}**")
            if pertanyaan:
                baris.append(f"  - Poin/Pertanyaan: {pertanyaan}")
            if jawaban:
                baris.append(f"  - Tanggapan/Kesimpulan: {jawaban}")
    else:
        baris.append("- Tidak ada sesi tanya jawab atau diskusi yang terekam.")

    baris.extend(["", "## Tindak Lanjut"])
    tindakList = dataRangkuman.get("tindakLanjut") or []
    if tindakList:
        for item in tindakList:
            baris.append(f"- {item}")
    else:
        baris.append("- Tidak ada tindak lanjut tambahan.")

    baris.extend(["", "## Lampiran: Transkrip Lengkap Bertimestamp"])
    if daftarSegmen:
        for seg in daftarSegmen:
            ts = formatTimestamp(int(seg.get("mulai_ms") or 0))
            nama = str(seg.get("nama_pembicara") or "Pembicara")
            teks = str(seg.get("teks") or "").strip()
            if teks:
                baris.append(f"- **[{ts}] {nama}:** {teks}")
    else:
        baris.append("- Transkrip kosong.")

    return "\n".join(baris).strip() + "\n"


def _normalisasiItemCatchup(item: Any, adalahInfo: bool = False) -> str:
    if isinstance(item, dict):
        if adalahInfo:
            isi = str(
                item.get("isi") or item.get("teks") or item.get("deskripsi") or ""
            ).strip()
            kategori = str(item.get("kategori") or "").strip().upper()
            waktu = str(item.get("waktuLabel") or item.get("waktu") or "").strip()
            pembicara = str(
                item.get("namaPembicara") or item.get("pembicara") or ""
            ).strip()
            if isi:
                awalan: list[str] = []
                if kategori:
                    awalan.append(f"[{kategori}]")
                infoMeta = ", ".join(p for p in (waktu, pembicara) if p)
                if infoMeta:
                    awalan.append(f"({infoMeta})")
                return f"{' '.join(awalan)}: {isi}" if awalan else isi
        else:
            teks = str(
                item.get("poin")
                or item.get("teks")
                or item.get("isi")
                or item.get("judul")
                or ""
            ).strip()
            if teks:
                return teks
        return " - ".join(
            str(v).strip() for v in item.values() if isinstance(v, str) and v.strip()
        )
    return str(item or "").strip()


class PerangkumNotulen:
    def __init__(
        self,
        db: DatabaseNotulen,
        klienAI: KlienAI,
        ambilConfig: Callable[[], KonfigurasiApp],
        folderNotes: Path,
        jedaMapReduceDetik: float = 8.0,
        jedaRetryFinalDetik: float = 10.0,
        maksPercobaanFinal: int = 2,
    ) -> None:
        self._db = db
        self._klienAI = klienAI
        self._ambilConfig = ambilConfig
        self._folderNotes = Path(folderNotes)
        self._folderNotes.mkdir(parents=True, exist_ok=True)
        self._jedaMapReduceDetik = jedaMapReduceDetik
        self._jedaRetryFinalDetik = jedaRetryFinalDetik
        self._maksPercobaanFinal = max(1, int(maksPercobaanFinal))

    async def _panggilLiveLlm(self, systemPrompt: str, userPrompt: str) -> str:
        # utamakan Groq LLM untuk live catch-up agar kuota harian Gemini hemat untuk final summary
        try:
            return await self._klienAI.panggilGroqChat(
                systemPrompt,
                userPrompt,
                jsonMode=True,
                temperature=0.2,
                timeoutDetik=30.0,
            )
        except Exception:
            return await self._klienAI.panggilGemini(
                systemPrompt,
                userPrompt,
                jsonMode=True,
                temperature=0.2,
                timeoutDetik=30.0,
            )

    async def _panggilFinalLlm(
        self,
        systemPrompt: str,
        userPrompt: str,
        onProgres: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        return await self._klienAI.panggilGemini(
            systemPrompt,
            userPrompt,
            jsonMode=True,
            temperature=0.15,
            timeoutDetik=150.0,
            onProgres=onProgres,
        )

    async def buatLiveCatchup(self, sessionId: str) -> dict[str, Any] | None:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            return None

        ringkasanLama = self._db.ambilLiveSummaries(sessionId)
        lastSegmentId = (
            int(ringkasanLama[-1]["sampai_segment_id"]) if ringkasanLama else 0
        )
        segmenBaru = self._db.ambilTranskripSesi(sessionId, setelahSegmentId=lastSegmentId)
        if not segmenBaru:
            return None

        totalKata = sum(len(str(s["teks"]).split()) for s in segmenBaru)
        if totalKata < 15:
            return None

        waktuMulai = formatTimestamp(int(segmenBaru[0]["mulai_ms"]))
        waktuSelesai = formatTimestamp(int(segmenBaru[-1]["selesai_ms"]))
        rentangDefault = f"{waktuMulai} - {waktuSelesai}"

        teksTranskrip = "\n".join(
            f"[{formatTimestamp(int(s['mulai_ms']))}] {s['nama_pembicara']}: {s['teks']}"
            for s in segmenBaru
        )
        konteksSebelumnya = (
            " | ".join(r["topik"] for r in ringkasanLama[-3:])
            if ringkasanLama
            else "Awal sesi"
        )

        systemPrompt = (
            "Anda adalah notulis akademik & meeting profesional berbahasa Indonesia. "
            "Tugas Anda membuat ringkasan live catch-up singkat, padat, runtut, akurat, dan mudah dipahami hanya dari transkrip yang diberikan. "
            "Transkrip berasal dari Speech-to-Text campuran Indonesia-Inggris; jika ada salah eja fonetik pada istilah teknis, perintah, atau nama produk yang jelas dari konteksnya, langsung tuliskan istilah yang benar secara bersih tanpa mengutip typo transkripnya, dan jangan menebak bila konteks meragukan. "
            "Abaikan filler lisan, potongan suara rusak yang tidak bermakna, serta pengulangan/pantulan duplikat. "
            "ATURAN KETAT: JANGAN mengarang atau menambah fakta, penjelasan dari pengetahuan luar AI, angka, atau tugas yang tidak dibahas di transkrip. "
            "Pertahankan istilah teknis bahasa Inggris apa adanya dan sertakan nama pembicara jika ada diskusi atau tugas. "
            "Keluarkan HANYA objek JSON valid dengan format persis: "
            '{"rentangWaktu": "MM:SS - MM:SS", "topik": "judul singkat topik", '
            '"poinRingkas": ["poin 1", "poin 2"], '
            '"infoPenting": [{"kategori": "tugas|deadline|ujian|pengumuman|penting", '
            '"waktuLabel": "MM:SS", "namaPembicara": "Nama", "isi": "detail jelas"}]}'
        )
        userPrompt = (
            f"Judul Meeting: {sesi['judul']}\n"
            f"Topik Sebelumnya: {konteksSebelumnya}\n"
            f"Rentang Waktu: {rentangDefault}\n\n"
            f"Transkrip Baru:\n{teksTranskrip}"
        )

        mentah = await self._panggilLiveLlm(systemPrompt, userPrompt)
        parsed = ekstrakJsonDariTeks(mentah)

        rentang = str(parsed.get("rentangWaktu") or rentangDefault)
        topik = str(parsed.get("topik") or "Pembahasan Lanjutan")
        poinList = [str(p).strip() for p in (parsed.get("poinRingkas") or []) if str(p).strip()]
        if not poinList:
            poinList = ["Pembahasan berlanjut sesuai transkrip."]

        sampaiId = int(segmenBaru[-1]["id"])
        liveObj = self._db.tambahLiveSummary(
            sessionId, rentang, topik, poinList, sampaiId
        )

        alertsBaru = self._db.tambahImportantAlerts(
            sessionId, list(parsed.get("infoPenting") or [])
        )
        return {"liveSummary": liveObj, "importantAlerts": alertsBaru}

    async def _panggilGroqDenganRetry(
        self,
        systemPrompt: str,
        userPrompt: str,
        jsonMode: bool = False,
        onProgres: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        for percobaan in range(3):
            try:
                return await self._klienAI.panggilGroqChat(
                    systemPrompt,
                    userPrompt,
                    jsonMode=jsonMode,
                    temperature=0.15,
                    timeoutDetik=60.0,
                    onProgres=onProgres,
                )
            except ErrorRateLimit as exc:
                if percobaan == 2:
                    raise
                jeda = exc.retryAfter or max(15.0, self._jedaMapReduceDetik)
                _kirimProgresAman(
                    onProgres,
                    {
                        "tahap": "retry_rate_limit",
                        "provider": "groq",
                        "pesan": f"Kuota Groq penuh (429), menunggu {int(jeda)} detik sebelum mencoba ulang ({percobaan + 2}/3)...",
                    },
                )
                await asyncio.sleep(jeda)
        raise RuntimeError("Gagal memanggil Groq LLM.")

    async def _mapReduceGroqFallback(
        self,
        judul: str,
        barisTranskrip: list[str],
        onProgres: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        # fallback darurat jika Gemini tidak tersedia agar transkrip panjang tetap terangkum utuh
        potongan: list[str] = []
        buffer: list[str] = []
        panjangSaatIni = 0
        for baris in barisTranskrip:
            if panjangSaatIni + len(baris) > 8000 and buffer:
                potongan.append("\n".join(buffer))
                buffer = []
                panjangSaatIni = 0
            buffer.append(baris)
            panjangSaatIni += len(baris)
        if buffer:
            potongan.append("\n".join(buffer))

        systemAkhir = self._systemPromptFinal()

        async def _susunJsonAkhir(userAkhir: str) -> dict[str, Any]:
            mentah = await self._panggilGroqDenganRetry(
                systemAkhir,
                userAkhir,
                jsonMode=True,
                onProgres=onProgres,
            )
            try:
                return ekstrakJsonDariTeks(mentah)
            except ValueError:
                _kirimProgresAman(
                    onProgres,
                    {
                        "tahap": "retry_json",
                        "provider": "groq",
                        "pesan": "Format jawaban Groq bukan JSON valid, mencoba ulang 1x dengan penekanan JSON...",
                    },
                )
                systemTegas = (
                    systemAkhir
                    + " PENTING: Keluarkan HANYA satu objek JSON valid diawali { dan diakhiri } tanpa teks pengantar atau penutup."
                )
                mentahUlang = await self._panggilGroqDenganRetry(
                    systemTegas,
                    userAkhir,
                    jsonMode=False,
                    onProgres=onProgres,
                )
                return ekstrakJsonDariTeks(mentahUlang)

        # gunakan 1-pass langsung bila muat satu potongan agar timestamp dan detail tidak terpangkas
        if len(potongan) <= 1:
            _kirimProgresAman(
                onProgres,
                {
                    "tahap": "groq_reduce",
                    "provider": "groq",
                    "pesan": "Groq menyusun rangkuman akhir langsung dari transkrip...",
                },
            )
            isiTunggal = potongan[0] if potongan else ""
            return await _susunJsonAkhir(
                f"Judul Meeting: {judul}\n\nTranskrip Lengkap Bertimestamp:\n{isiTunggal}"
            )

        ringkasanBagian: list[str] = []
        for idx, isi in enumerate(potongan, start=1):
            if idx > 1 and self._jedaMapReduceDetik > 0:
                await asyncio.sleep(self._jedaMapReduceDetik)
            _kirimProgresAman(
                onProgres,
                {
                    "tahap": "groq_map",
                    "provider": "groq",
                    "pesan": f"Groq merangkum bagian {idx}/{len(potongan)}...",
                },
            )
            teksBagian = await self._panggilGroqDenganRetry(
                "Rangkum bagian transkrip ini secara lengkap, runtut, dan mudah dipahami dalam bahasa Indonesia: "
                "luruskan salah eja fonetik Speech-to-Text pada istilah teknis atau nama produk yang jelas sesuai konteksnya tanpa mengutip typo mentah, "
                "abaikan filler atau potongan suara rusak yang tidak bermakna, JANGAN menambah fakta atau pengetahuan luar di luar pembahasan, "
                "pertahankan timestamp [MM:SS], semua detail materi, istilah teknis, "
                "nama pembicara diskusi (penanya dan penjawab), serta bedakan pekerjaan yang sudah selesai dengan tugas/deadline baru.",
                f"Judul: {judul}\nBagian {idx}/{len(potongan)}:\n{isi}",
                jsonMode=False,
                onProgres=onProgres,
            )
            ringkasanBagian.append(f"--- Bagian {idx} ---\n{teksBagian}")

        if len(potongan) > 0 and self._jedaMapReduceDetik > 0:
            await asyncio.sleep(self._jedaMapReduceDetik)
        gabungan = "\n\n".join(ringkasanBagian)
        _kirimProgresAman(
            onProgres,
            {
                "tahap": "groq_reduce",
                "provider": "groq",
                "pesan": "Groq menyusun rangkuman akhir dari semua bagian...",
            },
        )
        return await _susunJsonAkhir(
            f"Judul Meeting: {judul}\n\nRingkasan Lengkap Semua Bagian:\n{gabungan}"
        )

    def _systemPromptFinal(self) -> str:
        return (
            "Anda adalah notulis ahli berbahasa Indonesia yang sangat teliti. "
            "Buat rangkuman final yang RAPI, LENGKAP, TERSTRUKTUR, AKURAT, dan MUDAH DIPAHAMI "
            "agar pengguna yang sempat meninggalkan layar sebentar tidak ketinggalan satu pun materi, istilah penting, diskusi, ataupun tugas/deadline. "
            "ATURAN KETAT: "
            "1) Transkrip berasal dari Speech-to-Text campuran Indonesia-Inggris; jika ada salah eja fonetik pada istilah teknis, perintah, atau nama alat/produk yang jelas dari konteksnya, langsung tuliskan bentuk istilah yang benar secara bersih tanpa perlu mengutip typo transkripnya. Jika konteks tidak jelas atau meragukan, jangan menebak-nebak. "
            "2) Abaikan filler lisan, potongan kata rusak yang tidak bermakna, serta sisa pengulangan atau pantulan duplikat agar tidak masuk sebagai poin materi atau tugas palsu. "
            "3) Gunakan HANYA fakta yang benar-benar dibahas di transkrip. DILARANG KERAS mengarang atau menambahkan informasi, penjelasan dari pengetahuan luar AI, angka, jadwal, atau tugas/deadline yang tidak dibahas. "
            "4) Rapikan bahasa lisan yang terpotong-potong menjadi uraian bahasa Indonesia yang runtut, jelas, dan langsung pada inti agar mudah dipahami tanpa keluar dari konteks pembahasan. "
            "5) Jika ada sesi tanya jawab atau diskusi antar peserta, WAJIB sertakan nama pembicaranya sesuai label pada transkrip. "
            "Keluarkan HANYA objek JSON valid dengan struktur:\n"
            "{\n"
            '  "ringkasanSingkat": "Paragraf ringkas 3-5 kalimat gambaran menyeluruh",\n'
            '  "infoPenting": [{"kategori": "tugas|deadline|ujian|pengumuman|penting", "waktuLabel": "MM:SS", "namaPembicara": "Nama", "isi": "Detail lengkap"}],\n'
            '  "topikMateri": [{"judul": "Judul Topik", "rentangWaktu": "MM:SS - MM:SS", "penjelasan": "Penjelasan utuh yang mudah dipahami", "poinKunci": ["detail 1", "detail 2"]}],\n'
            '  "konsepIstilah": [{"istilah": "Nama Konsep/Istilah", "penjelasan": "Arti & konteksnya"}],\n'
            '  "diskusiTanyaJawab": [{"waktu": "MM:SS", "penanya": "Nama Penanya", "penjawab": "Nama Penjawab", "pertanyaan": "Inti pertanyaan/pendapat", "jawaban": "Inti jawaban/kesimpulan"}],\n'
            '  "tindakLanjut": ["Langkah konkret yang perlu dilakukan"]\n'
            "}"
        )

    async def buatRangkumanFinal(
        self,
        sessionId: str,
        onProgres: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError(f"Sesi {sessionId} tidak ditemukan.")

        daftarSegmen = self._db.ambilTranskripSesi(sessionId)
        cfg = self._ambilConfig()
        maksPercobaan = self._maksPercobaanFinal

        def laporkanProgres(percobaan: int, info: dict[str, Any]) -> None:
            pesanAsli = str(info.get("pesan") or "").strip()
            if pesanAsli and not pesanAsli.startswith("Percobaan "):
                pesan = f"Percobaan {percobaan}/{maksPercobaan}: {pesanAsli}"
            else:
                pesan = pesanAsli
            paket = {
                **info,
                "percobaan": percobaan,
                "maksPercobaan": maksPercobaan,
                "pesan": pesan,
            }
            _kirimProgresAman(onProgres, paket)

        if not daftarSegmen:
            dataRangkuman: dict[str, Any] = {
                "ringkasanSingkat": "Tidak ada ucapan yang terekam atau tertranskrip pada sesi ini.",
                "infoPenting": [],
                "topikMateri": [],
                "konsepIstilah": [],
                "diskusiTanyaJawab": [],
                "tindakLanjut": [],
            }
        else:
            barisTranskrip = [
                f"[{formatTimestamp(int(s['mulai_ms']))}] {s['nama_pembicara']}: {s['teks']}"
                for s in daftarSegmen
            ]
            transkripPenuh = "\n".join(barisTranskrip)
            alertsTerkumpul = self._db.ambilImportantAlerts(sessionId)
            infoAlerts = "\n".join(
                f"- [{a['kategori']}] ({a['waktu_label']}, {a['nama_pembicara']}): {a['isi']}"
                for a in alertsTerkumpul
            )
            userPrompt = (
                f"Judul Meeting: {sesi['judul']}\n"
                f"Sorotan Info Penting Selama Sesi:\n{infoAlerts or '- Belum ada'}\n\n"
                f"Transkrip Lengkap Bertimestamp:\n{transkripPenuh}"
            )

            dataRangkuman = {}
            for percobaan in range(1, maksPercobaan + 1):
                errGemini: Exception | None = None
                try:
                    mentah = await self._panggilFinalLlm(
                        self._systemPromptFinal(),
                        userPrompt,
                        onProgres=lambda info, p=percobaan: laporkanProgres(p, info),
                    )
                    dataRangkuman = ekstrakJsonDariTeks(mentah)
                    break
                except Exception as excGemini:
                    errGemini = excGemini
                    logger.warning(
                        "Percobaan %d/%d Gemini gagal untuk sesi %s: %s",
                        percobaan,
                        maksPercobaan,
                        sessionId,
                        excGemini,
                    )
                    laporkanProgres(
                        percobaan,
                        {
                            "tahap": "fallback_provider",
                            "provider": "groq",
                            "pesan": f"Semua model Gemini gagal ({excGemini}). Beralih ke fallback Groq...",
                        },
                    )

                try:
                    dataRangkuman = await self._mapReduceGroqFallback(
                        str(sesi["judul"]),
                        barisTranskrip,
                        onProgres=lambda info, p=percobaan: laporkanProgres(p, info),
                    )
                    break
                except Exception as excGroq:
                    logger.warning(
                        "Percobaan %d/%d Groq fallback gagal untuk sesi %s: %s",
                        percobaan,
                        maksPercobaan,
                        sessionId,
                        excGroq,
                    )
                    if (
                        errGemini is not None
                        and _adalahErrorFatalTanpaUlang(errGemini)
                        and _adalahErrorFatalTanpaUlang(excGroq)
                    ):
                        laporkanProgres(
                            percobaan,
                            {
                                "tahap": "gagal",
                                "pesan": f"Rangkuman gagal: {excGroq}",
                            },
                        )
                        raise excGroq

                    if percobaan < maksPercobaan:
                        jedaDetik = max(0.0, float(self._jedaRetryFinalDetik))
                        if jedaDetik > 0:
                            pesanRetry = (
                                f"Percobaan {percobaan}/{maksPercobaan} gagal. "
                                f"Menunggu {int(jedaDetik)} detik sebelum mencoba retry ke-{percobaan + 1}..."
                            )
                        else:
                            pesanRetry = (
                                f"Percobaan {percobaan}/{maksPercobaan} gagal. "
                                f"Mencoba retry ke-{percobaan + 1}..."
                            )
                        laporkanProgres(
                            percobaan,
                            {
                                "tahap": "retry_putaran",
                                "pesan": pesanRetry,
                            },
                        )
                        if jedaDetik > 0:
                            await asyncio.sleep(jedaDetik)
                    else:
                        logger.error(
                            "Seluruh %d percobaan rangkuman final gagal untuk sesi %s. Gemini: %s | Groq: %s",
                            maksPercobaan,
                            sessionId,
                            errGemini,
                            excGroq,
                        )
                        laporkanProgres(
                            percobaan,
                            {
                                "tahap": "gagal",
                                "pesan": f"Semua percobaan rangkuman ({maksPercobaan}/{maksPercobaan}) gagal: {excGroq}",
                            },
                        )
                        raise excGroq

        _kirimProgresAman(
            onProgres,
            {
                "tahap": "simpan",
                "pesan": "Menyimpan hasil rangkuman...",
            },
        )
        markdownText = renderMarkdownNotulen(sesi, dataRangkuman, daftarSegmen)
        tanggalPrefix = str(sesi.get("mulai_pada") or "")[:16].replace(":", "-").replace("T", "_")
        slug = _buatSlugAman(str(sesi.get("judul") or "meeting"))
        pathMarkdown = self._folderNotes / f"{tanggalPrefix}_{slug}.md"
        pathMarkdown.write_text(markdownText, encoding="utf-8")

        self._db.perbaruiSesi(
            sessionId,
            rangkuman_final_json=json.dumps(dataRangkuman, ensure_ascii=False),
            rangkuman_final_md=markdownText,
            path_markdown=str(pathMarkdown),
            status="COMPLETED",
            error_terakhir=None,
        )

        if cfg.hapusAudioSetelahSelesai:
            folderAudioSesi = self._folderNotes.parent / "audio" / sessionId
            if folderAudioSesi.exists():
                shutil.rmtree(folderAudioSesi, ignore_errors=True)

        return {
            "sessionId": sessionId,
            "dataRangkuman": dataRangkuman,
            "markdown": markdownText,
            "pathMarkdown": str(pathMarkdown),
        }

    def _potongTranskripUntukGroq(
        self, barisTranskrip: list[str], pertanyaan: str, maksKarakter: int = 22000
    ) -> str:
        gabungPenuh = "\n".join(barisTranskrip)
        if len(gabungPenuh) <= maksKarakter:
            return gabungPenuh

        kataKunci = {
            kata for kata in re.findall(r"[a-zA-Z0-9]{3,}", pertanyaan.lower())
        }
        indeksTerpilih: set[int] = set()
        totalKarakter = 0

        # prioritaskan baris yang cocok dengan kata kunci pertanyaan
        for idx, baris in enumerate(barisTranskrip):
            barisLower = baris.lower()
            if any(k in barisLower for k in kataKunci):
                indeksTerpilih.add(idx)
                totalKarakter += len(baris) + 1
                if totalKarakter >= maksKarakter:
                    break

        # lengkapi sisa anggaran karakter dengan segmen terbaru
        for idx in range(len(barisTranskrip) - 1, -1, -1):
            if idx in indeksTerpilih:
                continue
            panjang = len(barisTranskrip[idx]) + 1
            if totalKarakter + panjang > maksKarakter:
                continue
            indeksTerpilih.add(idx)
            totalKarakter += panjang

        if not indeksTerpilih:
            indeksTerpilih.add(len(barisTranskrip) - 1)
        return "\n".join(barisTranskrip[idx] for idx in sorted(indeksTerpilih))

    async def _panggilTanyaLlm(
        self,
        systemPrompt: str,
        userPromptPenuh: str,
        userPromptRingkas: str,
        batasKarakterGroq: int = 26000,
    ) -> tuple[str, str]:
        if len(userPromptPenuh) <= batasKarakterGroq:
            try:
                teks = await self._klienAI.panggilGroqChat(
                    systemPrompt,
                    userPromptPenuh,
                    jsonMode=True,
                    temperature=0.15,
                    timeoutDetik=30.0,
                )
                return teks, "Groq"
            except Exception:
                teks = await self._klienAI.panggilGemini(
                    systemPrompt,
                    userPromptPenuh,
                    jsonMode=True,
                    temperature=0.15,
                    timeoutDetik=30.0,
                )
                return teks, "Gemini"

        try:
            teks = await self._klienAI.panggilGemini(
                systemPrompt,
                userPromptPenuh,
                jsonMode=True,
                temperature=0.15,
                timeoutDetik=30.0,
            )
            return teks, "Gemini"
        except Exception:
            teks = await self._klienAI.panggilGroqChat(
                systemPrompt,
                userPromptRingkas,
                jsonMode=True,
                temperature=0.15,
                timeoutDetik=30.0,
            )
            return teks, "Groq"

    async def tanyaNotulen(self, sessionId: str, pertanyaan: str) -> dict[str, Any]:
        pertanyaanBersih = str(pertanyaan or "").strip()
        if not pertanyaanBersih:
            raise ValueError("Pertanyaan tidak boleh kosong.")
        if len(pertanyaanBersih) > 600:
            raise ValueError("Pertanyaan maksimal 600 karakter.")

        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError("Sesi tidak ditemukan.")

        daftarSegmen = self._db.ambilTranskripSesi(sessionId)
        if not daftarSegmen:
            raise ValueError(
                "Belum ada transkrip yang terekam pada sesi ini untuk ditanyakan."
            )

        barisTranskrip = [
            f"[{formatTimestamp(int(s['mulai_ms']))}] {s['nama_pembicara']}: {s['teks']}"
            for s in daftarSegmen
        ]
        transkripPenuh = "\n".join(barisTranskrip)
        transkripRingkas = self._potongTranskripUntukGroq(
            barisTranskrip, pertanyaanBersih
        )

        ringkasanSingkat = ""
        try:
            dataFinal = json.loads(sesi.get("rangkuman_final_json") or "{}")
            ringkasanSingkat = str(dataFinal.get("ringkasanSingkat") or "").strip()
        except json.JSONDecodeError:
            ringkasanSingkat = ""

        riwayatLama = self._db.ambilRiwayatTanya(sessionId)[-4:]
        teksRiwayat = "\n".join(
            f"- Tanya: {item['pertanyaan']}\n  Jawab: {item['jawaban']}"
            for item in riwayatLama
        )

        systemPrompt = (
            "Anda adalah asisten notulen berbahasa Indonesia yang akurat dan jujur. "
            "Pahami bahwa transkrip berasal dari Speech-to-Text sehingga istilah teknis atau nama produk bisa sedikit salah eja secara fonetik, lalu jawab dengan istilah yang benar sesuai konteks transkrip tanpa mengutip typo mentah. "
            "Jawab pertanyaan pengguna HANYA berdasarkan transkrip rapat/kuliah yang diberikan dengan bahasa yang jelas dan mudah dipahami tanpa keluar dari konteks pembahasan. "
            "DILARANG KERAS mengarang fakta, menambah penjelasan dari pengetahuan luar AI, angka, atau jadwal yang tidak tertulis di transkrip. "
            "Jika pertanyaan tidak dibahas di transkrip, nyatakan dengan jelas bahwa topik tersebut tidak ada dalam transkrip. "
            "Sertakan rujukan waktu [MM:SS] dan nama pembicara yang relevan bila ada. "
            "Keluarkan HANYA objek JSON valid dengan format persis: "
            '{"jawaban": "Jawaban ringkas dan jelas berbahasa Indonesia", '
            '"rujukan": [{"waktu": "MM:SS", "pembicara": "Nama", "kutipan": "potongan bukti singkat"}]}'
        )

        def susunPrompt(isiTranskrip: str) -> str:
            bagian = [f"Judul Sesi: {sesi['judul']}"]
            if ringkasanSingkat:
                bagian.append(f"Ringkasan Awal: {ringkasanSingkat}")
            if teksRiwayat:
                bagian.append(f"Riwayat Tanya Sebelumnya:\n{teksRiwayat}")
            bagian.append(f"Transkrip:\n{isiTranskrip}")
            bagian.append(f"Pertanyaan Pengguna: {pertanyaanBersih}")
            return "\n\n".join(bagian)

        mentah, sumberModel = await self._panggilTanyaLlm(
            systemPrompt,
            susunPrompt(transkripPenuh),
            susunPrompt(transkripRingkas),
        )

        try:
            parsed = ekstrakJsonDariTeks(mentah)
        except ValueError:
            parsed = {"jawaban": mentah.strip(), "rujukan": []}

        jawaban = str(parsed.get("jawaban") or "").strip() or mentah.strip()
        rujukanList: list[dict[str, str]] = []
        for item in parsed.get("rujukan") or []:
            if not isinstance(item, dict):
                continue
            kutipan = str(item.get("kutipan") or "").strip()
            waktu = str(item.get("waktu") or "").strip() or "00:00"
            pembicara = str(item.get("pembicara") or "").strip() or "Pembicara"
            if kutipan or item.get("waktu"):
                rujukanList.append(
                    {
                        "waktu": waktu[:20],
                        "pembicara": pembicara[:80],
                        "kutipan": kutipan[:220],
                    }
                )
            if len(rujukanList) >= 5:
                break

        return self._db.tambahRiwayatTanya(
            sessionId=sessionId,
            pertanyaan=pertanyaanBersih,
            jawaban=jawaban,
            sumberModel=sumberModel,
            rujukanList=rujukanList,
        )

    async def buatCatchupInstan(
        self, sessionId: str, menit: int = 5
    ) -> dict[str, Any]:
        menitAman = max(1, min(30, int(menit)))
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError("Sesi tidak ditemukan.")

        segmenRentang = self._db.ambilTranskripRentangTerakhir(
            sessionId, menitAman * 60 * 1000
        )
        if not segmenRentang:
            return {
                "ok": False,
                "adaTranskrip": False,
                "menit": menitAman,
                "rentangWaktu": "-",
                "topik": "",
                "ringkasanSingkat": "",
                "poinUtama": [],
                "infoPenting": [],
                "pesan": f"Belum ada ucapan yang tertranskrip dalam {menitAman} menit terakhir.",
            }

        waktuMulai = formatTimestamp(int(segmenRentang[0]["mulai_ms"]))
        waktuSelesai = formatTimestamp(int(segmenRentang[-1]["selesai_ms"]))
        rentangWaktu = f"{waktuMulai} - {waktuSelesai}"
        barisTranskrip = [
            f"[{formatTimestamp(int(s['mulai_ms']))}] {s['nama_pembicara']}: {s['teks']}"
            for s in segmenRentang
        ]
        transkripPenuh = "\n".join(barisTranskrip)
        transkripRingkas = self._potongTranskripUntukGroq(
            barisTranskrip, "", maksKarakter=22000
        )

        systemPrompt = (
            "Anda adalah notulis live meeting berbahasa Indonesia. "
            "Pengguna baru saja meninggalkan layar sebentar dan ingin langsung paham apa yang dibahas barusan. "
            "Transkrip berasal dari Speech-to-Text sehingga jika ada salah eja fonetik istilah teknis atau nama produk yang jelas dari konteks, tuliskan istilah yang benar secara bersih tanpa mengutip typo mentahnya, dan jangan menebak bila ragu. "
            "Abaikan filler lisan atau potongan suara rusak yang tidak bermakna. "
            "Buat ringkasan instan yang padat, runtut, mudah dipahami, dan akurat HANYA dari potongan transkrip berikut tanpa keluar dari konteks pembahasan. "
            "DILARANG KERAS mengarang fakta, menambah pengetahuan luar AI, atau membuat tugas palsu. Sertakan nama pembicara bila relevan. "
            "Keluarkan HANYA objek JSON valid dengan format persis: "
            '{"topik": "judul singkat pembahasan", '
            '"ringkasanSingkat": "1-2 kalimat inti yang terjadi barusan", '
            '"poinUtama": ["poin penting 1", "poin penting 2"], '
            '"infoPenting": ["tugas atau pengumuman jika ada"]}'
        )
        def susunPrompt(isi: str) -> str:
            return (
                f"Judul Sesi: {sesi['judul']}\n"
                f"Jendela Waktu: {menitAman} menit terakhir ({rentangWaktu})\n\n"
                f"Transkrip:\n{isi}"
            )

        mentah, _sumber = await self._panggilTanyaLlm(
            systemPrompt,
            susunPrompt(transkripPenuh),
            susunPrompt(transkripRingkas),
            batasKarakterGroq=24000,
        )
        try:
            parsed = ekstrakJsonDariTeks(mentah)
        except ValueError:
            parsed = {
                "topik": f"Ringkasan {menitAman} Menit Terakhir",
                "ringkasanSingkat": mentah.strip(),
                "poinUtama": [],
                "infoPenting": [],
            }

        topik = str(parsed.get("topik") or f"Ringkasan {menitAman} Menit Terakhir").strip()
        ringkasanSingkat = str(parsed.get("ringkasanSingkat") or "").strip()
        poinUtama = [
            teks
            for teks in (
                _normalisasiItemCatchup(p, adalahInfo=False)
                for p in (parsed.get("poinUtama") or [])
            )
            if teks
        ]
        infoPenting = [
            teks
            for teks in (
                _normalisasiItemCatchup(i, adalahInfo=True)
                for i in (parsed.get("infoPenting") or [])
            )
            if teks
        ]

        return {
            "ok": True,
            "adaTranskrip": True,
            "menit": menitAman,
            "rentangWaktu": rentangWaktu,
            "jumlahSegmen": len(segmenRentang),
            "topik": topik,
            "ringkasanSingkat": ringkasanSingkat,
            "poinUtama": poinUtama,
            "infoPenting": infoPenting,
            "dibuatPada": waktuSekarangIso(),
        }
