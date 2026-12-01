"""Offline unit tests for Hit & Run alert detection, SMTP notifications, and app wiring."""
import os
import tempfile
import unittest
from unittest import mock

from btmgr import app, notify, state, tracker


SAMPLE_PEERS_WITH_ALERT = """
<html><body>
<div class="hdr-hnr">
  <a href="/seeding_back.php">
    <i class="fa fa-exclamation-triangle hdr-hnr-icon"></i>
    <span class="hdr-hnr-text">You have <b>3</b> torrent(s) that need seeding! Seed them back now to avoid <b>Hit &amp; Run</b> penalties on your account.</span>
    <span class="hdr-hnr-cta">Seed Now <i class="fa fa-arrow-right"></i></span>
  </a>
</div>
<table>
  <tr>
    <td><a href="/t/1">Show S01E01 1080p WEB h264</a></td>
    <td data-label="Seeding"><span class="pr-done">72 hours</span><span class="pr-sub">Requirement met</span></td>
  </tr>
</table>
</body></html>
"""

SAMPLE_PEERS_NO_ALERT = """
<html><body>
<table>
  <tr>
    <td><a href="/t/1">Show S01E01 1080p WEB h264</a></td>
    <td data-label="Seeding"><span class="pr-done">72 hours</span><span class="pr-sub">Requirement met</span></td>
  </tr>
</table>
</body></html>
"""

SAMPLE_SEEDING_BACK = """
<html><body>
<table id="torrentTable" class="sb-table">
  <thead><tr><th>Torrent</th><th>Downloaded</th><th>Uploaded</th><th>Gap</th><th>Seed Time</th><th>Clear</th></tr></thead>
  <tbody>
    <tr id="tr101">
      <td><a class="sb-name" href="/t/101" title="Show.A.S01E01">Show A S01E01</a></td>
      <td class="sb-num">3.51 GB</td>
      <td class="sb-num">742 MB</td>
      <td class="sb-num sb-gap">2.78 GB</td>
      <td class="sb-time">46.5 hrs</td>
      <td class="sb-actions"></td>
    </tr>
    <tr id="tr102">
      <td><a class="sb-name" href="/t/102" title="Show.B.S02E03">Show B S02E03</a></td>
      <td class="sb-num">1.20 GB</td>
      <td class="sb-num">0 B</td>
      <td class="sb-num sb-gap">1.20 GB</td>
      <td class="sb-time">10.0 hrs</td>
      <td class="sb-actions"></td>
    </tr>
  </tbody>
</table>
</body></html>
"""


class TrackerAlertTests(unittest.TestCase):
    def test_parse_seed_back_alert_present(self):
        alert = tracker.parse_seed_back_alert(SAMPLE_PEERS_WITH_ALERT)
        self.assertIsNotNone(alert)
        self.assertEqual(alert["count"], 3)
        self.assertEqual(alert["href"], "/seeding_back.php")
        self.assertIn("Hit & Run", alert["message"])

    def test_parse_seed_back_alert_absent(self):
        self.assertIsNone(tracker.parse_seed_back_alert(SAMPLE_PEERS_NO_ALERT))

    def test_parse_seeding_back_table(self):
        items = tracker.parse_seeding_back(SAMPLE_SEEDING_BACK)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["name"], "Show A S01E01")
        self.assertEqual(items[0]["href"], "/t/101")
        self.assertEqual(items[0]["downloaded"], "3.51 GB")
        self.assertEqual(items[0]["uploaded"], "742 MB")
        self.assertEqual(items[0]["gap"], "2.78 GB")
        self.assertEqual(items[0]["seed_time"], "46.5 hrs")

    def test_get_tracker_status_fetches_seeding_back_on_alert(self):
        with mock.patch.object(tracker, "fetch_peers_html", return_value=SAMPLE_PEERS_WITH_ALERT), \
             mock.patch.object(tracker, "fetch_seeding_back_html", return_value=SAMPLE_SEEDING_BACK) as sb_mock:
            status = tracker.get_tracker_status("cookie")
        sb_mock.assert_called_once_with("cookie", url="/seeding_back.php", timeout=30)
        self.assertEqual(status["requirements"], {"Show S01E01 1080p WEB h264": True})
        self.assertEqual(status["alert"]["count"], 3)
        self.assertEqual(len(status["seeding_back"]), 2)
        self.assertIsNone(status["seeding_back_error"])

    def test_get_tracker_status_skips_seeding_back_without_alert(self):
        with mock.patch.object(tracker, "fetch_peers_html", return_value=SAMPLE_PEERS_NO_ALERT), \
             mock.patch.object(tracker, "fetch_seeding_back_html") as sb_mock:
            status = tracker.get_tracker_status("cookie")
        sb_mock.assert_not_called()
        self.assertIsNone(status["alert"])
        self.assertEqual(status["seeding_back"], [])


