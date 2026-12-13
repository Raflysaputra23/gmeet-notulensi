// service worker penghubung google meet ke server notulen lokal

const BASE_URL = "http://127.0.0.1:8765";

async function ambilTokenLokal(paksaRefresh = false) {
  if (!paksaRefresh) {
    const tersimpan = await chrome.storage.local.get(["localToken"]);
    if (tersimpan && tersimpan.localToken) {
      return tersimpan.localToken;
    }
  }
  const resp = await fetch(`${BASE_URL}/api/bootstrap`);
  if (!resp.ok) {
    throw new Error("Layanan Notulen lokal tidak merespons.");
  }
  const data = await resp.json();
  if (data.localToken) {
    await chrome.storage.local.set({ localToken: data.localToken });
    return data.localToken;
  }
  throw new Error("Token lokal tidak ditemukan.");
}

async function kirimApiLokal(path, body) {
  let token = await ambilTokenLokal(false);
  let resp = await fetch(`${BASE_URL}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Local-Token": token
    },
    body: JSON.stringify(body || {})
  });
  if (resp.status === 401) {
    token = await ambilTokenLokal(true);
    resp = await fetch(`${BASE_URL}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Local-Token": token
      },
      body: JSON.stringify(body || {})
    });
  }
  if (!resp.ok) {
    let pesan = `HTTP ${resp.status}`;
    try {
      const errData = await resp.json();
      pesan = errData.detail || errData.error || pesan;
    } catch (_) {}
    throw new Error(pesan);
  }
  return resp.json();
}

function perbaruiBadge(teks, warna) {
  chrome.action.setBadgeText({ text: teks });
  if (warna) {
    chrome.action.setBadgeBackgroundColor({ color: warna });
  }
}

function sinkronkanBadgeDariRespon(res) {
  const status = res && res.status ? res.status.status : "";
  if (status === "RECORDING") {
    perbaruiBadge("REC", "#DC2626");
  } else if (status === "FINALIZING") {
    perbaruiBadge("...", "#D97706");
  } else {
    perbaruiBadge("", "#64748B");
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    try {
      if (msg.tipe === "MEET_START") {
        const res = await kirimApiLokal("/api/meet/start", msg.payload);
        sinkronkanBadgeDariRespon(res);
        sendResponse({ ok: true, res });
      } else if (msg.tipe === "MEET_HEARTBEAT") {
        const res = await kirimApiLokal("/api/meet/heartbeat", msg.payload);
        sinkronkanBadgeDariRespon(res);
        sendResponse({ ok: true, res });
      } else if (msg.tipe === "MEET_STOP") {
        const res = await kirimApiLokal("/api/meet/stop", msg.payload);
        perbaruiBadge("", "#64748B");
        sendResponse({ ok: true, res });
      }
    } catch (err) {
      perbaruiBadge("!", "#B45309");
      sendResponse({ ok: false, error: String(err) });
    }
  })();
  return true;
});
