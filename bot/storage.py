"""SQLite storage (put the file on the Railway volume so it survives redeploys)."""
from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timezone
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    mint TEXT PRIMARY KEY, symbol TEXT, name TEXT, source TEXT,
    first_seen_ts REAL, next_check_ts REAL DEFAULT 0, status TEXT DEFAULT 'active',
    reason TEXT, strikes INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tokens_due ON tokens(status, next_check_ts);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, mint TEXT, symbol TEXT, name TEXT, ts REAL,
    tier TEXT, labels TEXT, score REAL, price REAL, mcap REAL, liquidity REAL,
    is_realert INTEGER DEFAULT 0,
    peak_price REAL, min_price REAL, last_price REAL, min_liquidity REAL, last_liquidity REAL,
    last_update_ts REAL, done INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_alerts_mint ON alerts(mint, ts);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
CREATE TABLE IF NOT EXISTS checkpoints (
    alert_id INTEGER, minutes INTEGER, ts REAL, price REAL, return_pct REAL, liquidity REAL,
    PRIMARY KEY (alert_id, minutes)
);
CREATE TABLE IF NOT EXISTS daily_stats (day TEXT, key TEXT, count INTEGER DEFAULT 0, PRIMARY KEY (day, key));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def utc_day(ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc).strftime("%Y-%m-%d")


class Storage:
    def __init__(self, data_dir: str, filename: str = "alerts.db"):
        os.makedirs(data_dir, exist_ok=True)
        self.path = os.path.join(data_dir, filename)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---------------- tokens ----------------
    def upsert_token(self, mint: str, source: str, now: float) -> bool:
        cur = self.db.execute(
            "INSERT OR IGNORE INTO tokens (mint, source, first_seen_ts, next_check_ts) VALUES (?,?,?,0)",
            (mint, source, now))
        self.db.commit()
        return cur.rowcount > 0

    def due_tokens(self, now: float, limit: int) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM tokens WHERE status='active' AND next_check_ts<=? ORDER BY next_check_ts LIMIT ?",
            (now, limit)).fetchall()

    def update_token(self, mint: str, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE tokens SET {cols} WHERE mint=?", (*fields.values(), mint))

    def commit(self) -> None:
        self.db.commit()

    def active_token_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM tokens WHERE status='active'").fetchone()[0]

    def prune_tokens(self, now: float, max_age_hours: float, max_active: int) -> None:
        self.db.execute("UPDATE tokens SET status='expired' WHERE status='active' AND first_seen_ts<?",
                        (now - max_age_hours * 3600,))
        over = self.active_token_count() - max_active
        if over > 0:
            self.db.execute(
                "UPDATE tokens SET status='expired' WHERE mint IN "
                "(SELECT mint FROM tokens WHERE status='active' ORDER BY first_seen_ts LIMIT ?)", (over,))
        # forget long-expired rows (keeps the table small; alerts are never deleted here)
        self.db.execute("DELETE FROM tokens WHERE status='expired' AND first_seen_ts<?",
                        (now - (max_age_hours + 48) * 3600,))
        self.db.commit()

    # ---------------- alerts ----------------
    def add_alert(self, mint, symbol, name, ts, tier, labels, score, price, mcap, liquidity, is_realert) -> int:
        cur = self.db.execute(
            "INSERT INTO alerts (mint,symbol,name,ts,tier,labels,score,price,mcap,liquidity,is_realert,"
            "peak_price,min_price,last_price,min_liquidity,last_liquidity,last_update_ts) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mint, symbol, name, ts, tier, ",".join(labels), score, price, mcap, liquidity, int(is_realert),
             price, price, price, liquidity, liquidity, ts))
        self.db.commit()
        return cur.lastrowid

    def last_alert(self, mint: str) -> Optional[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alerts WHERE mint=? ORDER BY ts DESC LIMIT 1", (mint,)).fetchone()

    def first_alert(self, mint: str) -> Optional[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alerts WHERE mint=? ORDER BY ts ASC LIMIT 1", (mint,)).fetchone()

    def count_alerts_since(self, ts: float) -> int:
        return self.db.execute("SELECT COUNT(*) FROM alerts WHERE ts>=?", (ts,)).fetchone()[0]

    def open_alerts(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alerts WHERE done=0 ORDER BY ts").fetchall()

    def update_alert(self, alert_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE alerts SET {cols} WHERE id=?", (*fields.values(), alert_id))

    def add_checkpoint(self, alert_id: int, minutes: int, ts: float, price, return_pct, liquidity) -> None:
        self.db.execute("INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?,?,?)",
                        (alert_id, minutes, ts, price, return_pct, liquidity))

    def checkpoint_minutes(self, alert_id: int) -> set[int]:
        rows = self.db.execute("SELECT minutes FROM checkpoints WHERE alert_id=?", (alert_id,)).fetchall()
        return {r[0] for r in rows}

    # ---------------- stats / meta ----------------
    def incr_stat(self, key: str, n: int = 1, ts: Optional[float] = None) -> None:
        day = utc_day(ts)
        self.db.execute(
            "INSERT INTO daily_stats (day,key,count) VALUES (?,?,?) "
            "ON CONFLICT(day,key) DO UPDATE SET count=count+excluded.count", (day, key, n))

    def stats_for_day(self, day: str) -> dict[str, int]:
        rows = self.db.execute("SELECT key,count FROM daily_stats WHERE day=?", (day,)).fetchall()
        return {r["key"]: r["count"] for r in rows}

    def get_meta(self, key: str) -> Optional[str]:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta (key,value) VALUES (?,?)", (key, value))
        self.db.commit()
