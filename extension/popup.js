const BASE_URL = "http://127.0.0.1:8765";

const statePopup = {
  statusTerakhir: "OFFLINE",
  durasiAktifDetik: 0,
  sedangProsesAksi: false,
  modeMicTerakhir: "",
  micAktifTerakhir: false,
  sedangUbahMic: false,
  timerPesanMic: null,
  timerSinkronMic: null,
  intervalTimer: null,
  intervalSinkron: null,
};

function formatDurasi(detik) {
  const s = Math.max(0, Number(detik) || 0);
  const m = String(Math.floor(s / 60)).padStart(2, "0");
  const d = String(s % 60).padStart(2, "0");
  return `${m}:${d}`;
}

async function ambilTokenPopup(paksaRefresh = false) {
  if (!paksaRefresh && typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
    const tersimpan = await chrome.storage.local.get(["localToken"]);
    if (tersimpan && tersimpan.localToken) {
      return tersimpan.localToken;
    }
  }
  const resp = await fetch(`${BASE_URL}/api/bootstrap`);
  if (!resp.ok) throw new Error("Layanan belum aktif");
  const data = await resp.json();
  if (data.localToken) {
    if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
      await chrome.storage.local.set({ localToken: data.localToken });
    }
    return data.localToken;
  }
  throw new Error("Token tidak tersedia");
}

