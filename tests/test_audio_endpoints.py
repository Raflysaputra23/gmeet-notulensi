from backend.audio_endpoints import (
    InfoPerangkatAudio,
    daftarPerangkatAudio,
    pilihTargetLoopback,
    pilihTargetMic,
)


def _buatPerangkat(index: int, nama: str, loopback: bool = True) -> InfoPerangkatAudio:
    return InfoPerangkatAudio(
        index=index,
        nama=nama,
        channels=2,
        sampleRate=48000,
        adalahLoopback=loopback,
    )


def test_speaker_atau_headset_kabel_sama_endpoint():
    daftar = [
        _buatPerangkat(1, "Speakers (Realtek(R) Audio) [Loopback]"),
        _buatPerangkat(2, "Headphones (USB Audio) [Loopback]"),
    ]
    endpoints = {
        "consoleOutput": "Speakers (Realtek(R) Audio)",
        "communicationsOutput": "Speakers (Realtek(R) Audio)",
    }
    hasil = pilihTargetLoopback(daftar, endpoints, "auto")
    assert len(hasil) == 1
    assert hasil[0].index == 1


def test_tws_bluetooth_split_endpoint_rekam_keduanya():
    daftar = [
        _buatPerangkat(1, "Speakers (Realtek(R) Audio) [Loopback]"),
        _buatPerangkat(5, "Headset (Galaxy Buds2 Pro Hands-Free AG Audio) [Loopback]"),
    ]
    endpoints = {
        "consoleOutput": "Speakers (Realtek(R) Audio)",
        "communicationsOutput": "Headset (Galaxy Buds2 Pro Hands-Free AG Audio)",
    }
    hasil = pilihTargetLoopback(daftar, endpoints, "auto")
    assert [d.index for d in hasil] == [5, 1]


def test_cocokkan_nama_terpotong_portaudio():
    daftar = [
        _buatPerangkat(9, "Headphones (Soundcore Life P3i Hands- [Loopback]"),
    ]
    endpoints = {
        "consoleOutput": "Headphones (Soundcore Life P3i Hands-Free AG Audio)",
        "communicationsOutput": None,
    }
    hasil = pilihTargetLoopback(daftar, endpoints, "auto")
    assert len(hasil) == 1
    assert hasil[0].index == 9


def test_preferensi_manual_dan_fallback_com_kosong():
    daftar = [
        _buatPerangkat(3, "Speaker Bawaan [Loopback]"),
        _buatPerangkat(7, "Monitor HDMI [Loopback]"),
    ]
    hasilManual = pilihTargetLoopback(daftar, {}, "Monitor HDMI")
    assert len(hasilManual) == 1
    assert hasilManual[0].index == 7

    hasilFallback = pilihTargetLoopback(daftar, {"consoleOutput": None, "communicationsOutput": None}, "auto")
    assert len(hasilFallback) == 1
    assert hasilFallback[0].index == 3


def test_pilih_target_mic_prioritas_communications():
    mics = [
        _buatPerangkat(10, "Microphone Array (Realtek)", loopback=False),
        _buatPerangkat(12, "Headset Mic (TWS Hands-Free)", loopback=False),
    ]
    endpoints = {
        "consoleInput": "Microphone Array (Realtek)",
        "communicationsInput": "Headset Mic (TWS Hands-Free)",
    }
    mic = pilihTargetMic(mics, endpoints, "auto")
    assert mic is not None
    assert mic.index == 12


class _MockPyAudio:
    def get_host_api_info_by_type(self, apiType):
        return {"index": 0}

    def get_device_count(self):
        return 2

    def get_device_info_by_index(self, idx):
        if idx == 0:
            return {
                "hostApi": 0,
                "name": "Speakers (Realtek) [Loopback]",
                "defaultSampleRate": 48000,
                "maxInputChannels": 2,
                "isLoopbackDevice": True,
            }
        return {
            "hostApi": 0,
            "name": "Microphone Array",
            "defaultSampleRate": 48000,
            "maxInputChannels": 2,
            "isLoopbackDevice": False,
        }


def test_daftar_perangkat_audio_dengan_mock_pyaudio(monkeypatch):
    monkeypatch.setattr(
        "backend.audio_endpoints.ambilNamaEndpointWindows",
        lambda: {
            "consoleOutput": "Speakers (Realtek)",
            "communicationsOutput": "Speakers (Realtek)",
            "communicationsInput": None,
            "consoleInput": "Microphone Array",
        },
    )
    hasil = daftarPerangkatAudio(_MockPyAudio())
    assert len(hasil["loopback"]) == 1
    assert len(hasil["mic"]) == 1
    assert "Output Utama" in hasil["loopback"][0].peran
    assert hasil["mic"][0].peran == "Mic Utama"
