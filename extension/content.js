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
  let micMutedTerakhir = null;
  let timerMutasiMic = null;

  const KATA_BUKAN_TOMBOL_MIC = [
    "opsi",
    "pengaturan",
    "settings",
    "options",
    "perangkat",
    "device",
    "pilih",
    "ubah",
    "lainnya",
    "more",
    "kamera",
    "camera",
    "video",
  ];

  const POLA_MIC_MUTED = [
    /\baktifkan mikrofon\b/i,
    /\bnyalakan mikrofon\b/i,
    /\bbunyikan mikrofon\b/i,
    /\bbuka bisu\b/i,
    /\bsuarakan mikrofon\b/i,
    /\bturn on microphone\b/i,
    /\bunmute microphone\b/i,
  ];

  const POLA_MIC_AKTIF = [
    /\bmatikan mikrofon\b/i,
    /\bnonaktifkan mikrofon\b/i,
    /\bbisukan mikrofon\b/i,
    /\bturn off microphone\b/i,
    /\bmute microphone\b/i,
  ];

  const IKON_BUKAN_NAMA = new Set([
    "more_vert",
    "mic_off",
    "mic",
    "push_pin",
    "keep",
    "keep_off",
    "frame_person",
    "present_to_all",
    "visual_effects",
    "closed_caption",
    "videocam",
    "videocam_off",
  ]);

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

  function elemenTerlihat(el) {
    if (!el || typeof el.getAttribute !== "function") return false;
    if (typeof window !== "undefined" && typeof window.getComputedStyle === "function") {
      const style = window.getComputedStyle(el);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        parseFloat(style.opacity || "1") <= 0.1
      ) {
        return false;
      }
    }
    if (typeof el.getBoundingClientRect === "function") {
      const rect = el.getBoundingClientRect();
      if (rect && rect.width === 0 && rect.height === 0) return false;
    }
    return true;
  }

  function dalamTilePeserta(el) {
    if (!el) return false;
    if (typeof el.closest === "function") {
      const tile = el.closest("[data-participant-id]");
      if (tile) return true;
    }
    let cur = el;
    while (cur && typeof cur.getAttribute === "function") {
      if (cur.getAttribute("data-participant-id") !== null) return true;
      cur = cur.parentElement;
    }
    return false;
  }

  function cariWadahBarKontrol() {
    const btnKeluar = cariTombolKeluar();
    if (!btnKeluar) return null;
    let induk = btnKeluar.parentElement;
    for (let i = 0; i < 4 && induk; i += 1) {
      if (induk.querySelectorAll && induk.querySelectorAll('button, [role="button"]').length >= 3) {
        return induk;
      }
      induk = induk.parentElement;
    }
    return null;
  }

  function ambilTeksTooltipElemen(el) {
    if (!el) return "";
    const bagian = [
      el.getAttribute("aria-label") || "",
      el.getAttribute("data-tooltip") || "",
      el.getAttribute("title") || "",
    ];
    const tooltipId = el.getAttribute("data-tooltip-id");
    if (tooltipId) {
      const tipEl = document.getElementById(tooltipId);
      if (tipEl && tipEl.textContent) {
        bagian.push(tipEl.textContent);
      }
    }
    return bagian.join(" ").replace(/\s+/g, " ").trim();
  }

  function ambilTeksIkonDalam(el) {
    if (!el || !el.querySelectorAll) return "";
    const hasil = [];
    el.querySelectorAll("i, span.google-material-icons, span.material-icons, span.material-symbols-outlined").forEach((ikon) => {
      const teks = (ikon.textContent || "").trim().toLowerCase();
      if (teks) hasil.push(teks);
    });
    return hasil.join(" ");
  }

  function adalahTombolKontrolLain(teksLower, teksIkonLower) {
    if (teksIkonLower.includes("videocam")) return true;
    return KATA_BUKAN_TOMBOL_MIC.some((kata) => teksLower.includes(kata));
  }

  function cekStatusMicGmeet() {
    // prioritaskan bar kontrol panggilan lalu fallback ke luar tile peserta
    const wadahKontrol = cariWadahBarKontrol();
    const daftarWadah = wadahKontrol ? [wadahKontrol, document] : [document];

    // lapis 1: baca atribut data-is-muted khusus tombol kontrol mikrofon di luar tile peserta
    for (const wadah of daftarWadah) {
      const kandidatMutedAttr = wadah.querySelectorAll('button[data-is-muted], [role="button"][data-is-muted]');
      for (const el of kandidatMutedAttr) {
        if (dalamTilePeserta(el) || !elemenTerlihat(el)) continue;
        const teks = ambilTeksTooltipElemen(el).toLowerCase();
        const ikon = ambilTeksIkonDalam(el);
        if (adalahTombolKontrolLain(teks, ikon)) continue;
        const cocokMic =
          teks.includes("mikrofon") ||
          teks.includes("microphone") ||
          /\bmic\b/.test(teks) ||
          /\bmic(_off)?\b/.test(ikon);
        if (cocokMic) {
          return {
            muted: el.getAttribute("data-is-muted") === "true",
            terdeteksi: true,
          };
        }
      }
    }

    // lapis 2: baca label tombol bahasa indonesia maupun inggris dengan batas kata yang ketat
    for (const wadah of daftarWadah) {
      const semuaTombol = wadah.querySelectorAll('button, [role="button"]');
      for (const btn of semuaTombol) {
        if (dalamTilePeserta(btn) || !elemenTerlihat(btn)) continue;
        const teks = ambilTeksTooltipElemen(btn).toLowerCase();
        const ikon = ambilTeksIkonDalam(btn);
        if (!teks || adalahTombolKontrolLain(teks, ikon)) continue;
        if (POLA_MIC_AKTIF.some((pola) => pola.test(teks))) {
          return { muted: false, terdeteksi: true };
        }
        if (POLA_MIC_MUTED.some((pola) => pola.test(teks))) {
          return { muted: true, terdeteksi: true };
        }
      }
    }

    // lapis 3: periksa ikon mic_off / mic di bar kontrol panggilan sekitar tombol keluar
    const tombolKontrol = (wadahKontrol || document).querySelectorAll('button, [role="button"]');
    for (const btn of tombolKontrol) {
      if (dalamTilePeserta(btn) || !elemenTerlihat(btn)) continue;
      const teks = ambilTeksTooltipElemen(btn).toLowerCase();
      const ikon = ambilTeksIkonDalam(btn);
      if (adalahTombolKontrolLain(teks, ikon)) continue;
      if (/\bmic_off\b/.test(ikon)) {
        return { muted: true, terdeteksi: true };
      }
      if (/\bmic\b/.test(ikon)) {
        return { muted: false, terdeteksi: true };
      }
    }

    return {
      muted: micMutedTerakhir !== null ? micMutedTerakhir : true,
      terdeteksi: false,
    };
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

  function adalahLabelDiriSendiri(teksMentah) {
    const bersih = String(teksMentah || "").replace(/\s+/g, " ").trim();
    const lower = bersih.toLowerCase();
    return (
      lower === "anda" ||
      lower === "you" ||
      /\((anda|you)\)\s*$/i.test(bersih)
    );
  }

  function ambilNamaDariTile(tile) {
    if (!tile || !tile.querySelectorAll) return { nama: "", namaMentah: "" };
    const kandidatEl = tile.querySelectorAll("[data-self-name], .zWGUib, .XEazBc, [data-tooltip], [title]");
    for (const el of kandidatEl) {
      const mentah = String(
        el.textContent || el.getAttribute("data-tooltip") || el.getAttribute("title") || ""
      ).replace(/\s+/g, " ").trim();
      if (!mentah) continue;
      const lower = mentah.toLowerCase();
      if (IKON_BUKAN_NAMA.has(lower)) continue;
      if (lower.includes("more_vert") || lower.includes("mic_off")) continue;
      const tanpaAnda = mentah.replace(/\s*\((anda|you)\)\s*$/i, "").trim();
      const namaBersih = bersihkanNamaPembicara(tanpaAnda || mentah);
      if (
        namaBersih &&
        namaBersih.length > 1 &&
        namaBersih.length < 70 &&
        !IKON_BUKAN_NAMA.has(namaBersih.toLowerCase())
      ) {
        return { nama: namaBersih, namaMentah: mentah };
      }
    }
    return { nama: "", namaMentah: "" };
  }

  function ambilDaftarPeserta() {
    const hasil = new Set();
    document.querySelectorAll("[data-participant-id]").forEach((tile) => {
      const { nama } = ambilNamaDariTile(tile);
      const lower = nama.toLowerCase();
      if (nama && lower !== "anda" && lower !== "you") {
        hasil.add(nama);
      }
    });
    return Array.from(hasil).slice(0, 30);
  }

  function deteksiPembicaraDariCaption() {
    // cari nama pembicara terbaru dari live caption dan pastikan teksnya benar-benar baru diperbarui
    const selectorCaption = [
      '[aria-label*="Teks" i] .NWpY1d',
      '[aria-label*="Captions" i] .NWpY1d',
      ".nMcdL .NWpY1d",
      '[jsname="YSxPC"] .NWpY1d',
      ".a4cQT .zs7s8d",
      '[aria-live="polite"] .NWpY1d',
      '[aria-live="polite"] .zs7s8d',
    ].join(", ");
    const blokCaption = document.querySelectorAll(selectorCaption);
    if (!blokCaption.length) return "";
    const terakhir = blokCaption[blokCaption.length - 1];
    const nama = bersihkanNamaPembicara(terakhir.textContent || "");
    if (!nama || adalahLabelDiriSendiri(nama)) return "";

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

  function tileSedangMuted(tile, ariaLower) {
    if (ariaLower.includes("dibisukan") || ariaLower.includes("muted")) return true;
    const mutedAttr = tile.querySelector('[data-is-muted="true"]');
    if (mutedAttr && elemenTerlihat(mutedAttr)) return true;
    const ikonElems = tile.querySelectorAll("i, span.google-material-icons, span.material-icons, span.material-symbols-outlined");
    for (const ikon of ikonElems) {
      if ((ikon.textContent || "").trim().toLowerCase() === "mic_off" && elemenTerlihat(ikon)) {
        return true;
      }
    }
    return false;
  }

  function deteksiPembicaraDariTile() {
    // saring tile aktif secara selektif agar indikator statis atau peserta muted tidak lengket
    const kandidat = document.querySelectorAll("[data-participant-id]");
    const kandidatKuat = [];
    const kandidatLemah = [];

    for (const tile of kandidat) {
      if (tile.getAttribute("data-is-self") === "true") continue;
      const aria = (tile.getAttribute("aria-label") || "").toLowerCase();
      if (tileSedangMuted(tile, aria)) continue;

      const { nama, namaMentah } = ambilNamaDariTile(tile);
      if (!nama || adalahLabelDiriSendiri(namaMentah)) continue;

      const punyaAriaBicara =
        aria.includes("sedang berbicara") ||
        aria.includes("speaking") ||
        aria.includes("is talking") ||
        Boolean(tile.querySelector('[aria-label*="sedang berbicara" i], [aria-label*="speaking" i], [aria-label*="is talking" i]'));

      const elAnimasiKuat = tile.querySelector(".kssMZb, .S7urwe, .MNVeJb, .JHK7jb");
      const punyaAnimasiKuat = Boolean(elAnimasiKuat && elemenTerlihat(elAnimasiKuat));

      if (punyaAriaBicara || punyaAnimasiKuat) {
        if (!kandidatKuat.includes(nama)) kandidatKuat.push(nama);
        continue;
      }

      const elIndikatorLemah = tile.querySelector(".gjg47c, .IisKdb");
      if (elIndikatorLemah && elemenTerlihat(elIndikatorLemah)) {
        if (!kandidatLemah.includes(nama)) kandidatLemah.push(nama);
      }
    }

    if (kandidatKuat.length === 1) return kandidatKuat[0];
    if (kandidatKuat.length > 1) return kandidatKuat[0];
    // jika beberapa tile hanya memakai indikator statis tanpa kejelasan siapa bicara, hindari salah tebak
    if (kandidatLemah.length === 1) return kandidatLemah[0];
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
        'button[aria-label*="Aktifkan teks" i], button[aria-label*="Nyalakan teks" i], button[aria-label*="Aktifkan subtitle" i], button[aria-label*="Turn on captions" i]'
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

  function kirimHeartbeatSekarang() {
    if (!dalamPanggilan || !kodeAktif) return;
    catatSampelPembicara();
    const statusMic = cekStatusMicGmeet();
    if (statusMic.terdeteksi) {
      micMutedTerakhir = statusMic.muted;
    }
    const eventsKirim = antreanSpeakerEvents.splice(0, antreanSpeakerEvents.length);
    kirimKeBackground("MEET_HEARTBEAT", {
      meetingCode: kodeAktif,
      judul: ambilJudulMeeting(),
      micMuted: statusMic.muted,
      micTerdeteksi: statusMic.terdeteksi,
      peserta: ambilDaftarPeserta(),
      speakerEvents: eventsKirim,
    });
  }

  function pantauPerubahanMic() {
    if (!dalamPanggilan) return;
    const statusMic = cekStatusMicGmeet();
    if (statusMic.terdeteksi && statusMic.muted !== micMutedTerakhir) {
      micMutedTerakhir = statusMic.muted;
      kirimHeartbeatSekarang();
    }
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

    const statusAwal = cekStatusMicGmeet();
    micMutedTerakhir = statusAwal.terdeteksi ? statusAwal.muted : null;

    kirimKeBackground("MEET_START", {
      meetingCode: kodeAktif,
      judul: ambilJudulMeeting(),
      meetUrl: window.location.href,
      peserta: ambilDaftarPeserta(),
      micMuted: statusAwal.muted,
      micTerdeteksi: statusAwal.terdeteksi,
    });

    setTimeout(cobaAktifkanCC, 2500);

    if (intervalPembicara) clearInterval(intervalPembicara);
    intervalPembicara = setInterval(() => {
      pantauPerubahanMic();
      catatSampelPembicara();
    }, 500);

    if (intervalHeartbeat) clearInterval(intervalHeartbeat);
    intervalHeartbeat = setInterval(kirimHeartbeatSekarang, 5000);
  }

  function hentikanSesiMeet() {
    if (!dalamPanggilan) return;
    const sekarangEpochMs = Date.now();
    const sekarangMs = Math.max(0, sekarangEpochMs - waktuMulaiMs);
    catatSampelPembicara();
    dorongEventPembicara(sekarangMs, sekarangEpochMs);
    pembicaraTerakhir = "";
    micMutedTerakhir = null;
    if (timerMutasiMic) {
      clearTimeout(timerMutasiMic);
      timerMutasiMic = null;
    }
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

  const observerAtributMic = new MutationObserver(() => {
    if (!dalamPanggilan || timerMutasiMic) return;
    timerMutasiMic = setTimeout(() => {
      timerMutasiMic = null;
      pantauPerubahanMic();
    }, 150);
  });
  observerAtributMic.observe(document.documentElement, {
    attributes: true,
    subtree: true,
    attributeFilter: ["data-is-muted", "aria-label"],
  });
  setInterval(periksaStatusPanggilan, 2000);
  window.addEventListener("beforeunload", hentikanSesiMeet);
})();
