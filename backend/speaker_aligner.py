from __future__ import annotations

from collections import Counter
import re

FRASA_HALUSINASI_TUNGGAL = frozenset(
    {
        "tepuk tangan",
        "tepuk berpengaruh",
        "terima kasih telah menonton",
        "terima kasih sudah menonton",
        "terima kasih banyak telah menonton",
        "selamat menonton",
        "jangan lupa like dan subscribe",
        "thank you for watching",
        "thanks for watching",
        "subtitles by",
        "transcribed by",
        "topik",
        "topik lanjutan",
        "tertima kasih",
    }
)

FRASA_RAWAN_HALUSINASI = frozenset(
    {
        "terima kasih",
        "terima kasih banyak",
        "terima kasih semuanya",
        "terserah",
        "sampai jumpa",
    }
)

KATA_ULANG_WAJAR = frozenset(
    {
        "sama",
        "hati",
        "iya",
        "oke",
        "siap",
        "pelan",
        "kira",
        "baru",
        "lain",
        "tiba",
        "kadang",
        "masing",
        "sedikit",
        "kura",
        "oleh",
        "bapak",
        "ibu",
        "teman",
        "anak",
        "orang",
    }
)


def normalisasiTeks(teks: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(teks or "").lower())).strip()


def bersihkanNamaPembicara(nama: str) -> str:
    bersih = re.sub(r"\s+", " ", str(nama or "")).strip()
    if not bersih:
        return ""
    # pangkas nama dobel tanpa spasi dari DOM GMeet
    if len(bersih) >= 6 and len(bersih) % 2 == 0:
        mid = len(bersih) // 2
        if bersih[:mid] == bersih[mid:]:
            bersih = bersih[:mid].strip()
    kata = bersih.split()
    if len(kata) >= 2 and len(kata) % 2 == 0:
        midKata = len(kata) // 2
        if kata[:midKata] == kata[midKata:] and (len(kata) >= 4 or len(kata[0]) >= 6):
            bersih = " ".join(kata[:midKata])
    return bersih


def adalahHalusinasiWhisper(item: dict) -> bool:
    teksAsli = str(item.get("text", "")).strip()
    if not teksAsli:
        return True

    compression = item.get("compression_ratio")
    if isinstance(compression, (int, float)) and compression >= 2.6:
        return True

    noSpeech = item.get("no_speech_prob")
    avgLogprob = item.get("avg_logprob")
    if isinstance(noSpeech, (int, float)) and noSpeech >= 0.90:
        return True
    if (
        isinstance(noSpeech, (int, float))
        and isinstance(avgLogprob, (int, float))
        and noSpeech >= 0.85
        and avgLogprob <= -1.0
    ):
        return True

    teksNorm = normalisasiTeks(teksAsli)
    if not teksNorm or teksNorm in FRASA_HALUSINASI_TUNGGAL:
        return True

    kataList = teksNorm.split()
    if (
        len(kataList) <= 4
        and isinstance(noSpeech, (int, float))
        and isinstance(avgLogprob, (int, float))
        and noSpeech >= 0.70
        and avgLogprob <= -0.60
    ):
        return True

    # saring pengulangan kata identik non-reduplikasi seperti "Terlihat terlihat."
    if len(kataList) >= 3 and len(set(kataList)) == 1:
        return True
    if (
        len(kataList) == 2
        and kataList[0] == kataList[1]
        and kataList[0] not in KATA_ULANG_WAJAR
        and (
            len(kataList[0]) >= 6
            or (isinstance(noSpeech, (int, float)) and noSpeech >= 0.50)
        )
    ):
        return True

    if teksNorm in FRASA_RAWAN_HALUSINASI:
        if isinstance(noSpeech, (int, float)) and noSpeech >= 0.50:
            return True
        if isinstance(avgLogprob, (int, float)) and avgLogprob <= -0.50:
            return True

    return False


def _normalisasiKata(kata: str) -> str:
    return re.sub(r"[^\w]", "", kata.lower())


def dedupOverlapTeks(teksSebelumnya: str, teksBaru: str) -> str:
    teksBaruBersih = teksBaru.strip()
    if not teksSebelumnya.strip() or not teksBaruBersih:
        return teksBaruBersih

    kataLama = teksSebelumnya.strip().split()
    kataBaru = teksBaruBersih.split()
    normLama = [_normalisasiKata(k) for k in kataLama if _normalisasiKata(k)]
    normBaru = [_normalisasiKata(k) for k in kataBaru if _normalisasiKata(k)]

    maksCek = min(10, len(normLama), len(normBaru))
    panjangDuplikat = 0

    # cari potongan awalan teks baru yang identik dengan akhiran teks sebelumnya
    for n in range(maksCek, 0, -1):
        if normLama[-n:] == normBaru[:n]:
            panjangDuplikat = n
            break

    if panjangDuplikat == 0:
        return teksBaruBersih

    terhapus = 0
    indeksMulai = 0
    for idx, kata in enumerate(kataBaru):
        if _normalisasiKata(kata):
            terhapus += 1
        if terhapus >= panjangDuplikat:
            indeksMulai = idx + 1
            break

    return " ".join(kataBaru[indeksMulai:]).strip()


