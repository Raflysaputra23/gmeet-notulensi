const stateApp = {
  token: "",
  status: null,
  transkrip: [],
  liveSummaries: [],
  importantAlerts: [],
  sesiArsipTerpilih: null,
  timerInterval: null,
};

function el(id) {
  return document.getElementById(id);
}

function urlGoogleDocsAman(url) {
  return /^https:\/\/docs\.google\.com\//i.test(String(url || "").trim());
}

function escapeHtml(teks) {
  const div = document.createElement("div");
  div.textContent = teks == null ? "" : String(teks);
  return div.innerHTML;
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
    btn.textContent = "Mode Terang";
  } else {
    document.documentElement.removeAttribute("data-theme");
    btn.textContent = "Mode Gelap";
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
  el("subjudulSesiLive").textContent =
    st.status === "RECORDING"
      ? `Sumber: ${st.sumber === "gmeet" ? "Google Meet otomatis" : "Rekaman manual"}`
      : "Masuk ke panggilan Google Meet di Chrome atau mulai rekaman manual untuk sumber lain.";

  el("btnMulaiManual").classList.toggle("tersembunyi", st.status === "RECORDING");
  el("btnMulaiManual").disabled = st.status === "FINALIZING";
  el("btnStopManual").classList.toggle("tersembunyi", st.status !== "RECORDING");
  if (st.modeMic) {
    el("selectModeMic").value = st.modeMic;
  }

  renderAudioStatus(st.audio || {});
}

