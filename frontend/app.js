const stateApp = {
  token: "",
  status: null,
  transkrip: [],
  liveSummaries: [],
  importantAlerts: [],
  qaLive: [],
  sesiArsipTerpilih: null,
  sedangSyncGdocsLokal: null,
  sesiSedangRegenerate: new Set(),
  progresFinalisasi: null,
  progresRegenerate: {},
  sedangCatchupInstan: false,
  sedangTanyaLive: false,
  sedangMuatPerangkat: false,
  timerDeviceChange: null,
  timerInterval: null,
};

const meterAudioAnim = {
  targetLoop: 0,
  targetMic: 0,
  tampilLoop: 0,
  tampilMic: 0,
  rafId: null,
  terakhirMs: 0,
};

// path svg resmi dari paket phosphor-icons untuk UI bebas emote dan simbol ascii
const IKON_PHOSPHOR = {
  moon: "M233.54,142.23a8,8,0,0,0-8-2,88.08,88.08,0,0,1-109.8-109.8,8,8,0,0,0-10-10,104.84,104.84,0,0,0-52.91,37A104,104,0,0,0,136,224a103.09,103.09,0,0,0,62.52-20.88,104.84,104.84,0,0,0,37-52.91A8,8,0,0,0,233.54,142.23ZM188.9,190.34A88,88,0,0,1,65.66,67.11a89,89,0,0,1,31.4-26A106,106,0,0,0,96,56,104.11,104.11,0,0,0,200,160a106,106,0,0,0,14.92-1.06A89,89,0,0,1,188.9,190.34Z",
  sun: "M120,40V16a8,8,0,0,1,16,0V40a8,8,0,0,1-16,0Zm72,88a64,64,0,1,1-64-64A64.07,64.07,0,0,1,192,128Zm-16,0a48,48,0,1,0-48,48A48.05,48.05,0,0,0,176,128ZM58.34,69.66A8,8,0,0,0,69.66,58.34l-16-16A8,8,0,0,0,42.34,53.66Zm0,116.68-16,16a8,8,0,0,0,11.32,11.32l16-16a8,8,0,0,0-11.32-11.32ZM192,72a8,8,0,0,0,5.66-2.34l16-16a8,8,0,0,0-11.32-11.32l-16,16A8,8,0,0,0,192,72Zm5.66,114.34a8,8,0,0,0-11.32,11.32l16,16a8,8,0,0,0,11.32-11.32ZM48,128a8,8,0,0,0-8-8H16a8,8,0,0,0,0,16H40A8,8,0,0,0,48,128Zm80,80a8,8,0,0,0-8,8v24a8,8,0,0,0,16,0V216A8,8,0,0,0,128,208Zm112-88H216a8,8,0,0,0,0,16h24a8,8,0,0,0,0-16Z",
  warningCircle: "M128,24A104,104,0,1,0,232,128,104.11,104.11,0,0,0,128,24Zm0,192a88,88,0,1,1,88-88A88.1,88.1,0,0,1,128,216Zm-8-80V80a8,8,0,0,1,16,0v56a8,8,0,0,1-16,0Zm20,36a12,12,0,1,1-12-12A12,12,0,0,1,140,172Z",
  arrowSquareOut: "M224,104a8,8,0,0,1-16,0V59.32l-66.33,66.34a8,8,0,0,1-11.32-11.32L196.68,48H152a8,8,0,0,1,0-16h64a8,8,0,0,1,8,8Zm-40,24a8,8,0,0,0-8,8v72H48V80h72a8,8,0,0,0,0-16H48A16,16,0,0,0,32,80V208a16,16,0,0,0,16,16H176a16,16,0,0,0,16-16V136A8,8,0,0,0,184,128Z",
  cloudArrowUp: "M178.34,165.66,160,147.31V208a8,8,0,0,1-16,0V147.31l-18.34,18.35a8,8,0,0,1-11.32-11.32l32-32a8,8,0,0,1,11.32,0l32,32a8,8,0,0,1-11.32,11.32ZM160,40A88.08,88.08,0,0,0,81.29,88.68,64,64,0,1,0,72,216h40a8,8,0,0,0,0-16H72a48,48,0,0,1,0-96c1.1,0,2.2,0,3.29.12A88,88,0,0,0,72,128a8,8,0,0,0,16,0,72,72,0,1,1,100.8,66,8,8,0,0,0,3.2,15.34,7.9,7.9,0,0,0,3.2-.68A88,88,0,0,0,160,40Z",
  copy: "M216,32H88a8,8,0,0,0-8,8V80H40a8,8,0,0,0-8,8V216a8,8,0,0,0,8,8H168a8,8,0,0,0,8-8V176h40a8,8,0,0,0,8-8V40A8,8,0,0,0,216,32ZM160,208H48V96H160Zm48-48H176V88a8,8,0,0,0-8-8H96V48H208Z",
  downloadSimple: "M224,144v64a8,8,0,0,1-8,8H40a8,8,0,0,1-8-8V144a8,8,0,0,1,16,0v56H208V144a8,8,0,0,1,16,0Zm-101.66,5.66a8,8,0,0,0,11.32,0l40-40a8,8,0,0,0-11.32-11.32L136,124.69V32a8,8,0,0,0-16,0v92.69L93.66,98.34a8,8,0,0,0-11.32,11.32Z",
  arrowsClockwise: "M224,48V96a8,8,0,0,1-8,8H168a8,8,0,0,1,0-16h28.69L182.06,73.37a79.56,79.56,0,0,0-56.13-23.43h-.45A79.52,79.52,0,0,0,69.59,72.71,8,8,0,0,1,58.41,61.27a96,96,0,0,1,135,.79L208,76.69V48a8,8,0,0,1,16,0ZM186.41,183.29a80,80,0,0,1-112.47-.66L59.31,168H88a8,8,0,0,0,0-16H40a8,8,0,0,0-8,8v48a8,8,0,0,0,16,0V179.31l14.63,14.63A95.43,95.43,0,0,0,130,222.06h.53a95.36,95.36,0,0,0,67.07-27.33,8,8,0,0,0-11.18-11.44Z",
  trash: "M216,48H176V40a24,24,0,0,0-24-24H104A24,24,0,0,0,80,40v8H40a8,8,0,0,0,0,16h8V208a16,16,0,0,0,16,16H192a16,16,0,0,0,16-16V64h8a8,8,0,0,0,0-16ZM96,40a8,8,0,0,1,8-8h48a8,8,0,0,1,8,8v8H96Zm96,168H64V64H192ZM112,104v64a8,8,0,0,1-16,0V104a8,8,0,0,1,16,0Zm48,0v64a8,8,0,0,1-16,0V104a8,8,0,0,1,16,0Z",
  arrowRight: "M221.66,133.66l-72,72a8,8,0,0,1-11.32-11.32L196.69,136H40a8,8,0,0,1,0-16H196.69L138.34,61.66a8,8,0,0,1,11.32-11.32l72,72A8,8,0,0,1,221.66,133.66Z",
  checkCircle: "M173.66,98.34a8,8,0,0,1,0,11.32l-56,56a8,8,0,0,1-11.32,0l-24-24a8,8,0,0,1,11.32-11.32L112,148.69l50.34-50.35A8,8,0,0,1,173.66,98.34ZM232,128A104,104,0,1,1,128,24,104.11,104.11,0,0,1,232,128Zm-16,0a88,88,0,1,0-88,88A88.1,88.1,0,0,0,216,128Z",
  x: "M205.66,194.34a8,8,0,0,1-11.32,11.32L128,139.31,61.66,205.66a8,8,0,0,1-11.32-11.32L116.69,128,50.34,61.66A8,8,0,0,1,61.66,50.34L128,116.69l66.34-66.35a8,8,0,0,1,11.32,11.32L139.31,128Z",
};

function buatIkonSvg(nama, ukuran = 16) {
  const pathData = IKON_PHOSPHOR[nama];
  if (!pathData) return "";
  return `<svg class="ikon" style="width:${ukuran}px;height:${ukuran}px" viewBox="0 0 256 256" fill="currentColor" aria-hidden="true"><path d="${pathData}"/></svg>`;
}

function el(id) {
  return document.getElementById(id);
}

