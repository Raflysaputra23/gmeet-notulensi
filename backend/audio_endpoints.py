from __future__ import annotations

import json
import sys
from typing import Any
from pydantic import BaseModel


class InfoPerangkatAudio(BaseModel):
    index: int
    nama: str
    channels: int
    sampleRate: int
    adalahLoopback: bool
    peran: str = ""


def _normalisasiNama(nama: str) -> str:
    teks = nama.strip()
    if teks.endswith("[Loopback]"):
        teks = teks[: -len("[Loopback]")].strip()
    return " ".join(teks.lower().split())


def ambilNamaEndpointWindows() -> dict[str, str | None]:
    # baca endpoint default eConsole dan eCommunications lewat Windows Core Audio COM
    hasil: dict[str, str | None] = {
        "consoleOutput": None,
        "communicationsOutput": None,
        "communicationsInput": None,
        "consoleInput": None,
    }
    try:
        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IMMDeviceEnumerator
        from pycaw.constants import CLSID_MMDeviceEnumerator
    except Exception:
        return hasil

    perluUninit = False
    try:
        hr = comtypes.CoInitialize()
        perluUninit = hr in (0, 1)
    except Exception:
        perluUninit = False

    try:
        enumerator = comtypes.CoCreateInstance(
            CLSID_MMDeviceEnumerator,
            IMMDeviceEnumerator,
            CLSCTX_ALL,
        )
        # dataFlow: 0=eRender(output), 1=eCapture(input); role: 0=eConsole, 2=eCommunications
        petaPeran = [
            ("consoleOutput", 0, 0),
            ("communicationsOutput", 0, 2),
            ("communicationsInput", 1, 2),
            ("consoleInput", 1, 0),
        ]
        for kunci, dataFlow, role in petaPeran:
            try:
                dev = enumerator.GetDefaultAudioEndpoint(dataFlow, role)
                created = AudioUtilities.CreateDevice(dev)
                if created and getattr(created, "FriendlyName", None):
                    hasil[kunci] = str(created.FriendlyName)
            except Exception:
                hasil[kunci] = None
    except Exception:
        return hasil
    finally:
        if perluUninit:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass

    return hasil


def _cocokkanPerangkat(
    targetNama: str | None, daftar: list[InfoPerangkatAudio]
) -> InfoPerangkatAudio | None:
    if not targetNama or not daftar:
        return None
    targetNorm = _normalisasiNama(targetNama)
    if not targetNorm:
        return None

    for item in daftar:
        if _normalisasiNama(item.nama) == targetNorm:
            return item
    # tangani pemotongan nama panjang oleh PortAudio/WASAPI
    for item in daftar:
        itemNorm = _normalisasiNama(item.nama)
        if itemNorm and (targetNorm.startswith(itemNorm) or itemNorm.startswith(targetNorm)):
            return item
    for item in daftar:
        itemNorm = _normalisasiNama(item.nama)
        if itemNorm and (itemNorm in targetNorm or targetNorm in itemNorm):
            return item
    return None


