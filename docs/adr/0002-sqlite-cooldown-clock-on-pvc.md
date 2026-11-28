# ADR-0002: SQLite cooldown clock on a PVC; run stays a CronJob

Date: 2026-11-28

## Status

Accepted (amends ADR-0001)

## Context

ADR-0001 encoded cooldown state purely in the Deluge label (`completed` → `completed-cooldown`), noting the label records *that* a torrent is cooling but not *when* the pause began. Enforcing the 24-hour cooldown requires the start time. Without it, the run after the pause deletes the torrent after only ~1 hour of cooling instead of 24.

Two questions: where to record `cooldown_started_at`, and whether the workload should stay a periodic CronJob or become an always-on pod now that it has durable state.

## Decision

1. Record `cooldown_started_at` in a small SQLite database (table `cooldown`: torrent_id, name, started_at), stored on a 16Mi PVC mounted at `/data`. Configurable via `BTMGR_STATE_DB` / `--state-db`.
2. Keep the CronJob with `concurrencyPolicy: Forbid` (guarantees a single SQLite writer). No daemon.

## Consequences

- The 24h cooldown is actually enforced; deletion waits for `started_at + 24h`.
- If the DB is lost, safety degrades gracefully: a cooling torrent without a recorded start restarts its 24h clock rather than deleting early.
- Deleting a torrent removes its cooldown row (self-cleaning state).
- CronJob remains the right model: every decision has hour-scale granularity, the machine is idempotent and self-healing, and missed runs cost nothing. If sub-hourly reaction is ever needed, tightening the schedule requires no re-architecture.
- ADR-0001's "no separate store" consequence is superseded; the label encoding (`completed-cooldown`) remains in force as the *state marker*, now paired with the DB as the *clock*.