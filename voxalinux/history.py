"""Opt-in local SQLite transcript history (with optional encryption) & usage analytics."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import sqlite3
import stat
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import config_dir, data_dir, ensure_secure_dir

GROQ_LIMIT_HOUR_SECS = 7200.0
GROQ_LIMIT_DAY_SECS = 28800.0


@dataclass
class HistoryEntry:
    id: int
    ts: float
    raw: str
    out: str
    mode: str
    backend: str
    app_id: str
    words: int
    raw_words: int
    secs: float


def _load_or_create_key(key_path: Path) -> bytes:
    ensure_secure_dir(key_path.parent)
    if key_path.exists():
        return base64.urlsafe_b64decode(key_path.read_text(encoding="utf-8").strip())
    raw = os.urandom(32)
    key_path.write_text(base64.urlsafe_b64encode(raw).decode("ascii"), encoding="utf-8")
    try:
        os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return raw


def _xor_stream(data: bytes, key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    idx = 0
    while idx < len(data):
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        take = min(len(block), len(data) - idx)
        for i in range(take):
            out[idx + i] = data[idx + i] ^ block[i]
        idx += take
        counter += 1
    return bytes(out)


def encrypt_text(plaintext: str, key: bytes) -> str:
    """Authenticated stream cipher (SHA-256 CTR + HMAC-SHA256) with zero external deps."""
    nonce = os.urandom(16)
    ct = _xor_stream(plaintext.encode("utf-8"), key, nonce)
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return "enc:" + base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")


def decrypt_text(token: str, key: bytes) -> str:
    if not token.startswith("enc:"):
        return token
    blob = base64.urlsafe_b64decode(token[4:].encode("ascii"))
    nonce, tag, ct = blob[:16], blob[16:48], blob[48:]
    expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("History decryption HMAC verification failed")
    return _xor_stream(ct, key, nonce).decode("utf-8")


class HistoryStore:
    def __init__(
        self,
        db_path: Path | None = None,
        key_path: Path | None = None,
        encrypt: bool = False,
        max_items: int = 500,
    ) -> None:
        self.db_path = db_path or (data_dir() / "history.db")
        self.key_path = key_path or (config_dir() / "history.key")
        self.encrypt = encrypt
        self.max_items = max_items
        ensure_secure_dir(self.db_path.parent)
        self._key = _load_or_create_key(self.key_path) if encrypt else None
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    raw TEXT NOT NULL,
                    out TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    backend TEXT NOT NULL,
                    app_id TEXT NOT NULL,
                    words INTEGER NOT NULL,
                    raw_words INTEGER NOT NULL,
                    secs REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    secs REAL NOT NULL,
                    backend TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _enc(self, s: str) -> str:
        if self.encrypt and self._key:
            return encrypt_text(s, self._key)
        return s

    def _dec(self, s: str) -> str:
        if s.startswith("enc:"):
            if not self._key:
                self._key = _load_or_create_key(self.key_path)
            return decrypt_text(s, self._key)
        return s

    def add(
        self,
        raw: str,
        out: str,
        mode: str,
        backend: str,
        app_id: str,
        words: int,
        raw_words: int,
        secs: float,
        record_usage: bool = True,
        ts: float | None = None,
    ) -> int:
        now = ts if ts is not None else time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO history (ts, raw, out, mode, backend, app_id, words, raw_words, secs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, self._enc(raw), self._enc(out), mode, backend, app_id, words, raw_words, secs),
            )
            entry_id = int(cur.lastrowid)
            if record_usage:
                conn.execute(
                    "INSERT INTO usage (ts, secs, backend) VALUES (?, ?, ?)",
                    (now, secs, backend),
                )
            conn.execute(
                "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
                (self.max_items,),
            )
            conn.commit()
            return entry_id

    def get(self, entry_id: int) -> HistoryEntry | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (entry_id,)).fetchone()
        if not row:
            return None
        return self._row_to_entry(row)

    def list(self, query: str = "", limit: int = 100) -> list[HistoryEntry]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        entries = [self._row_to_entry(r) for r in rows]
        if query:
            q = query.lower()
            entries = [e for e in entries if q in e.out.lower() or q in e.raw.lower()]
        return entries

    def delete(self, entry_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
            conn.commit()
            return cur.rowcount > 0

    def _row_to_entry(self, row: sqlite3.Row) -> HistoryEntry:
        return HistoryEntry(
            id=int(row["id"]),
            ts=float(row["ts"]),
            raw=self._dec(row["raw"]),
            out=self._dec(row["out"]),
            mode=row["mode"],
            backend=row["backend"],
            app_id=row["app_id"],
            words=int(row["words"]),
            raw_words=int(row["raw_words"]),
            secs=float(row["secs"]),
        )

    def stats(self, now: float | None = None) -> dict[str, Any]:
        t = now if now is not None else time.time()
        hour_ago = t - 3600.0
        day_ago = t - 86400.0
        week_ago = t - 7 * 86400.0

        with self._connect() as conn:
            u_hour = conn.execute(
                "SELECT COALESCE(SUM(secs), 0), MIN(ts) FROM usage WHERE ts > ? AND backend = 'groq'",
                (hour_ago,),
            ).fetchone()
            u_day = conn.execute(
                "SELECT COALESCE(SUM(secs), 0), MIN(ts) FROM usage WHERE ts > ? AND backend = 'groq'",
                (day_ago,),
            ).fetchone()
            h_all = conn.execute("SELECT ts, words, raw_words, secs FROM history").fetchall()

        week_words = sum(int(r["words"]) for r in h_all if float(r["ts"]) >= week_ago)
        total_raw_words = sum(int(r["raw_words"]) for r in h_all)
        total_words = sum(int(r["words"]) for r in h_all)
        total_secs = sum(float(r["secs"]) for r in h_all)
        avg_wpm = round(total_raw_words / (total_secs / 60.0)) if total_secs > 3 else 0
        saved_mins = max(0.0, sum(int(r["words"]) / 40.0 - float(r["secs"]) / 60.0 for r in h_all))

        return {
            "groq_hour_secs": float(u_hour[0] or 0.0),
            "groq_hour_limit": GROQ_LIMIT_HOUR_SECS,
            "groq_hour_frees_in_secs": max(0.0, (float(u_hour[1]) + 3600.0 - t)) if u_hour[1] else 0.0,
            "groq_day_secs": float(u_day[0] or 0.0),
            "groq_day_limit": GROQ_LIMIT_DAY_SECS,
            "groq_day_frees_in_secs": max(0.0, (float(u_day[1]) + 86400.0 - t)) if u_day[1] else 0.0,
            "week_words": week_words,
            "total_words": total_words,
            "avg_wpm": avg_wpm,
            "saved_mins": round(saved_mins, 1),
            "count": len(h_all),
        }

    def to_dicts(self, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        return [asdict(e) for e in self.list(query=query, limit=limit)]