function tampilkanToast({
  tipe = "info",
  judul = "",
  pesan = "",
  aksiLabel = "",
  onAksi = null,
  tautanUrl = "",
  tautanLabel = "",
  durasiMs = 7000,
}) {
  const wadah = el("wadahNotifikasi");
  if (!wadah) return;

  while (wadah.children.length >= 3) {
    wadah.removeChild(wadah.firstElementChild);
  }

  const toast = document.createElement("div");
  const kelasTipe = ["sukses", "gagal", "peringatan", "info"].includes(tipe) ? tipe : "info";
  toast.className = `toast-item toast-${kelasTipe}`;
  toast.setAttribute("role", kelasTipe === "gagal" ? "alert" : "status");

  const ikonNama = kelasTipe === "sukses" ? "checkCircle" : "warningCircle";
  const tautanAman = urlGoogleDocsAman(tautanUrl)
    ? `<a href="${escapeHtml(tautanUrl)}" target="_blank" rel="noopener noreferrer" class="btn-sekunder">${buatIkonSvg("arrowSquareOut", 15)}<span>${escapeHtml(tautanLabel || "Buka Google Docs")}</span></a>`
    : "";
  const tombolAksiHtml = aksiLabel && typeof onAksi === "function"
    ? `<button type="button" class="btn-utama toast-btn-aksi"><span>${escapeHtml(aksiLabel)}</span></button>`
    : "";
  const blokAksi = tombolAksiHtml || tautanAman
    ? `<div class="toast-aksi">${tombolAksiHtml}${tautanAman}</div>`
    : "";

  toast.innerHTML = `
    <span class="toast-ikon">${buatIkonSvg(ikonNama, 20)}</span>
    <div class="toast-isi">
      <p class="toast-judul">${escapeHtml(judul)}</p>
      <p class="toast-pesan">${escapeHtml(pesan)}</p>
      ${blokAksi}
    </div>
    <button type="button" class="btn-ikon-tutup toast-tutup" aria-label="Tutup notifikasi">${buatIkonSvg("x", 15)}</button>
  `;

  let timerId = null;
  const tutupToast = () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    if (toast.parentElement) {
      toast.parentElement.removeChild(toast);
    }
  };

  toast.querySelector(".toast-tutup").addEventListener("click", tutupToast);
  const btnAksi = toast.querySelector(".toast-btn-aksi");
  if (btnAksi && typeof onAksi === "function") {
    btnAksi.addEventListener("click", () => {
      onAksi();
      tutupToast();
    });
  }
  if (durasiMs > 0) {
    timerId = setTimeout(tutupToast, durasiMs);
  }
  wadah.appendChild(toast);
}

function tampilkanBannerError(pesan) {
  const banner = el("bannerKoneksi");
  banner.innerHTML = `${buatIkonSvg("warningCircle", 18)}<span>${escapeHtml(pesan)}</span>`;
  banner.classList.remove("tersembunyi");
}

function sembunyikanBannerError() {
  el("bannerKoneksi").classList.add("tersembunyi");
}

function urlGoogleDocsAman(url) {
  return /^https:\/\/docs\.google\.com\/[^\s"'<>]+$/i.test(String(url || "").trim());
}

function escapeHtml(teks) {
  return String(teks == null ? "" : teks)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDetik(totalDetik) {
  const s = Math.max(0, Number(totalDetik) || 0);
  const jam = Math.floor(s / 3600);
  const menit = Math.floor((s % 3600) / 60);
  const detik = s % 60;
  return [jam, menit, detik].map((v) => String(v).padStart(2, "0")).join(":");
}

function formatMs(ms) {
  const total = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
  const menit = Math.floor(total / 60);
  const detik = total % 60;
  return `${String(menit).padStart(2, "0")}:${String(detik).padStart(2, "0")}`;
}

async function apiFetch(url, opsi = {}) {
  const headers = Object.assign({}, opsi.headers || {});
  if (stateApp.token) {
    headers["X-Local-Token"] = stateApp.token;
  }
  if (opsi.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(url, Object.assign({}, opsi, { headers }));
  if (!resp.ok) {
    let pesan = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      pesan = data.detail || data.error || pesan;
    } catch (_) {}
    throw new Error(pesan);
  }
  const tipe = resp.headers.get("content-type") || "";
  if (tipe.includes("application/json")) {
    return resp.json();
  }
  return resp.text();
}

function terapkanTema(tema) {
  const btn = el("btnTema");
  if (tema === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
    btn.innerHTML = `${buatIkonSvg("sun", 16)}<span>Mode Terang</span>`;
  } else {
    document.documentElement.removeAttribute("data-theme");
    btn.innerHTML = `${buatIkonSvg("moon", 16)}<span>Mode Gelap</span>`;
  }
  localStorage.setItem("notulen_tema", tema);
}

function pindahTab(namaTab) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const aktif = btn.dataset.tab === namaTab;
    btn.classList.toggle("aktif", aktif);
    btn.setAttribute("aria-selected", aktif ? "true" : "false");
  });
  document.querySelectorAll(".panel-tab").forEach((panel) => {
    panel.classList.toggle("aktif", panel.id === `panel-${namaTab}`);
  });
  if (namaTab === "arsip") {
    muatDaftarArsip();
  } else if (namaTab === "pengaturan") {
    muatPengaturan()
      .then(() => muatPerangkatAudio())
      .catch((err) => {
        const st = el("statusSimpanPengaturan");
        st.textContent = `Gagal memuat pengaturan: ${err.message}`;
        st.className = "teks-status-tes gagal";
      });
  }
}

function renderStatusLive() {
  const st = stateApp.status;
  if (!st) return;
  const pill = el("pillStatus");
  pill.className = "status-pill";
  if (st.status === "RECORDING") {
    pill.textContent = "Merekam";
    pill.classList.add("status-recording");
  } else if (st.status === "FINALIZING") {
    pill.textContent = "Menyusun Rangkuman";
    pill.classList.add("status-finalizing");
  } else {
    pill.textContent = "Siap";
    pill.classList.add("status-idle");
  }

  el("timerSesi").textContent = formatDetik(st.durasiDetik || 0);
  el("judulSesiLive").textContent =
    st.status === "RECORDING"
      ? st.judul || "Sesi Aktif"
      : st.status === "FINALIZING"
      ? "Menyelesaikan Transkrip & Rangkuman Final"
      : "Menunggu Google Meet";
  const pesanFinalisasi =
    (stateApp.progresFinalisasi && stateApp.progresFinalisasi.pesan) ||
    (st.progresFinalisasi && st.progresFinalisasi.pesan) ||
    "Menyelesaikan transkrip dan menyusun rangkuman akhir...";
  el("subjudulSesiLive").textContent =
    st.status === "RECORDING"
      ? `Sumber: ${st.sumber === "gmeet" ? "Google Meet otomatis" : "Rekaman manual"}`
      : st.status === "FINALIZING"
      ? pesanFinalisasi
      : "Masuk ke panggilan Google Meet di Chrome atau mulai rekaman manual untuk sumber lain.";

  el("btnMulaiManual").classList.toggle("tersembunyi", st.status === "RECORDING");
  el("btnMulaiManual").disabled = st.status === "FINALIZING";
  el("btnStopManual").classList.toggle("tersembunyi", st.status !== "RECORDING");
  if (st.modeMic) {
    el("selectModeMic").value = st.modeMic;
  }

  const sedangRekam = st.status === "RECORDING";
  el("btnCatchup5").disabled = !sedangRekam || stateApp.sedangCatchupInstan;
  el("btnCatchup10").disabled = !sedangRekam || stateApp.sedangCatchupInstan;
  el("inputTanyaLive").disabled = !sedangRekam || stateApp.sedangTanyaLive;
  el("btnKirimTanyaLive").disabled = !sedangRekam || stateApp.sedangTanyaLive;
  if (el("btnBersihkanQaLive")) {
    el("btnBersihkanQaLive").disabled = !sedangRekam || stateApp.sedangTanyaLive;
  }
  document.querySelectorAll("#kartuTanyaLive .btn-chip-tanya").forEach((btn) => {
    btn.disabled = !sedangRekam || stateApp.sedangTanyaLive;
  });

  renderAudioStatus(st.audio || {});
}

function clampMeter01(nilai) {
  const angka = Number(nilai);
  if (!Number.isFinite(angka) || angka <= 0) return 0;
  if (angka >= 1) return 1;
  return angka;
}

function terapkanClipMeter(idEl, nilai) {
  const targetEl = el(idEl);
  if (!targetEl) return;
  const v = clampMeter01(nilai);
  const kananPct = ((1 - v) * 100).toFixed(2);
  targetEl.style.clipPath = `inset(0 ${kananPct}% 0 0)`;
}

function hitungLangkahMeter(saatIni, target, dt) {
  const tau = target > saatIni ? 0.035 : 0.18;
  const alpha = 1 - Math.exp(-dt / tau);
  const baru = saatIni + (target - saatIni) * alpha;
  return Math.abs(target - baru) < 0.002 ? target : baru;
}

function langkahAnimasiMeter(waktuMs) {
  const dtRaw = meterAudioAnim.terakhirMs ? (waktuMs - meterAudioAnim.terakhirMs) / 1000 : 0.016;
  const dt = Math.min(0.05, Math.max(0.001, dtRaw));
  meterAudioAnim.terakhirMs = waktuMs;

  meterAudioAnim.tampilLoop = hitungLangkahMeter(meterAudioAnim.tampilLoop, meterAudioAnim.targetLoop, dt);
  meterAudioAnim.tampilMic = hitungLangkahMeter(meterAudioAnim.tampilMic, meterAudioAnim.targetMic, dt);

  terapkanClipMeter("barLoopback", meterAudioAnim.tampilLoop);
  terapkanClipMeter("barMic", meterAudioAnim.tampilMic);

  const masihBergerak =
    Math.abs(meterAudioAnim.targetLoop - meterAudioAnim.tampilLoop) >= 0.002 ||
    Math.abs(meterAudioAnim.targetMic - meterAudioAnim.tampilMic) >= 0.002;
  if (masihBergerak && !document.hidden) {
    meterAudioAnim.rafId = window.requestAnimationFrame(langkahAnimasiMeter);
  } else {
    meterAudioAnim.rafId = null;
    meterAudioAnim.terakhirMs = 0;
  }
}

