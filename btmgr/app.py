"""btmgr main run: the candidate -> pause -> cooldown -> delete state machine.

One run is idempotent. For every Deluge torrent:
  candidate   = label `completed` + tracker host in TRACKER_HOSTS
                + time_added at least MIN_AGE seconds ago
  pause       = candidate whose tracker peers-list row shows "Requirement met"
                -> pause in Deluge, relabel to `completed-cooldown`
  cooldown    = torrent labeled `completed-cooldown` and paused
  delete      = cooldown torrent whose label has held for at least
                COOLDOWN_SECONDS -> remove torrent and data

Label state (per ADR-0001): `completed` -> `completed-cooldown` -> deleted.
The time a torrent entered cooldown is not stored anywhere; deletion is gated
on the tracker still listing the torrent with Requirement met, which is
re-verified every run.

Dry run (--dry-run): performs every check and prints what it would do, but
performs no writes (no pause, no label change, no deletion).
"""
import argparse
import re
import json
import os
import sys
import time

from dotenv import load_dotenv

from .deluge import DelugeClient, DelugeError
from .tracker import get_requirement_status

TRACKER_HOSTS = {"jumbohostpro.eu", "connecting.center"}
MIN_AGE = 3 * 24 * 3600          # 3 days since time_added
COOLDOWN = 24 * 3600             # 24 hours cooldown pause before delete

KEYS = ["name", "label", "tracker_host", "time_added", "state"]

LABEL_COMPLETED = "completed"
LABEL_COOLDOWN = "completed-cooldown"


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


def is_candidate(torrent, now):
    return (
        torrent.get("label") == LABEL_COMPLETED
        and torrent.get("tracker_host") in TRACKER_HOSTS
        and (now - (torrent.get("time_added") or 0)) >= MIN_AGE
    )


def is_cooling(torrent, now):
    return torrent.get("label") == LABEL_COOLDOWN


def run(dry_run=False, verbose=False, state_path=None):
    from .state import StateStore
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    missing = [v for v in ("DELUGE_URL", "DELUGE_PASSWORD", "TORRENTING_COOKIE")
               if not os.getenv(v)]
    if missing:
        print(f"❌ missing env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    store = StateStore(state_path or os.getenv("BTMGR_STATE_DB", "/data/btmgr.db"))

    now = int(time.time())
    client = DelugeClient(os.getenv("DELUGE_URL"), os.getenv("DELUGE_PASSWORD"))
    client.connect()
    torrents = client.get_torrents(KEYS)

    status = get_requirement_status(os.getenv("TORRENTING_COOKIE"))
    # index tracker entries by normalized name so dotted Deluge names match
    status_by_norm = {normalize_name(n): met for n, met in status.items()}

    def tracker_met(name):
        return status_by_norm.get(normalize_name(name))

    print(f"deluge torrents: {len(torrents)} | tracker entries: {len(status)}")

    to_pause, to_delete, cooling, keep = [], [], [], []
    for t in torrents:
        name = t["name"]
        if is_cooling(t, now):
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
            elif now - started >= COOLDOWN:
                to_delete.append(t)
            else:
                remaining = (COOLDOWN - (now - started)) // 3600
                keep.append(f"{name[:55]} (cooldown, ~{remaining}h left)")
        elif is_candidate(t, now):
            if tracker_met(name):
                to_pause.append(t)
            else:
                keep.append(name)
        else:
            keep.append(name)

    print(f"candidates ready to pause: {len(to_pause)} | cooling (clock running): {len(cooling)} "
          f"| ready to delete: {len(to_delete)} | keep seeding: {len(keep)}")
    if verbose:
        for name in keep:
            print(f"  keep: {name[:70]}")

    mode = "DRY RUN" if dry_run else "APPLY"
    print(f"--- {mode} ---")

    for t in to_pause:
        print(f"⏸ pause+relabel {LABEL_COMPLETED}->{LABEL_COOLDOWN}: {t['name'][:60]}")
        if not dry_run:
            client.ensure_label(LABEL_COOLDOWN)
            client.pause_torrents([t["id"]])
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

    if not dry_run and (to_pause or to_delete):
        print("✅ changes applied")
    elif not dry_run:
        print("✅ nothing to do")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="btmgr: manage Torrenting.com seed retention")
    parser.add_argument("--dry-run", action="store_true",
                        help="report actions without pausing/labeling/deleting")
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
