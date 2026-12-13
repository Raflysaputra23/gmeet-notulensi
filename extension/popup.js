const BASE_URL = "http://127.0.0.1:8765";

const statePopup = {
  statusTerakhir: "OFFLINE",
  durasiAktifDetik: 0,
  sedangProsesAksi: false,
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

function sinkronkanStateTombol() {
  const btnMulai = document.getElementById("btnMulaiManual");
  const btnStop = document.getElementById("btnStopRekam");
  if (btnMulai) {
    btnMulai.disabled = statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "IDLE";
  }
  if (btnStop) {
    btnStop.disabled = statePopup.sedangProsesAksi || statePopup.statusTerakhir !== "RECORDING";
  }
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
  sinkronkanStateTombol();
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
    if (!statePopup.sedangProsesAksi) {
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
});
