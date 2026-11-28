# ADR-0001: Cooldown state is encoded in the Deluge label, not a separate store

Date: 2026-11-28

## Status

Accepted — amended by [ADR-0002](0002-sqlite-cooldown-clock-on-pvc.md): the label remains the state *marker*, but a SQLite-on-PVC store records the cooldown *start time* needed to enforce the 24h clock.

## Context

btmgr runs as a Kubernetes CronJob. Between runs the pod is ephemeral, so the cooldown period (a candidate paused for ≥24h after requirement met before deletion) needs state that survives pod termination. The app must be able to distinguish a torrent in cooldown from one merely paused by a human.

## Decision

Cooldown state lives in Deluge itself: when a candidate enters cooldown, its label is changed from `completed` to `completed-cooldown`. The app infers state from labels each run. No SQLite, PVC, or ConfigMap state store.

## Consequences

- The Deluge UI visibly shows which torrents are in cooldown.
- No extra infrastructure (PVC/DB) for a CronJob.
- The label records *that* a torrent is cooling down, not *when* the pause began. Cooldown expiry is therefore re-derived each run from Deluge data (e.g. `time_added` + observed pause semantics); if a precise pause timestamp is ever required, a store will need to be revisited.
- Deleting the torrent at the end of cooldown deletes the label with it — the state machine is self-cleaning.