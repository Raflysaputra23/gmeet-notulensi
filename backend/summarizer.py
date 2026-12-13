from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from backend.ai_clients import ErrorRateLimit, KlienAI
from backend.config import KonfigurasiApp
from backend.database import DatabaseNotulen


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


class PerangkumNotulen:
    def __init__(
        self,
        db: DatabaseNotulen,
        klienAI: KlienAI,
        ambilConfig: Callable[[], KonfigurasiApp],
        folderNotes: Path,
        jedaMapReduceDetik: float = 8.0,
    ) -> None:
        self._db = db
        self._klienAI = klienAI
        self._ambilConfig = ambilConfig
        self._folderNotes = Path(folderNotes)
        self._folderNotes.mkdir(parents=True, exist_ok=True)
        self._jedaMapReduceDetik = jedaMapReduceDetik

    async def _panggilLiveLlm(self, systemPrompt: str, userPrompt: str) -> str:
        # utamakan Groq LLM untuk live catch-up agar kuota harian Gemini hemat untuk final summary
        try:
            return await self._klienAI.panggilGroqChat(
                systemPrompt, userPrompt, jsonMode=True, temperature=0.2
            )
        except Exception:
            return await self._klienAI.panggilGemini(
                systemPrompt, userPrompt, jsonMode=True, temperature=0.2
            )

    async def _panggilFinalLlm(self, systemPrompt: str, userPrompt: str) -> str:
        return await self._klienAI.panggilGemini(
            systemPrompt, userPrompt, jsonMode=True, temperature=0.15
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
            "Tugas Anda membuat ringkasan live catch-up singkat, padat, dan akurat hanya dari transkrip yang diberikan. "
            "JANGAN mengarang fakta atau istilah yang tidak ada di transkrip. "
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
        self, systemPrompt: str, userPrompt: str, jsonMode: bool = False
    ) -> str:
        for percobaan in range(3):
            try:
                return await self._klienAI.panggilGroqChat(
                    systemPrompt, userPrompt, jsonMode=jsonMode, temperature=0.15
                )
            except ErrorRateLimit as exc:
                if percobaan == 2:
                    raise
                jeda = exc.retryAfter or max(15.0, self._jedaMapReduceDetik)
                await asyncio.sleep(jeda)
        raise RuntimeError("Gagal memanggil Groq LLM.")

    async def _mapReduceGroqFallback(
        self, judul: str, barisTranskrip: list[str]
    ) -> dict[str, Any]:
        # fallback darurat jika Gemini tidak tersedia agar transkrip panjang tetap terangkum utuh
        potongan: list[str] = []
        buffer: list[str] = []
        panjangSaatIni = 0
        for baris in barisTranskrip:
            if panjangSaatIni + len(baris) > 10000 and buffer:
                potongan.append("\n".join(buffer))
                buffer = []
                panjangSaatIni = 0
            buffer.append(baris)
            panjangSaatIni += len(baris)
        if buffer:
            potongan.append("\n".join(buffer))

        ringkasanBagian: list[str] = []
        for idx, isi in enumerate(potongan, start=1):
            if idx > 1 and self._jedaMapReduceDetik > 0:
                await asyncio.sleep(self._jedaMapReduceDetik)
            teksBagian = await self._panggilGroqDenganRetry(
                "Rangkum bagian transkrip ini secara lengkap dalam bahasa Indonesia: "
                "pertahankan semua detail materi, istilah teknis, nama pembicara diskusi, dan tugas/deadline.",
                f"Judul: {judul}\nBagian {idx}/{len(potongan)}:\n{isi}",
                jsonMode=False,
            )
            ringkasanBagian.append(f"--- Bagian {idx} ---\n{teksBagian}")

        if len(potongan) > 0 and self._jedaMapReduceDetik > 0:
            await asyncio.sleep(self._jedaMapReduceDetik)
        gabungan = "\n\n".join(ringkasanBagian)
        systemAkhir = self._systemPromptFinal()
        mentah = await self._panggilGroqDenganRetry(
            systemAkhir,
            f"Judul Meeting: {judul}\n\nRingkasan Lengkap Semua Bagian:\n{gabungan}",
            jsonMode=True,
        )
        return ekstrakJsonDariTeks(mentah)

    def _systemPromptFinal(self) -> str:
        return (
            "Anda adalah notulis ahli berbahasa Indonesia yang sangat teliti. "
            "Buat rangkuman final yang RAPI, LENGKAP, TERSTRUKTUR, dan MUDAH DIPAHAMI "
            "agar pengguna yang sempat meninggalkan layar sebentar tidak ketinggalan satu pun materi, istilah penting, diskusi, ataupun tugas/deadline. "
            "ATURAN KETAT: Gunakan HANYA fakta yang tertulis di transkrip. JANGAN mengarang fakta, angka, atau deadline. "
            "Jika ada sesi tanya jawab atau diskusi antar peserta, WAJIB sertakan nama pembicaranya sesuai label pada transkrip. "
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

    async def buatRangkumanFinal(self, sessionId: str) -> dict[str, Any]:
        sesi = self._db.ambilSesi(sessionId)
        if not sesi:
            raise ValueError(f"Sesi {sessionId} tidak ditemukan.")

        daftarSegmen = self._db.ambilTranskripSesi(sessionId)
        cfg = self._ambilConfig()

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
            try:
                mentah = await self._panggilFinalLlm(self._systemPromptFinal(), userPrompt)
                dataRangkuman = ekstrakJsonDariTeks(mentah)
            except Exception:
                dataRangkuman = await self._mapReduceGroqFallback(
                    str(sesi["judul"]), barisTranskrip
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