class NotifyTests(unittest.TestCase):
    def test_load_smtp_config_disabled_when_host_unset(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(notify.load_smtp_config_from_env())

    def test_load_smtp_config_validates_required_fields(self):
        with mock.patch.dict(os.environ, {"SMTP_HOST": "smtp.example.com"}, clear=True):
            with self.assertRaises(ValueError):
                notify.load_smtp_config_from_env()

        with mock.patch.dict(
            os.environ,
            {"SMTP_HOST": "smtp.example.com", "SMTP_FROM": "a@example.com", "SMTP_USER": "u"},
            clear=True,
        ):
            with self.assertRaises(ValueError):
                notify.load_smtp_config_from_env()

    def test_load_smtp_config_port_defaults(self):
        base = {"SMTP_HOST": "mail.local", "SMTP_FROM": "btmgr@local", "SMTP_TO": "a@local, b@local"}
        with mock.patch.dict(os.environ, base, clear=True):
            cfg = notify.load_smtp_config_from_env()
            self.assertEqual(cfg.port, 587)
            self.assertEqual(cfg.security, "starttls")
            self.assertEqual(cfg.mail_to, ("a@local", "b@local"))

        with mock.patch.dict(os.environ, {**base, "SMTP_PORT": "465"}, clear=True):
            self.assertEqual(notify.load_smtp_config_from_env().security, "ssl")

        with mock.patch.dict(os.environ, {**base, "SMTP_PORT": "25"}, clear=True):
            self.assertEqual(notify.load_smtp_config_from_env().security, "none")

    def test_send_email_starttls_and_login(self):
        cfg = notify.SmtpConfig(
            host="smtp.example.com",
            port=587,
            security="starttls",
            user="alerts@example.com",
            password="secret",
            mail_from="alerts@example.com",
            mail_to=("you@example.com",),
        )
        msg = notify.build_seed_back_email(
            {"count": 2, "message": "You have 2 torrent(s) that need seeding!", "href": "/seeding_back.php"},
            [{"name": "Show A", "seed_time": "10 hrs", "gap": "1 GB", "downloaded": "2 GB", "uploaded": "1 GB"}],
            mail_from=cfg.mail_from,
            mail_to=cfg.mail_to,
        )
        self.assertIn("2 torrent(s)", msg["Subject"])
        self.assertIn("Show A", msg.get_content())

        with mock.patch("smtplib.SMTP") as smtp_cls:
            server = smtp_cls.return_value.__enter__.return_value
            notify.send_email(cfg, msg)
        smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=30)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("alerts@example.com", "secret")
        server.send_message.assert_called_once_with(msg)

    def test_send_email_ssl(self):
        cfg = notify.SmtpConfig(
            host="smtp.example.com",
            port=465,
            security="ssl",
            user=None,
            password=None,
            mail_from="btmgr@example.com",
            mail_to=("you@example.com",),
        )
        msg = notify.build_seed_back_email(
            {"count": 1, "message": "alert", "href": "/seeding_back.php"},
            [],
            mail_from=cfg.mail_from,
            mail_to=cfg.mail_to,
        )
        with mock.patch("smtplib.SMTP_SSL") as ssl_cls:
            server = ssl_cls.return_value.__enter__.return_value
            notify.send_email(cfg, msg)
        ssl_cls.assert_called_once()
        server.login.assert_not_called()
        server.send_message.assert_called_once_with(msg)


