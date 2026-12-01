"""btmgr main run: the candidate -> cooldown -> delete state machine.

One run is idempotent. For every Deluge torrent:
  candidate   = label `completed` + tracker host in TRACKER_HOSTS
                + time_added at least MINIMUM_SEED_TIME hours ago
  cooldown    = candidate whose tracker peers-list row shows "Requirement met"
                -> relabel to `completed-cooldown` while leaving it running
  delete      = cooldown torrent whose label has held for at least
                DELETE_COOLDOWN_TIME hours -> remove torrent and data

Label state (per ADR-0001): `completed` -> `completed-cooldown` -> deleted.
The time a torrent entered cooldown is not stored anywhere; deletion is gated
on the tracker still listing the torrent with Requirement met, which is
re-verified every run.

Dry run (--dry-run): performs every check and prints what it would do, but
performs no writes (no label change, no deletion).
"""
import argparse
import re
import json
import os
import sys
import time

from dotenv import load_dotenv

from .deluge import DelugeClient, DelugeError
from .notify import build_seed_back_email, load_smtp_config_from_env, send_email
from .tracker import get_tracker_status

TRACKER_HOSTS = {"jumbohostpro.eu", "connecting.center"}
MIN_AGE = 3 * 24 * 3600          # 3 days since time_added
COOLDOWN = 24 * 3600             # 24 hours cooldown before delete

KEYS = ["name", "label", "tracker_host", "time_added", "state"]

LABEL_COMPLETED = "completed"
LABEL_COOLDOWN = "completed-cooldown"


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


def normalize_name(name):
    """Deluge stores scene names with dots ('Marshals.S02E07...WEB.h264-ETHEL');
    the tracker's peers list shows them with spaces ('Marshals S02E07...WEB h264-ETHEL').
    and without the release-group suffix. Normalize by lowercasing, replacing
    . and _ with spaces, and truncating at the last '-' group marker so both
    sides compare equal."""
    n = name.lower().replace("_", " ").replace(".", " ")
    n = re.sub(r"\s+", " ", n).strip()
    # drop file extension if present
    n = re.sub(r" (mkv|mp4|avi|rar|iso|torrent)$", "", n)
    # drop trailing release group: everything from the last ' -group' chunk
    if " -" in n:
        n = n.rsplit(" -", 1)[0].strip()
    return n


def is_candidate(torrent, now, min_age=MIN_AGE):
    return (
        torrent.get("label") == LABEL_COMPLETED
        and torrent.get("tracker_host") in TRACKER_HOSTS
        and (now - (torrent.get("time_added") or 0)) >= min_age
    )


def is_cooling(torrent, now):
    return torrent.get("label") == LABEL_COOLDOWN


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


