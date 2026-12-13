// google apps script untuk menyimpan notulen ke folder google drive pribadi
const SECRET_TOKEN = "__GANTI_DENGAN_SECRET_DARI_DASHBOARD__";
const NAMA_FOLDER = "Notulen GMeet";

function _balasJson(objek) {
  return ContentService
    .createTextOutput(JSON.stringify(objek))
    .setMimeType(ContentService.MimeType.JSON);
}

function _ambilAtauBuatFolder(namaFolder) {
  const daftar = DriveApp.getFoldersByName(namaFolder);
  if (daftar.hasNext()) {
    return daftar.next();
  }
  return DriveApp.createFolder(namaFolder);
}

function _tulisIsiDokumen(doc, payload) {
  const body = doc.getBody();
  body.clear();

  const judul = payload.judul || "Notulen Meeting";
  const rangkuman = payload.rangkuman || {};
  const meta = payload.metadata || {};

  const pJudul = body.appendParagraph(judul);
  pJudul.setHeading(DocumentApp.ParagraphHeading.TITLE);

  const pMeta = body.appendParagraph(
    "Waktu: " + (meta.mulaiPada || "-") +
    " | Durasi: " + (meta.durasiMenit || 0) + " menit" +
    " | Peserta: " + ((meta.peserta || []).join(", ") || "-") +
    (meta.meetUrl ? "\nTautan: " + meta.meetUrl : "")
  );
  pMeta.editAsText().setForegroundColor("#57534E");

  // ringkasan singkat
  body.appendParagraph("Ringkasan Singkat (TL;DR)").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  body.appendParagraph(rangkuman.ringkasanSingkat || "Belum ada ringkasan.");

  // kotak sorotan info penting, tugas dan deadline
  body.appendParagraph("Info Penting, Tugas & Deadline").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const infoList = rangkuman.infoPenting || [];
  const tabelInfo = body.appendTable();
  const barisInfo = tabelInfo.appendTableRow();
  const selInfo = barisInfo.appendTableCell();
  selInfo.setBackgroundColor("#FEF3C7");
  if (infoList.length === 0) {
    selInfo.appendParagraph("Tidak ada tugas atau pengumuman khusus yang terdeteksi.");
  } else {
    infoList.forEach(function (item) {
      const barisTeks = "[" + String(item.kategori || "PENTING").toUpperCase() + "] (" +
        (item.waktuLabel || "00:00") + ", " + (item.namaPembicara || "Pembicara") + "): " +
        (item.isi || "");
      selInfo.appendParagraph("• " + barisTeks);
    });
  }
  if (selInfo.getNumChildren() > 1) {
    const anakPertama = selInfo.getChild(0);
    if (
      anakPertama.getType() === DocumentApp.ElementType.PARAGRAPH &&
      anakPertama.asParagraph().getText() === ""
    ) {
      selInfo.removeChild(anakPertama);
    }
  }

  // materi lengkap per topik
  body.appendParagraph("Rangkuman Materi Lengkap per Topik").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const topikList = rangkuman.topikMateri || [];
  if (topikList.length === 0) {
    body.appendParagraph("Tidak ada topik materi yang terekam.");
  } else {
    topikList.forEach(function (topik, idx) {
      body.appendParagraph((idx + 1) + ". " + (topik.judul || "Topik") + " (" + (topik.rentangWaktu || "-") + ")")
        .setHeading(DocumentApp.ParagraphHeading.HEADING3);
      if (topik.penjelasan) {
        body.appendParagraph(topik.penjelasan);
      }
      (topik.poinKunci || []).forEach(function (poin) {
        body.appendListItem(String(poin)).setGlyphType(DocumentApp.GlyphType.BULLET);
      });
    });
  }

  // konsep dan istilah
  body.appendParagraph("Konsep, Istilah & Contoh Penting").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const konsepList = rangkuman.konsepIstilah || [];
  if (konsepList.length === 0) {
    body.appendParagraph("Tidak ada istilah khusus yang dicatat.");
  } else {
    konsepList.forEach(function (item) {
      const li = body.appendListItem((item.istilah || "") + ": " + (item.penjelasan || ""));
      li.setGlyphType(DocumentApp.GlyphType.BULLET);
    });
  }

  // diskusi dan tanya jawab berlabel nama pembicara
  body.appendParagraph("Tanya Jawab & Diskusi Penting").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const diskusiList = rangkuman.diskusiTanyaJawab || [];
  if (diskusiList.length === 0) {
    body.appendParagraph("Tidak ada sesi tanya jawab yang terekam.");
  } else {
    diskusiList.forEach(function (item) {
      const header = "[" + (item.waktu || "-") + "] " + (item.penanya || "Peserta") + " -> " + (item.penjawab || "Pemateri");
      const pHeader = body.appendParagraph(header);
      pHeader.editAsText().setBold(true);
      if (item.pertanyaan) {
        body.appendListItem("Poin/Pertanyaan: " + item.pertanyaan).setGlyphType(DocumentApp.GlyphType.BULLET);
      }
      if (item.jawaban) {
        body.appendListItem("Tanggapan: " + item.jawaban).setGlyphType(DocumentApp.GlyphType.BULLET);
      }
    });
  }

  // tindak lanjut
  body.appendParagraph("Tindak Lanjut").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const tindakList = rangkuman.tindakLanjut || [];
  if (tindakList.length === 0) {
    body.appendParagraph("Tidak ada tindak lanjut tambahan.");
  } else {
    tindakList.forEach(function (t) {
      body.appendListItem(String(t)).setGlyphType(DocumentApp.GlyphType.BULLET);
    });
  }

  // lampiran transkrip lengkap
  body.appendParagraph("Lampiran: Transkrip Lengkap Bertimestamp").setHeading(DocumentApp.ParagraphHeading.HEADING2);
  const segmenList = payload.transkrip || [];
  if (segmenList.length === 0) {
    body.appendParagraph("Transkrip kosong.");
  } else {
    segmenList.forEach(function (seg) {
      const pSeg = body.appendParagraph("[" + (seg.waktu || "00:00") + "] " + (seg.pembicara || "Pembicara") + ": " + (seg.teks || ""));
      pSeg.editAsText().setFontSize(9);
    });
  }

  doc.saveAndClose();
}

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return _balasJson({ ok: false, error: "Payload kosong." });
    }
    const payload = JSON.parse(e.postData.contents);
    if (!payload.secret || payload.secret !== SECRET_TOKEN) {
      return _balasJson({ ok: false, error: "Secret token tidak valid." });
    }

    const folder = _ambilAtauBuatFolder(NAMA_FOLDER);
    if (payload.action === "test") {
      if (payload.buatDokumenTes) {
        const docTes = DocumentApp.create("[TES] GMeet Notulen Siap");
        const fileTes = DriveApp.getFileById(docTes.getId());
        fileTes.moveTo(folder);
        _tulisIsiDokumen(docTes, {
          judul: "Tes Koneksi GMeet Notulen",
          metadata: { mulaiPada: new Date().toISOString(), durasiMenit: 1, peserta: ["Tes Sistem"] },
          rangkuman: {
            ringkasanSingkat: "Dokumen tes berhasil dibuat otomatis dari aplikasi GMeet Notulen.",
            infoPenting: [{ kategori: "penting", waktuLabel: "00:00", namaPembicara: "Sistem", isi: "Contoh sorotan penting." }],
            diskusiTanyaJawab: [{ waktu: "00:00", penanya: "Peserta", penjawab: "Sistem", pertanyaan: "Tes format diskusi?", jawaban: "Format berfungsi normal." }]
          },
          transkrip: [{ waktu: "00:00", pembicara: "Sistem", teks: "Contoh baris transkrip." }]
        });
        return _balasJson({ ok: true, docId: docTes.getId(), docUrl: docTes.getUrl(), folder: NAMA_FOLDER });
      }
      return _balasJson({ ok: true, folder: NAMA_FOLDER, pesan: "Webhook Apps Script aktif." });
    }

    const mode = payload.mode || "create";
    let doc;
    if (mode === "overwrite" && payload.docId) {
      doc = DocumentApp.openById(payload.docId);
      doc.setName(payload.namaFile || payload.judul || "Notulen Meeting");
    } else {
      doc = DocumentApp.create(payload.namaFile || payload.judul || "Notulen Meeting");
      const fileBaru = DriveApp.getFileById(doc.getId());
      fileBaru.moveTo(folder);
    }

    _tulisIsiDokumen(doc, payload);
    return _balasJson({
      ok: true,
      docId: doc.getId(),
      docUrl: doc.getUrl(),
      folder: NAMA_FOLDER
    });
  } catch (err) {
    return _balasJson({ ok: false, error: String(err) });
  }
}