function renderAudioStatus(audio) {
  const sedangRekam = Boolean(stateApp.status && stateApp.status.status === "RECORDING");
  const targetLoop = sedangRekam ? clampMeter01(audio.levelLoopback) : 0;
  const targetMic = sedangRekam && audio.micAktif ? clampMeter01(audio.levelMic) : 0;
  meterAudioAnim.targetLoop = targetLoop;
  meterAudioAnim.targetMic = targetMic;

  const hematGerak =
    Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) ||
    document.hidden;
  if (hematGerak) {
    if (meterAudioAnim.rafId) {
      window.cancelAnimationFrame(meterAudioAnim.rafId);
      meterAudioAnim.rafId = null;
    }
    meterAudioAnim.terakhirMs = 0;
    meterAudioAnim.tampilLoop = targetLoop;
    meterAudioAnim.tampilMic = targetMic;
    terapkanClipMeter("barLoopback", targetLoop);
    terapkanClipMeter("barMic", targetMic);
  } else if (!meterAudioAnim.rafId) {
    meterAudioAnim.terakhirMs = 0;
    meterAudioAnim.rafId = window.requestAnimationFrame(langkahAnimasiMeter);
  }

  const perangkat = audio.perangkatAktif && audio.perangkatAktif.length
    ? audio.perangkatAktif.join(" + ")
    : "Otomatis";
  el("namaPerangkatAktif").textContent = perangkat;
  el("statusMicLabel").textContent = audio.micAktif ? "Aktif" : "Mati";
  el("peringatanHening").classList.toggle("tersembunyi", !audio.peringatanHening);
}

function renderAlertsLive() {
  const container = el("daftarAlertLive");
  el("jumlahAlert").textContent = String(stateApp.importantAlerts.length);
  if (!stateApp.importantAlerts.length) {
    container.className = "daftar-kosong";
    container.textContent = "Belum ada tugas, deadline, atau pengumuman penting yang terdeteksi.";
    return;
  }
  container.className = "";
  container.innerHTML = stateApp.importantAlerts
    .map(
      (a) =>
        `<div class="item-alert"><strong>[${escapeHtml((a.kategori || "penting").toUpperCase())}] (${escapeHtml(a.waktu_label || a.waktuLabel || "00:00")}, ${escapeHtml(a.nama_pembicara || a.namaPembicara || "Pembicara")}):</strong> ${escapeHtml(a.isi)}</div>`
    )
    .join("");
}

function renderCatchupLive() {
  const container = el("daftarCatchupLive");
  if (!stateApp.liveSummaries.length) {
    container.className = "daftar-kosong";
    container.textContent = "Ringkasan berjalan muncul otomatis setiap ~3 menit saat pembicaraan terekam.";
    return;
  }
  container.className = "";
  container.innerHTML = [...stateApp.liveSummaries]
    .reverse()
    .map((item) => {
      const poinHtml = (item.poin || []).map((p) => `<li>${escapeHtml(p)}</li>`).join("");
      return `<div class="item-catchup"><h4>${escapeHtml(item.rentang_waktu)} : ${escapeHtml(item.topik)}</h4><ul>${poinHtml}</ul></div>`;
    })
    .join("");
}

function renderTranskripLive() {
  const container = el("daftarTranskripLive");
  const filter = el("inputCariLive").value.trim().toLowerCase();
  const data = stateApp.transkrip.filter((s) => {
    if (!filter) return true;
    return (
      (s.teks || "").toLowerCase().includes(filter) ||
      (s.nama_pembicara || "").toLowerCase().includes(filter)
    );
  });

  if (!data.length) {
    container.className = "daftar-transkrip daftar-kosong";
    container.textContent = stateApp.transkrip.length
      ? "Tidak ada baris transkrip yang cocok dengan pencarian."
      : "Transkrip kata per kata beserta nama pembicara tampil di sini saat meeting berjalan.";
    return;
  }

  container.className = "daftar-transkrip";
  container.innerHTML = data
    .map(
      (s) =>
        `<div class="baris-transkrip"><div class="meta-transkrip"><span class="waktu-ts">[${formatMs(s.mulai_ms)}]</span><span class="nama-pembicara">${escapeHtml(s.nama_pembicara)}</span></div><div>${escapeHtml(s.teks)}</div></div>`
    )
    .join("");
  if (!filter) {
    container.scrollTop = container.scrollHeight;
  }
}

function renderDaftarQa(container, items, teksKosong) {
  if (!container) return;
  if (!items || !items.length) {
    container.className = "daftar-qa daftar-kosong";
    container.textContent = teksKosong;
    return;
  }
  container.className = "daftar-qa";
  container.innerHTML = items
    .map((item) => {
      const rujukan = Array.isArray(item.rujukan) ? item.rujukan : [];
      const rujukanHtml = rujukan.length
        ? `<ul class="qa-rujukan-list">${rujukan
            .map(
              (r) =>
                `<li><strong>[${escapeHtml(r.waktu || "00:00")}] ${escapeHtml(r.pembicara || "Pembicara")}:</strong> ${escapeHtml(r.kutipan || "")}</li>`
            )
            .join("")}</ul>`
        : "";
      const waktuLabel = escapeHtml((item.dibuat_pada || "").slice(11, 16) || "-");
      const sumberLabel = escapeHtml(item.sumber_model || "AI");
      return `<div class="item-qa">
        <p class="qa-pertanyaan">${escapeHtml(item.pertanyaan)}</p>
        <p class="qa-jawaban">${escapeHtml(item.jawaban)}</p>
        ${rujukanHtml}
        <div class="qa-meta">
          <span class="lencana">Dijawab ${sumberLabel}</span>
          <span class="lencana">${waktuLabel}</span>
        </div>
      </div>`;
    })
    .join("");
  container.scrollTop = container.scrollHeight;
}

function renderQaLive() {
  const adaQa = stateApp.qaLive && stateApp.qaLive.length > 0;
  el("btnBersihkanQaLive").classList.toggle("tersembunyi", !adaQa);
  renderDaftarQa(
    el("daftarQaLive"),
    stateApp.qaLive,
    stateApp.status && stateApp.status.status === "RECORDING"
      ? "Belum ada pertanyaan. Ajukan pertanyaan tentang pembahasan sesi yang sedang berjalan."
      : "Mulai rekaman untuk bertanya langsung tentang isi pembahasan saat ini."
  );
}

function renderCatchupInstan(hasil) {
  const wadah = el("wadahCatchupInstan");
  if (!hasil || !hasil.ok) {
    wadah.classList.add("tersembunyi");
    wadah.innerHTML = "";
    return;
  }
  const poinHtml = (hasil.poinUtama || []).length
    ? `<ul>${hasil.poinUtama.map((p) => `<li>${escapeHtml(p)}</li>`).join("")}</ul>`
    : "";
  const infoHtml = (hasil.infoPenting || []).length
    ? `<div class="subblok-catchup-info"><strong>Info Penting:</strong><ul>${hasil.infoPenting
        .map((i) => `<li>${escapeHtml(i)}</li>`)
        .join("")}</ul></div>`
    : "";

  wadah.innerHTML = `
    <div class="kepala-catchup-instan">
      <div>
        <h4>${escapeHtml(hasil.topik || `Ringkasan ${hasil.menit} Menit Terakhir`)}</h4>
        <span class="lencana">${escapeHtml(hasil.rentangWaktu || "-")}</span>
      </div>
      <button type="button" id="btnTutupCatchupInstan" class="btn-ikon-tutup" aria-label="Tutup catch-up instan">${buatIkonSvg("x", 15)}</button>
    </div>
    ${hasil.ringkasanSingkat ? `<p>${escapeHtml(hasil.ringkasanSingkat)}</p>` : ""}
    ${poinHtml}
    ${infoHtml}
  `;
  wadah.classList.remove("tersembunyi");
  el("btnTutupCatchupInstan").addEventListener("click", () => {
    wadah.classList.add("tersembunyi");
    wadah.innerHTML = "";
    el("statusCatchupInstan").textContent = "";
    el("statusCatchupInstan").className = "teks-status-tes";
  });
}

async function jalankanCatchupInstan(menit) {
  if (stateApp.sedangCatchupInstan || !stateApp.status || stateApp.status.status !== "RECORDING") {
    return;
  }
  const sesiAwal = stateApp.status.sesiId;
  const st = el("statusCatchupInstan");
  stateApp.sedangCatchupInstan = true;
  renderStatusLive();
  st.textContent = `Merangkum ${menit} menit terakhir...`;
  st.className = "teks-status-tes";

  try {
    const res = await apiFetch("/api/live/catchup-instant", {
      method: "POST",
      body: JSON.stringify({ menit }),
    });
    if (!stateApp.status || stateApp.status.status !== "RECORDING" || stateApp.status.sesiId !== sesiAwal) {
      return;
    }
    if (!res.ok) {
      renderCatchupInstan(null);
      st.textContent = res.pesan || "Belum ada transkrip terbaru untuk dirangkum.";
      st.className = "teks-status-tes";
      return;
    }
    renderCatchupInstan(res);
    st.textContent = `Ringkasan ${res.menit} menit terakhir siap (${res.jumlahSegmen || 0} segmen).`;
    st.className = "teks-status-tes sukses";
  } catch (err) {
    if (!stateApp.status || stateApp.status.status !== "RECORDING" || stateApp.status.sesiId !== sesiAwal) {
      return;
    }
    renderCatchupInstan(null);
    st.textContent = err.message;
    st.className = "teks-status-tes gagal";
  } finally {
    stateApp.sedangCatchupInstan = false;
    renderStatusLive();
  }
}

