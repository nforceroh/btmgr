"""Hit & Run / seed-back alert decisions and notification.

Owns the due/not-due decision: signature computation, resend interval,
and recording/clearing alert state. SMTP delivery sits behind an adapter
seam (send_email in production, a fake in tests). handle() returns an
AlertOutcome; the caller renders it.
"""
import json
from dataclasses import dataclass, replace

from .notify import build_seed_back_email, send_email

NO_ALERT = "no_alert"
SENT = "sent"
SKIPPED_UNCHANGED = "skipped_unchanged"
SKIPPED_NO_SMTP = "skipped_no_smtp"
DRY_RUN = "dry_run"
FAILED = "failed"


@dataclass
class AlertOutcome:
    status: str
    alert: dict | None = None
    seeding_back: list | None = None
    seeding_back_error: str | None = None
    elapsed_hours: int | None = None
    error: str | None = None
    ok: bool = True


def _alert_signature(alert, seeding_back):
    if seeding_back:
        return json.dumps(
            {"count": alert.get("count"), "names": sorted(i["name"] for i in seeding_back)},
            sort_keys=True,
        )
    return json.dumps(
        {"count": alert.get("count"), "message": alert.get("message")},
        sort_keys=True,
    )


class AlertNotifier:
    def __init__(self, store, smtp_config, resend_interval, sender=None):
        self.store = store
        self.smtp_config = smtp_config
        self.resend_interval = resend_interval
        self.sender = sender or send_email

    def handle(self, tracker_status, now, dry_run=False):
        """Decide and (unless dry-run) send any Hit & Run alert email.

        Returns an AlertOutcome describing what happened; ok is False only
        when SMTP delivery failed.
        """
        alert = tracker_status.alert
        if alert is None:
            if not dry_run:
                self.store.clear_alert_state()
            return AlertOutcome(status=NO_ALERT)

        seeding_back = tracker_status.seeding_back or []
        seeding_back_error = tracker_status.seeding_back_error
        base = AlertOutcome(
            status="", alert=alert, seeding_back=seeding_back,
            seeding_back_error=seeding_back_error)

        if self.smtp_config is None:
            return replace(base, status=SKIPPED_NO_SMTP)

        signature = _alert_signature(alert, seeding_back)
        prev = self.store.get_alert_state()
        if prev is not None and self.resend_interval > 0:
            prev_sig, prev_sent_at = prev
            if prev_sig == signature and (now - prev_sent_at) < self.resend_interval:
                return replace(base, status=SKIPPED_UNCHANGED,
                               elapsed_hours=(now - prev_sent_at) // 3600)

        if dry_run:
            return replace(base, status=DRY_RUN)

        msg = build_seed_back_email(
            alert,
            seeding_back,
            seeding_back_error=seeding_back_error,
            mail_from=self.smtp_config.mail_from,
            mail_to=self.smtp_config.mail_to,
        )
        try:
            self.sender(self.smtp_config, msg)
        except Exception as exc:
            return replace(base, status=FAILED,
                           error=f"{type(exc).__name__}: {exc}", ok=False)

        self.store.record_alert_sent(signature, now=now)
        return replace(base, status=SENT)
