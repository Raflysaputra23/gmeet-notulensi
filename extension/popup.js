const BASE_URL = "http://127.0.0.1:8765";

function formatDurasi(detik) {
  const s = Math.max(0, Number(detik) || 0);
  const m = String(Math.floor(s / 60)).padStart(2, "0");
  const d = String(s % 60).padStart(2, "0");
  return `${m}:${d}`;
}

async function ambilTokenPopup(paksaRefresh = false) {
  if (!paksaRefresh) {
    const tersimpan = await chrome.storage.local.get(["localToken"]);
    if (tersimpan && tersimpan.localToken) {
      return tersimpan.localToken;
    }
  }
  const resp = await fetch(`${BASE_URL}/api/bootstrap`);
  if (!resp.ok) throw new Error("Layanan belum aktif");
  const data = await resp.json();
  if (data.localToken) {
    await chrome.storage.local.set({ localToken: data.localToken });
    return data.localToken;
  }
  throw new Error("Token tidak tersedia");
}

async function muatStatusPopup() {
  const teksStatus = document.getElementById("teksStatus");
  const teksDetail = document.getElementById("teksDetail");
  try {
    let token = await ambilTokenPopup(false);
    let resp = await fetch(`${BASE_URL}/api/status`, {
      headers: { "X-Local-Token": token }
    });
    if (resp.status === 401) {
      token = await ambilTokenPopup(true);
      resp = await fetch(`${BASE_URL}/api/status`, {
        headers: { "X-Local-Token": token }
      });
    }
    if (!resp.ok) throw new Error("Layanan belum aktif");
    const data = await resp.json();
    if (data.status === "RECORDING") {
      teksStatus.textContent = `Merekam (${formatDurasi(data.durasiDetik)})`;
      teksStatus.className = "status rekam";
      teksDetail.textContent = data.judul || "Google Meet aktif";
    } else if (data.status === "FINALIZING") {
      teksStatus.textContent = "Menyusun Rangkuman Final";
      teksStatus.className = "status finalizing";
      teksDetail.textContent = "Menunggu transkrip dan simpan ke Google Docs.";
    } else {
      teksStatus.textContent = "Layanan Lokal Aktif (Siap)";
      teksStatus.className = "status";
      teksDetail.textContent = "Masuk ke Google Meet untuk mulai merekam otomatis.";
    }
  } catch (_) {
    teksStatus.textContent = "Layanan Lokal Belum Jalan";
    teksStatus.className = "status error";
    teksDetail.textContent = "Jalankan install_autostart.ps1 atau run_dev.ps1 terlebih dahulu.";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  muatStatusPopup();
  const chk = document.getElementById("chkAutoCC");
  chrome.storage.local.get(["autoAktifkanCC"], (res) => {
    chk.checked = Boolean(res && res.autoAktifkanCC);
  });
  chk.addEventListener("change", () => {
    chrome.storage.local.set({ autoAktifkanCC: chk.checked });
  });
  document.getElementById("btnBukaDashboard").addEventListener("click", () => {
    chrome.tabs.create({ url: BASE_URL });
  });
});