def _hitungSkorPembicara(
    jendelaMulai: int,
    jendelaSelesai: int,
    speakerEvents: list[dict],
) -> dict[str, float]:
    skorPembicara: dict[str, float] = {}
    for ev in speakerEvents:
        evMulai = int(ev.get("mulai_ms", ev.get("mulaiMs", 0)))
        evSelesai = int(ev.get("selesai_ms", ev.get("selesaiMs", 0)))
        nama = bersihkanNamaPembicara(
            str(ev.get("nama_pembicara", ev.get("namaPembicara", "")))
        )
        if not nama:
            continue

        irisan = min(jendelaSelesai, evSelesai) - max(jendelaMulai, evMulai)
        if irisan <= 0:
            continue

        sumberSinyal = str(ev.get("sumber_sinyal", ev.get("sumberSinyal", "tile")))
        bobot = float(ev.get("confidence", 2.0 if sumberSinyal == "caption" else 1.0))
        if sumberSinyal == "caption":
            bobot = max(bobot, 2.0)

        skorPembicara[nama] = skorPembicara.get(nama, 0.0) + (irisan * bobot)
    return skorPembicara


def tentukanPembicaraSegmen(
    mulaiMs: int,
    selesaiMs: int,
    speakerEvents: list[dict],
    sumberAudio: str,
    namaPengguna: str,
) -> str:
    if sumberAudio == "mic":
        namaBersih = namaPengguna.strip() or "Anda"
        return f"{namaBersih} (Anda)"

    if not speakerEvents:
        return "Pembicara"

    # utamakan irisan waktu ketat sebelum memakai toleransi +-1 detik
    skorPembicara = _hitungSkorPembicara(mulaiMs, selesaiMs, speakerEvents)
    if not skorPembicara:
        skorPembicara = _hitungSkorPembicara(mulaiMs - 1000, selesaiMs + 1000, speakerEvents)

    if not skorPembicara:
        return "Pembicara"

    urut = sorted(skorPembicara.items(), key=lambda x: x[1], reverse=True)
    utamaNama, utamaSkor = urut[0]
    if len(urut) > 1:
        keduaNama, keduaSkor = urut[1]
        if keduaSkor >= 0.35 * utamaSkor:
            return f"{utamaNama} / {keduaNama}"

    return utamaNama


def prosesSegmenWhisper(
    segmenWhisper: list[dict],
    chunkMulaiMs: int,
    speakerEvents: list[dict],
    sumberAudio: str,
    namaPengguna: str,
    teksSebelumnya: str = "",
) -> list[dict]:
    hasil: list[dict] = []
    sudahDedupAwal = False
    normSebelumnya = normalisasiTeks(teksSebelumnya)
    sebelumPendek = bool(normSebelumnya) and len(normSebelumnya.split()) <= 4
    normTerakhir = ""

    for item in segmenWhisper:
        # saring halusinasi lebih dulu agar segmen ucapan asli tetap kena dedup overlap
        if adalahHalusinasiWhisper(item):
            continue
        teksAsli = str(item.get("text", "")).strip()
        if not teksAsli:
            continue

        if not sudahDedupAwal:
            teksAsli = dedupOverlapTeks(teksSebelumnya, teksAsli)
            sudahDedupAwal = True

        if not teksAsli:
            continue

        normSaatIni = normalisasiTeks(teksAsli)
        if not normSaatIni:
            continue
        if len(normSaatIni.split()) <= 4 and (
            normSaatIni == normTerakhir
            or (not hasil and sebelumPendek and normSaatIni == normSebelumnya)
        ):
            continue
        normTerakhir = normSaatIni

        mulaiSegMs = chunkMulaiMs + int(round(float(item.get("start", 0.0)) * 1000))
        selesaiSegMs = chunkMulaiMs + int(round(float(item.get("end", 0.0)) * 1000))
        if selesaiSegMs < mulaiSegMs:
            selesaiSegMs = mulaiSegMs

        namaPembicara = tentukanPembicaraSegmen(
            mulaiSegMs,
            selesaiSegMs,
            speakerEvents,
            sumberAudio,
            namaPengguna,
        )
        hasil.append(
            {
                "mulai_ms": mulaiSegMs,
                "selesai_ms": selesaiSegMs,
                "nama_pembicara": namaPembicara,
                "sumber_audio": sumberAudio,
                "teks": teksAsli,
            }
        )

    # buang satu chunk penuh bila hanya berisi frasa rawan halusinasi tanpa konteks lain
    if hasil and all(normalisasiTeks(h["teks"]) in FRASA_RAWAN_HALUSINASI for h in hasil):
        return []

    return hasil


def adalahEchoSpeakerKeMic(teksMic: str, teksLoopback: str) -> bool:
    normMic = normalisasiTeks(teksMic)
    normLoop = normalisasiTeks(teksLoopback)
    if not normMic or not normLoop:
        return False

    kataMic = normMic.split()
    kataLoop = normLoop.split()
    if len(kataMic) < 4 or len(kataLoop) < 4:
        return False

    if " ".join(kataMic) in " ".join(kataLoop):
        return True

    cocokKata = sum((Counter(kataMic) & Counter(kataLoop)).values())
    rasioKata = cocokKata / float(len(kataMic))

    bigramMic = list(zip(kataMic, kataMic[1:]))
    bigramLoop = list(zip(kataLoop, kataLoop[1:]))
    cocokBigram = sum((Counter(bigramMic) & Counter(bigramLoop)).values())
    rasioBigram = cocokBigram / float(max(1, len(bigramMic)))

    if rasioKata >= 0.65 and rasioBigram >= 0.45:
        return True
    if len(kataMic) >= 8 and rasioKata >= 0.72 and rasioBigram >= 0.35:
        return True
    return False
