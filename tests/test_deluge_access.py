"""Test script: verify Deluge Web UI JSON-RPC access (HTTPS, self-signed cert OK)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from btmgr.deluge import DelugeClient, DelugeError

DELUGE_URL = os.getenv("DELUGE_URL")
DELUGE_PASSWORD = os.getenv("DELUGE_PASSWORD")

if not DELUGE_URL or not DELUGE_PASSWORD:
    print("❌ DELUGE_URL and DELUGE_PASSWORD must be set in .env", file=sys.stderr)
    sys.exit(1)

print(f"🔗 Connecting to Deluge at {DELUGE_URL} ...")

try:
    client = DelugeClient(DELUGE_URL, DELUGE_PASSWORD)
    client.connect()
    print("✅ Logged in and connected to daemon")

    torrents = client.get_torrents(["name", "label", "tracker_host", "time_added", "state", "progress"])
    print(f"✅ Found {len(torrents)} torrents:")

    for t in sorted(torrents, key=lambda t: t.get("time_added") or 0):
        print(f"  - {t['name'][:60]!r:64} label={t.get('label')!r:12} "
              f"host={t.get('tracker_host')!r:22} state={t.get('state')} added={t.get('time_added')}")

except DelugeError as e:
    print(f"❌ Deluge RPC error: {e}", file=sys.stderr)
    sys.exit(1)
except Exception as e:
    print(f"❌ Unexpected error: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(1)
