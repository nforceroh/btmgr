"""Deluge Web UI JSON-RPC client over HTTPS.

The deluge-client library does raw TCP sockets and cannot speak HTTPS, so we
talk JSON-RPC directly to the Web UI /json endpoint instead. Flow:
auth.login -> session cookie -> web.get_hosts -> web.connect -> daemon methods.
"""
import json
import ssl
from urllib.request import Request, urlopen
from urllib.error import HTTPError

UA = "Mozilla/5.0 (X11; Linux x86_64) btmgr/0.1"


class DelugeError(Exception):
    pass


class DelugeClient:
    def __init__(self, url, password, verify_tls=False, timeout=30):
        self.url = url
        self.password = password
        self.timeout = timeout
        self._ctx = ssl.create_default_context()
        if not verify_tls:
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE
        self._session = None
        self._id = 0

    def _rpc(self, method, params=None):
        body = {"method": method, "params": params or [], "id": self._id}
        self._id += 1
        headers = {"User-Agent": UA, "Content-Type": "application/json"}
        if self._session:
            headers["Cookie"] = self._session
        req = Request(self.url, data=json.dumps(body).encode(), headers=headers)
        try:
            resp = urlopen(req, timeout=self.timeout, context=self._ctx)
        except HTTPError as e:
            raise DelugeError(f"HTTP {e.code} on {method}: {e.read().decode()[:200]}")
        data = json.loads(resp.read().decode())
        cookie = resp.headers.get("Set-Cookie")
        if cookie:
            self._session = cookie.split(";")[0]
        if data.get("error"):
            raise DelugeError(f"RPC error on {method}: {data['error']}")
        return data["result"]

    def connect(self):
        ok = self._rpc("auth.login", [self.password])
        if not ok:
            raise DelugeError("auth.login failed: wrong DELUGE_PASSWORD?")
        hosts = self._rpc("web.get_hosts")
        if not hosts:
            raise DelugeError("web.get_hosts returned no daemon hosts")
        self._rpc("web.connect", [hosts[0][0]])

    def get_torrents(self, keys):
        result = self._rpc("core.get_torrents_status", [{}, keys])
        # result: {torrent_id: {key: value, ...}, ...}
        return [{"id": tid, **info} for tid, info in (result or {}).items()]

    def pause_torrents(self, torrent_ids):
        return self._rpc("core.pause_torrents", [list(torrent_ids)])

    def set_label(self, torrent_id, label):
        return self._rpc("label.set_torrent", [torrent_id, label])

    def remove_torrents(self, torrent_ids, remove_data=True):
        return self._rpc("core.remove_torrents", [list(torrent_ids), remove_data])

    def ensure_label(self, label):
        """Create a label if it doesn't exist yet (label.add errors when it does)."""
        try:
            self._rpc("label.add", [label])
        except DelugeError as e:
            if "Unknown Label" in str(e) or "already exists" in str(e).lower():
                return  # already present
            raise