def _handle_seed_back_alert(tracker_status, store, smtp_config, now, resend_interval, dry_run):
    """Log any Hit & Run / seed-back alert and send an SMTP email if due.

    Returns True on success (or nothing to send), False if SMTP delivery failed.
    """
    alert = tracker_status.get("alert")
    if alert is None:
        if not dry_run:
            store.clear_alert_state()
        return True

    seeding_back = tracker_status.get("seeding_back") or []
    seeding_back_error = tracker_status.get("seeding_back_error")
    print(f"⚠ TRACKER ALERT: {alert['message']}")
    for item in seeding_back:
        print(f"  - {item['name']} (seed time: {item.get('seed_time', '?')}, gap: {item.get('gap', '?')})")
    if seeding_back_error and not seeding_back:
        print(f"  (could not fetch Seed-Back Center details: {seeding_back_error})")

    if smtp_config is None:
        print("ℹ SMTP_HOST not configured; skipping alert email")
        return True

    signature = _alert_signature(alert, seeding_back)
    prev = store.get_alert_state()
    if prev is not None and resend_interval > 0:
        prev_sig, prev_sent_at = prev
        if prev_sig == signature and (now - prev_sent_at) < resend_interval:
            elapsed_h = (now - prev_sent_at) // 3600
            print(f"📧 Hit & Run alert unchanged (notified ~{elapsed_h}h ago); skipping duplicate email")
            return True

    if dry_run:
        print(f"📧 [dry-run] would send Hit & Run alert email to {', '.join(smtp_config.mail_to)}")
        return True

    msg = build_seed_back_email(
        alert,
        seeding_back,
        seeding_back_error=seeding_back_error,
        mail_from=smtp_config.mail_from,
        mail_to=smtp_config.mail_to,
    )
    try:
        send_email(smtp_config, msg)
    except Exception as exc:
        print(f"❌ failed to send Hit & Run alert email: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False

    store.record_alert_sent(signature, now=now)
    print(f"📧 sent Hit & Run alert email to {', '.join(smtp_config.mail_to)}")
    return True


def run(dry_run=False, verbose=False, state_path=None):
    from .state import StateStore
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    missing = [v for v in ("DELUGE_URL", "DELUGE_PASSWORD", "TORRENTING_COOKIE")
               if not os.getenv(v)]
    if missing:
        print(f"❌ missing env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    min_age = configured_duration("MINIMUM_SEED_TIME", 72)
    cooldown = configured_duration("DELETE_COOLDOWN_TIME", 24)
    resend_interval = configured_duration("ALERT_RESEND_HOURS", 24)
    smtp_config = load_smtp_config_from_env()
    store = StateStore(state_path or os.getenv("BTMGR_STATE_DB", "/data/btmgr.db"))
    try:
        now = int(time.time())
        client = DelugeClient(os.getenv("DELUGE_URL"), os.getenv("DELUGE_PASSWORD"))
        client.connect()
        torrents = client.get_torrents(KEYS)

        tracker_status = get_tracker_status(os.getenv("TORRENTING_COOKIE"))
        status = tracker_status["requirements"]
        seeding_back_norms = {
            normalize_name(item["name"])
            for item in (tracker_status.get("seeding_back") or [])
        }
        # index tracker entries by normalized name so dotted Deluge names match
        status_by_norm = {normalize_name(n): met for n, met in status.items()}

        def tracker_met(name):
            return status_by_norm.get(normalize_name(name))

        print(f"deluge torrents: {len(torrents)} | tracker entries: {len(status)}")
        email_ok = _handle_seed_back_alert(
            tracker_status, store, smtp_config, now, resend_interval, dry_run
        )

        to_label, to_delete, cooling, keep = [], [], [], []
        for t in torrents:
            name = t["name"]
            if is_cooling(t, now):
                if normalize_name(name) in seeding_back_norms:
                    print(f"⚠ cooling torrent is on Seed-Back Center; keeping: {name}")
                    keep.append(name)
                    continue
                if tracker_met(name) is False:
                    print(f"⚠ cooling but tracker shows NOT met (removed from peers list?): {name}")
                    keep.append(name)
                    continue
                started = store.get_cooldown_started_at(t["id"])
                if started is None:
                    # cooldown label exists but no recorded start (store was lost);
                    # restart the clock rather than delete early
                    print(f"⚠ cooling without recorded start; restarting 24h clock: {name}")
                    cooling.append((t, now))
                elif now - started >= cooldown:
                    to_delete.append(t)
                else:
                    remaining = (cooldown - (now - started)) // 3600
                    keep.append(f"{name[:55]} (cooldown, ~{remaining}h left)")
            elif is_candidate(t, now, min_age):
                if tracker_met(name):
                    to_label.append(t)
                else:
                    keep.append(name)
            else:
                keep.append(name)

        print(f"candidates ready to label: {len(to_label)} | cooling (clock running): {len(cooling)} "
              f"| ready to delete: {len(to_delete)} | keep seeding: {len(keep)}")
        if verbose:
            for name in keep:
                print(f"  keep: {name[:70]}")

        mode = "DRY RUN" if dry_run else "APPLY"
        print(f"--- {mode} ---")

        for t in to_label:
            print(f"🏷 relabel (keep running) {LABEL_COMPLETED}->{LABEL_COOLDOWN}: {t['name'][:60]}")
            if not dry_run:
                client.ensure_label(LABEL_COOLDOWN)
                client.set_label(t["id"], LABEL_COOLDOWN)
                store.start_cooldown(t["id"], t["name"])

        for t, started in cooling:
            if not dry_run:
                store.start_cooldown(t["id"], t["name"], now=started)

        for t in to_delete:
            print(f"🗑 delete torrent+data: {t['name'][:60]}")
            if not dry_run:
                client.remove_torrents([t["id"]], remove_data=True)
                store.end_cooldown(t["id"])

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
                        help="also list torrents kept seeding")
    parser.add_argument("--state-db", default=None,
                        help="path to the SQLite state file (default $BTMGR_STATE_DB or /data/btmgr.db)")
    args = parser.parse_args(argv)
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
