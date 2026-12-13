import unittest

from btmgr.alerts import (
    DRY_RUN,
    FAILED,
    NO_ALERT,
    SENT,
    SKIPPED_NO_SMTP,
    SKIPPED_UNCHANGED,
    AlertNotifier,
)
from btmgr.notify import SmtpConfig
from btmgr.state import InMemoryStateStore
from btmgr.tracker import TrackerStatus

NOW = 1_000_000
RESEND = 24 * 3600


def smtp_config():
    return SmtpConfig(
        host="smtp.example.com",
        port=587,
        security="starttls",
        user=None,
        password=None,
        mail_from="btmgr@example.com",
        mail_to=("you@example.com",),
    )


def alert_status():
    return TrackerStatus(
        alert={"count": 1, "message": "1 torrent needs seeding", "href": "/seeding_back.php"},
        seeding_back=[{"name": "Example.Release", "seed_time": "1h", "gap": "2h"}],
    )


class FakeSender:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def __call__(self, config, message):
        if self.fail:
            raise RuntimeError("smtp down")
        self.sent.append(message)


class AlertNotifierTests(unittest.TestCase):
    def test_no_alert_clears_state(self):
        store = InMemoryStateStore()
        store.record_alert_sent("sig", now=NOW - 10)
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=FakeSender())
        outcome = notifier.handle(TrackerStatus(), NOW)
        self.assertEqual(NO_ALERT, outcome.status)
        self.assertTrue(outcome.ok)
        self.assertIsNone(store.get_alert_state())

    def test_due_alert_sends_and_records(self):
        store = InMemoryStateStore()
        sender = FakeSender()
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=sender)
        outcome = notifier.handle(alert_status(), NOW)
        self.assertEqual(SENT, outcome.status)
        self.assertTrue(outcome.ok)
        self.assertEqual(1, len(sender.sent))
        self.assertIsNotNone(store.get_alert_state())

    def test_unchanged_alert_within_resend_interval_skips(self):
        store = InMemoryStateStore()
        sender = FakeSender()
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=sender)
        notifier.handle(alert_status(), NOW)
        outcome = notifier.handle(alert_status(), NOW + 3600)
        self.assertEqual(SKIPPED_UNCHANGED, outcome.status)
        self.assertEqual(1, outcome.elapsed_hours)
        self.assertEqual(1, len(sender.sent))

    def test_unchanged_alert_after_resend_interval_resends(self):
        store = InMemoryStateStore()
        sender = FakeSender()
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=sender)
        notifier.handle(alert_status(), NOW)
        outcome = notifier.handle(alert_status(), NOW + RESEND)
        self.assertEqual(SENT, outcome.status)
        self.assertEqual(2, len(sender.sent))

    def test_dry_run_does_not_send_or_record(self):
        store = InMemoryStateStore()
        sender = FakeSender()
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=sender)
        outcome = notifier.handle(alert_status(), NOW, dry_run=True)
        self.assertEqual(DRY_RUN, outcome.status)
        self.assertEqual(0, len(sender.sent))
        self.assertIsNone(store.get_alert_state())

    def test_no_smtp_config_skips_email(self):
        store = InMemoryStateStore()
        notifier = AlertNotifier(store, None, RESEND, sender=FakeSender())
        outcome = notifier.handle(alert_status(), NOW)
        self.assertEqual(SKIPPED_NO_SMTP, outcome.status)
        self.assertTrue(outcome.ok)

    def test_send_failure_returns_failed_without_recording(self):
        store = InMemoryStateStore()
        notifier = AlertNotifier(store, smtp_config(), RESEND, sender=FakeSender(fail=True))
        outcome = notifier.handle(alert_status(), NOW)
        self.assertEqual(FAILED, outcome.status)
        self.assertFalse(outcome.ok)
        self.assertIsNone(store.get_alert_state())


if __name__ == "__main__":
    unittest.main()