async function kirimPertanyaanLive(pertanyaan) {
  const teks = String(pertanyaan || "").trim();
  const sesiId = stateApp.status && stateApp.status.sesiId;
  if (!teks || !sesiId || stateApp.sedangTanyaLive || stateApp.status.status !== "RECORDING") {
    return;
  }
  const sesiAwal = sesiId;
  const st = el("statusTanyaLive");
  stateApp.sedangTanyaLive = true;
  renderStatusLive();
  st.textContent = "Mencari jawaban di transkrip live...";
  st.className = "teks-status-tes";

  try {
    const res = await apiFetch(`/api/sessions/${encodeURIComponent(sesiAwal)}/ask`, {
      method: "POST",
      body: JSON.stringify({ pertanyaan: teks }),
    });
    if (!stateApp.status || stateApp.status.status !== "RECORDING" || stateApp.status.sesiId !== sesiAwal) {
      return;
    }
    if (res && res.item) {
      stateApp.qaLive.push(res.item);
      renderQaLive();
    }
    el("inputTanyaLive").value = "";
    st.textContent = "Jawaban ditambahkan berdasarkan transkrip saat ini.";
    st.className = "teks-status-tes sukses";
  } catch (err) {
    if (!stateApp.status || stateApp.status.status !== "RECORDING" || stateApp.status.sesiId !== sesiAwal) {
      return;
    }
    st.textContent = err.message;
    st.className = "teks-status-tes gagal";
  } finally {
    stateApp.sedangTanyaLive = false;
    renderStatusLive();
  }
}

function sinkronProgresRegenerateDariSnapshot(peta) {
  if (!peta || typeof peta !== "object") return;
  stateApp.sesiSedangRegenerate = new Set(Object.keys(peta));
  const hasilBaru = {};
  for (const [sid, info] of Object.entries(peta)) {
    if (info && info.pesan) {
      hasilBaru[sid] = String(info.pesan);
    }
  }
  stateApp.progresRegenerate = hasilBaru;
}

async function muatStatusAwal() {
  const data = await apiFetch("/api/status");
  stateApp.status = data;
  stateApp.progresFinalisasi =
    data.status === "FINALIZING" ? data.progresFinalisasi || null : null;
  if (data.progresRegenerate) {
    sinkronProgresRegenerateDariSnapshot(data.progresRegenerate);
  }
  stateApp.transkrip = data.transkrip || [];
  stateApp.liveSummaries = data.liveSummaries || [];
  stateApp.importantAlerts = data.importantAlerts || [];
  stateApp.qaLive = data.qaHistory || [];
  if (data.status !== "RECORDING") {
    renderCatchupInstan(null);
    el("statusCatchupInstan").textContent = "";
    el("statusCatchupInstan").className = "teks-status-tes";
    el("statusTanyaLive").textContent = "";
    el("statusTanyaLive").className = "teks-status-tes";
  }
  renderStatusLive();
  renderAlertsLive();
  renderCatchupLive();
  renderTranskripLive();
  renderQaLive();
}

function sambungkanSse() {
  const sumber = new EventSource(`/api/events?token=${encodeURIComponent(stateApp.token)}`);
  sumber.addEventListener("status_berubah", (ev) => {
    const st = JSON.parse(ev.data);
    const sesiBerubah = !stateApp.status || stateApp.status.sesiId !== st.sesiId;
    stateApp.status = st;
    if (st.status !== "FINALIZING") {
      stateApp.progresFinalisasi = null;
    } else if (st.progresFinalisasi) {
      stateApp.progresFinalisasi = st.progresFinalisasi;
    }
    if (st.progresRegenerate) {
      sinkronProgresRegenerateDariSnapshot(st.progresRegenerate);
    }
    if (sesiBerubah && st.status === "RECORDING") {
      stateApp.transkrip = [];
      stateApp.liveSummaries = [];
      stateApp.importantAlerts = [];
      stateApp.qaLive = [];
      renderCatchupInstan(null);
      el("statusCatchupInstan").textContent = "";
      el("statusTanyaLive").textContent = "";
      renderAlertsLive();
      renderCatchupLive();
      renderTranskripLive();
      renderQaLive();
    } else if (st.status !== "RECORDING") {
      stateApp.qaLive = [];
      renderCatchupInstan(null);
      el("statusCatchupInstan").textContent = "";
      el("statusTanyaLive").textContent = "";
      renderQaLive();
    }
    renderStatusLive();
  });
  sumber.addEventListener("audio_level", (ev) => {
    const audio = JSON.parse(ev.data);
    if (stateApp.status) {
      stateApp.status.audio = audio;
    }
    renderAudioStatus(audio);
  });
  sumber.addEventListener("transkrip_baru", (ev) => {
    const payload = JSON.parse(ev.data);
    if (payload.sessionId && stateApp.status && payload.sessionId !== stateApp.status.sesiId) {
      return;
    }
    stateApp.transkrip.push(...(payload.segmen || []));
    stateApp.transkrip.sort(
      (a, b) => (a.mulai_ms || 0) - (b.mulai_ms || 0) || (a.id || 0) - (b.id || 0)
    );
    renderTranskripLive();
  });
  sumber.addEventListener("transkrip_dihapus", (ev) => {
    const payload = JSON.parse(ev.data);
    if (payload.sessionId && stateApp.status && payload.sessionId !== stateApp.status.sesiId) {
      return;
    }
    const hapusSet = new Set((payload.segmenIds || []).map((id) => Number(id)));
    if (hapusSet.size === 0) return;
    stateApp.transkrip = stateApp.transkrip.filter((s) => !hapusSet.has(Number(s.id)));
    renderTranskripLive();
  });
  sumber.addEventListener("live_summary", (ev) => {
    const item = JSON.parse(ev.data);
    if (item.session_id && stateApp.status && item.session_id !== stateApp.status.sesiId) {
      return;
    }
    stateApp.liveSummaries.push(item);
    renderCatchupLive();
  });
  sumber.addEventListener("important_alert", (ev) => {
    const item = JSON.parse(ev.data);
    if (item.session_id && stateApp.status && item.session_id !== stateApp.status.sesiId) {
      return;
    }
    stateApp.importantAlerts.push(item);
    renderAlertsLive();
  });
  sumber.addEventListener("progres_rangkuman", (ev) => {
    let data = {};
    try {
      data = JSON.parse(ev.data || "{}");
    } catch (_) {
      return;
    }
    const pesan = String(data.pesan || "").trim();
    if (!pesan) return;

    if (data.sumber === "finalisasi") {
      stateApp.progresFinalisasi = data;
      if (stateApp.status && stateApp.status.status === "FINALIZING") {
        el("subjudulSesiLive").textContent = pesan;
      }
      return;
    }

    if (data.sumber === "regenerate" && data.sessionId) {
      if (data.tahap !== "gagal") {
        stateApp.sesiSedangRegenerate.add(data.sessionId);
      }
      stateApp.progresRegenerate[data.sessionId] = pesan;
      if (stateApp.sesiArsipTerpilih === data.sessionId) {
        const stDetail = el("statusAksiDetail");
        const btnRegen = el("btnRegenerateDetail");
        if (stDetail) {
          stDetail.textContent = pesan;
          stDetail.className =
            data.tahap === "gagal" ? "teks-status-tes gagal" : "teks-status-tes";
        }
        if (btnRegen) {
          btnRegen.disabled = true;
        }
      }
    }
  });
  sumber.addEventListener("sesi_selesai", (ev) => {
    muatStatusAwal().catch(() => {});
    muatDaftarArsip().catch(() => {});
    let payload = {};
    try {
      payload = JSON.parse(ev.data || "{}");
    } catch (_) {}

    const judulSesi = payload.judul || "Notulen meeting";
    if (payload.regenerated) {
      if (payload.sessionId) {
        stateApp.sesiSedangRegenerate.delete(payload.sessionId);
        delete stateApp.progresRegenerate[payload.sessionId];
      }
      if (payload.error) {
        if (payload.sessionId && stateApp.sesiArsipTerpilih === payload.sessionId) {
          const stDetail = el("statusAksiDetail");
          const btnRegen = el("btnRegenerateDetail");
          if (stDetail) {
            stDetail.textContent = payload.error;
            stDetail.className = "teks-status-tes gagal";
          }
          if (btnRegen) btnRegen.disabled = false;
        }
        tampilkanToast({
          tipe: "gagal",
          judul: "Gagal Menyusun Ulang",
          pesan: `${judulSesi}: ${payload.error}`,
          durasiMs: 10000,
        });
        return;
      }
      if (payload.sessionId && stateApp.sesiArsipTerpilih === payload.sessionId) {
        bukaDetailArsip(payload.sessionId, {
          teks: "Rangkuman berhasil disusun ulang.",
          tipe: "sukses",
        });
      }
      const panelArsipAktif = Boolean(
        el("panel-arsip") && el("panel-arsip").classList.contains("aktif")
      );
      const sedangLihatDetail =
        panelArsipAktif &&
        Boolean(payload.sessionId) &&
        stateApp.sesiArsipTerpilih === payload.sessionId;
      tampilkanToast({
        tipe: "sukses",
        judul: "Rangkuman Diperbarui",
        pesan: `${judulSesi} berhasil disusun ulang.`,
        aksiLabel: payload.sessionId && !sedangLihatDetail ? "Lihat Notulen" : "",
        onAksi:
          payload.sessionId && !sedangLihatDetail
            ? () => {
                pindahTab("arsip");
                bukaDetailArsip(payload.sessionId);
              }
            : null,
      });
      return;
    }

    if (payload.error) {
      tampilkanToast({
        tipe: "gagal",
        judul: "Rangkuman Gagal",
        pesan: `${judulSesi}: ${payload.error}`,
        durasiMs: 12000,
      });
      return;
    }

    let tipeToast = "sukses";
    let judulToast = "Rangkuman Selesai";
    let pesanToast = `${judulSesi} siap dibaca di Arsip Notulen.`;
    if (payload.gdocsStatus === "synced") {
      pesanToast = `${judulSesi} tersimpan lokal dan ke Google Docs.`;
    } else if (payload.gdocsStatus === "skipped_empty") {
      tipeToast = "info";
      judulToast = "Sesi Selesai";
      pesanToast = `${judulSesi} berakhir tanpa ucapan yang terekam.`;
    } else if (payload.gdocsStatus === "failed") {
      tipeToast = "peringatan";
      judulToast = "Rangkuman Selesai (Lokal)";
      pesanToast = `${judulSesi} tersimpan lokal, namun gagal kirim ke Google Docs${payload.gdocsError ? `: ${payload.gdocsError}` : "."}`;
    }

    tampilkanToast({
      tipe: tipeToast,
      judul: judulToast,
      pesan: pesanToast,
      aksiLabel: payload.sessionId ? "Lihat Notulen" : "",
      onAksi: payload.sessionId
        ? () => {
            pindahTab("arsip");
            bukaDetailArsip(payload.sessionId);
          }
        : null,
      tautanUrl: payload.gdocsUrl || "",
      tautanLabel: "Buka Google Docs",
      durasiMs: 10000,
    });
  });
  sumber.addEventListener("gdocs_berubah", (ev) => {
    let payload = {};
    try {
      payload = JSON.parse(ev.data || "{}");
    } catch (_) {}
    if (payload.sessionId && stateApp.sedangSyncGdocsLokal === payload.sessionId) {
      return;
    }
    if (stateApp.sesiArsipTerpilih) {
      bukaDetailArsip(stateApp.sesiArsipTerpilih).catch(() => {});
    }
  });
  sumber.onerror = () => {
    tampilkanBannerError("Koneksi ke layanan lokal terputus sementara, mencoba menyambung ulang...");
  };
  sumber.onopen = () => {
    sembunyikanBannerError();
  };
}

