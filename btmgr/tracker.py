"""Torrenting.com peers list fetcher and parser.

Fetches https://torrenting.com/peers with the account cookie and extracts,
for each torrent the account is seeding, its display name and whether the
"Requirement met" badge is shown. The Requirement met badge is the
authoritative cooldown trigger (see CONTEXT.md).
"""
import gzip
import re
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) btmgr/0.1"

PEERS_URL = "https://torrenting.com/peers"


def fetch_peers_html(cookie, timeout=30):
    req = urllib.request.Request(
        PEERS_URL,
        headers={"Cookie": cookie, "User-Agent": UA,
                 "Accept-Encoding": "gzip"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return body.decode("utf-8", errors="replace")


def parse_peers(html):
    """Return a dict {row_name: {"requirement_met": bool, "seeding": str}}.

    Rows look like:
      <tr>... <a href="/t/...">NAME</a> ... <td data-label="Seeding">
        <span class="pr-done">10 hours</span><span class="pr-sub">Requirement met</span>
      </td>...
    Rows without the badge show "<N> to go" instead.
    """
    peers = {}
    for row in re.findall(r"<tr.*?</tr>", html, re.S):
        name_m = re.search(r"<a[^>]*>([^<>]{3,200})</a>", row)
        if not name_m:
            continue
        name = name_m.group(1).strip()
        seed_m = re.search(r'data-label="Seeding">(.*?)</td>', row, re.S)
        if not seed_m:
            continue
        cell_text = re.sub(r"<[^>]+>", "|", seed_m.group(1))
        cell_text = re.sub(r"\|+", "|", cell_text).strip("|")
        peers[name] = {
            "requirement_met": "requirement met" in cell_text.lower(),
            "seeding": cell_text,
        }
    return peers


def get_requirement_status(cookie):
    """Fetch the peers list and return {name: requirement_met}."""
    html = fetch_peers_html(cookie)
    return {name: info["requirement_met"]
            for name, info in parse_peers(html).items()}
