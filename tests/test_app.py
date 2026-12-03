import unittest

from btmgr.app import candidate_checks, is_candidate, _log_candidate_diagnostic


class CandidateChecksTests(unittest.TestCase):
    def setUp(self):
        self.torrent = {
            "name": "example",
            "label": "completed",
            "tracker_host": "jumbohostpro.eu",
            "time_added": 100,
        }
        self.minimum_age = 72 * 3600

    def test_candidate_at_minimum_age(self):
        now = self.torrent["time_added"] + self.minimum_age

        self.assertTrue(is_candidate(self.torrent, now, self.minimum_age))

    def test_candidate_just_under_minimum_age(self):
        now = self.torrent["time_added"] + self.minimum_age - 1

        self.assertFalse(is_candidate(self.torrent, now, self.minimum_age))

    def test_diagnostic_separates_age_and_tracker_result(self):
        now = self.torrent["time_added"] + self.minimum_age
        checks = candidate_checks(self.torrent, now, self.minimum_age)

        with self.assertLogs("btmgr.app", level="DEBUG") as logged:
            _log_candidate_diagnostic(
                self.torrent, checks, None, self.minimum_age, "keep: no matching tracker entry"
            )

        diagnostic = logged.output[0]
        self.assertIn("age=72.00h (minimum 72h; ok)", diagnostic)
        self.assertIn("tracker=not-listed", diagnostic)
        self.assertIn("decision=keep: no matching tracker entry", diagnostic)


if __name__ == "__main__":
    unittest.main()