function perbaruiSorotanDaftarArsip(sessionId) {
  document.querySelectorAll("#daftarSesiArsip .btn-sesi-item").forEach((btn) => {
    const aktif = btn.dataset.id === sessionId;
    btn.classList.toggle("aktif", aktif);
    if (aktif) {
      btn.setAttribute("aria-current", "true");
    } else {
      btn.removeAttribute("aria-current");
    }
  });
}

async function muatDaftarArsip() {
  const q = el("inputCariArsip").value.trim();
  const listEl = el("daftarSesiArsip");
  listEl.innerHTML = `<p class="teks-sekunder">Memuat riwayat notulen...</p>`;
  try {
    const data = await apiFetch(`/api/sessions?q=${encodeURIComponent(q)}`);
    const items = data.items || [];
    if (!items.length) {
      listEl.innerHTML = `<p class="teks-sekunder">${q ? "Tidak ada riwayat meeting yang cocok dengan pencarian." : "Belum ada riwayat meeting tersimpan."}</p>`;
      return;
    }
    listEl.innerHTML = items
      .map((s) => {
        const aktif = stateApp.sesiArsipTerpilih === s.id ? "aktif" : "";
        const ariaCurrent = aktif ? ' aria-current="true"' : "";
        const tanggal = escapeHtml((s.mulai_pada || "").slice(0, 16).replace("T", " "));
        const lencanaGdocs = s.gdocs_status === "synced"
          ? `<span class="lencana lencana-sukses">${buatIkonSvg("checkCircle", 14)}<span>Google Docs</span></span>`
          : s.gdocs_status === "outdated"
          ? `<span class="lencana">Perlu sinkron ulang</span>`
          : `<span class="lencana">Lokal</span>`;
        return `<button type="button" class="btn-sesi-item ${aktif}" data-id="${escapeHtml(s.id)}"${ariaCurrent}>
          <strong>${escapeHtml(s.judul)}</strong>
          <span class="meta-sesi-baris">
            <span class="lencana">${tanggal || "-"}</span>
            <span class="lencana">${escapeHtml(s.status)}</span>
            ${lencanaGdocs}
          </span>
        </button>`;
      })
      .join("");

    listEl.querySelectorAll(".btn-sesi-item").forEach((btn) => {
      btn.addEventListener("click", () => bukaDetailArsip(btn.dataset.id));
    });
  } catch (err) {
    listEl.innerHTML = `<p class="teks-status-tes gagal">Gagal memuat arsip: ${escapeHtml(err.message)}</p>`;
  }
}

