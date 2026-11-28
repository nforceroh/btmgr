"""Test script: verify Torrenting.com peers list access."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

TORRENTING_COOKIE = os.getenv("TORRENTING_COOKIE")

if not TORRENTING_COOKIE:
    print("❌ TORRENTING_COOKIE must be set in .env", file=sys.stderr)
    sys.exit(1)

print(f"🌐 Fetching Torrenting.com peers list (cookie present)...")

import urllib.request

req = urllib.request.Request(
    "https://torrenting.com/peers",
    headers={"Cookie": TORRENTING_COOKIE}
)

try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        # The page is HTML; just verify we got 200 and some content
        body = resp.read()
        print(f"✅ Got response: {len(body)} bytes")
        print(f"   Status: {resp.status}")
        # Quick check: does the body contain expected markers?
        text = body.decode("utf-8", errors="replace")
        markers = ["Requirement met", "Peers", "torrenting.com"]
        found = [m for m in markers if m.lower() in text.lower()]
        if found:
            print(f"   ✓ Markers found in page: {', '.join(found)}")
        else:
            print(f"   ⚠ No expected markers found (page structure may have changed)")

except urllib.error.HTTPError as e:
    print(f"❌ HTTP error: {e.code} {e.reason}", file=sys.stderr)
    body = e.read()
    try:
        print(f"   Body snippet: {body.decode('utf-8', errors='replace')[:200]}")
    except:
        pass
    sys.exit(1)
except Exception as e:
    print(f"❌ Fetch error: {e}", file=sys.stderr)
    sys.exit(1)