def daftarPerangkatAudio(pyaudioInstance: Any = None) -> dict[str, Any]:
    endpoints = ambilNamaEndpointWindows()
    daftarLoopback: list[InfoPerangkatAudio] = []
    daftarMic: list[InfoPerangkatAudio] = []

    p = pyaudioInstance
    buatSendiri = False
    if p is None:
        try:
            import pyaudiowpatch as pyaudio

            p = pyaudio.PyAudio()
            buatSendiri = True
        except Exception:
            return {
                "endpoints": endpoints,
                "loopback": [],
                "mic": [],
            }

    try:
        wasapiApiIndex = None
        try:
            wasapiInfo = p.get_host_api_info_by_type(13)  # paWASAPI = 13
            wasapiApiIndex = wasapiInfo["index"]
        except Exception:
            if hasattr(p, "get_host_api_count"):
                for hIdx in range(p.get_host_api_count()):
                    hInfo = p.get_host_api_info_by_index(hIdx)
                    if "wasapi" in str(hInfo.get("name", "")).lower():
                        wasapiApiIndex = hInfo["index"]
                        break

        jumlah = p.get_device_count()
        for idx in range(jumlah):
            try:
                info = p.get_device_info_by_index(idx)
            except Exception:
                continue

            if wasapiApiIndex is not None and info.get("hostApi") != wasapiApiIndex:
                continue

            nama = str(info.get("name", f"Device {idx}"))
            rate = int(info.get("defaultSampleRate", 48000) or 48000)
            maxIn = int(info.get("maxInputChannels", 0) or 0)
            isLoopback = bool(info.get("isLoopbackDevice", False)) or nama.endswith("[Loopback]")

            if maxIn <= 0:
                continue

            if isLoopback:
                peranList = []
                if endpoints["consoleOutput"] and _cocokkanPerangkat(endpoints["consoleOutput"], [InfoPerangkatAudio(index=idx, nama=nama, channels=maxIn, sampleRate=rate, adalahLoopback=True)]):
                    peranList.append("Output Utama")
                if endpoints["communicationsOutput"] and _cocokkanPerangkat(endpoints["communicationsOutput"], [InfoPerangkatAudio(index=idx, nama=nama, channels=maxIn, sampleRate=rate, adalahLoopback=True)]):
                    peranList.append("Output Panggilan")
                daftarLoopback.append(
                    InfoPerangkatAudio(
                        index=idx,
                        nama=nama,
                        channels=maxIn,
                        sampleRate=rate,
                        adalahLoopback=True,
                        peran=", ".join(peranList),
                    )
                )
            else:
                peranMic = ""
                if endpoints["communicationsInput"] and _cocokkanPerangkat(endpoints["communicationsInput"], [InfoPerangkatAudio(index=idx, nama=nama, channels=maxIn, sampleRate=rate, adalahLoopback=False)]):
                    peranMic = "Mic Panggilan"
                elif endpoints["consoleInput"] and _cocokkanPerangkat(endpoints["consoleInput"], [InfoPerangkatAudio(index=idx, nama=nama, channels=maxIn, sampleRate=rate, adalahLoopback=False)]):
                    peranMic = "Mic Utama"
                daftarMic.append(
                    InfoPerangkatAudio(
                        index=idx,
                        nama=nama,
                        channels=maxIn,
                        sampleRate=rate,
                        adalahLoopback=False,
                        peran=peranMic,
                    )
                )
    finally:
        if buatSendiri and p is not None:
            try:
                p.terminate()
            except Exception:
                pass

    return {
        "endpoints": endpoints,
        "loopback": daftarLoopback,
        "mic": daftarMic,
    }


def pilihTargetLoopback(
    daftarLoopback: list[InfoPerangkatAudio],
    infoEndpoint: dict[str, str | None],
    preferensi: str = "auto",
) -> list[InfoPerangkatAudio]:
    if not daftarLoopback:
        return []

    if preferensi and preferensi != "auto":
        cocok = _cocokkanPerangkat(preferensi, daftarLoopback)
        if cocok is None:
            for item in daftarLoopback:
                if str(item.index) == preferensi.strip():
                    cocok = item
                    break
        if cocok is not None:
            return [cocok]

    # tangkap eConsole dan eCommunications sekaligus jika berbeda (kasus TWS Bluetooth)
    targetList: list[InfoPerangkatAudio] = []
    indeksTerpilih: set[int] = set()

    for kunci in ("communicationsOutput", "consoleOutput"):
        cocok = _cocokkanPerangkat(infoEndpoint.get(kunci), daftarLoopback)
        if cocok is not None and cocok.index not in indeksTerpilih:
            targetList.append(cocok)
            indeksTerpilih.add(cocok.index)

    if not targetList:
        return [daftarLoopback[0]]
    return targetList


def pilihTargetMic(
    daftarMic: list[InfoPerangkatAudio],
    infoEndpoint: dict[str, str | None],
    preferensi: str = "auto",
) -> InfoPerangkatAudio | None:
    if not daftarMic:
        return None

    if preferensi and preferensi != "auto":
        cocok = _cocokkanPerangkat(preferensi, daftarMic)
        if cocok is None:
            for item in daftarMic:
                if str(item.index) == preferensi.strip():
                    cocok = item
                    break
        if cocok is not None:
            return cocok

    for kunci in ("communicationsInput", "consoleInput"):
        cocok = _cocokkanPerangkat(infoEndpoint.get(kunci), daftarMic)
        if cocok is not None:
            return cocok

    return daftarMic[0]


if __name__ == "__main__":
    data = daftarPerangkatAudio()
    keluaran = {
        "endpoints": data["endpoints"],
        "loopback": [item.model_dump() for item in data["loopback"]],
        "mic": [item.model_dump() for item in data["mic"]],
    }
    print(json.dumps(keluaran, indent=2, ensure_ascii=False))
    sys.exit(0)
