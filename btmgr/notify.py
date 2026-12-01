"""SMTP email notification support for Torrenting.com Hit & Run alerts."""
from dataclasses import dataclass
from email.message import EmailMessage
import os
import smtplib
import ssl
import urllib.parse

from .tracker import BASE_URL


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    security: str  # "starttls", "ssl", or "none"
    user: str | None
    password: str | None
    mail_from: str
    mail_to: tuple[str, ...]
    verify_tls: bool = True
    timeout: int = 30


def _parse_bool(value, name):
    norm = value.strip().lower()
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean (true/false), got {value!r}")


def _resolve_security(raw_tls, port):
    if raw_tls is None or not raw_tls.strip():
        if port == 465:
            return "ssl"
        if port == 25:
            return "none"
        return "starttls"
    norm = raw_tls.strip().lower()
    if norm in {"ssl", "smtps"}:
        return "ssl"
    if norm in {"starttls", "tls", "1", "true", "yes", "on"}:
        return "starttls"
    if norm in {"none", "plain", "0", "false", "no", "off"}:
        return "none"
    raise ValueError(
        f"SMTP_TLS must be one of starttls, ssl, none (or true/false), got {raw_tls!r}"
    )


def load_smtp_config_from_env():
    """Load SMTP settings from environment variables.

    Returns None when SMTP_HOST is unset/empty (notifications disabled).
    Raises ValueError if SMTP_HOST is set with invalid or incomplete settings.
    """
    host = (os.getenv("SMTP_HOST") or "").strip()
    if not host:
        return None

    raw_port = (os.getenv("SMTP_PORT") or "587").strip()
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"SMTP_PORT must be an integer, got {raw_port!r}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"SMTP_PORT must be between 1 and 65535, got {port}")

    security = _resolve_security(os.getenv("SMTP_TLS"), port)

    raw_verify = os.getenv("SMTP_VERIFY_TLS")
    verify_tls = _parse_bool(raw_verify, "SMTP_VERIFY_TLS") if raw_verify else True

    user = (os.getenv("SMTP_USER") or "").strip() or None
    password = os.getenv("SMTP_PASSWORD")
    if password is not None and password == "":
        password = None
    if user and password is None:
        raise ValueError("SMTP_PASSWORD must be set when SMTP_USER is configured")

    mail_from = (os.getenv("SMTP_FROM") or user or "").strip()
    if not mail_from:
        raise ValueError("SMTP_FROM must be set when SMTP_HOST is configured")

    raw_to = os.getenv("SMTP_TO") or ""
    mail_to = tuple(addr.strip() for addr in raw_to.split(",") if addr.strip())
    if not mail_to:
        raise ValueError("SMTP_TO must be set when SMTP_HOST is configured")

    return SmtpConfig(
        host=host,
        port=port,
        security=security,
        user=user,
        password=password,
        mail_from=mail_from,
        mail_to=mail_to,
        verify_tls=verify_tls,
    )


def build_seed_back_email(alert, seeding_back, seeding_back_error=None,
                          mail_from=None, mail_to=()):
    """Build an EmailMessage describing an active Hit & Run / seed-back alert."""
    count = alert.get("count")
    count_label = f"{count} torrent(s)" if count is not None else "torrents"
    subject = f"[btmgr] Torrenting.com Hit & Run alert: {count_label} need seeding"

    seed_back_url = urllib.parse.urljoin(BASE_URL, alert.get("href") or "/seeding_back.php")
    lines = [
        "Torrenting.com reported a Hit & Run / seed-back alert:",
        "",
        f"  {alert.get('message', '')}",
        f"  Seed-Back Center: {seed_back_url}",
        "",
    ]
    if seeding_back:
        lines.append(f"Affected torrents ({len(seeding_back)}):")
        for item in seeding_back:
            details = []
            if item.get("seed_time"):
                details.append(f"seed time: {item['seed_time']}")
            if item.get("gap"):
                details.append(f"gap: {item['gap']}")
            if item.get("downloaded") or item.get("uploaded"):
                details.append(
                    f"down: {item.get('downloaded', '?')}, up: {item.get('uploaded', '?')}"
                )
            suffix = f" ({'; '.join(details)})" if details else ""
            lines.append(f"  - {item['name']}{suffix}")
        lines.append("")
    elif seeding_back_error:
        lines.append(
            f"Note: could not fetch Seed-Back Center details ({seeding_back_error})."
        )
        lines.append("")

    lines.append("Sent by btmgr.")

    msg = EmailMessage()
    msg["Subject"] = subject
    if mail_from:
        msg["From"] = mail_from
    if mail_to:
        msg["To"] = ", ".join(mail_to)
    msg.set_content("\n".join(lines))
    return msg


def _ssl_context(verify_tls):
    ctx = ssl.create_default_context()
    if not verify_tls:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def send_email(config, message):
    """Send an EmailMessage using the provided SmtpConfig."""
    ctx = _ssl_context(config.verify_tls)
    if config.security == "ssl":
        with smtplib.SMTP_SSL(
            config.host, config.port, timeout=config.timeout, context=ctx
        ) as server:
            server.ehlo()
            if config.user:
                server.login(config.user, config.password)
            server.send_message(message)
        return

    with smtplib.SMTP(config.host, config.port, timeout=config.timeout) as server:
        server.ehlo()
        if config.security == "starttls":
            server.starttls(context=ctx)
            server.ehlo()
        if config.user:
            server.login(config.user, config.password)
        server.send_message(message)
