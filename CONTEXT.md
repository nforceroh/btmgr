# Torrenting Seed Retention

btmgr manages the lifecycle of torrents on the Torrenting.com private tracker: it watches Deluge, honours the tracker's minimum seeding requirement, then relabels and eventually deletes the torrent and its data.

## Language

**Seed requirement**:
The tracker's rule that a torrent must be seeded for a minimum of 3 days before its data may be removed.
_Avoid_: hit-and-run rule, min-seed time

**Requirement met**:
The tracker's own badge on the peers list marking a torrent whose seed requirement is satisfied. It is the authoritative cooldown trigger; no local clock may replace it.
_Avoid_: done seeding, finished

**Peers list**:
The tracker page (`/peers`) listing the torrents this account is seeding, with per-torrent seed time and requirement status.
_Avoid_: /peers (implementation detail)

**Tracker hosts**:
The announce domains that mark a torrent as belonging to Torrenting.com (jumbohostpro.eu, connecting.center). Membership in this set is part of candidate identification.
_Avoid_: tracker (ambiguous — could mean Torrenting.com itself)

**Candidate**:
A Deluge torrent carrying the `completed` label, added at least 3 days ago, whose tracker host is one of the tracker hosts. Only candidates may be relabeled or deleted.
_Avoid_: target, matched torrent

**Cooldown**:
The at-least-24-hour cooldown a candidate is held after requirement met, before deletion. The torrent remains running during this period.
_Avoid_: grace period, buffer

**Cooldown label**:
The Deluge label `completed-cooldown`, replacing `completed` on a candidate when it enters cooldown. It marks cooldown state and survives restarts; it does not record when cooldown began.
_Avoid_: running state (implementation detail)

**Lifecycle**:
The per-run decision for every Deluge torrent — relabel a candidate whose requirement is met, delete a torrent whose cooldown has elapsed, restart a missing cooldown clock, or keep seeding — computed from Deluge state, the peers list, and recorded cooldown starts.
_Avoid_: state machine (implementation detail)

**Cooldown clock**:
The record of when each torrent entered cooldown, kept in the SQLite store on the PVC (per ADR-0002). The cooldown label marks *that* a torrent is cooling; the clock records *when* it began.
_Avoid_: cooldown state (ambiguous with the label)
