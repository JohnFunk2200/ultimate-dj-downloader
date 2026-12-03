"""TIDAL track lists through TIDAL's official API (openapi.tidal.com, client-credentials flow).

No song limit, unlike the public embed page (12 songs per playlist). Needs a TIDAL developer key:
  1. tidal_credentials.json in the settings folder (a user's own key), or
  2. tidal_credentials.json next to run.py (when running from source), or
  3. the key built into the app by packaging/build.py (ytdlp_gui/_tidal_key.py, never committed).
Without a key, services.tidal_tracks falls back to the embed page.
"""

import base64
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import net
from .paths import CONFIG_DIR

API = "https://openapi.tidal.com/v2"
_lock = threading.Lock()
_token = {"value": "", "expires": 0.0}


def credentials():
    for f in (CONFIG_DIR / "tidal_credentials.json", Path(__file__).resolve().parent.parent / "tidal_credentials.json"):
        try:
            c = json.loads(f.read_text("utf-8-sig"))
            cid, sec = str(c.get("client_id", "")).strip(), str(c.get("client_secret", "")).strip()
            if cid and sec and "PASTE" not in cid + sec:
                return cid, sec
        except (OSError, ValueError):
            pass
    try:
        from . import _tidal_key
        return _tidal_key.get()
    except Exception:
        return None


def available() -> bool:
    return credentials() is not None


def _get_token() -> str:
    with _lock:
        if _token["value"] and time.time() < _token["expires"] - 60:
            return _token["value"]
        cid, sec = credentials()
        req = urllib.request.Request(
            "https://auth.tidal.com/v1/oauth2/token", data=b"grant_type=client_credentials",
            headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode(),
                     "Content-Type": "application/x-www-form-urlencoded", "User-Agent": net.APP_UA})
        with urllib.request.urlopen(req, timeout=30, context=net.SSL_CTX) as r:
            t = json.loads(r.read())
        _token["value"], _token["expires"] = t["access_token"], time.time() + int(t.get("expires_in", 3600))
        return _token["value"]


def _get(path: str):
    url = path if path.startswith("http") else API + path
    for attempt in range(6):
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + _get_token(),
                                                   "Accept": "application/vnd.api+json", "User-Agent": net.APP_UA})
        try:
            with urllib.request.urlopen(req, timeout=30, context=net.SSL_CTX) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 5:          # too many requests: wait and retry
                time.sleep(min(30.0, float(e.headers.get("Retry-After") or 2 ** attempt)))
                continue
            if e.code == 401 and attempt == 0:         # token expired early
                _token["value"] = ""
                continue
            if e.code == 404:
                raise ValueError("TIDAL could not find this - is it public, and is the link right?") from None
            raise


def _pages(path: str, report=None, total=0):
    """All pages of a JSON:API list. Yields (data, included) per page."""
    url, n = path, 0
    while url:
        d = _get(url)
        n += len(d.get("data", []))
        if report and total > 20:
            report(n, total)
        yield d.get("data", []), d.get("included", [])
        nxt = (d.get("links") or {}).get("next")
        url = (API + nxt if nxt and not nxt.startswith("http") else nxt) or None


def _iso_seconds(s) -> float:
    m = re.match(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?)?$", s or "")
    if not m:
        return 0.0
    d, h, mi, se = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(se or 0)


def _cover(art) -> str:
    files = ((art or {}).get("attributes") or {}).get("files") or []
    files = [f for f in files if f.get("href")]
    if not files:
        return ""
    # largest picture up to 1280 px (plenty for embedded art, keeps files small)
    ok = [f for f in files if (f.get("meta") or {}).get("width", 0) <= 1280] or files
    return max(ok, key=lambda f: (f.get("meta") or {}).get("width", 0))["href"]


def _rel_ids(res, name):
    return [r["id"] for r in (((res.get("relationships") or {}).get(name) or {}).get("data") or [])]


