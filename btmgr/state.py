"""SQLite state store for cooldown timestamps.

Per ADR-0002 (supersedes the no-store part of ADR-0001): the Deluge label
records *that* a torrent is in cooldown, but not *when* it started. The
24-hour cooldown requires the start time, so it is recorded here.

Schema is deliberately tiny; the store is safe to lose (rebuilds from
Deluge labels, losing only exact cooldown start times).
"""
import os
import sqlite3
import time


class StateStore:
    def __init__(self, path):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS cooldown ("
            " torrent_id TEXT PRIMARY KEY,"
            " name TEXT NOT NULL,"
            " started_at INTEGER NOT NULL)"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS alert_state ("
            " kind TEXT PRIMARY KEY,"
            " signature TEXT NOT NULL,"
            " sent_at INTEGER NOT NULL)"
        )
        self.conn.commit()

    def start_cooldown(self, torrent_id, name, now=None):
        self.conn.execute(
            "INSERT OR REPLACE INTO cooldown (torrent_id, name, started_at) VALUES (?,?,?)",
            (torrent_id, name, int(now if now is not None else time.time())),
        )
        self.conn.commit()

    def get_cooldown_started_at(self, torrent_id):
        row = self.conn.execute(
            "SELECT started_at FROM cooldown WHERE torrent_id = ?",
            (torrent_id,),
        ).fetchone()
        return row[0] if row else None

    def end_cooldown(self, torrent_id):
        self.conn.execute(
            "DELETE FROM cooldown WHERE torrent_id = ?", (torrent_id,)
        )
        self.conn.commit()

    def get_alert_state(self, kind="seed_back"):
        row = self.conn.execute(
            "SELECT signature, sent_at FROM alert_state WHERE kind = ?",
            (kind,),
        ).fetchone()
        return (row[0], row[1]) if row else None

    def record_alert_sent(self, signature, now=None, kind="seed_back"):
        self.conn.execute(
            "INSERT OR REPLACE INTO alert_state (kind, signature, sent_at) VALUES (?,?,?)",
            (kind, signature, int(now if now is not None else time.time())),
        )
        self.conn.commit()

    def clear_alert_state(self, kind="seed_back"):
        self.conn.execute(
            "DELETE FROM alert_state WHERE kind = ?", (kind,)
        )
        self.conn.commit()

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
