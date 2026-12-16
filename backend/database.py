from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def waktuSekarangIso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class DatabaseNotulen:
    def __init__(self, dbPath: Path) -> None:
        self.dbPath = Path(dbPath)
        self.dbPath.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.dbPath),
            check_same_thread=False,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._inisialisasiSkema()

    def _inisialisasiSkema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    meeting_code TEXT,
                    judul TEXT NOT NULL,
                    sumber TEXT NOT NULL,
                    meet_url TEXT,
                    status TEXT NOT NULL,
                    mulai_pada TEXT NOT NULL,
                    selesai_pada TEXT,
                    durasi_detik INTEGER DEFAULT 0,
                    daftar_peserta_json TEXT DEFAULT '[]',
                    rangkuman_final_json TEXT,
                    rangkuman_final_md TEXT,
                    path_markdown TEXT,
                    gdocs_doc_id TEXT,
                    gdocs_url TEXT,
                    gdocs_status TEXT DEFAULT 'not_configured',
                    gdocs_revisi INTEGER DEFAULT 0,
                    error_terakhir TEXT
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    nomor_urut INTEGER NOT NULL,
                    sumber_audio TEXT NOT NULL,
                    path_file TEXT NOT NULL,
                    mulai_ms INTEGER NOT NULL,
                    selesai_ms INTEGER NOT NULL,
                    overlap_ms INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    percobaan INTEGER DEFAULT 0,
                    retry_setelah REAL DEFAULT 0,
                    error_terakhir TEXT,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_chunks_antrean
                    ON chunks(status, retry_setelah, id);

                CREATE TABLE IF NOT EXISTS speaker_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    mulai_ms INTEGER NOT NULL,
                    selesai_ms INTEGER NOT NULL,
                    nama_pembicara TEXT NOT NULL,
                    sumber_sinyal TEXT NOT NULL,
                    confidence REAL DEFAULT 1.0,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_speaker_sesi
                    ON speaker_events(session_id, mulai_ms, selesai_ms);

                CREATE TABLE IF NOT EXISTS transcript_segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    chunk_id INTEGER NOT NULL,
                    mulai_ms INTEGER NOT NULL,
                    selesai_ms INTEGER NOT NULL,
                    nama_pembicara TEXT NOT NULL,
                    sumber_audio TEXT NOT NULL,
                    teks TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_transkrip_sesi
                    ON transcript_segments(session_id, mulai_ms, id);

                CREATE TABLE IF NOT EXISTS live_summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    rentang_waktu TEXT NOT NULL,
                    topik TEXT NOT NULL,
                    poin_json TEXT NOT NULL,
                    sampai_segment_id INTEGER DEFAULT 0,
                    dibuat_pada TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS important_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    kategori TEXT NOT NULL,
                    waktu_label TEXT NOT NULL,
                    nama_pembicara TEXT NOT NULL,
                    isi TEXT NOT NULL,
                    dibuat_pada TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS qa_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    pertanyaan TEXT NOT NULL,
                    jawaban TEXT NOT NULL,
                    sumber_model TEXT NOT NULL,
                    rujukan_json TEXT DEFAULT '[]',
                    dibuat_pada TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_qa_sesi
                    ON qa_history(session_id, id);
                """
            )
            self._conn.commit()

    def tutup(self) -> None:
        with self._lock:
            self._conn.close()

    def buatSesi(
        self,
        sessionId: str,
        judul: str,
        sumber: str,
        meetingCode: str = "",
        meetUrl: str = "",
        status: str = "RECORDING",
        mulaiPada: str | None = None,
    ) -> dict[str, Any]:
        waktuMulai = mulaiPada or waktuSekarangIso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (id, meeting_code, judul, sumber, meet_url, status, mulai_pada)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sessionId, meetingCode, judul, sumber, meetUrl, status, waktuMulai),
            )
            self._conn.commit()
        return self.ambilSesi(sessionId)  # type: ignore[return-value]

    def ambilSesi(self, sessionId: str) -> dict[str, Any] | None:
        with self._lock:
            baris = self._conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (sessionId,)
            ).fetchone()
            return dict(baris) if baris else None

    def daftarSesi(self, cari: str = "", batas: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if cari.strip():
                pola = f"%{cari.strip()}%"
                baris = self._conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE judul LIKE ? OR rangkuman_final_md LIKE ? OR meeting_code LIKE ?
                    ORDER BY mulai_pada DESC
                    LIMIT ?
                    """,
                    (pola, pola, pola, batas),
                ).fetchall()
            else:
                baris = self._conn.execute(
                    "SELECT * FROM sessions ORDER BY mulai_pada DESC LIMIT ?",
                    (batas,),
                ).fetchall()
            return [dict(item) for item in baris]

    def perbaruiSesi(self, sessionId: str, **kolom: Any) -> None:
        if not kolom:
            return
        daftarSet = ", ".join(f"{nama} = ?" for nama in kolom)
        nilai = list(kolom.values()) + [sessionId]
        with self._lock:
            self._conn.execute(
                f"UPDATE sessions SET {daftarSet} WHERE id = ?",
                nilai,
            )
            self._conn.commit()

    def gabungDaftarPeserta(self, sessionId: str, pesertaBaru: list[str]) -> list[str]:
        with self._lock:
            sesi = self.ambilSesi(sessionId)
            if not sesi:
                return []
            try:
                lama = json.loads(sesi.get("daftar_peserta_json") or "[]")
            except json.JSONDecodeError:
                lama = []
            gabungan = list(dict.fromkeys([*(p.strip() for p in lama if p.strip()), *(p.strip() for p in pesertaBaru if p.strip())]))
            self.perbaruiSesi(
                sessionId,
                daftar_peserta_json=json.dumps(gabungan, ensure_ascii=False),
            )
            return gabungan

    def hapusSesi(self, sessionId: str) -> bool:
        with self._lock:
            kursor = self._conn.execute("DELETE FROM sessions WHERE id = ?", (sessionId,))
            self._conn.commit()
            return kursor.rowcount > 0

    def tambahChunk(
        self,
        sessionId: str,
        nomorUrut: int,
        sumberAudio: str,
        pathFile: str,
        mulaiMs: int,
        selesaiMs: int,
        overlapMs: int = 0,
        status: str = "pending",
    ) -> int:
        with self._lock:
            kursor = self._conn.execute(
                """
                INSERT INTO chunks (
                    session_id, nomor_urut, sumber_audio, path_file,
                    mulai_ms, selesai_ms, overlap_ms, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sessionId,
                    nomorUrut,
                    sumberAudio,
                    pathFile,
                    mulaiMs,
                    selesaiMs,
                    overlapMs,
                    status,
                ),
            )
            self._conn.commit()
            return int(kursor.lastrowid)

    def ambilChunkSiapProses(self, waktuSekarangEpoch: float | None = None) -> dict[str, Any] | None:
        sekarang = waktuSekarangEpoch if waktuSekarangEpoch is not None else time.time()
        with self._lock:
            baris = self._conn.execute(
                """
                SELECT * FROM chunks
                WHERE status IN ('pending', 'retry') AND retry_setelah <= ?
                ORDER BY mulai_ms ASC, id ASC
                LIMIT 1
                """,
                (sekarang,),
            ).fetchone()
            return dict(baris) if baris else None

    def perbaruiChunk(self, chunkId: int, **kolom: Any) -> None:
        if not kolom:
            return
        daftarSet = ", ".join(f"{nama} = ?" for nama in kolom)
        nilai = list(kolom.values()) + [chunkId]
        with self._lock:
            self._conn.execute(
                f"UPDATE chunks SET {daftarSet} WHERE id = ?",
                nilai,
            )
            self._conn.commit()

    def hitungChunkBelumSelesai(self, sessionId: str) -> int:
        with self._lock:
            baris = self._conn.execute(
                """
                SELECT COUNT(*) AS total FROM chunks
                WHERE session_id = ? AND status IN ('pending', 'transcribing', 'retry')
                """,
                (sessionId,),
            ).fetchone()
            return int(baris["total"]) if baris else 0

    def daftarChunkSesi(self, sessionId: str) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                "SELECT * FROM chunks WHERE session_id = ? ORDER BY mulai_ms ASC, id ASC",
                (sessionId,),
            ).fetchall()
            return [dict(item) for item in baris]

    def tambahSpeakerEvents(self, sessionId: str, events: list[dict[str, Any]]) -> None:
        if not events:
            return
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO speaker_events (
                    session_id, mulai_ms, selesai_ms, nama_pembicara, sumber_sinyal, confidence
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        sessionId,
                        int(ev["mulaiMs"]),
                        int(ev["selesaiMs"]),
                        str(ev["namaPembicara"]).strip(),
                        str(ev.get("sumberSinyal", "tile")),
                        float(ev.get("confidence", 1.0)),
                    )
                    for ev in events
                    if str(ev.get("namaPembicara", "")).strip()
                ],
            )
            self._conn.commit()

    def ambilSpeakerEvents(
        self, sessionId: str, mulaiMs: int | None = None, selesaiMs: int | None = None
    ) -> list[dict[str, Any]]:
        with self._lock:
            if mulaiMs is not None and selesaiMs is not None:
                baris = self._conn.execute(
                    """
                    SELECT * FROM speaker_events
                    WHERE session_id = ? AND selesai_ms >= ? AND mulai_ms <= ?
                    ORDER BY mulai_ms ASC
                    """,
                    (sessionId, mulaiMs, selesaiMs),
                ).fetchall()
            else:
                baris = self._conn.execute(
                    "SELECT * FROM speaker_events WHERE session_id = ? ORDER BY mulai_ms ASC",
                    (sessionId,),
                ).fetchall()
            return [dict(item) for item in baris]

    def tambahSegmenTranskrip(
        self, sessionId: str, chunkId: int, segmenList: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        hasil: list[dict[str, Any]] = []
        if not segmenList:
            return hasil
        with self._lock:
            for seg in segmenList:
                kursor = self._conn.execute(
                    """
                    INSERT INTO transcript_segments (
                        session_id, chunk_id, mulai_ms, selesai_ms,
                        nama_pembicara, sumber_audio, teks
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sessionId,
                        chunkId,
                        int(seg["mulai_ms"]),
                        int(seg["selesai_ms"]),
                        str(seg["nama_pembicara"]),
                        str(seg["sumber_audio"]),
                        str(seg["teks"]),
                    ),
                )
                hasil.append(
                    {
                        "id": int(kursor.lastrowid),
                        "session_id": sessionId,
                        "chunk_id": chunkId,
                        "mulai_ms": int(seg["mulai_ms"]),
                        "selesai_ms": int(seg["selesai_ms"]),
                        "nama_pembicara": str(seg["nama_pembicara"]),
                        "sumber_audio": str(seg["sumber_audio"]),
                        "teks": str(seg["teks"]),
                    }
                )
            self._conn.commit()
        return hasil

    def ambilTranskripSesi(
        self, sessionId: str, setelahSegmentId: int = 0
    ) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE session_id = ? AND id > ?
                ORDER BY mulai_ms ASC, id ASC
                """,
                (sessionId, setelahSegmentId),
            ).fetchall()
            return [dict(item) for item in baris]

    def ambilTeksTerakhirChunkSebelum(
        self,
        sessionId: str,
        sumberAudio: str,
        batasMulaiMs: int,
        maksJarakMs: int | None = None,
    ) -> str:
        with self._lock:
            if maksJarakMs is not None:
                # ukur dari selesai_ms agar segmen panjang yang baru berakhir tetap tercakup
                batasMinimalSelesaiMs = batasMulaiMs - int(maksJarakMs)
                baris = self._conn.execute(
                    """
                    SELECT teks FROM transcript_segments
                    WHERE session_id = ? AND sumber_audio = ?
                      AND mulai_ms < ? AND selesai_ms >= ?
                    ORDER BY mulai_ms DESC, id DESC
                    LIMIT 3
                    """,
                    (sessionId, sumberAudio, batasMulaiMs, batasMinimalSelesaiMs),
                ).fetchall()
            else:
                baris = self._conn.execute(
                    """
                    SELECT teks FROM transcript_segments
                    WHERE session_id = ? AND sumber_audio = ? AND mulai_ms < ?
                    ORDER BY mulai_ms DESC, id DESC
                    LIMIT 3
                    """,
                    (sessionId, sumberAudio, batasMulaiMs),
                ).fetchall()
            if not baris:
                return ""
            potongan = [item["teks"] for item in reversed(baris)]
            return " ".join(potongan)[-220:]

    def ambilSegmenSumberRentang(
        self, sessionId: str, sumberAudio: str, mulaiMs: int, selesaiMs: int
    ) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE session_id = ? AND sumber_audio = ?
                  AND mulai_ms <= ? AND selesai_ms >= ?
                ORDER BY mulai_ms ASC, id ASC
                """,
                (sessionId, sumberAudio, int(selesaiMs), int(mulaiMs)),
            ).fetchall()
            return [dict(item) for item in baris]

    def hapusSegmenTranskripByIds(
        self, sessionId: str, segmenIds: list[int]
    ) -> list[int]:
        idsValid = [int(i) for i in dict.fromkeys(segmenIds) if int(i) > 0]
        if not idsValid:
            return []
        tandaTanya = ", ".join("?" for _ in idsValid)
        with self._lock:
            baris = self._conn.execute(
                f"SELECT id FROM transcript_segments WHERE session_id = ? AND id IN ({tandaTanya})",
                [sessionId, *idsValid],
            ).fetchall()
            adaIds = [int(b["id"]) for b in baris]
            if not adaIds:
                return []
            tandaTanyaHapus = ", ".join("?" for _ in adaIds)
            self._conn.execute(
                f"DELETE FROM transcript_segments WHERE session_id = ? AND id IN ({tandaTanyaHapus})",
                [sessionId, *adaIds],
            )
            self._conn.commit()
            return adaIds

    def tambahLiveSummary(
        self,
        sessionId: str,
        rentangWaktu: str,
        topik: str,
        poinList: list[str],
        sampaiSegmentId: int,
    ) -> dict[str, Any]:
        dibuatPada = waktuSekarangIso()
        poinJson = json.dumps(poinList, ensure_ascii=False)
        with self._lock:
            kursor = self._conn.execute(
                """
                INSERT INTO live_summaries (
                    session_id, rentang_waktu, topik, poin_json, sampai_segment_id, dibuat_pada
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sessionId, rentangWaktu, topik, poinJson, sampaiSegmentId, dibuatPada),
            )
            self._conn.commit()
            return {
                "id": int(kursor.lastrowid),
                "session_id": sessionId,
                "rentang_waktu": rentangWaktu,
                "topik": topik,
                "poin": poinList,
                "sampai_segment_id": sampaiSegmentId,
                "dibuat_pada": dibuatPada,
            }

    def ambilLiveSummaries(self, sessionId: str) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                "SELECT * FROM live_summaries WHERE session_id = ? ORDER BY id ASC",
                (sessionId,),
            ).fetchall()
            hasil: list[dict[str, Any]] = []
            for item in baris:
                data = dict(item)
                try:
                    data["poin"] = json.loads(data.pop("poin_json", "[]"))
                except json.JSONDecodeError:
                    data["poin"] = []
                hasil.append(data)
            return hasil

    def tambahImportantAlerts(
        self, sessionId: str, alerts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not alerts:
            return []
        dibuatPada = waktuSekarangIso()
        hasil: list[dict[str, Any]] = []
        with self._lock:
            for item in alerts:
                isi = str(item.get("isi", "")).strip()
                if not isi:
                    continue
                kategori = str(item.get("kategori", "penting")).strip() or "penting"
                waktuLabel = str(item.get("waktuLabel", "")).strip() or "00:00"
                namaPembicara = str(item.get("namaPembicara", "")).strip() or "Pembicara"
                kursor = self._conn.execute(
                    """
                    INSERT INTO important_alerts (
                        session_id, kategori, waktu_label, nama_pembicara, isi, dibuat_pada
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (sessionId, kategori, waktuLabel, namaPembicara, isi, dibuatPada),
                )
                hasil.append(
                    {
                        "id": int(kursor.lastrowid),
                        "session_id": sessionId,
                        "kategori": kategori,
                        "waktu_label": waktuLabel,
                        "nama_pembicara": namaPembicara,
                        "isi": isi,
                        "dibuat_pada": dibuatPada,
                    }
                )
            self._conn.commit()
        return hasil

    def ambilImportantAlerts(self, sessionId: str) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                "SELECT * FROM important_alerts WHERE session_id = ? ORDER BY id ASC",
                (sessionId,),
            ).fetchall()
            return [dict(item) for item in baris]

    def pulihkanSesiMenggantung(self) -> list[str]:
        # pulihkan sesi dan chunk yang terhenti saat aplikasi tertutup paksa
        with self._lock:
            self._conn.execute(
                "UPDATE chunks SET status = 'pending', retry_setelah = 0 WHERE status = 'transcribing'"
            )
            baris = self._conn.execute(
                "SELECT id FROM sessions WHERE status IN ('RECORDING', 'FINALIZING')"
            ).fetchall()
            sesiTertunda = [item["id"] for item in baris]
            if sesiTertunda:
                self._conn.execute(
                    "UPDATE sessions SET status = 'FINALIZING', selesai_pada = COALESCE(selesai_pada, ?) WHERE status = 'RECORDING'",
                    (waktuSekarangIso(),),
                )
            self._conn.commit()
            return sesiTertunda

    def ambilTranskripRentangTerakhir(
        self, sessionId: str, jendelaMs: int
    ) -> list[dict[str, Any]]:
        with self._lock:
            barisMaks = self._conn.execute(
                "SELECT MAX(selesai_ms) AS maks_ms FROM transcript_segments WHERE session_id = ?",
                (sessionId,),
            ).fetchone()
            maksMs = barisMaks["maks_ms"] if barisMaks else None
            if maksMs is None:
                return []
            batasMs = max(0, int(maksMs) - max(1000, int(jendelaMs)))
            baris = self._conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE session_id = ? AND selesai_ms >= ?
                ORDER BY mulai_ms ASC, id ASC
                """,
                (sessionId, batasMs),
            ).fetchall()
            return [dict(item) for item in baris]

    def tambahRiwayatTanya(
        self,
        sessionId: str,
        pertanyaan: str,
        jawaban: str,
        sumberModel: str,
        rujukanList: list[dict[str, str]],
    ) -> dict[str, Any]:
        dibuatPada = waktuSekarangIso()
        rujukanJson = json.dumps(rujukanList, ensure_ascii=False)
        with self._lock:
            kursor = self._conn.execute(
                """
                INSERT INTO qa_history (
                    session_id, pertanyaan, jawaban, sumber_model, rujukan_json, dibuat_pada
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sessionId, pertanyaan, jawaban, sumberModel, rujukanJson, dibuatPada),
            )
            self._conn.commit()
            return {
                "id": int(kursor.lastrowid),
                "session_id": sessionId,
                "pertanyaan": pertanyaan,
                "jawaban": jawaban,
                "sumber_model": sumberModel,
                "rujukan": rujukanList,
                "dibuat_pada": dibuatPada,
            }

    def ambilRiwayatTanya(self, sessionId: str) -> list[dict[str, Any]]:
        with self._lock:
            baris = self._conn.execute(
                "SELECT * FROM qa_history WHERE session_id = ? ORDER BY id ASC",
                (sessionId,),
            ).fetchall()
            hasil: list[dict[str, Any]] = []
            for item in baris:
                data = dict(item)
                try:
                    rujukan = json.loads(data.pop("rujukan_json", "[]") or "[]")
                    data["rujukan"] = rujukan if isinstance(rujukan, list) else []
                except json.JSONDecodeError:
                    data["rujukan"] = []
                hasil.append(data)
            return hasil

    def hapusRiwayatTanya(self, sessionId: str) -> int:
        with self._lock:
            kursor = self._conn.execute(
                "DELETE FROM qa_history WHERE session_id = ?",
                (sessionId,),
            )
            self._conn.commit()
            return int(kursor.rowcount)
