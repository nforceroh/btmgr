"""btmgr main run: thin adapter over the lifecycle module.

Fetches Deluge torrents and tracker status, snapshots recorded cooldown
starts, asks lifecycle.plan() for decisions, then prints and applies them.
Lifecycle decisions live in btmgr.lifecycle; peers list lookup lives in
btmgr.tracker.

Dry run (--dry-run): performs every check and prints what it would do, but
performs no writes (no label change, no deletion).
"""
import argparse
import logging
import os
import sys
import time

from dotenv import load_dotenv

from .alerts import (
    DRY_RUN,
    FAILED,
    NO_ALERT,
    SENT,
    SKIPPED_NO_SMTP,
    SKIPPED_UNCHANGED,
    AlertNotifier,
)
from .deluge import DelugeClient, DelugeError
from .lifecycle import (
    COOLDOWN,
    DELETE,
    DETAIL_CANDIDATE,
    DETAIL_MISSING_START,
    DETAIL_NOT_MET,
    DETAIL_REMAINING,
    DETAIL_SEED_BACK,
    KEEP,
    LABEL_COOLDOWN,
    MIN_AGE,
    RELABEL,
    RESTART_CLOCK,
    plan,
)
from .notify import load_smtp_config_from_env
from .state import SqliteStateStore
from .tracker import get_tracker_status

logger = logging.getLogger(__name__)

KEYS = ["name", "label", "tracker_host", "time_added", "state"]


def configured_duration(name, default_hours):
    value = os.getenv(name)
    if value is None:
        return default_hours * 3600
    try:
        hours = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number of hours") from exc
    if hours < 0:
        raise ValueError(f"{name} must not be negative")
    return hours * 3600


def _log_candidate_diagnostic(torrent, checks, tracker_result, min_age, decision):
    tracker_state = (
        "requirement-met" if tracker_result is True
        else "requirement-not-met" if tracker_result is False
        else "not-listed"
    )
    logger.debug(
        "candidate check: %s | label=%r (%s) | tracker_host=%r (%s) | "
        "time_added=%r | age=%.2fh (minimum %gh; %s) | tracker=%s | decision=%s",
        torrent["name"][:70],
        torrent.get("label"),
        "ok" if checks.label_ok else "mismatch",
        torrent.get("tracker_host"),
        "allowed" if checks.tracker_host_ok else "not-allowed",
        checks.added_at,
        checks.age_seconds / 3600,
        min_age / 3600,
        "ok" if checks.age_ok else "too-young",
        tracker_state,
        decision,
    )


def _report_alert(outcome, smtp_config):
    if outcome.status == NO_ALERT:
        return
    alert = outcome.alert
    print(f"⚠ TRACKER ALERT: {alert['message']}")
    for item in outcome.seeding_back or []:
        print(f"  - {item['name']} (seed time: {item.get('seed_time', '?')}, gap: {item.get('gap', '?')})")
    if outcome.seeding_back_error and not outcome.seeding_back:
        print(f"  (could not fetch Seed-Back Center details: {outcome.seeding_back_error})")
    if outcome.status == SKIPPED_NO_SMTP:
        print("ℹ SMTP_HOST not configured; skipping alert email")
    elif outcome.status == SKIPPED_UNCHANGED:
        print(f"📧 Hit & Run alert unchanged (notified ~{outcome.elapsed_hours}h ago); skipping duplicate email")
    elif outcome.status == DRY_RUN:
        print(f"📧 [dry-run] would send Hit & Run alert email to {', '.join(smtp_config.mail_to)}")
    elif outcome.status == SENT:
        print(f"📧 sent Hit & Run alert email to {', '.join(smtp_config.mail_to)}")
    elif outcome.status == FAILED:
        print(f"❌ failed to send Hit & Run alert email: {outcome.error}", file=sys.stderr)