class AppAlertIntegrationTests(unittest.TestCase):
    def _env(self, extra=None):
        env = {
            "DELUGE_URL": "https://deluge.example/json",
            "DELUGE_PASSWORD": "pw",
            "TORRENTING_COOKIE": "uid=1",
            "SMTP_HOST": "smtp.example.com",
            "SMTP_FROM": "btmgr@example.com",
            "SMTP_TO": "you@example.com",
        }
        if extra:
            env.update(extra)
        return env

    def test_run_sends_email_once_and_deduplicates_until_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "btmgr.db")
            tracker_data = {
                "requirements": {"Show S01E01 1080p WEB h264": True},
                "alert": {"count": 1, "message": "You have 1 torrent(s) that need seeding!", "href": "/seeding_back.php"},
                "seeding_back": [{"name": "Show A", "seed_time": "10 hrs", "gap": "1 GB"}],
                "seeding_back_error": None,
            }
            fake_client = mock.MagicMock()
            fake_client.get_torrents.return_value = []

            with mock.patch.dict(os.environ, self._env(), clear=True), \
                 mock.patch.object(app, "load_dotenv"), \
                 mock.patch.object(app, "DelugeClient", return_value=fake_client), \
                 mock.patch.object(app, "get_tracker_status", return_value=tracker_data), \
                 mock.patch.object(app, "send_email") as send_mock:
                # Dry run must not send email
                self.assertEqual(app.run(dry_run=True, state_path=db_path), 0)
                send_mock.assert_not_called()

                # First real run sends email
                self.assertEqual(app.run(dry_run=False, state_path=db_path), 0)
                self.assertEqual(send_mock.call_count, 1)

                # Immediate second run with same alert is deduplicated
                self.assertEqual(app.run(dry_run=False, state_path=db_path), 0)
                self.assertEqual(send_mock.call_count, 1)

            # Clear alert when tracker no longer shows banner
            no_alert = {"requirements": {}, "alert": None, "seeding_back": [], "seeding_back_error": None}
            with mock.patch.dict(os.environ, self._env(), clear=True), \
                 mock.patch.object(app, "load_dotenv"), \
                 mock.patch.object(app, "DelugeClient", return_value=fake_client), \
                 mock.patch.object(app, "get_tracker_status", return_value=no_alert), \
                 mock.patch.object(app, "send_email") as send_mock:
                self.assertEqual(app.run(dry_run=False, state_path=db_path), 0)
                send_mock.assert_not_called()

            # Re-appearing alert notifies again immediately
            with mock.patch.dict(os.environ, self._env(), clear=True), \
                 mock.patch.object(app, "load_dotenv"), \
                 mock.patch.object(app, "DelugeClient", return_value=fake_client), \
                 mock.patch.object(app, "get_tracker_status", return_value=tracker_data), \
                 mock.patch.object(app, "send_email") as send_mock:
                self.assertEqual(app.run(dry_run=False, state_path=db_path), 0)
                self.assertEqual(send_mock.call_count, 1)

    def test_run_returns_nonzero_if_smtp_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "btmgr.db")
            tracker_data = {
                "requirements": {},
                "alert": {"count": 1, "message": "You have 1 torrent(s) that need seeding!", "href": "/seeding_back.php"},
                "seeding_back": [],
                "seeding_back_error": None,
            }
            fake_client = mock.MagicMock()
            fake_client.get_torrents.return_value = []

            with mock.patch.dict(os.environ, self._env(), clear=True), \
                 mock.patch.object(app, "load_dotenv"), \
                 mock.patch.object(app, "DelugeClient", return_value=fake_client), \
                 mock.patch.object(app, "get_tracker_status", return_value=tracker_data), \
                 mock.patch.object(app, "send_email", side_effect=OSError("connection refused")):
                rc = app.run(dry_run=False, state_path=db_path)
            self.assertEqual(rc, 1)
            with state.StateStore(db_path) as store:
                self.assertIsNone(store.get_alert_state())


if __name__ == "__main__":
    unittest.main()