async function bukaDetailArsip(sessionId, pesanStatus = null) {
  stateApp.sesiArsipTerpilih = sessionId;
  perbaruiSorotanDaftarArsip(sessionId);
  const panel = el("detailArsipContainer");
  panel.innerHTML = `<p class="teks-sekunder">Memuat detail notulen...</p>`;
  if (window.innerWidth <= 819) {
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  try {
    const detail = await apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}`);
    const sesi = detail.sesi;
    const transkrip = detail.transkrip || [];
    let rangkuman = {};
    try {
      rangkuman = JSON.parse(sesi.rangkuman_final_json || "{}");
    } catch (_) {}

    const gdocsTombol = urlGoogleDocsAman(sesi.gdocs_url)
      ? `<a href="${escapeHtml(sesi.gdocs_url)}" target="_blank" rel="noopener noreferrer" class="btn-utama">${buatIkonSvg("arrowSquareOut", 16)}<span>Buka di Google Docs</span></a>`
      : "";
    const labelSync = sesi.gdocs_status === "outdated"
      ? "Simpan Revisi Baru ke Google Docs"
      : sesi.gdocs_url
      ? "Kirim Salinan ke Google Docs"
      : "Simpan ke Google Docs";

    const infoHtml = (rangkuman.infoPenting || []).length
      ? `<div class="kotak-sorotan"><ul>${rangkuman.infoPenting
          .map(
            (i) =>
              `<li><strong>[${escapeHtml((i.kategori || "penting").toUpperCase())}] (${escapeHtml(i.waktuLabel || "00:00")}, ${escapeHtml(i.namaPembicara || "Pembicara")}):</strong> ${escapeHtml(i.isi)}</li>`
          )
          .join("")}</ul></div>`
      : `<p class="teks-sekunder">Tidak ada tugas atau pengumuman khusus.</p>`;

    const topikHtml = (rangkuman.topikMateri || []).length
      ? rangkuman.topikMateri
          .map(
            (t, idx) =>
              `<div><h4>${idx + 1}. ${escapeHtml(t.judul)} (${escapeHtml(t.rentangWaktu || "-")})</h4><p>${escapeHtml(t.penjelasan || "")}</p><ul>${(t.poinKunci || []).map((p) => `<li>${escapeHtml(p)}</li>`).join("")}</ul></div>`
          )
          .join("")
      : `<p class="teks-sekunder">Belum ada topik materi terstruktur.</p>`;

    const diskusiHtml = (rangkuman.diskusiTanyaJawab || []).length
      ? `<ul>${rangkuman.diskusiTanyaJawab
          .map(
            (d) =>
              `<li class="baris-diskusi-item"><strong class="baris-diskusi-kepala"><span>[${escapeHtml(d.waktu || "-")}] ${escapeHtml(d.penanya || "Peserta")}</span>${buatIkonSvg("arrowRight", 14)}<span>${escapeHtml(d.penjawab || "Pemateri")}:</span></strong> ${escapeHtml(d.pertanyaan || "")}<br><span class="teks-sekunder">Tanggapan: ${escapeHtml(d.jawaban || "")}</span></li>`
          )
          .join("")}</ul>`
      : `<p class="teks-sekunder">Tidak ada sesi tanya jawab yang terekam.</p>`;

    const konsepHtml = (rangkuman.konsepIstilah || []).length
      ? `<ul>${rangkuman.konsepIstilah
          .map((k) => `<li><strong>${escapeHtml(k.istilah)}:</strong> ${escapeHtml(k.penjelasan)}</li>`)
          .join("")}</ul>`
      : `<p class="teks-sekunder">Tidak ada istilah khusus yang dicatat.</p>`;

    const tindakHtml = (rangkuman.tindakLanjut || []).length
      ? `<ul>${rangkuman.tindakLanjut.map((t) => `<li>${escapeHtml(t)}</li>`).join("")}</ul>`
      : `<p class="teks-sekunder">Tidak ada tindak lanjut tambahan.</p>`;

    const transkripHtml = transkrip.length
      ? transkrip
          .map(
            (t) =>
              `<div class="baris-transkrip"><span class="waktu-ts">[${formatMs(t.mulai_ms)}]</span> <span class="nama-pembicara">${escapeHtml(t.nama_pembicara)}:</span> ${escapeHtml(t.teks)}</div>`
          )
          .join("")
      : `<p class="teks-sekunder">Transkrip kosong.</p>`;

    const labelMulai = escapeHtml((sesi.mulai_pada || "-").slice(0, 16).replace("T", " "));
    panel.innerHTML = `
      <h2>${escapeHtml(sesi.judul)}</h2>
      <div class="meta-detail-baris">
        <span class="lencana">Mulai: ${labelMulai}</span>
        <span class="lencana">Status: ${escapeHtml(sesi.status)}</span>
        <span class="lencana">Google Docs: ${escapeHtml(sesi.gdocs_status)}</span>
      </div>
      <div class="detail-aksi">
        ${gdocsTombol}
        <button type="button" id="btnSyncGdocsDetail" class="btn-sekunder">${buatIkonSvg("cloudArrowUp", 16)}<span>${labelSync}</span></button>
        <button type="button" id="btnSalinMdDetail" class="btn-sekunder">${buatIkonSvg("copy", 16)}<span>Salin Markdown</span></button>
        <a href="/api/sessions/${encodeURIComponent(sesi.id)}/markdown?token=${encodeURIComponent(stateApp.token)}" class="btn-sekunder">${buatIkonSvg("downloadSimple", 16)}<span>Unduh .md</span></a>
        <button type="button" id="btnRegenerateDetail" class="btn-sekunder">${buatIkonSvg("arrowsClockwise", 16)}<span>Buat Ulang Rangkuman</span></button>
        <button type="button" id="btnHapusDetail" class="btn-bahaya">${buatIkonSvg("trash", 16)}<span>Hapus</span></button>
      </div>
      <p id="statusAksiDetail" class="teks-status-tes" role="status"></p>
      <div class="blok-rangkuman">
        <h3>Ringkasan Singkat (TL;DR)</h3>
        <p>${escapeHtml(rangkuman.ringkasanSingkat || "Belum ada rangkuman.")}</p>
        <h3>Info Penting, Tugas &amp; Deadline</h3>
        ${infoHtml}
        <h3>Rangkuman Materi Lengkap</h3>
        ${topikHtml}
        <h3>Konsep &amp; Istilah Penting</h3>
        ${konsepHtml}
        <h3>Tanya Jawab &amp; Diskusi</h3>
        ${diskusiHtml}
        <h3>Tindak Lanjut</h3>
        ${tindakHtml}
        <details class="lampiran-transkrip">
          <summary><strong>Lampiran Transkrip Lengkap (${transkrip.length} segmen)</strong></summary>
          <div class="isi-lampiran-transkrip">${transkripHtml}</div>
        </details>
      </div>
      <section class="blok-tanya-arsip" aria-label="Tanya notulen ini">
        <div class="kepala-kartu">
          <h3>Tanya Notulen Ini</h3>
          <button type="button" id="btnBersihkanQaArsip" class="btn-sekunder btn-kecil tersembunyi">${buatIkonSvg("trash", 15)}<span>Bersihkan Riwayat</span></button>
        </div>
        <div class="baris-chip-tanya">
          <button type="button" class="btn-chip-tanya" data-tanya-arsip="Apa saja tugas, deadline, atau tindak lanjut di sesi ini?">Tugas &amp; Deadline</button>
          <button type="button" class="btn-chip-tanya" data-tanya-arsip="Jelaskan poin paling penting dari seluruh pembahasan">Poin Terpenting</button>
          <button type="button" class="btn-chip-tanya" data-tanya-arsip="Apa saja pertanyaan dan jawaban penting yang muncul di diskusi?">Intisari Diskusi</button>
        </div>
        <div id="daftarQaArsip" class="daftar-qa daftar-kosong"></div>
        <form id="formTanyaArsip" class="form-tanya">
          <label for="inputTanyaArsip" class="sr-only">Pertanyaan tentang notulen ini</label>
          <input type="text" id="inputTanyaArsip" maxlength="600" placeholder="Tanyakan isi materi, tugas, atau detail pembahasan sesi ini...">
          <button type="submit" id="btnKirimTanyaArsip" class="btn-utama">${buatIkonSvg("arrowRight", 16)}<span>Tanya</span></button>
        </form>
        <p id="statusTanyaArsip" class="teks-status-tes" role="status"></p>
      </section>
    `;

    const riwayatQaArsip = Array.isArray(detail.qaHistory) ? [...detail.qaHistory] : [];
    let sedangKirimQaIni = false;
    const sinkronQaArsip = () => {
      if (stateApp.sesiArsipTerpilih !== sesi.id) return;
      const btnBersihkan = el("btnBersihkanQaArsip");
      const daftarQa = el("daftarQaArsip");
      if (!daftarQa) return;
      const adaQa = riwayatQaArsip.length > 0;
      if (btnBersihkan) {
        btnBersihkan.classList.toggle("tersembunyi", !adaQa);
      }
      renderDaftarQa(
        daftarQa,
        riwayatQaArsip,
        transkrip.length
          ? "Belum ada pertanyaan. Ajukan pertanyaan di bawah untuk menelusuri isi notulen ini."
          : "Transkrip sesi ini masih kosong."
      );
    };
    sinkronQaArsip();

    const aturLoadingTanyaArsip = (sedangLoading) => {
      if (stateApp.sesiArsipTerpilih !== sesi.id) return;
      const inputTanya = el("inputTanyaArsip");
      const btnKirim = el("btnKirimTanyaArsip");
      const btnBersihkan = el("btnBersihkanQaArsip");
      if (inputTanya) {
        inputTanya.disabled = sedangLoading || transkrip.length === 0;
      }
      if (btnKirim) {
        btnKirim.disabled = sedangLoading || transkrip.length === 0;
      }
      if (btnBersihkan) {
        btnBersihkan.disabled = sedangLoading;
      }
      panel.querySelectorAll(".btn-chip-tanya").forEach((chip) => {
        chip.disabled = sedangLoading || transkrip.length === 0;
      });
    };
    aturLoadingTanyaArsip(false);

    const ajukanPertanyaanArsip = async (pertanyaan) => {
      const teks = String(pertanyaan || "").trim();
      if (!teks || sedangKirimQaIni || transkrip.length === 0) {
        return;
      }
      const stTanya = el("statusTanyaArsip");
      sedangKirimQaIni = true;
      aturLoadingTanyaArsip(true);
      if (stTanya) {
        stTanya.textContent = "Mencari jawaban di transkrip sesi...";
        stTanya.className = "teks-status-tes";
      }
      try {
        const res = await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}/ask`, {
          method: "POST",
          body: JSON.stringify({ pertanyaan: teks }),
        });
        if (stateApp.sesiArsipTerpilih !== sesi.id) return;
        if (res && res.item) {
          riwayatQaArsip.push(res.item);
          sinkronQaArsip();
        }
        const inputTanya = el("inputTanyaArsip");
        if (inputTanya) inputTanya.value = "";
        const stSetelah = el("statusTanyaArsip");
        if (stSetelah) {
          stSetelah.textContent = "Jawaban ditemukan dan disimpan di riwayat sesi ini.";
          stSetelah.className = "teks-status-tes sukses";
        }
      } catch (err) {
        if (stateApp.sesiArsipTerpilih !== sesi.id) return;
        const stSetelah = el("statusTanyaArsip");
        if (stSetelah) {
          stSetelah.textContent = err.message;
          stSetelah.className = "teks-status-tes gagal";
        }
      } finally {
        sedangKirimQaIni = false;
        aturLoadingTanyaArsip(false);
      }
    };

    el("formTanyaArsip").addEventListener("submit", (ev) => {
      ev.preventDefault();
      ajukanPertanyaanArsip(el("inputTanyaArsip").value);
    });
    panel.querySelectorAll("[data-tanya-arsip]").forEach((chip) => {
      chip.addEventListener("click", () => {
        ajukanPertanyaanArsip(chip.dataset.tanyaArsip);
      });
    });
    el("btnBersihkanQaArsip").addEventListener("click", async () => {
      if (sedangKirimQaIni) return;
      const btnBersihkan = el("btnBersihkanQaArsip");
      if (btnBersihkan) btnBersihkan.disabled = true;
      try {
        await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}/qa`, { method: "DELETE" });
        if (stateApp.sesiArsipTerpilih !== sesi.id) return;
        riwayatQaArsip.length = 0;
        sinkronQaArsip();
        const stSetelah = el("statusTanyaArsip");
        if (stSetelah) {
          stSetelah.textContent = "Riwayat tanya jawab dibersihkan.";
          stSetelah.className = "teks-status-tes";
        }
      } catch (err) {
        if (stateApp.sesiArsipTerpilih !== sesi.id) return;
        const stSetelah = el("statusTanyaArsip");
        if (stSetelah) {
          stSetelah.textContent = err.message;
          stSetelah.className = "teks-status-tes gagal";
        }
      } finally {
        if (stateApp.sesiArsipTerpilih === sesi.id && el("btnBersihkanQaArsip")) {
          el("btnBersihkanQaArsip").disabled = sedangKirimQaIni;
        }
      }
    });

    const sedangRegenBackend = Boolean(detail.sedangRegenerate);
    const pesanRegenBackend =
      detail.progresRegenerate && detail.progresRegenerate.pesan
        ? String(detail.progresRegenerate.pesan)
        : "";
    if (sedangRegenBackend) {
      stateApp.sesiSedangRegenerate.add(sesi.id);
      if (pesanRegenBackend) {
        stateApp.progresRegenerate[sesi.id] = pesanRegenBackend;
      }
    } else {
      stateApp.sesiSedangRegenerate.delete(sesi.id);
      delete stateApp.progresRegenerate[sesi.id];
    }

    const stAwal = el("statusAksiDetail");
    if (pesanStatus && pesanStatus.teks) {
      stAwal.textContent = pesanStatus.teks;
      stAwal.className = `teks-status-tes ${pesanStatus.tipe || "sukses"}`;
    } else if (sedangRegenBackend) {
      const btnRegen = el("btnRegenerateDetail");
      if (btnRegen) btnRegen.disabled = true;
      stAwal.textContent =
        pesanRegenBackend ||
        stateApp.progresRegenerate[sesi.id] ||
        "Menyusun ulang rangkuman dari transkrip penuh...";
      stAwal.className = "teks-status-tes";
    }

    el("btnSyncGdocsDetail").addEventListener("click", async () => {
      const btn = el("btnSyncGdocsDetail");
      const st = el("statusAksiDetail");
      btn.disabled = true;
      stateApp.sedangSyncGdocsLokal = sesi.id;
      st.textContent = "Mengirim ke Google Docs...";
      st.className = "teks-status-tes";
      try {
        const res = await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}/gdocs`, {
          method: "POST",
          body: JSON.stringify({ mode: "create" }),
        });
        if (!res.ok) throw new Error(res.error || "Gagal menyimpan ke Google Docs.");
        await bukaDetailArsip(sesi.id, {
          teks: "Berhasil dikirim ke Google Docs.",
          tipe: "sukses",
        });
        await muatDaftarArsip();
        tampilkanToast({
          tipe: "sukses",
          judul: "Tersimpan ke Google Docs",
          pesan: `${sesi.judul} berhasil disalin ke Google Docs.`,
          tautanUrl: res.docUrl || "",
          tautanLabel: "Buka Google Docs",
        });
      } catch (err) {
        st.textContent = err.message;
        st.className = "teks-status-tes gagal";
        btn.disabled = false;
        tampilkanToast({
          tipe: "gagal",
          judul: "Gagal Kirim Google Docs",
          pesan: err.message,
          durasiMs: 10000,
        });
      } finally {
        stateApp.sedangSyncGdocsLokal = null;
      }
    });

    el("btnSalinMdDetail").addEventListener("click", async () => {
      const st = el("statusAksiDetail");
      try {
        await navigator.clipboard.writeText(sesi.rangkuman_final_md || "");
        st.textContent = "Markdown berhasil disalin ke clipboard.";
        st.className = "teks-status-tes sukses";
        tampilkanToast({
          tipe: "sukses",
          judul: "Markdown Disalin",
          pesan: `Isi ${sesi.judul} disalin ke clipboard.`,
          durasiMs: 4000,
        });
      } catch (err) {
        st.textContent = `Gagal menyalin: ${err.message}`;
        st.className = "teks-status-tes gagal";
      }
    });

    el("btnRegenerateDetail").addEventListener("click", async () => {
      const btn = el("btnRegenerateDetail");
      const st = el("statusAksiDetail");
      const teksAwal = "Memulai penyusunan ulang rangkuman...";
      btn.disabled = true;
      stateApp.sesiSedangRegenerate.add(sesi.id);
      st.textContent = teksAwal;
      st.className = "teks-status-tes";
      try {
        const res = await apiFetch(
          `/api/sessions/${encodeURIComponent(sesi.id)}/regenerate`,
          { method: "POST" }
        );
        if (
          res &&
          res.progres &&
          res.progres.pesan &&
          stateApp.sesiSedangRegenerate.has(sesi.id) &&
          stateApp.sesiArsipTerpilih === sesi.id
        ) {
          const stAktif = el("statusAksiDetail");
          if (stAktif && stAktif.textContent === teksAwal) {
            stAktif.textContent = res.progres.pesan;
          }
        }
      } catch (err) {
        stateApp.sesiSedangRegenerate.delete(sesi.id);
        delete stateApp.progresRegenerate[sesi.id];
        if (stateApp.sesiArsipTerpilih === sesi.id) {
          const stAktif = el("statusAksiDetail");
          const btnAktif = el("btnRegenerateDetail");
          if (stAktif) {
            stAktif.textContent = err.message;
            stAktif.className = "teks-status-tes gagal";
          }
          if (btnAktif) btnAktif.disabled = false;
        }
        tampilkanToast({
          tipe: "gagal",
          judul: "Gagal Menyusun Ulang",
          pesan: err.message,
          durasiMs: 10000,
        });
      }
    });

    el("btnHapusDetail").addEventListener("click", async () => {
      if (!confirm(`Hapus riwayat "${sesi.judul}" dari arsip lokal?`)) return;
      try {
        await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}`, { method: "DELETE" });
        stateApp.sesiArsipTerpilih = null;
        panel.innerHTML = `<div class="daftar-kosong">Sesi berhasil dihapus dari arsip lokal.</div>`;
        await muatDaftarArsip();
        tampilkanToast({
          tipe: "info",
          judul: "Sesi Dihapus",
          pesan: `${sesi.judul} dihapus dari arsip lokal.`,
          durasiMs: 4000,
        });
      } catch (err) {
        const st = el("statusAksiDetail");
        st.textContent = err.message;
        st.className = "teks-status-tes gagal";
      }
    });
  } catch (err) {
    panel.innerHTML = `<p class="teks-status-tes gagal">Gagal memuat detail: ${escapeHtml(err.message)}</p>`;
  }
}

async function muatPengaturan() {
  el("statusKesiapanWrap").innerHTML = `<span class="lencana">Memuat status...</span>`;
  const cfg = await apiFetch("/api/settings");
  el("setGroqKey").value = cfg.groqApiKey || "";
  el("setGeminiKey").value = cfg.geminiApiKey || "";
  el("setGdocsUrl").value = cfg.gdocsWebhookUrl || "";
  el("setGdocsSecret").value = cfg.gdocsWebhookSecret || "";
  el("setNamaPengguna").value = cfg.namaPengguna || "";
  el("setBahasa").value = cfg.bahasaTranskrip || "id";
  el("setIntervalLive").value = String(cfg.intervalLiveDetik || 180);
  el("setModelLive").value = cfg.groqLiveModel || "llama-3.3-70b-versatile";
  el("setModelFinal").value = cfg.geminiFinalModel || "gemini-3.8-flash";
  el("setHapusAudio").checked = Boolean(cfg.hapusAudioSetelahSelesai);
  el("setOutputAudio").dataset.nilaiSaatIni = cfg.perangkatOutput || "auto";
  el("setMicAudio").dataset.nilaiSaatIni = cfg.perangkatMic || "auto";
  el("statusPairingExt").textContent = cfg.allowedExtensionId
    ? `Pairing Extension Chrome: Terkunci ke ${cfg.allowedExtensionId}`
    : "Pairing Extension Chrome: Otomatis mengunci saat extension pertama kali terhubung";

  const buatLencanaStatus = (nama, siap, labelKosong) =>
    siap
      ? `<span class="lencana lencana-sukses">${buatIkonSvg("checkCircle", 14)}<span>${nama}: Siap</span></span>`
      : `<span class="lencana">${nama}: ${labelKosong}</span>`;

  el("statusKesiapanWrap").innerHTML = [
    buatLencanaStatus("Groq", cfg.groqTersedia, "Belum diisi"),
    buatLencanaStatus("Gemini", cfg.geminiTersedia, "Belum diisi"),
    buatLencanaStatus("Google Docs", cfg.gdocsTersedia, "Opsional"),
  ].join("");
}

async function muatPerangkatAudio() {
  if (stateApp.sedangMuatPerangkat) return;
  stateApp.sedangMuatPerangkat = true;
  try {
    const data = await apiFetch("/api/audio/devices");
    const selOut = el("setOutputAudio");
    const nilaiOut = selOut.dataset.nilaiSaatIni || selOut.value || "auto";
    delete selOut.dataset.nilaiSaatIni;
    selOut.innerHTML = `<option value="auto">Otomatis (Ikuti Speaker / Headset / TWS aktif)</option>`;
    (data.loopback || []).forEach((dev) => {
      const opt = document.createElement("option");
      opt.value = dev.nama;
      opt.textContent = dev.peran ? `${dev.nama} [${dev.peran}]` : dev.nama;
      selOut.appendChild(opt);
    });
    if (nilaiOut && nilaiOut !== "auto" && !Array.from(selOut.options).some((o) => o.value === nilaiOut)) {
      const optOffline = document.createElement("option");
      optOffline.value = nilaiOut;
      optOffline.textContent = `${nilaiOut} (Tidak tersambung)`;
      selOut.appendChild(optOffline);
    }
    selOut.value = nilaiOut;

    const selMic = el("setMicAudio");
    const nilaiMic = selMic.dataset.nilaiSaatIni || selMic.value || "auto";
    delete selMic.dataset.nilaiSaatIni;
    selMic.innerHTML = `<option value="auto">Otomatis (Mic Panggilan / Utama)</option>`;
    (data.mic || []).forEach((dev) => {
      const opt = document.createElement("option");
      opt.value = dev.nama;
      opt.textContent = dev.peran ? `${dev.nama} [${dev.peran}]` : dev.nama;
      selMic.appendChild(opt);
    });
    if (nilaiMic && nilaiMic !== "auto" && !Array.from(selMic.options).some((o) => o.value === nilaiMic)) {
      const optOffline = document.createElement("option");
      optOffline.value = nilaiMic;
      optOffline.textContent = `${nilaiMic} (Tidak tersambung)`;
      selMic.appendChild(optOffline);
    }
    selMic.value = nilaiMic;
    if (data.error) {
      const st = el("hasilTesAudio");
      st.textContent = `Gagal membaca perangkat audio: ${data.error}`;
      st.className = "teks-status-tes gagal";
    }
  } catch (err) {
    const st = el("hasilTesAudio");
    st.textContent = `Gagal memuat daftar audio: ${err.message}`;
    st.className = "teks-status-tes gagal";
  } finally {
    stateApp.sedangMuatPerangkat = false;
  }
}

async function jalankanTes(endpoint, targetStatusEl, payload = null) {
  targetStatusEl.textContent = "Menguji...";
  targetStatusEl.className = "teks-status-tes";
  try {
    const res = await apiFetch(endpoint, {
      method: "POST",
      body: payload ? JSON.stringify(payload) : "{}",
    });
    targetStatusEl.textContent = res.pesan || (res.ok ? "Berhasil" : "Gagal");
    targetStatusEl.className = `teks-status-tes ${res.ok ? "sukses" : "gagal"}`;
    if (urlGoogleDocsAman(res.docUrl)) {
      targetStatusEl.innerHTML += ` <a href="${escapeHtml(res.docUrl)}" target="_blank" rel="noopener noreferrer">Buka Dokumen Tes</a>`;
    }
    return res;
  } catch (err) {
    targetStatusEl.textContent = err.message;
    targetStatusEl.className = "teks-status-tes gagal";
    return null;
  }
}

async function inisialisasi() {
  terapkanTema(localStorage.getItem("notulen_tema") || "light");
  el("btnTema").addEventListener("click", () => {
    const sedangGelap = document.documentElement.getAttribute("data-theme") === "dark";
    terapkanTema(sedangGelap ? "light" : "dark");
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => pindahTab(btn.dataset.tab));
  });

  try {
    const boot = await apiFetch("/api/bootstrap");
    stateApp.token = boot.localToken;
    await muatStatusAwal();
    sambungkanSse();
  } catch (err) {
    tampilkanBannerError(`Gagal terhubung ke layanan lokal: ${err.message}`);
    el("judulSesiLive").textContent = "Layanan Lokal Belum Terhubung";
    el("subjudulSesiLive").textContent = "Pastikan layanan Notulen GMeet sedang berjalan di latar belakang lalu muat ulang halaman.";
    renderAlertsLive();
    renderCatchupLive();
    renderTranskripLive();
  }

  // perbarui timer detik secara halus saat sedang merekam
  stateApp.timerInterval = setInterval(() => {
    if (stateApp.status && stateApp.status.status === "RECORDING") {
      stateApp.status.durasiDetik = (stateApp.status.durasiDetik || 0) + 1;
      el("timerSesi").textContent = formatDetik(stateApp.status.durasiDetik);
    }
  }, 1000);

  el("inputCariLive").addEventListener("input", renderTranskripLive);
  el("inputCariArsip").addEventListener("input", () => muatDaftarArsip());

  el("btnCatchup5").addEventListener("click", () => jalankanCatchupInstan(5));
  el("btnCatchup10").addEventListener("click", () => jalankanCatchupInstan(10));
  el("formTanyaLive").addEventListener("submit", (ev) => {
    ev.preventDefault();
    kirimPertanyaanLive(el("inputTanyaLive").value);
  });
  document.querySelectorAll("[data-tanya-live]").forEach((chip) => {
    chip.addEventListener("click", () => {
      kirimPertanyaanLive(chip.dataset.tanyaLive);
    });
  });
  el("btnBersihkanQaLive").addEventListener("click", async () => {
    const sesiId = stateApp.status && stateApp.status.sesiId;
    if (!sesiId || stateApp.sedangTanyaLive) return;
    const sesiAwal = sesiId;
    const btn = el("btnBersihkanQaLive");
    btn.disabled = true;
    try {
      await apiFetch(`/api/sessions/${encodeURIComponent(sesiAwal)}/qa`, { method: "DELETE" });
      if (!stateApp.status || stateApp.status.sesiId !== sesiAwal) return;
      stateApp.qaLive = [];
      renderQaLive();
      el("statusTanyaLive").textContent = "Riwayat tanya jawab dibersihkan.";
      el("statusTanyaLive").className = "teks-status-tes";
    } catch (err) {
      if (!stateApp.status || stateApp.status.sesiId !== sesiAwal) return;
      el("statusTanyaLive").textContent = err.message;
      el("statusTanyaLive").className = "teks-status-tes gagal";
    } finally {
      renderStatusLive();
    }
  });

  el("selectModeMic").addEventListener("change", async (ev) => {
    try {
      await apiFetch("/api/sessions/mic-mode", {
        method: "POST",
        body: JSON.stringify({ modeMic: ev.target.value }),
      });
    } catch (err) {
      tampilkanBannerError(`Gagal mengubah mode mic: ${err.message}`);
    }
  });

  const modal = el("modalManual");
  el("btnMulaiManual").addEventListener("click", () => {
    el("inputJudulManual").value = "";
    modal.showModal();
  });
  el("btnBatalManual").addEventListener("click", () => modal.close());
  if (el("btnTutupModalManual")) {
    el("btnTutupModalManual").addEventListener("click", () => modal.close());
  }
  el("formModalManual").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const judul = el("inputJudulManual").value.trim();
    modal.close();
    try {
      await apiFetch("/api/sessions/manual/start", {
        method: "POST",
        body: JSON.stringify({ judul }),
      });
      await muatStatusAwal();
    } catch (err) {
      tampilkanBannerError(`Gagal memulai rekaman manual: ${err.message}`);
    }
  });

  el("btnStopManual").addEventListener("click", async () => {
    try {
      await apiFetch("/api/sessions/stop", { method: "POST", body: "{}" });
      await muatStatusAwal();
    } catch (err) {
      tampilkanBannerError(`Gagal menghentikan rekaman: ${err.message}`);
    }
  });

  el("formPengaturan").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const st = el("statusSimpanPengaturan");
    st.textContent = "Menyimpan...";
    st.className = "teks-status-tes";
    try {
      await apiFetch("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          groqApiKey: el("setGroqKey").value.trim(),
          geminiApiKey: el("setGeminiKey").value.trim(),
          gdocsWebhookUrl: el("setGdocsUrl").value.trim(),
          gdocsWebhookSecret: el("setGdocsSecret").value.trim(),
          namaPengguna: el("setNamaPengguna").value.trim(),
          bahasaTranskrip: el("setBahasa").value,
          intervalLiveDetik: Number(el("setIntervalLive").value) || 180,
          groqLiveModel: el("setModelLive").value.trim(),
          geminiFinalModel: el("setModelFinal").value.trim(),
          perangkatOutput: el("setOutputAudio").value,
          perangkatMic: el("setMicAudio").value,
          hapusAudioSetelahSelesai: el("setHapusAudio").checked,
        }),
      });
      await muatPengaturan();
      await muatPerangkatAudio();
      st.textContent = "Pengaturan berhasil disimpan.";
      st.className = "teks-status-tes sukses";
      tampilkanToast({
        tipe: "sukses",
        judul: "Pengaturan Disimpan",
        pesan: "Konfigurasi layanan dan perangkat audio diperbarui.",
        durasiMs: 4000,
      });
    } catch (err) {
      st.textContent = err.message;
      st.className = "teks-status-tes gagal";
    }
  });

  el("btnTesGroq").addEventListener("click", () => jalankanTes("/api/test/groq", el("hasilTesGroq")));
  el("btnTesGemini").addEventListener("click", () => jalankanTes("/api/test/gemini", el("hasilTesGemini")));
  el("btnTesGdocs").addEventListener("click", () =>
    jalankanTes("/api/test/gdocs", el("hasilTesGdocs"), { buatDokumenTes: false })
  );
  el("btnTesBuatGdoc").addEventListener("click", () =>
    jalankanTes("/api/test/gdocs", el("hasilTesGdocs"), { buatDokumenTes: true })
  );
  el("btnMuatPerangkat").addEventListener("click", muatPerangkatAudio);
  el("btnTesAudio").addEventListener("click", async () => {
    const btn = el("btnTesAudio");
    btn.disabled = true;
    try {
      const res = await jalankanTes("/api/audio/test", el("hasilTesAudio"), {
        preferensiOutput: el("setOutputAudio").value,
      });
      if (res && res.perangkatTerputus) {
        await muatPerangkatAudio();
      }
    } finally {
      btn.disabled = false;
    }
  });
  if (navigator.mediaDevices && typeof navigator.mediaDevices.addEventListener === "function") {
    navigator.mediaDevices.addEventListener("devicechange", () => {
      const panelPengaturan = el("panel-pengaturan");
      if (!panelPengaturan || !panelPengaturan.classList.contains("aktif")) {
        return;
      }
      if (stateApp.timerDeviceChange) {
        clearTimeout(stateApp.timerDeviceChange);
      }
      stateApp.timerDeviceChange = setTimeout(() => {
        stateApp.timerDeviceChange = null;
        muatPerangkatAudio();
      }, 900);
    });
  }
  el("btnResetExt").addEventListener("click", async () => {
    try {
      await apiFetch("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ allowedExtensionId: "" }),
      });
      await muatPengaturan();
    } catch (err) {
      el("statusSimpanPengaturan").textContent = err.message;
      el("statusSimpanPengaturan").className = "teks-status-tes gagal";
    }
  });

  el("btnSalinAppsScript").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/apps-script-code");
      await navigator.clipboard.writeText(res.code);
      el("statusSalinScript").textContent = "Kode Code.gs (sudah berisi secret Anda) berhasil disalin.";
      el("statusSalinScript").className = "teks-status-tes sukses";
    } catch (err) {
      el("statusSalinScript").textContent = err.message;
      el("statusSalinScript").className = "teks-status-tes gagal";
    }
  });
}

document.addEventListener("DOMContentLoaded", inisialisasi);
