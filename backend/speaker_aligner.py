from __future__ import annotations

import re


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

    jendelaMulai = mulaiMs - 1500
    jendelaSelesai = selesaiMs + 1500
    skorPembicara: dict[str, float] = {}

    for ev in speakerEvents:
        evMulai = int(ev.get("mulai_ms", ev.get("mulaiMs", 0)))
        evSelesai = int(ev.get("selesai_ms", ev.get("selesaiMs", 0)))
        nama = str(ev.get("nama_pembicara", ev.get("namaPembicara", ""))).strip()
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

    for item in segmenWhisper:
        teksAsli = str(item.get("text", "")).strip()
        if not teksAsli:
            continue

        if not sudahDedupAwal:
            teksAsli = dedupOverlapTeks(teksSebelumnya, teksAsli)
            sudahDedupAwal = True

        if not teksAsli:
            continue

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

    return hasil
