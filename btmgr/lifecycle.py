"""Candidate -> cooldown -> delete lifecycle decisions.

One run is idempotent. For every Deluge torrent:
  candidate   = label `completed` + tracker host in TRACKER_HOSTS
                + time_added at least MINIMUM_SEED_TIME hours ago
  cooldown    = candidate whose tracker peers-list row shows "Requirement met"
                -> relabel to `completed-cooldown` while leaving it running
  delete      = cooldown torrent whose recorded start is at least
                DELETE_COOLDOWN_TIME hours ago -> remove torrent and data

Label state (per ADR-0001): `completed` -> `completed-cooldown` -> deleted.
The cooldown start time is recorded by the cooldown clock (per ADR-0002);
this module snapshots it and returns intents.
"""
from dataclasses import dataclass, field

TRACKER_HOSTS = {"jumbohostpro.eu", "connecting.center"}
MIN_AGE = 3 * 24 * 3600          # 3 days since time_added
COOLDOWN = 24 * 3600             # 24 hours cooldown before delete

LABEL_COMPLETED = "completed"
LABEL_COOLDOWN = "completed-cooldown"

RELABEL = "relabel"
DELETE = "delete"
RESTART_CLOCK = "restart_clock"
KEEP = "keep"

# Detail codes for keep/restart entries, so callers render output by code,
# never by matching reason prose.
DETAIL_SEED_BACK = "seed_back"
DETAIL_NOT_MET = "not_met"
DETAIL_REMAINING = "remaining"
DETAIL_MISSING_START = "missing_start"
DETAIL_CANDIDATE = "candidate"


@dataclass
class CandidateChecks:
    label_ok: bool
    tracker_host_ok: bool
    added_at: int | None
    age_seconds: int
    age_ok: bool
    candidate: bool


@dataclass
class PlanEntry:
    torrent: dict
    action: str
    reason: str
    detail: str | None = None
    checks: CandidateChecks | None = None
    tracker_result: bool | None = None
    remaining_hours: int | None = None


@dataclass
class Plan:
    entries: list = field(default_factory=list)
    age_qualified: int = 0

    def by_action(self, action):
        return [e for e in self.entries if e.action == action]


def candidate_checks(torrent, now, min_age):
    added_at = torrent.get("time_added")
    age_seconds = now - (added_at or 0)
    label_ok = torrent.get("label") == LABEL_COMPLETED
    tracker_host_ok = torrent.get("tracker_host") in TRACKER_HOSTS
    age_ok = age_seconds >= min_age
    return CandidateChecks(
        label_ok=label_ok,
        tracker_host_ok=tracker_host_ok,
        added_at=added_at,
        age_seconds=age_seconds,
        age_ok=age_ok,
        candidate=label_ok and tracker_host_ok and age_ok,
    )


def plan(torrents, tracker_status, clock, now, min_age=MIN_AGE, cooldown=COOLDOWN):
    """Decide the lifecycle action for every torrent.

    tracker_status provides requirement_met(name) -> True/False/None and
    is_seeding_back(name) -> bool. clock provides snapshot(torrent_ids) ->
    {torrent_id: recorded start} for cooldown starts.
    """
    cooldown_starts = clock.snapshot(
        t["id"] for t in torrents if t.get("label") == LABEL_COOLDOWN
    )
    result = Plan()
    for t in torrents:
        name = t["name"]
        if t.get("label") == LABEL_COOLDOWN:
            if tracker_status.is_seeding_back(name):
                result.entries.append(PlanEntry(
                    t, KEEP, "cooling torrent is on Seed-Back Center",
                    detail=DETAIL_SEED_BACK))
                continue
            status_result = tracker_status.requirement_met(name)
            if status_result is False:
                result.entries.append(PlanEntry(
                    t, KEEP,
                    "cooling but tracker shows NOT met (removed from peers list?)",
                    detail=DETAIL_NOT_MET, tracker_result=status_result))
                continue
            started = cooldown_starts.get(t["id"])
            if started is None:
                result.entries.append(PlanEntry(
                    t, RESTART_CLOCK,
                    "cooling without recorded start; restarting 24h clock",
                    detail=DETAIL_MISSING_START, tracker_result=status_result))
            elif now - started >= cooldown:
                result.entries.append(PlanEntry(
                    t, DELETE, "cooldown elapsed", tracker_result=status_result))
            else:
                remaining = (cooldown - (now - started)) // 3600
                result.entries.append(PlanEntry(
                    t, KEEP, f"cooldown, ~{remaining}h left",
                    detail=DETAIL_REMAINING, tracker_result=status_result,
                    remaining_hours=remaining))
        else:
            checks = candidate_checks(t, now, min_age)
            status_result = tracker_status.requirement_met(name)
            if checks.candidate:
                result.age_qualified += 1
            if checks.candidate and status_result is True:
                result.entries.append(PlanEntry(
                    t, RELABEL, "requirement met", detail=DETAIL_CANDIDATE,
                    checks=checks, tracker_result=status_result))
            elif checks.candidate:
                reason = (
                    "keep: tracker requirement not met"
                    if status_result is False
                    else "keep: no matching tracker entry"
                )
                result.entries.append(PlanEntry(
                    t, KEEP, reason, detail=DETAIL_CANDIDATE,
                    checks=checks, tracker_result=status_result))
            else:
                failures = []
                if not checks.label_ok:
                    failures.append("label is not completed")
                if not checks.tracker_host_ok:
                    failures.append("tracker host is not allowed")
                if not checks.age_ok:
                    failures.append("below minimum age")
                result.entries.append(PlanEntry(
                    t, KEEP, "keep: " + ", ".join(failures),
                    detail=DETAIL_CANDIDATE,
                    checks=checks, tracker_result=status_result))
    return result
