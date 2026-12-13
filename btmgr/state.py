"""Cooldown clock and alert state store.

Per ADR-0002 (supersedes the no-store part of ADR-0001): the Deluge label
records *that* a torrent is in cooldown, but not *when* it started. The
24-hour cooldown requires the start time, so it is recorded here.

Two protocols, two adapters each: CooldownClock (begin / finish /
snapshot) and AlertStateStore (get / record / clear). SQLite on the PVC
is the production adapter; in-memory serves tests. The store is safe to
lose (rebuilds from Deluge labels, losing only exact cooldown starts).
"""
import os
import sqlite3
import time
from typing import Protocol


class CooldownClock(Protocol):
    def begin(self, torrent_id, name, now=None):
        """Record that cooldown started for torrent_id at now (default: now)."""
        ...

    def finish(self, torrent_id):
        """Forget the recorded start (torrent deleted)."""
        ...

    def snapshot(self, torrent_ids):
        """Map torrent_id -> recorded start for the given ids (missing omitted)."""
        ...

    def close(self):
        ...


class AlertStateStore(Protocol):
    def get_alert_state(self, kind="seed_back"):
        """(signature, sent_at) for the last sent alert, or None."""
        ...

    def record_alert_sent(self, signature, now=None, kind="seed_back"):
        ...

    def clear_alert_state(self, kind="seed_back"):
        ...


class SqliteStateStore:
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

    def begin(self, torrent_id, name, now=None):
        self.conn.execute(
            "INSERT OR REPLACE INTO cooldown (torrent_id, name, started_at) VALUES (?,?,?)",
            (torrent_id, name, int(now if now is not None else time.time())),
        )
        self.conn.commit()

    def finish(self, torrent_id):
        self.conn.execute(
            "DELETE FROM cooldown WHERE torrent_id = ?", (torrent_id,)
        )
        self.conn.commit()

    def snapshot(self, torrent_ids):
        ids = list(torrent_ids)
        if not ids:
            return {}
        placeholders = ",".join("?" * len(ids))
        rows = self.conn.execute(
            f"SELECT torrent_id, started_at FROM cooldown WHERE torrent_id IN ({placeholders})",
            ids,
        ).fetchall()
        return {tid: started for tid, started in rows}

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


class InMemoryStateStore:
    def __init__(self):
        self._starts = {}
        self._alert_state = {}

    def begin(self, torrent_id, name, now=None):
        self._starts[torrent_id] = int(now if now is not None else time.time())

    def finish(self, torrent_id):
        self._starts.pop(torrent_id, None)

    def snapshot(self, torrent_ids):
        return {tid: self._starts[tid] for tid in torrent_ids if tid in self._starts}

    def get_alert_state(self, kind="seed_back"):
        return self._alert_state.get(kind)

    def record_alert_sent(self, signature, now=None, kind="seed_back"):
        self._alert_state[kind] = (signature, int(now if now is not None else time.time()))

    def clear_alert_state(self, kind="seed_back"):
        self._alert_state.pop(kind, None)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
