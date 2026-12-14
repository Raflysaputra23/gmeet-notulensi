// sensor panggilan aktif dan pelacak nama pembicara google meet

(function () {
  const POLA_KODE_MEET = /^\/([a-z]{3}-[a-z]{4}-[a-z]{3})/i;

  let dalamPanggilan = false;
  let kodeAktif = "";
  let waktuMulaiMs = 0;
  let intervalHeartbeat = null;
  let intervalPembicara = null;
  let antreanSpeakerEvents = [];
  let pembicaraTerakhir = "";
  let sumberTerakhir = "tile";
  let confidenceTerakhir = 1.0;
  let mulaiSegmenSpeakerMs = 0;
  let mulaiSegmenEpochMs = 0;
  let teksCaptionTerakhir = "";
  let waktuCaptionBerubahMs = 0;
  let sudahCobaAutoCC = false;

  function ambilKodeMeet() {
    const cocok = window.location.pathname.match(POLA_KODE_MEET);
    return cocok ? cocok[1].toLowerCase() : "";
  }

  function cariTombolKeluar() {
    const selectorList = [
      'button[aria-label*="Tinggalkan panggilan" i]',
      'button[aria-label*="Leave call" i]',
      'button[data-tooltip*="Tinggalkan panggilan" i]',
      'button[data-tooltip*="Leave call" i]'
    ];
    for (const sel of selectorList) {
      const btn = document.querySelector(sel);
      if (btn) return btn;
    }
    // fallback struktural ikon call_end pada bar kontrol panggilan
    const ikonList = document.querySelectorAll("button i, button span.google-material-icons");
    for (const ikon of ikonList) {
      if ((ikon.textContent || "").trim() === "call_end") {
        return ikon.closest("button");
      }
    }
    return null;
  }

  function ambilJudulMeeting() {
    const judulDom = document.querySelector("[data-meeting-title]");
    if (judulDom && judulDom.getAttribute("data-meeting-title")) {
      return judulDom.getAttribute("data-meeting-title").trim();
    }
    const teksJudul = (document.title || "")
      .replace(/^Meet\s*[-:]\s*/i, "")
      .replace(/\s*[-:]\s*Google Meet$/i, "")
      .trim();
    if (teksJudul && teksJudul.toLowerCase() !== "google meet") {
      return teksJudul;
    }
    return `Google Meet (${kodeAktif || "room"})`;
  }

  function cekMicMuted() {
    const btnNyala = document.querySelector(
      'button[aria-label*="Aktifkan mikrofon" i], button[aria-label*="Turn on microphone" i]'
    );
    if (btnNyala) return true;
    const btnMati = document.querySelector(
      'button[aria-label*="Nonaktifkan mikrofon" i], button[aria-label*="Turn off microphone" i]'
    );
    if (btnMati) return false;
    const nodeMuted = document.querySelector('[data-is-muted][aria-label*="mikrofon" i], [data-is-muted][aria-label*="microphone" i]');
    if (nodeMuted) {
      return nodeMuted.getAttribute("data-is-muted") === "true";
    }
    return true;
  }

  function bersihkanNamaPembicara(teks) {
    let bersih = String(teks || "").replace(/\s+/g, " ").trim();
    if (!bersih) return "";
    // pangkas nama dobel tanpa spasi dari DOM GMeet
    if (bersih.length >= 6 && bersih.length % 2 === 0) {
      const mid = bersih.length / 2;
      if (bersih.slice(0, mid) === bersih.slice(mid)) {
        bersih = bersih.slice(0, mid).trim();
      }
    }
    const kata = bersih.split(" ");
    if (kata.length >= 2 && kata.length % 2 === 0) {
      const midKata = kata.length / 2;
      const paruh1 = kata.slice(0, midKata).join(" ");
      const paruh2 = kata.slice(midKata).join(" ");
      if (paruh1 === paruh2 && (kata.length >= 4 || kata[0].length >= 6)) {
        bersih = paruh1;
      }
    }
    return bersih;
  }

  function ambilDaftarPeserta() {
    const hasil = new Set();
    document.querySelectorAll("[data-participant-id] [data-self-name], [data-participant-id] [title]").forEach((el) => {
      const teks = bersihkanNamaPembicara(el.textContent || el.getAttribute("title") || "");
      if (teks && teks.length > 1 && teks.length < 70 && !teks.includes("more_vert")) {
        hasil.add(teks);
      }
    });
    return Array.from(hasil).slice(0, 30);
  }

  function deteksiPembicaraDariCaption() {
    // cari nama pembicara terbaru dari live caption dan pastikan teksnya benar-benar baru diperbarui
    const blokCaption = document.querySelectorAll('[jsname="YSxPC"] .NWpY1d, .a4cQT .zs7s8d, [aria-live="polite"] .zs7s8d');
    if (!blokCaption.length) return "";
    const terakhir = blokCaption[blokCaption.length - 1];
    const nama = bersihkanNamaPembicara(terakhir.textContent || "");
    if (!nama) return "";

    const wadah = terakhir.parentElement;
    const teksKontainer = wadah ? (wadah.textContent || "").trim() : nama;
    const sekarang = Date.now();
    if (teksKontainer !== teksCaptionTerakhir) {
      teksCaptionTerakhir = teksKontainer;
      waktuCaptionBerubahMs = sekarang;
    }
    if (sekarang - waktuCaptionBerubahMs <= 3500) {
      return nama;
    }
    return "";
  }

  function deteksiPembicaraDariTile() {
    // cari ubin peserta yang menampilkan indikator berbicara aktif
    const kandidat = document.querySelectorAll("[data-participant-id]");
    for (const tile of kandidat) {
      const aria = (tile.getAttribute("aria-label") || "").toLowerCase();
      const punyaAnimasi = tile.querySelector('[aria-label*="sedang berbicara" i], [aria-label*="speaking" i], .gjg47c, .IisKdb');
      const terlihatAktif = aria.includes("berbicara") || aria.includes("speaking") || punyaAnimasi;
      if (terlihatAktif) {
        const namaEl = tile.querySelector("[data-self-name], .zWGUib, .XEazBc");
        const nama = bersihkanNamaPembicara(namaEl ? namaEl.textContent : "");
        if (nama && nama.length < 70) {
          return nama;
        }
      }
    }
    return "";
  }

  function dorongEventPembicara(sekarangMs, sekarangEpochMs) {
    if (pembicaraTerakhir && mulaiSegmenSpeakerMs < sekarangMs) {
      antreanSpeakerEvents.push({
        mulaiMs: mulaiSegmenSpeakerMs,
        selesaiMs: sekarangMs,
        mulaiEpochMs: mulaiSegmenEpochMs,
        selesaiEpochMs: sekarangEpochMs,
        namaPembicara: pembicaraTerakhir,
        sumberSinyal: sumberTerakhir,
        confidence: confidenceTerakhir
      });
    }
  }

  function catatSampelPembicara() {
    if (!dalamPanggilan) return;
    const sekarangEpochMs = Date.now();
    const sekarangMs = Math.max(0, sekarangEpochMs - waktuMulaiMs);

    let nama = deteksiPembicaraDariCaption();
    let sumber = "caption";
    let confidence = 2.0;
    if (!nama) {
      nama = deteksiPembicaraDariTile();
      sumber = "tile";
      confidence = 1.0;
    }

    if (nama !== pembicaraTerakhir || (nama && sumber !== sumberTerakhir)) {
      dorongEventPembicara(sekarangMs, sekarangEpochMs);
      pembicaraTerakhir = nama;
      sumberTerakhir = sumber;
      confidenceTerakhir = confidence;
      mulaiSegmenSpeakerMs = sekarangMs;
      mulaiSegmenEpochMs = sekarangEpochMs;
    } else if (nama && sekarangMs - mulaiSegmenSpeakerMs >= 4000) {
      dorongEventPembicara(sekarangMs, sekarangEpochMs);
      mulaiSegmenSpeakerMs = sekarangMs;
      mulaiSegmenEpochMs = sekarangEpochMs;
    }
  }

  function cobaAktifkanCC() {
    if (sudahCobaAutoCC) return;
    sudahCobaAutoCC = true;
    chrome.storage.local.get(["autoAktifkanCC"], (res) => {
      if (!res || !res.autoAktifkanCC) return;
      const btnCC = document.querySelector(
        'button[aria-label*="Aktifkan teks" i], button[aria-label*="Turn on captions" i]'
      );
      if (btnCC) {
        btnCC.click();
      }
    });
  }

  function kirimKeBackground(tipe, payload) {
    try {
      chrome.runtime.sendMessage({ tipe, payload });
    } catch (_) {}
  }

  function mulaiSesiMeet(kode) {
    dalamPanggilan = true;
    kodeAktif = kode;
    waktuMulaiMs = Date.now();
    antreanSpeakerEvents = [];
    pembicaraTerakhir = "";
    sumberTerakhir = "tile";
    confidenceTerakhir = 1.0;
    mulaiSegmenSpeakerMs = 0;
    mulaiSegmenEpochMs = waktuMulaiMs;
    teksCaptionTerakhir = "";
    waktuCaptionBerubahMs = 0;
    sudahCobaAutoCC = false;

    kirimKeBackground("MEET_START", {
      meetingCode: kodeAktif,
      judul: ambilJudulMeeting(),
      meetUrl: window.location.href,
      peserta: ambilDaftarPeserta()
    });

    setTimeout(cobaAktifkanCC, 2500);

    if (intervalPembicara) clearInterval(intervalPembicara);
    intervalPembicara = setInterval(catatSampelPembicara, 500);

    if (intervalHeartbeat) clearInterval(intervalHeartbeat);
    intervalHeartbeat = setInterval(() => {
      if (!dalamPanggilan) return;
      catatSampelPembicara();
      const eventsKirim = antreanSpeakerEvents.splice(0, antreanSpeakerEvents.length);
      kirimKeBackground("MEET_HEARTBEAT", {
        meetingCode: kodeAktif,
        judul: ambilJudulMeeting(),
        micMuted: cekMicMuted(),
        peserta: ambilDaftarPeserta(),
        speakerEvents: eventsKirim
      });
    }, 5000);
  }

  function hentikanSesiMeet() {
    if (!dalamPanggilan) return;
    const sekarangEpochMs = Date.now();
    const sekarangMs = Math.max(0, sekarangEpochMs - waktuMulaiMs);
    catatSampelPembicara();
    dorongEventPembicara(sekarangMs, sekarangEpochMs);
    pembicaraTerakhir = "";
    const sisaEvents = antreanSpeakerEvents.splice(0, antreanSpeakerEvents.length);

    dalamPanggilan = false;
    if (intervalHeartbeat) {
      clearInterval(intervalHeartbeat);
      intervalHeartbeat = null;
    }
    if (intervalPembicara) {
      clearInterval(intervalPembicara);
      intervalPembicara = null;
    }
    const kode = kodeAktif;
    kodeAktif = "";
    kirimKeBackground("MEET_STOP", {
      meetingCode: kode,
      speakerEvents: sisaEvents
    });
  }

  function periksaStatusPanggilan() {
    const kode = ambilKodeMeet();
    const tombolKeluar = kode ? cariTombolKeluar() : null;
    if (kode && tombolKeluar) {
      if (!dalamPanggilan) {
        mulaiSesiMeet(kode);
      }
    } else if (dalamPanggilan) {
      hentikanSesiMeet();
    }
  }

  let timerMutasi = null;
  const observer = new MutationObserver(() => {
    if (timerMutasi) return;
    timerMutasi = setTimeout(() => {
      timerMutasi = null;
      periksaStatusPanggilan();
    }, 300);
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
  setInterval(periksaStatusPanggilan, 2000);
  window.addEventListener("beforeunload", hentikanSesiMeet);
})();