function renderAudioStatus(audio) {
  const levelLoop = Math.min(100, Math.round((audio.levelLoopback || 0) * 100));
  const levelMic = Math.min(100, Math.round((audio.levelMic || 0) * 100));
  el("barLoopback").style.width = `${levelLoop}%`;
  el("barMic").style.width = `${levelMic}%`;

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
    container.textContent = "Ringkasan berjalan akan muncul otomatis setiap beberapa menit setelah pembicaraan terekam.";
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
      : "Transkrip kata per kata beserta nama pembicara akan tampil di sini saat meeting berjalan.";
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

async function muatStatusAwal() {
  const data = await apiFetch("/api/status");
  stateApp.status = data;
  stateApp.transkrip = data.transkrip || [];
  stateApp.liveSummaries = data.liveSummaries || [];
  stateApp.importantAlerts = data.importantAlerts || [];
  renderStatusLive();
  renderAlertsLive();
  renderCatchupLive();
  renderTranskripLive();
}

function sambungkanSse() {
  const sumber = new EventSource(`/api/events?token=${encodeURIComponent(stateApp.token)}`);
  sumber.addEventListener("status_berubah", (ev) => {
    const st = JSON.parse(ev.data);
    const sesiBerubah = !stateApp.status || stateApp.status.sesiId !== st.sesiId;
    stateApp.status = st;
    if (sesiBerubah && st.status === "RECORDING") {
      stateApp.transkrip = [];
      stateApp.liveSummaries = [];
      stateApp.importantAlerts = [];
      renderAlertsLive();
      renderCatchupLive();
      renderTranskripLive();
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
  sumber.addEventListener("sesi_selesai", () => {
    muatStatusAwal().catch(() => {});
    muatDaftarArsip().catch(() => {});
  });
  sumber.addEventListener("gdocs_berubah", () => {
    if (stateApp.sesiArsipTerpilih) {
      bukaDetailArsip(stateApp.sesiArsipTerpilih).catch(() => {});
    }
  });
  sumber.onerror = () => {
    el("bannerKoneksi").textContent = "Koneksi ke layanan lokal terputus sementara, mencoba menyambung ulang...";
    el("bannerKoneksi").classList.remove("tersembunyi");
  };
  sumber.onopen = () => {
    el("bannerKoneksi").classList.add("tersembunyi");
  };
}

async function muatDaftarArsip() {
  const q = el("inputCariArsip").value.trim();
  const listEl = el("daftarSesiArsip");
  try {
    const data = await apiFetch(`/api/sessions?q=${encodeURIComponent(q)}`);
    const items = data.items || [];
    if (!items.length) {
      listEl.innerHTML = `<p class="teks-sekunder">Belum ada riwayat meeting tersimpan.</p>`;
      return;
    }
    listEl.innerHTML = items
      .map((s) => {
        const aktif = stateApp.sesiArsipTerpilih === s.id ? "aktif" : "";
        const badgeGdocs = s.gdocs_status === "synced"
          ? "Google Docs tersimpan"
          : s.gdocs_status === "outdated"
          ? "Perlu sinkron ulang"
          : "Lokal";
        return `<button type="button" class="btn-sesi-item ${aktif}" data-id="${escapeHtml(s.id)}">
          <strong>${escapeHtml(s.judul)}</strong>
          <span class="teks-sekunder">${escapeHtml((s.mulai_pada || "").slice(0, 16).replace("T", " "))} | ${escapeHtml(s.status)} | ${badgeGdocs}</span>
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

async function bukaDetailArsip(sessionId) {
  stateApp.sesiArsipTerpilih = sessionId;
  const panel = el("detailArsipContainer");
  panel.innerHTML = `<p class="teks-sekunder">Memuat detail notulen...</p>`;
  try {
    const detail = await apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}`);
    const sesi = detail.sesi;
    const transkrip = detail.transkrip || [];
    let rangkuman = {};
    try {
      rangkuman = JSON.parse(sesi.rangkuman_final_json || "{}");
    } catch (_) {}

    const gdocsTombol = urlGoogleDocsAman(sesi.gdocs_url)
      ? `<a href="${escapeHtml(sesi.gdocs_url)}" target="_blank" rel="noopener noreferrer" class="btn-utama">Buka di Google Docs</a>`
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
              `<li><strong>[${escapeHtml(d.waktu || "-")}] ${escapeHtml(d.penanya || "Peserta")} -&gt; ${escapeHtml(d.penjawab || "Pemateri")}:</strong> ${escapeHtml(d.pertanyaan || "")}<br><span class="teks-sekunder">Tanggapan: ${escapeHtml(d.jawaban || "")}</span></li>`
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

    panel.innerHTML = `
      <h2>${escapeHtml(sesi.judul)}</h2>
      <p class="teks-sekunder">Mulai: ${escapeHtml(sesi.mulai_pada)} | Status: ${escapeHtml(sesi.status)} | Google Docs: ${escapeHtml(sesi.gdocs_status)}</p>
      <div class="detail-aksi">
        ${gdocsTombol}
        <button type="button" id="btnSyncGdocsDetail" class="btn-sekunder">${labelSync}</button>
        <button type="button" id="btnSalinMdDetail" class="btn-sekunder">Salin Markdown</button>
        <a href="/api/sessions/${encodeURIComponent(sesi.id)}/markdown?token=${encodeURIComponent(stateApp.token)}" class="btn-sekunder">Unduh .md</a>
        <button type="button" id="btnRegenerateDetail" class="btn-sekunder">Buat Ulang Rangkuman</button>
        <button type="button" id="btnHapusDetail" class="btn-bahaya">Hapus</button>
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
        <details style="margin-top:20px;">
          <summary><strong>Lampiran Transkrip Lengkap (${transkrip.length} segmen)</strong></summary>
          <div style="margin-top:10px; display:flex; flex-direction:column; gap:8px;">${transkripHtml}</div>
        </details>
      </div>
    `;

    el("btnSyncGdocsDetail").addEventListener("click", async () => {
      const st = el("statusAksiDetail");
      st.textContent = "Mengirim ke Google Docs...";
      st.className = "teks-status-tes";
      try {
        const res = await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}/gdocs`, {
          method: "POST",
          body: JSON.stringify({ mode: "create" }),
        });
        if (!res.ok) throw new Error(res.error || "Gagal menyimpan ke Google Docs.");
        await bukaDetailArsip(sesi.id);
        await muatDaftarArsip();
      } catch (err) {
        st.textContent = err.message;
        st.className = "teks-status-tes gagal";
      }
    });

    el("btnSalinMdDetail").addEventListener("click", async () => {
      const st = el("statusAksiDetail");
      try {
        await navigator.clipboard.writeText(sesi.rangkuman_final_md || "");
        st.textContent = "Markdown berhasil disalin ke clipboard.";
        st.className = "teks-status-tes sukses";
      } catch (err) {
        st.textContent = `Gagal menyalin: ${err.message}`;
        st.className = "teks-status-tes gagal";
      }
    });

    el("btnRegenerateDetail").addEventListener("click", async () => {
      const st = el("statusAksiDetail");
      st.textContent = "Menyusun ulang rangkuman dari transkrip penuh...";
      st.className = "teks-status-tes";
      try {
        await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}/regenerate`, { method: "POST" });
        await bukaDetailArsip(sesi.id);
        await muatDaftarArsip();
      } catch (err) {
        st.textContent = err.message;
        st.className = "teks-status-tes gagal";
      }
    });

    el("btnHapusDetail").addEventListener("click", async () => {
      if (!confirm(`Hapus riwayat "${sesi.judul}" dari arsip lokal?`)) return;
      try {
        await apiFetch(`/api/sessions/${encodeURIComponent(sesi.id)}`, { method: "DELETE" });
        stateApp.sesiArsipTerpilih = null;
        panel.innerHTML = `<div class="daftar-kosong">Sesi berhasil dihapus.</div>`;
        await muatDaftarArsip();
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

  el("statusKesiapanWrap").innerHTML = [
    `<span class="lencana">Groq: ${cfg.groqTersedia ? "Siap" : "Belum diisi"}</span>`,
    `<span class="lencana">Gemini: ${cfg.geminiTersedia ? "Siap" : "Belum diisi"}</span>`,
    `<span class="lencana">Google Docs: ${cfg.gdocsTersedia ? "Siap" : "Opsional/Belum diisi"}</span>`,
  ].join("");
}

async function muatPerangkatAudio() {
  try {
    const data = await apiFetch("/api/audio/devices");
    const selOut = el("setOutputAudio");
    const nilaiOut = selOut.dataset.nilaiSaatIni || selOut.value || "auto";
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
  } catch (err) {
    const st = el("hasilTesAudio");
    st.textContent = `Gagal memuat daftar audio: ${err.message}`;
    st.className = "teks-status-tes gagal";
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
  } catch (err) {
    targetStatusEl.textContent = err.message;
    targetStatusEl.className = "teks-status-tes gagal";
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
    el("bannerKoneksi").textContent = `Gagal terhubung ke layanan lokal: ${err.message}`;
    el("bannerKoneksi").classList.remove("tersembunyi");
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

  el("selectModeMic").addEventListener("change", async (ev) => {
    try {
      await apiFetch("/api/sessions/mic-mode", {
        method: "POST",
        body: JSON.stringify({ modeMic: ev.target.value }),
      });
    } catch (err) {
      el("bannerKoneksi").textContent = `Gagal mengubah mode mic: ${err.message}`;
      el("bannerKoneksi").classList.remove("tersembunyi");
    }
  });

  const modal = el("modalManual");
  el("btnMulaiManual").addEventListener("click", () => {
    el("inputJudulManual").value = "";
    modal.showModal();
  });
  el("btnBatalManual").addEventListener("click", () => modal.close());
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
      el("bannerKoneksi").textContent = `Gagal memulai rekaman manual: ${err.message}`;
      el("bannerKoneksi").classList.remove("tersembunyi");
    }
  });

  el("btnStopManual").addEventListener("click", async () => {
    try {
      await apiFetch("/api/sessions/stop", { method: "POST", body: "{}" });
      await muatStatusAwal();
    } catch (err) {
      el("bannerKoneksi").textContent = `Gagal menghentikan rekaman: ${err.message}`;
      el("bannerKoneksi").classList.remove("tersembunyi");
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
      st.textContent = "Pengaturan berhasil disimpan.";
      st.className = "teks-status-tes sukses";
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
  el("btnTesAudio").addEventListener("click", () =>
    jalankanTes("/api/audio/test", el("hasilTesAudio"), {
      preferensiOutput: el("setOutputAudio").value,
    })
  );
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
