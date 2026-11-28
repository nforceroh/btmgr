# Torrenting Seed Retention

btmgr manages the lifecycle of torrents on the Torrenting.com private tracker: it watches Deluge, honours the tracker's minimum seeding requirement, then pauses and deletes the torrent and its data.

## Language

**Seed requirement**:
The tracker's rule that a torrent must be seeded for a minimum of 3 days before its data may be removed.
_Avoid_: hit-and-run rule, min-seed time

**Requirement met**:
The tracker's own badge on the peers list marking a torrent whose seed requirement is satisfied. It is the authoritative pause trigger; no local clock may replace it.
_Avoid_: done seeding, finished

**Peers list**:
The tracker page (`/peers`) listing the torrents this account is seeding, with per-torrent seed time and requirement status.
_Avoid_: /peers (implementation detail)

**Tracker hosts**:
The announce domains that mark a torrent as belonging to Torrenting.com (jumbohostpro.eu, connecting.center). Membership in this set is part of candidate identification.
_Avoid_: tracker (ambiguous — could mean Torrenting.com itself)

**Candidate**:
A Deluge torrent carrying the `completed` label, added at least 3 days ago, whose tracker host is one of the tracker hosts. Only candidates may be paused or deleted.
_Avoid_: target, matched torrent

**Cooldown**:
The at-least-24-hour pause a candidate is held in Deluge after requirement met, before deletion.
_Avoid_: grace period, buffer

**Cooldown label**:
The Deluge label `completed-cooldown`, replacing `completed` on a candidate when it enters cooldown. It marks paused state and survives restarts; it does not record when the pause began.
_Avoid_: paused state (implementation detail)
