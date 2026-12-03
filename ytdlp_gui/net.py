"""Small HTTP helpers (stdlib only, with certifi so HTTPS works inside a packaged app)."""

import json
import ssl
import threading
import time
import urllib.error
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:  # pragma: no cover - certifi missing
    SSL_CTX = ssl.create_default_context()

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
APP_UA = "yt-dlp-gui"


def _request(url: str, ua: str, accept: str = "*/*"):
    req = urllib.request.Request(url, headers={
        "User-Agent": ua, "Accept": accept, "Accept-Language": "en-US,en;q=0.9"})
    return urllib.request.urlopen(req, timeout=30, context=SSL_CTX)


class RateGate:
    """Shared speed limit for one website, used by all worker threads.
    Keeps a minimum gap between requests, and when the site answers 'too many requests'
    every thread pauses until the site's cool-down is over (and requests are spaced out more afterwards)."""

    def __init__(self, min_interval: float):
        self.base = self.interval = min_interval
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.interval
        if at > now:
            time.sleep(at - now)

    def penalize(self, seconds: float):
        with self.lock:
            now = time.monotonic()
            if self.next_at <= now + 0.5:      # first refusal of this burst: also go slower from now on
                self.interval = min(2.0, self.interval * 1.5)
            self.next_at = max(self.next_at, now + seconds)

    def relax(self):
        with self.lock:
            self.interval = max(self.base, self.interval * 0.97)


def get_text(url: str, ua: str = BROWSER_UA, gate: RateGate = None, attempts: int = 5) -> str:
    """GET a page; waits and retries when the site says 'too many requests' or is briefly unavailable."""
    for attempt in range(attempts):
        if gate:
            gate.wait()
        try:
            with _request(url, ua) as r:
                text = r.read().decode("utf-8", errors="replace")
            if gate:
                gate.relax()
            return text
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503) or attempt == attempts - 1:
                raise
            try:
                pause = float(e.headers.get("Retry-After") or 0)
            except ValueError:
                pause = 0.0
            pause = min(120.0, pause or 5.0 * 2 ** attempt)      # 5, 10, 20, 40 s ...
            if gate:
                gate.penalize(pause)
            else:
                time.sleep(pause)


def get_json(url: str, ua: str = APP_UA):
    with _request(url, ua, "application/json") as r:
        return json.loads(r.read().decode("utf-8"))


def download(url: str, dest, progress=None, ua: str = APP_UA) -> None:
    """Stream url to dest. progress(done_bytes, total_bytes_or_0) is called as it goes."""
    with _request(url, ua) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