class _Index:
    def __init__(self):
        self.items = {}

    def add(self, included):
        for x in included or []:
            self.items[(x["type"], x["id"])] = x

    def get(self, typ, i):
        return self.items.get((typ, i))

    def track(self, res, num, folder_album=""):
        """Converts a TIDAL track (or video) resource into the app's track object."""
        from .services import Obj
        a = res.get("attributes") or {}
        artists = [((self.get("artists", i) or {}).get("attributes") or {}).get("name") for i in _rel_ids(res, "artists")]
        artists = ", ".join(x for x in artists if x)
        album, cover = folder_album, ""
        for alb_id in _rel_ids(res, "albums")[:1]:
            alb = self.get("albums", alb_id) or {}
            album = album or (alb.get("attributes") or {}).get("title", "")
            for art_id in _rel_ids(alb, "coverArt")[:1]:
                cover = _cover(self.get("artworks", art_id))
        title = a.get("title") or ""
        if a.get("version") and a["version"].lower() not in title.lower():
            title = f"{title} ({a['version']})"      # e.g. "Remastered 2011", "Radio Edit"
        return Obj(title=title, artist=artists, album=album, dur=_iso_seconds(a.get("duration")), num=num,
                   id=res.get("id"), cover=cover, site="td", isrc=a.get("isrc", ""))


def tracks(typ: str, tid: str, country: str = "US", report=None) -> dict:
    """typ = track | album | playlist. Returns the same dict shape as services.tidal_tracks."""
    cc = urllib.parse.quote(country or "US")
    idx = _Index()
    out = []
    if typ == "track":
        d = _get(f"/tracks/{tid}?countryCode={cc}&include=artists,albums,albums.coverArt")
        idx.add(d.get("included"))
        out.append(idx.track(d["data"], 1))
        return {"name": "", "type": typ, "tracks": out, "note": ""}

    if typ == "album":
        d = _get(f"/albums/{tid}?countryCode={cc}&include=artists,coverArt")
        idx.add(d.get("included"))
        alb = d["data"]
        name = (alb.get("attributes") or {}).get("title", "")
        total = (alb.get("attributes") or {}).get("numberOfItems") or 0
        cover = "".join(_cover(idx.get("artworks", i)) for i in _rel_ids(alb, "coverArt")[:1])
        ids = []
        for data, inc in _pages(f"/albums/{tid}/relationships/items?countryCode={cc}&include=items", report, total):
            idx.add(inc)
            ids += [x["id"] for x in data if x.get("type") in ("tracks", "videos")]
        for i in range(0, len(ids), 20):   # artists of each song (features differ per track)
            dd = _get(f"/tracks?countryCode={cc}&include=artists&filter%5Bid%5D={','.join(ids[i:i + 20])}")
            idx.add(dd.get("data"))
            idx.add(dd.get("included"))
        for n, i in enumerate(ids, 1):
            res = idx.get("tracks", i) or idx.get("videos", i)
            if res:
                t = idx.track(res, n, name)
                t.cover = t.cover or cover
                out.append(t)
        return {"name": name, "type": typ, "tracks": out, "note": ""}

    d = _get(f"/playlists/{tid}?countryCode={cc}")
    pa = d["data"].get("attributes") or {}
    name = pa.get("name") or "TIDAL playlist"
    total = pa.get("numberOfItems") or 0
    n = 0
    for data, inc in _pages(f"/playlists/{tid}/relationships/items?countryCode={cc}"
                            "&include=items,items.artists,items.albums,items.albums.coverArt", report, total):
        idx.add(inc)
        for x in data:
            res = idx.get(x.get("type"), x.get("id"))
            if res and x.get("type") in ("tracks", "videos"):
                n += 1
                out.append(idx.track(res, n))
    if not out:
        raise ValueError("TIDAL returned an empty playlist - is it public?")
    return {"name": name, "type": typ, "tracks": out, "note": ""}
