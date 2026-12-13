"""Torrenting.com peers list fetcher and parser.

Fetches https://torrenting.com/peers with the account cookie and extracts,
for each torrent the account is seeding, its display name and whether the
"Requirement met" badge is shown. The Requirement met badge is the
authoritative cooldown trigger (see CONTEXT.md).

Also detects the site-wide Hit & Run / seed-back alert banner (`div.hdr-hnr`)
when present in the peers-list HTML and, if triggered, fetches
https://torrenting.com/seeding_back.php for the list of affected torrents.
"""
import gzip
import html
import logging
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from urllib.error import HTTPError

logger = logging.getLogger(__name__)

UA = "Mozilla/5.0 (X11; Linux x86_64) btmgr/0.1"

BASE_URL = "https://torrenting.com"
PEERS_URL = f"{BASE_URL}/peers"
SEEDING_BACK_URL = f"{BASE_URL}/seeding_back.php"


def _strip_tags(fragment):
    text = re.sub(r"<[^>]+>", " ", fragment)
    return html.unescape(re.sub(r"\s+", " ", text)).strip()


def _safe_url(url):
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.hostname or ''}{parts.path}"


def fetch_html(url, cookie, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"Cookie": cookie, "User-Agent": UA,
                 "Accept-Encoding": "gzip"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            content_encoding = resp.headers.get("Content-Encoding")
            if content_encoding == "gzip":
                body = gzip.decompress(body)
            logger.debug(
                "tracker HTTP response: status=%s url=%s content_type=%s "
                "content_encoding=%s bytes=%d",
                resp.status,
                _safe_url(resp.geturl()),
                resp.headers.get("Content-Type", "unknown"),
                content_encoding or "identity",
                len(body),
            )
            return body.decode("utf-8", errors="replace")
    except HTTPError as exc:
        logger.warning(
            "tracker HTTP error: status=%d url=%s",
            exc.code,
            _safe_url(exc.url),
        )
        raise


def fetch_peers_html(cookie, timeout=30):
    return fetch_html(PEERS_URL, cookie, timeout=timeout)


def fetch_seeding_back_html(cookie, url=SEEDING_BACK_URL, timeout=30):
    target = urllib.parse.urljoin(BASE_URL, url)
    return fetch_html(target, cookie, timeout=timeout)


def parse_peers(html_text):
    """Return a dict {row_name: {"requirement_met": bool, "seeding": str}}.

    Rows look like:
      <tr>... <a href="/t/...">NAME</a> ... <td data-label="Seeding">
        <span class="pr-done">10 hours</span><span class="pr-sub">Requirement met</span>
      </td>...
    Rows without the badge show "<N> to go" instead.
    """
    peers = {}
    for row in re.findall(r"<tr.*?</tr>", html_text, re.S):
        name_m = re.search(r"<a[^>]*>([^<>]{3,200})</a>", row)
        if not name_m:
            continue
        name = html.unescape(name_m.group(1)).strip()
        seed_m = re.search(r'data-label="Seeding">(.*?)</td>', row, re.S)
        if not seed_m:
            continue
        cell_text = re.sub(r"<[^>]+>", "|", seed_m.group(1))
        cell_text = html.unescape(re.sub(r"\|+", "|", cell_text)).strip("|")
        peers[name] = {
            "requirement_met": "requirement met" in cell_text.lower(),
            "seeding": cell_text,
        }
    return peers


def parse_seed_back_alert(html_text):
    """Detect the Hit & Run / seed-back alert banner (`div.hdr-hnr`).

    Returns None when no alert banner is present, or a dict:
      {"count": int | None, "message": str, "href": str}
    """
    banner_m = re.search(
        r'<div[^>]*class=["\'][^"\']*\bhdr-hnr\b[^"\']*["\'][^>]*>(.*?)</div>',
        html_text,
        re.S | re.I,
    )
    if not banner_m:
        return None
    banner = banner_m.group(1)
    href_m = re.search(r'href=["\']([^"\']+)["\']', banner, re.I)
    text_m = re.search(
        r'<span[^>]*class=["\'][^"\']*\bhdr-hnr-text\b[^"\']*["\'][^>]*>(.*?)</span>',
        banner,
        re.S | re.I,
    )
    message = _strip_tags(text_m.group(1) if text_m else banner)
    count_m = re.search(r"\b(\d+)\s+torrent", message, re.I)
    return {
        "count": int(count_m.group(1)) if count_m else None,
        "message": message,
        "href": html.unescape(href_m.group(1)) if href_m else "/seeding_back.php",
    }


def parse_seeding_back(html_text):
    """Parse torrents from the Seed-Back Center table (`#torrentTable`).

    Returns a list of dicts with name, href, downloaded, uploaded, gap, seed_time.
    """
    table_m = re.search(
        r'<table[^>]*(?:id=["\']torrentTable["\']|class=["\'][^"\']*\bsb-table\b[^"\']*["\'])[^>]*>(.*?)</table>',
        html_text,
        re.S | re.I,
    )
    if not table_m:
        return []
    body_m = re.search(r"<tbody[^>]*>(.*?)</tbody>", table_m.group(1), re.S | re.I)
    section = body_m.group(1) if body_m else table_m.group(1)
    items = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", section, re.S | re.I):
        name_m = re.search(
            r'<a[^>]*class=["\'][^"\']*\bsb-name\b[^"\']*["\'][^>]*>(.*?)</a>',
            row,
            re.S | re.I,
        )
        if not name_m:
            continue
        href_m = re.search(r'href=["\']([^"\']+)["\']', name_m.group(0), re.I)
        cells = [_strip_tags(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        items.append({
            "name": _strip_tags(name_m.group(1)),
            "href": html.unescape(href_m.group(1)) if href_m else None,
            "downloaded": cells[1] if len(cells) > 1 else "",
            "uploaded": cells[2] if len(cells) > 2 else "",
            "gap": cells[3] if len(cells) > 3 else "",
            "seed_time": cells[4] if len(cells) > 4 else "",
        })
    return items


def _normalize_name(name):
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


@dataclass
class TrackerStatus:
    requirements: dict = field(default_factory=dict)
    alert: dict | None = None
    seeding_back: list = field(default_factory=list)
    seeding_back_error: str | None = None

    def __post_init__(self):
        self._by_norm = {
            _normalize_name(n): met for n, met in self.requirements.items()
        }
        self._seeding_back_norms = {
            _normalize_name(item["name"]) for item in self.seeding_back
        }

    def requirement_met(self, name):
        """True/False when the peers list lists the torrent, else None."""
        return self._by_norm.get(_normalize_name(name))

    def is_seeding_back(self, name):
        return _normalize_name(name) in self._seeding_back_norms


def get_tracker_status(cookie, timeout=30):
    """Fetch peers list and any active Hit & Run / seed-back alert details."""
    peers_html = fetch_peers_html(cookie, timeout=timeout)
    parsed_peers = parse_peers(peers_html)
    logger.debug(
        "tracker peers parse: table_rows=%d seeding_cells=%d parsed_entries=%d "
        "password_input=%s challenge_marker=%s",
        len(re.findall(r"<tr\b", peers_html, re.I)),
        len(re.findall(r'data-label\s*=\s*["\']seeding["\']', peers_html, re.I)),
        len(parsed_peers),
        bool(re.search(r"<input\b[^>]*\btype\s*=\s*[\"']password[\"']", peers_html, re.I)),
        bool(re.search(r"captcha|challenge-platform|cf-chl-", peers_html, re.I)),
    )
    requirements = {
        name: info["requirement_met"]
        for name, info in parsed_peers.items()
    }
    alert = parse_seed_back_alert(peers_html)
    seeding_back = []
    seeding_back_error = None
    if alert is not None:
        try:
            sb_html = fetch_seeding_back_html(cookie, url=alert["href"], timeout=timeout)
            seeding_back = parse_seeding_back(sb_html)
            logger.debug("tracker seed-back parse: parsed_entries=%d", len(seeding_back))
        except Exception as exc:
            seeding_back_error = f"{type(exc).__name__}: {exc}"
    return TrackerStatus(
        requirements=requirements,
        alert=alert,
        seeding_back=seeding_back,
        seeding_back_error=seeding_back_error,
    )