async function kirimApiPopup(path, opsi = {}) {
  const buatOpsi = (token) => {
    const headers = Object.assign({}, opsi.headers || {}, {
      "X-Local-Token": token,
    });
    if (opsi.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    return Object.assign({}, opsi, { headers });
  };

  let token = await ambilTokenPopup(false);
  let resp = await fetch(`${BASE_URL}${path}`, buatOpsi(token));
  if (resp.status === 401) {
    token = await ambilTokenPopup(true);
    resp = await fetch(`${BASE_URL}${path}`, buatOpsi(token));
  }
  if (!resp.ok) {
    let pesan = `HTTP ${resp.status}`;
    try {
      const errData = await resp.json();
      pesan = errData.detail || errData.error || errData.pesan || pesan;
    } catch (_) {}
    throw new Error(pesan);
  }
  return resp.json();
}

function sinkronkanBadgePopup(status) {
  if (typeof chrome === "undefined" || !chrome.action) return;
  if (status === "RECORDING") {
    chrome.action.setBadgeText({ text: "REC" });
    chrome.action.setBadgeBackgroundColor({ color: "#DC2626" });
  } else if (status === "FINALIZING") {
    chrome.action.setBadgeText({ text: "..." });
    chrome.action.setBadgeBackgroundColor({ color: "#D97706" });
  } else if (status === "OFFLINE") {
    chrome.action.setBadgeText({ text: "!" });
    chrome.action.setBadgeBackgroundColor({ color: "#B45309" });
  } else {
    chrome.action.setBadgeText({ text: "" });
    chrome.action.setBadgeBackgroundColor({ color: "#64748B" });
  }
}

function tampilkanPesanAksi(teks, tipe = "") {
  const elPesan = document.getElementById("pesanAksi");
  if (!elPesan) return;
  if (!teks) {
    elPesan.textContent = "";
    elPesan.className = "pesan-aksi tersembunyi";
    return;
  }
  elPesan.textContent = teks;
  elPesan.className = tipe ? `pesan-aksi ${tipe}` : "pesan-aksi";
}

function perbaruiLabelTombol(tombol, teks) {
  const span = tombol ? tombol.querySelector("span") : null;
  if (span) {
    span.textContent = teks;
  }
}

function tampilkanPesanMic(teks, tipe = "", autoTutupMs = 0) {
  if (statePopup.timerPesanMic) {
    clearTimeout(statePopup.timerPesanMic);
    statePopup.timerPesanMic = null;
  }
  const elPesan = document.getElementById("pesanMic");
  if (!elPesan) return;
  if (!teks) {
    elPesan.textContent = "";
    elPesan.className = "pesan-aksi tersembunyi";
    return;
  }
  elPesan.textContent = teks;
  elPesan.className = tipe ? `pesan-aksi ${tipe}` : "pesan-aksi";
  if (autoTutupMs > 0) {
    statePopup.timerPesanMic = setTimeout(() => {
      statePopup.timerPesanMic = null;
      const elSaatIni = document.getElementById("pesanMic");
      if (elSaatIni) {
        elSaatIni.textContent = "";
        elSaatIni.className = "pesan-aksi tersembunyi";
      }
    }, autoTutupMs);
  }
}

function terapkanModeMicKeUi(modeMic, micAktif, statusSesi) {
  const modeValid = ["auto_gmeet", "on", "off"].includes(modeMic) ? modeMic : "";
  statePopup.modeMicTerakhir = modeValid;
  statePopup.micAktifTerakhir = Boolean(micAktif);

  document.querySelectorAll(".btn-mic-mode").forEach((btn) => {
    const terpilih = Boolean(modeValid) && btn.dataset.modeMic === modeValid;
    btn.classList.toggle("aktif", terpilih);
    btn.classList.toggle("mode-off", terpilih && modeValid === "off");
    btn.setAttribute("aria-checked", terpilih ? "true" : "false");
  });

  const teksStatusMic = document.getElementById("teksStatusMic");
  if (!teksStatusMic) return;

  if (statusSesi === "OFFLINE" || !modeValid) {
    teksStatusMic.textContent = "Tidak terhubung";
    teksStatusMic.className = "status-mic-teks";
  } else if (modeValid === "on") {
    teksStatusMic.textContent = "Selalu Aktif";
    teksStatusMic.className = "status-mic-teks aktif";
  } else if (modeValid === "off") {
    teksStatusMic.textContent = "Mati";
    teksStatusMic.className = "status-mic-teks mati";
  } else if (statusSesi === "RECORDING") {
    teksStatusMic.textContent = micAktif ? "Otomatis (Aktif)" : "Otomatis (Mati)";
    teksStatusMic.className = micAktif ? "status-mic-teks aktif" : "status-mic-teks mati";
  } else {
    teksStatusMic.textContent = "Otomatis GMeet";
    teksStatusMic.className = "status-mic-teks";
  }
}

function sinkronkanStateTombol() {
  const btnMulai = document.getElementById("btnMulaiManual");
  const btnStop = document.getElementById("btnStopRekam");
  if (btnMulai) {
    btnMulai.disabled = statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "IDLE";
  }
  if (btnStop) {
    btnStop.disabled = statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "RECORDING";
  }
  document.querySelectorAll(".btn-mic-mode").forEach((btn) => {
    btn.disabled = statePopup.sedangUbahMic || statePopup.statusTerakhir === "OFFLINE";
  });
}

function terapkanStatusKeUi(data) {
  const teksStatus = document.getElementById("teksStatus");
  const teksDetail = document.getElementById("teksDetail");
  const grupJudul = document.getElementById("grupJudulManual");
  const btnMulai = document.getElementById("btnMulaiManual");
  const btnStop = document.getElementById("btnStopRekam");

  const statusSebelum = statePopup.statusTerakhir;
  const status = (data && data.status) || "IDLE";
  statePopup.statusTerakhir = status;
  statePopup.durasiAktifDetik = Math.max(0, Number(data && data.durasiDetik) || 0);
  terapkanModeMicKeUi(
    data && data.modeMic,
    Boolean(data && data.audio && data.audio.micAktif),
    status
  );

  sinkronkanBadgePopup(status);
  if (statusSebelum === "FINALIZING" && status === "IDLE") {
    tampilkanPesanAksi("Rangkuman selesai dan tersimpan di Arsip Notulen.", "sukses");
  } else if (statusSebelum === "RECORDING" && status === "IDLE") {
    tampilkanPesanAksi("");
  }

  if (status === "RECORDING") {
    teksStatus.textContent = `Merekam (${formatDurasi(statePopup.durasiAktifDetik)})`;
    teksStatus.className = "status rekam";
    teksDetail.textContent = (data && data.judul) || "Sesi rekaman aktif";
    grupJudul.classList.add("tersembunyi");
    btnMulai.classList.add("tersembunyi");
    btnStop.classList.remove("tersembunyi");
    sinkronkanStateTombol();
    return;
  }

  if (status === "FINALIZING") {
    teksStatus.textContent = "Menyusun Rangkuman Final";
    teksStatus.className = "status finalizing";
    teksDetail.textContent = "Menunggu transkrip dan simpan ke Google Docs.";
    grupJudul.classList.add("tersembunyi");
    btnStop.classList.add("tersembunyi");
    btnMulai.classList.remove("tersembunyi");
    sinkronkanStateTombol();
    return;
  }

  teksStatus.textContent = "Layanan Lokal Aktif (Siap)";
  teksStatus.className = "status";
  teksDetail.textContent = "Otomatis saat masuk Google Meet, atau klik Rekam Manual.";
  grupJudul.classList.remove("tersembunyi");
  btnStop.classList.add("tersembunyi");
  btnMulai.classList.remove("tersembunyi");
  sinkronkanStateTombol();
}

function terapkanOfflineKeUi() {
  const teksStatus = document.getElementById("teksStatus");
  const teksDetail = document.getElementById("teksDetail");
  const grupJudul = document.getElementById("grupJudulManual");
  const btnMulai = document.getElementById("btnMulaiManual");
  const btnStop = document.getElementById("btnStopRekam");

  statePopup.statusTerakhir = "OFFLINE";
  statePopup.durasiAktifDetik = 0;
  sinkronkanBadgePopup("OFFLINE");
  teksStatus.textContent = "Layanan Lokal Belum Jalan";
  teksStatus.className = "status error";
  teksDetail.textContent = "Jalankan install_autostart.ps1 atau run_dev.ps1 terlebih dahulu.";
  grupJudul.classList.add("tersembunyi");
  btnStop.classList.add("tersembunyi");
  btnMulai.classList.remove("tersembunyi");
  terapkanModeMicKeUi("", false, "OFFLINE");
  tampilkanPesanMic("");
  sinkronkanStateTombol();
}

async function ubahModeMicPopup(modeBaru) {
  if (!["auto_gmeet", "on", "off"].includes(modeBaru)) {
    return;
  }
  if (
    statePopup.sedangUbahMic ||
    statePopup.statusTerakhir === "OFFLINE" ||
    modeBaru === statePopup.modeMicTerakhir
  ) {
    return;
  }

  statePopup.sedangUbahMic = true;
  sinkronkanStateTombol();
  tampilkanPesanMic("");

  const labelPesan = {
    auto_gmeet: "Mode mic: Otomatis ikuti Google Meet.",
    on: "Mode mic: Selalu aktif.",
    off: "Mode mic: Mati (fokus pemateri).",
  };

  try {
    const snapshot = await kirimApiPopup("/api/sessions/mic-mode", {
      method: "POST",
      body: JSON.stringify({ modeMic: modeBaru }),
    });
    if (snapshot) {
      terapkanStatusKeUi(snapshot);
    }
    tampilkanPesanMic(labelPesan[modeBaru], "sukses", 3000);
    // tunggu sejenak agar status aktual mic dari loop audio sinkron setelah kembali ke auto_gmeet
    if (modeBaru === "auto_gmeet" && statePopup.statusTerakhir === "RECORDING") {
      if (statePopup.timerSinkronMic) {
        clearTimeout(statePopup.timerSinkronMic);
      }
      statePopup.timerSinkronMic = setTimeout(() => {
        statePopup.timerSinkronMic = null;
        if (!statePopup.sedangUbahMic) {
          muatStatusPopup();
        }
      }, 250);
    }
  } catch (err) {
    tampilkanPesanMic(err.message || "Gagal mengubah mode mikrofon.", "gagal");
    await muatStatusPopup();
  } finally {
    statePopup.sedangUbahMic = false;
    sinkronkanStateTombol();
  }
}

async function muatStatusPopup() {
  try {
    const data = await kirimApiPopup("/api/status");
    terapkanStatusKeUi(data);
  } catch (_) {
    terapkanOfflineKeUi();
  }
}

async function mulaiRekamManual() {
  if (statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "IDLE") {
    return;
  }
  const btnMulai = document.getElementById("btnMulaiManual");
  const inputJudul = document.getElementById("inputJudulManual");
  const judul = inputJudul ? inputJudul.value.trim() : "";

  statePopup.sedangProsesAksi = true;
  btnMulai.disabled = true;
  perbaruiLabelTombol(btnMulai, "Memulai...");
  tampilkanPesanAksi("");

  try {
    const res = await kirimApiPopup("/api/sessions/manual/start", {
      method: "POST",
      body: JSON.stringify({ judul }),
    });
    if (res && res.ok === false) {
      tampilkanPesanAksi(res.pesan || "Gagal memulai rekaman.", "gagal");
    } else {
      if (inputJudul) {
        inputJudul.value = "";
      }
      tampilkanPesanAksi("Rekaman manual dimulai.", "sukses");
      if (res && res.status) {
        terapkanStatusKeUi(res.status);
      }
    }
    await muatStatusPopup();
  } catch (err) {
    tampilkanPesanAksi(err.message || "Gagal memulai rekaman.", "gagal");
    await muatStatusPopup();
  } finally {
    statePopup.sedangProsesAksi = false;
    perbaruiLabelTombol(btnMulai, "Mulai Rekam Manual");
    sinkronkanStateTombol();
  }
}

async function hentikanRekamAktif() {
  if (statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "RECORDING") {
    return;
  }
  const btnStop = document.getElementById("btnStopRekam");

  statePopup.sedangProsesAksi = true;
  btnStop.disabled = true;
  perbaruiLabelTombol(btnStop, "Menghentikan...");
  tampilkanPesanAksi("");

  try {
    const res = await kirimApiPopup("/api/sessions/stop", {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (res && res.ok === false) {
      tampilkanPesanAksi(res.pesan || "Gagal menghentikan rekaman.", "gagal");
    } else {
      tampilkanPesanAksi("Rekaman dihentikan. Sedang menyusun rangkuman...", "sukses");
    }
    await muatStatusPopup();
  } catch (err) {
    tampilkanPesanAksi(err.message || "Gagal menghentikan rekaman.", "gagal");
    await muatStatusPopup();
  } finally {
    statePopup.sedangProsesAksi = false;
    perbaruiLabelTombol(btnStop, "Hentikan Rekaman");
    sinkronkanStateTombol();
  }
}

document.addEventListener("DOMContentLoaded", () => {
  muatStatusPopup();

  document.getElementById("btnMulaiManual").addEventListener("click", mulaiRekamManual);
  document.getElementById("btnStopRekam").addEventListener("click", hentikanRekamAktif);

  const tombolModeMic = Array.from(document.querySelectorAll(".btn-mic-mode"));
  tombolModeMic.forEach((btn) => {
    btn.addEventListener("click", () => ubahModeMicPopup(btn.dataset.modeMic));
  });
  const grupMic = document.querySelector(".grup-mic-mode");
  if (grupMic) {
    grupMic.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
      const idx = tombolModeMic.indexOf(document.activeElement);
      if (idx === -1) return;
      ev.preventDefault();
      const arah = ev.key === "ArrowRight" ? 1 : -1;
      const targetBtn = tombolModeMic[(idx + arah + tombolModeMic.length) % tombolModeMic.length];
      targetBtn.focus();
      ubahModeMicPopup(targetBtn.dataset.modeMic);
    });
  }

  const inputJudul = document.getElementById("inputJudulManual");
  if (inputJudul) {
    inputJudul.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        mulaiRekamManual();
      }
    });
  }

  const chk = document.getElementById("chkAutoCC");
  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
    chrome.storage.local.get(["autoAktifkanCC"], (res) => {
      chk.checked = Boolean(res && res.autoAktifkanCC);
    });
    chk.addEventListener("change", () => {
      chrome.storage.local.set({ autoAktifkanCC: chk.checked });
    });
  }

  document.getElementById("btnBukaDashboard").addEventListener("click", () => {
    if (typeof chrome !== "undefined" && chrome.tabs && chrome.tabs.create) {
      chrome.tabs.create({ url: BASE_URL });
    } else {
      window.open(BASE_URL, "_blank", "noopener");
    }
  });

  // perbarui detik timer saat popup terbuka dan sinkronkan status berkala
  statePopup.intervalTimer = setInterval(() => {
    if (statePopup.statusTerakhir === "RECORDING") {
      statePopup.durasiAktifDetik += 1;
      document.getElementById("teksStatus").textContent = `Merekam (${formatDurasi(statePopup.durasiAktifDetik)})`;
    }
  }, 1000);

  statePopup.intervalSinkron = setInterval(() => {
    if (!statePopup.sedangProsesAksi && !statePopup.sedangUbahMic) {
      muatStatusPopup();
    }
  }, 4000);
});

window.addEventListener("beforeunload", () => {
  if (statePopup.intervalTimer) {
    clearInterval(statePopup.intervalTimer);
  }
  if (statePopup.intervalSinkron) {
    clearInterval(statePopup.intervalSinkron);
  }
  if (statePopup.timerPesanMic) {
    clearTimeout(statePopup.timerPesanMic);
  }
  if (statePopup.timerSinkronMic) {
    clearTimeout(statePopup.timerSinkronMic);
  }
});
