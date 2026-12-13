import unittest

from btmgr.lifecycle import DELETE, KEEP, RELABEL, RESTART_CLOCK, plan
from btmgr.state import InMemoryStateStore
from btmgr.tracker import TrackerStatus

NOW = 1_000_000
MIN_AGE = 72 * 3600
COOLDOWN = 24 * 3600


def torrent(name="Example.Release", label="completed", host="jumbohostpro.eu",
            added=NOW - MIN_AGE, tid="t1"):
    return {
        "id": tid,
        "name": name,
        "label": label,
        "tracker_host": host,
        "time_added": added,
    }


def status(requirements=None, seeding_back=None):
    return TrackerStatus(
        requirements=requirements or {},
        seeding_back=seeding_back or [],
    )


def clock_with(starts=None):
    clock = InMemoryStateStore()
    for tid, started in (starts or {}).items():
        clock.begin(tid, "Example", now=started)
    return clock


class LifecyclePlanTests(unittest.TestCase):
    def test_candidate_at_minimum_age_with_requirement_met_relabels(self):
        result = plan([torrent()], status({"Example Release": True}), clock_with(), NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([RELABEL], [e.action for e in result.entries])
        self.assertEqual(1, result.age_qualified)

    def test_candidate_just_under_minimum_age_keeps(self):
        t = torrent(added=NOW - MIN_AGE + 1)
        result = plan([t], status({"Example Release": True}), clock_with(), NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([KEEP], [e.action for e in result.entries])
        self.assertEqual(0, result.age_qualified)
        self.assertIn("below minimum age", result.entries[0].reason)

    def test_candidate_without_tracker_entry_keeps(self):
        result = plan([torrent()], status(), clock_with(), NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([KEEP], [e.action for e in result.entries])
        self.assertEqual("keep: no matching tracker entry", result.entries[0].reason)
        self.assertEqual(1, result.age_qualified)

    def test_candidate_with_requirement_not_met_keeps(self):
        result = plan([torrent()], status({"Example Release": False}), clock_with(), NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([KEEP], [e.action for e in result.entries])
        self.assertEqual("keep: tracker requirement not met", result.entries[0].reason)

    def test_cooling_with_elapsed_clock_deletes(self):
        t = torrent(label="completed-cooldown")
        clock = clock_with({"t1": NOW - COOLDOWN})
        result = plan([t], status({"Example Release": True}), clock, NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([DELETE], [e.action for e in result.entries])

    def test_cooling_within_clock_keeps_with_remaining(self):
        t = torrent(label="completed-cooldown")
        clock = clock_with({"t1": NOW - 3600})
        result = plan([t], status({"Example Release": True}), clock, NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        entry = result.entries[0]
        self.assertEqual(KEEP, entry.action)
        self.assertEqual(23, entry.remaining_hours)

    def test_cooling_without_recorded_start_restarts_clock(self):
        t = torrent(label="completed-cooldown")
        result = plan([t], status({"Example Release": True}), clock_with(), NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([RESTART_CLOCK], [e.action for e in result.entries])

    def test_cooling_on_seed_back_center_keeps(self):
        t = torrent(label="completed-cooldown")
        sb = status({"Example Release": True},
                    seeding_back=[{"name": "Example Release"}])
        clock = clock_with({"t1": NOW - COOLDOWN})
        result = plan([t], sb, clock, NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([KEEP], [e.action for e in result.entries])

    def test_cooling_with_requirement_not_met_keeps(self):
        t = torrent(label="completed-cooldown")
        clock = clock_with({"t1": NOW - COOLDOWN})
        result = plan([t], status({"Example Release": False}), clock, NOW,
                      min_age=MIN_AGE, cooldown=COOLDOWN)
        self.assertEqual([KEEP], [e.action for e in result.entries])


if __name__ == "__main__":
    unittest.main()
