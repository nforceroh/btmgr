import unittest
from unittest.mock import patch

from btmgr.tracker import fetch_html, get_tracker_status


class FakeResponse:
    status = 200
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def __init__(self, body, url):
        self.body = body
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.body

    def geturl(self):
        return self.url


class TrackerLoggingTests(unittest.TestCase):
    def test_fetch_logs_safe_response_metadata_only(self):
        response = FakeResponse(
            b"<html>private response body</html>",
            "https://torrenting.com/peers?session=private-query",
        )

        with patch("btmgr.tracker.urllib.request.urlopen", return_value=response):
            with self.assertLogs("btmgr.tracker", level="DEBUG") as logged:
                body = fetch_html(
                    "https://torrenting.com/peers?request=private-query",
                    "private-cookie",
                )

        self.assertIn("private response body", body)
        message = logged.output[0]
        self.assertIn("status=200", message)
        self.assertIn("url=https://torrenting.com/peers", message)
        self.assertNotIn("private-query", message)
        self.assertNotIn("private-cookie", message)
        self.assertNotIn("private response body", message)

    def test_tracker_parse_logs_rows_and_page_markers(self):
        peers_html = (
            '<table><tr><td><a href="/torrent/1">Example.Release</a></td>'
            '<td data-label="Seeding"><span>Requirement met</span></td></tr></table>'
        )

        with patch("btmgr.tracker.fetch_peers_html", return_value=peers_html):
            with self.assertLogs("btmgr.tracker", level="DEBUG") as logged:
                status = get_tracker_status("unused-cookie")

        self.assertTrue(status.requirements["Example.Release"])
        self.assertTrue(status.requirement_met("Example.Release"))
        self.assertIsNone(status.requirement_met("Missing.Release"))
        self.assertIn(
            "table_rows=1 seeding_cells=1 parsed_entries=1 "
            "password_input=False challenge_marker=False",
            logged.output[0],
        )


if __name__ == "__main__":
    unittest.main()