def _report_plan(result, verbose, min_age):
    for entry in result.entries:
        t = entry.torrent
        name = t["name"]
        if entry.detail == DETAIL_SEED_BACK:
            print(f"⚠ cooling torrent is on Seed-Back Center; keeping: {name}")
            if verbose:
                logger.debug("cooldown check: %s | on Seed-Back Center | decision=keep", name[:70])
        elif entry.detail == DETAIL_NOT_MET:
            print(f"⚠ cooling but tracker shows NOT met (removed from peers list?): {name}")
            if verbose:
                logger.debug(
                    "cooldown check: %s | tracker=requirement-not-met | decision=keep",
                    name[:70],
                )
        elif entry.detail == DETAIL_MISSING_START:
            print(f"⚠ cooling without recorded start; restarting 24h clock: {name}")
            if verbose:
                logger.debug(
                    "cooldown check: %s | start time missing | decision=restart clock",
                    name[:70],
                )
        elif entry.detail == DETAIL_REMAINING:
            if verbose:
                logger.debug(
                    "cooldown check: %s | about %sh remaining | decision=keep",
                    name[:70],
                    entry.remaining_hours,
                )
        elif entry.action == DELETE:
            if verbose:
                logger.debug("cooldown check: %s | cooldown elapsed | decision=delete", name[:70])
        elif entry.detail == DETAIL_CANDIDATE and verbose:
            decision = "relabel" if entry.action == RELABEL else entry.reason
            _log_candidate_diagnostic(t, entry.checks, entry.tracker_result, min_age, decision)


def run(dry_run=False, verbose=False, state_path=None):
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    missing = [v for v in ("DELUGE_URL", "DELUGE_PASSWORD", "TORRENTING_COOKIE")
               if not os.getenv(v)]
    if missing:
        print(f"❌ missing env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    min_age = configured_duration("MINIMUM_SEED_TIME", MIN_AGE // 3600)
    cooldown = configured_duration("DELETE_COOLDOWN_TIME", COOLDOWN // 3600)
    resend_interval = configured_duration("ALERT_RESEND_HOURS", 24)
    smtp_config = load_smtp_config_from_env()
    store = SqliteStateStore(state_path or os.getenv("BTMGR_STATE_DB", "/data/btmgr.db"))
    try:
        now = int(time.time())
        client = DelugeClient(os.getenv("DELUGE_URL"), os.getenv("DELUGE_PASSWORD"))
        client.connect()
        torrents = client.get_torrents(KEYS)

        tracker_status = get_tracker_status(os.getenv("TORRENTING_COOKIE"))

        print(f"deluge torrents: {len(torrents)} | tracker entries: {len(tracker_status.requirements)}")
        notifier = AlertNotifier(store, smtp_config, resend_interval)
        outcome = notifier.handle(tracker_status, now, dry_run=dry_run)
        _report_alert(outcome, smtp_config)
        email_ok = outcome.ok

        result = plan(torrents, tracker_status, store, now,
                      min_age=min_age, cooldown=cooldown)
        to_label = result.by_action(RELABEL)
        to_delete = result.by_action(DELETE)
        cooling = result.by_action(RESTART_CLOCK)
        keep = result.by_action(KEEP)

        _report_plan(result, verbose, min_age)

        print(f"age-qualified candidates: {result.age_qualified} | candidates ready to label: {len(to_label)} "
              f"| cooling (clock running): {len(cooling)} "
              f"| ready to delete: {len(to_delete)} | keep seeding: {len(keep)}")
        mode = "DRY RUN" if dry_run else "APPLY"
        print(f"--- {mode} ---")

        for entry in to_label:
            t = entry.torrent
            print(f"🏷 relabel (keep running) completed->{LABEL_COOLDOWN}: {t['name'][:60]}")
            if not dry_run:
                client.ensure_label(LABEL_COOLDOWN)
                client.set_label(t["id"], LABEL_COOLDOWN)
                store.begin(t["id"], t["name"])

        for entry in cooling:
            t = entry.torrent
            if not dry_run:
                store.begin(t["id"], t["name"], now=now)

        for entry in to_delete:
            t = entry.torrent
            print(f"🗑 delete torrent+data: {t['name'][:60]}")
            if not dry_run:
                client.remove_torrents([t["id"]], remove_data=True)
                store.finish(t["id"])

        if not dry_run and (to_label or to_delete):
            print("✅ changes applied")
        elif not dry_run:
            print("✅ nothing to do")
        return 0 if email_ok else 1
    finally:
        store.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="btmgr: manage Torrenting.com seed retention")
    parser.add_argument("--dry-run", action="store_true",
                        help="report actions without labeling/deleting")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="enable per-torrent DEBUG logging")
    parser.add_argument("--state-db", default=None,
                        help="path to the SQLite state file (default $BTMGR_STATE_DB or /data/btmgr.db)")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )
    try:
        return run(dry_run=args.dry_run, verbose=args.verbose, state_path=args.state_db)
    except DelugeError as e:
        print(f"❌ deluge error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"❌ {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
