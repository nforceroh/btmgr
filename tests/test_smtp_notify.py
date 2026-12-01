"""Test script: verify SMTP configuration by sending a test Hit & Run alert email."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
from btmgr.notify import build_seed_back_email, load_smtp_config_from_env, send_email

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

try:
    config = load_smtp_config_from_env()
except ValueError as exc:
    print(f"❌ Invalid SMTP config: {exc}", file=sys.stderr)
    sys.exit(1)

if config is None:
    print("❌ SMTP_HOST must be set in .env to run this test", file=sys.stderr)
    sys.exit(1)

print(
    f"📧 Sending test alert via {config.host}:{config.port} ({config.security}) "
    f"to {', '.join(config.mail_to)}..."
)

msg = build_seed_back_email(
    alert={
        "count": 1,
        "message": "TEST ALERT: You have 1 torrent(s) that need seeding!",
        "href": "/seeding_back.php",
    },
    seeding_back=[
        {
            "name": "Example.Release.1080p.WEB.H264-GROUP",
            "href": "/t/0",
            "downloaded": "1.50 GB",
            "uploaded": "100 MB",
            "gap": "1.40 GB",
            "seed_time": "12.0 hrs",
        }
    ],
    mail_from=config.mail_from,
    mail_to=config.mail_to,
)

try:
    send_email(config, msg)
    print("✅ Test email sent")
except Exception as exc:
    print(f"❌ SMTP error: {type(exc).__name__}: {exc}", file=sys.stderr)
    sys.exit(1)
