"""Helpers without any UI: formatting, Spotify / TIDAL track lists, search queries."""

import html as htmllib
import json
import math
import re
import urllib.parse

from . import net


class Obj:
    """Attribute bag: missing attributes read as None (like a PowerShell hashtable)."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        return None


# ---------------------------------------------------------------- formatting
def to_float(s) -> float:
    try:
        v = float(str(s).strip())
        return 0.0 if math.isnan(v) else v
    except (TypeError, ValueError):
        return 0.0


def fmt_dur(sec) -> str:
    sec = to_float(sec)
    if sec <= 0:
        return ""
    t = int(round(sec))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def parse_time(s):
    """'90', '1:30', '1:02:30', '1:02:30.5', '1h2m30s' -> seconds (float). '' -> None. Bad input -> ValueError."""
    s = (s or "").strip().lower().replace(",", ".")
    if not s:
        return None
    m = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?", s)
    if m and any(m.groups()):
        h, mi, se = m.groups()
        return int(h or 0) * 3600 + int(mi or 0) * 60 + float(se or 0)
    parts = s.split(":")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise ValueError(s)
    if any("." in p for p in parts[:-1]) or any(float(p) >= 60 for p in parts[1:]):
        raise ValueError(s)
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def cut_range(start_text, end_text):
    """The two 'Only a part' boxes -> (start, end) in seconds, end None = to the end. Both empty -> None.
    Raises ValueError with a message for the status line."""
    try:
        a = parse_time(start_text)
    except ValueError:
        raise ValueError(f'"{start_text}" is not a time - use e.g. 1:02:30') from None
    try:
        b = parse_time(end_text)
    except ValueError:
        raise ValueError(f'"{end_text}" is not a time - use e.g. 1:10:00') from None
    if a is None and b is None:
        return None
    a = a or 0.0
    if b is not None and b <= a:
        raise ValueError("The end time must be after the start time")
    return a, b


def fmt_clock(sec) -> str:
    """Seconds -> 1:02:30 / 4:05 (keeps tenths when given)."""
    t = float(sec)
    whole = int(t)
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    frac = f"{t - whole:.1f}"[1:] if t - whole >= 0.05 else ""
    return f"{h}:{m:02}:{s:02}{frac}" if h else f"{m}:{s:02}{frac}"


def cut_args(rng) -> tuple:
    """(yt-dlp arguments, file name suffix) for a cut range from cut_range()."""
    if not rng:
        return [], ""
    a, b = rng
    end = "inf" if b is None else f"{b:g}"
    label = f"{fmt_clock(a)}-{fmt_clock(b) if b is not None else 'end'}".replace(":", ".")
    return ["--download-sections", f"*{a:g}-{end}", "--force-keyframes-at-cuts"], f" (part {label})"


def fmt_diff(a, b) -> str:
    a, b = to_float(a), to_float(b)
    if not a or not b:
        return ""
    d = int(round(b - a))
    return "exact length" if d == 0 else (f"+{d}s" if d > 0 else f"{d}s")


def safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1F]', "_", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    if len(s) > 150:
        s = s[:150].strip()
    return s


def fmt_quality(acodec, abr) -> str:
    kbps = to_float(abr)
    a = acodec or ""
    if re.match(r"^opus", a):
        name = "Opus"
    elif re.match(r"^(mp4a|aac)", a):
        name = "AAC"
    elif re.match(r"^mp3", a):
        name = "MP3"
    elif re.match(r"^vorbis", a):
        name = "Vorbis"
    elif re.match(r"^flac", a):
        name = "FLAC"
    elif re.match(r"^alac", a):
        name = "ALAC"
    elif re.match(r"^pcm", a):
        name = "PCM"
    elif re.match(r"^(none|NA)?$", a):
        name = ""
    else:
        name = a
    return f"{name} {round(kbps)} kbps".strip() if kbps > 0 else name


def fmt_vcodec(v) -> str:
    v = v or ""
    if re.match(r"^avc", v):
        return "H.264"
    if re.match(r"^(vp09|vp9)", v):
        return "VP9"
    if re.match(r"^av01", v):
        return "AV1"
    if re.match(r"^(hev|hvc)", v):
        return "H.265"
    if re.match(r"^(none|NA)?$", v):
        return ""
    return v.split(".")[0]


def song_name(tr) -> str:
    if not tr.artist or (tr.artist.lower() in str(tr.title or "").lower()):
        return str(tr.title or "")
    return f"{tr.artist} - {tr.title}"


def search_query(tr) -> str:
    artists = " ".join(re.split(r",\s*", tr.artist or "")[:2])
    title = re.sub(r"\s+-\s+.*Remaster.*$", "", tr.title or "")
    return f"{artists} {title}".strip()


def yt_block(text: str) -> str:
    """A short reason when YouTube refused yt-dlp (which is different from 'no result'), else ''."""
    t = (text or "").lower()
    if "not a bot" in t or "sign in to confirm" in t:
        return "YouTube asked to confirm you're not a bot - usually because of a VPN"
    if "429" in t or "too many requests" in t:
        return "YouTube is limiting this connection (too many requests) - wait a bit or turn the VPN off"
    if "http error 403" in t:
        return "YouTube refused the request (HTTP 403) - VPN, or yt-dlp needs an update"
    if "challenge" in t or "javascript runtime" in t or "js runtime" in t:
        return "YouTube's player check failed - update yt-dlp and deno under Tools & updates"
    if "requested format is not available" in t or "only images are available" in t:
        return "YouTube gave no audio for it - usually a VPN block, or yt-dlp needs an update"
    return ""


def search_args(query: str, source: str, count: int = 5) -> list:
    if source == "isrc":     # exact recording by its ISRC code (the length filter weeds out junk results)
        return ["-I", "1:3", "https://music.youtube.com/search?q=" + urllib.parse.quote(query, safe="") + "#songs"]
    if source == "ytm":
        return ["-I", f"1:{count}", "https://music.youtube.com/search?q=" + urllib.parse.quote(query, safe="") + "#songs"]
    return [f"ytsearch{count}:{query}"]


def dur_filter_args(tr, source: str) -> list:
    d = to_float(tr.dur)
    if d <= 0:
        return []
    tol = 10 if source in ("ytm", "isrc") else 15
    return ["--match-filters", f"duration>={math.floor(d - tol)} & duration<={math.ceil(d + tol)}"]


def meta_value(v: str) -> str:
    """A fixed value for --parse-metadata (FROM:TO); % and : are escaped."""
    return "%(nofield|)s" + str(v).replace("%", "%%").replace(":", "\\:")


def site_of(u: str) -> str:
    if re.search(r"soundcloud\.com|snd\.sc", u):
        return "sc"
    if re.search(r"open\.spotify\.com|spotify\.link", u):
        return "sp"
    if re.search(r"tidal\.com", u):
        return "td"
    if re.match(r"^https?://", u):
        return "yt"
    return ""


def youtube_search_url(q: str) -> str:
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q, safe="")


# ---------------------------------------------------------------- Spotify / TIDAL (public embed pages, no login)
def _clean_artists(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ")).strip()


def _next_data(page: str):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError, ValueError):
        return None


def _spotify_image(ent) -> str:
    imgs = []
    vi = (ent or {}).get("visualIdentity") or {}
    for i in vi.get("image") or []:
        imgs.append((int(i.get("maxWidth") or 0), i.get("url")))
    ca = (ent or {}).get("coverArt") or {}
    for i in ca.get("sources") or []:
        imgs.append((int(i.get("width") or 0), i.get("url")))
    imgs = [x for x in imgs if x[1]]
    return max(imgs)[1] if imgs else ""


def _tidal_image(info) -> str:
    if not info or not info.get("artwork"):
        return ""
    def w(a):
        try:
            return int(str(a.get("sizes", "0x0")).split("x")[0])
        except ValueError:
            return 0
    best = max(info["artwork"], key=w)
    return best.get("src", "")


# Spotify answers "too many requests" when its pages are read too fast: all reads share one speed limit
# (about 5 per second, slower after a "slow down"), and songs that were read once are remembered on disk.
SPOTIFY_GATE = net.RateGate(0.2)
_sp_cache = None
_sp_cache_lock = __import__("threading").Lock()


def _sp_cache_file():
    from .paths import DATA_DIR
    return DATA_DIR / "cache" / "spotify_tracks.json"


def _sp_cached(sid):
    global _sp_cache
    with _sp_cache_lock:
        if _sp_cache is None:
            try:
                _sp_cache = json.loads(_sp_cache_file().read_text("utf-8"))
            except (OSError, ValueError):
                _sp_cache = {}
        return _sp_cache.get(sid)


def _sp_remember(sid, d):
    with _sp_cache_lock:
        if _sp_cache is not None:
            _sp_cache[sid] = d


def save_spotify_cache():
    with _sp_cache_lock:
        if not _sp_cache:
            return
        f = _sp_cache_file()
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            items = list(_sp_cache.items())[-20000:]          # keep the file a sensible size
            f.write_text(json.dumps(dict(items)), "utf-8")
        except OSError:
            pass


def _sp_page(typ, sid):
    return net.get_text(f"https://open.spotify.com/embed/{typ}/{sid}", gate=SPOTIFY_GATE, attempts=6)


def cover_url(tr) -> str:
    """Cover for one song (Spotify playlist songs need their own track page)."""
    if tr.cover:
        return tr.cover
    if tr.site == "sp" and tr.id:
        c = _sp_cached(tr.id)
        if c and c.get("cover"):
            tr.cover = c["cover"]
            return tr.cover
        try:
            tr.cover = _spotify_image(_next_data(_sp_page("track", tr.id)))
        except Exception:
            pass
    return tr.cover or ""


def spotify_tracks(url: str) -> dict:
    m = re.search(r"open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?(track|album|playlist)/([A-Za-z0-9]+)", url)
    if not m:
        raise ValueError(f"Not a Spotify track, album or playlist link (use Share > Copy link): {url}")
    typ, sid = m.group(1), m.group(2)
    if typ == "track":
        c = _sp_cached(sid)
        if c:
            return {"name": "", "type": "track", "note": "", "capped": False,
                    "tracks": [Obj(title=c["title"], artist=c["artist"], album="", dur=c["dur"], num=1, id=sid,
                                   cover=c.get("cover", ""), site="sp")]}
    page = _sp_page(typ, sid)
    if "__NEXT_DATA__" not in page:
        raise ValueError(f"Spotify did not return the track list (the page format may have changed): {url}")
    ent = _next_data(page)
    if not ent:
        raise ValueError(f"Spotify returned no data - is the {typ} public? {url}")
    tracks = []
    cover = _spotify_image(ent) if typ != "playlist" else ""
    if typ == "track":
        artists = ", ".join(a.get("name", "") for a in ent.get("artists") or [])
        tracks.append(Obj(title=ent.get("name"), artist=_clean_artists(artists), album="",
                          dur=to_float(ent.get("duration")) / 1000, num=1, id=sid, cover=cover, site="sp"))
        t = tracks[0]
        _sp_remember(sid, {"title": t.title, "artist": t.artist, "dur": t.dur, "cover": t.cover})
    else:
        for i, t in enumerate(ent.get("trackList") or [], 1):
            tracks.append(Obj(title=t.get("title"), artist=_clean_artists(t.get("subtitle")),
                              dur=to_float(t.get("duration")) / 1000, num=i,
                              album=ent.get("name") if typ == "album" else "",
                              id=re.sub(r"^spotify:track:", "", t.get("uri") or ""), cover=cover, site="sp"))
    note = ("Spotify only shows the first 100 songs of a playlist publicly - the rest are not included."
            if typ == "playlist" and len(tracks) >= 100 else "")
    return {"name": "" if typ == "track" else ent.get("name", ""), "type": typ, "tracks": tracks, "note": note,
            "capped": typ == "playlist" and len(tracks) >= 100}


def _strip_tags(s: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", "", s or "").strip())


def tidal_tracks(url: str, country: str = "US", report=None) -> dict:
    m = re.search(r"tidal\.com/(?:browse/)?(track|album|playlist)s?/(?:[a-z0-9-]+/)?([0-9a-f-]{5,})(?=$|[/?#])", url)
    if not m:
        raise ValueError(f"Not a TIDAL track, album or playlist link (use Share > Copy link): {url}")
    typ, tid = m.group(1), m.group(2)
    fallback_note = ""
    from . import tidal_api
    if tidal_api.available():   # official API: no song limit
        try:
            return tidal_api.tracks(typ, tid, country, report)
        except ValueError:
            raise
        except Exception as e:  # noqa: BLE001 - API down / key revoked: use the embed page instead
            fallback_note = f"TIDAL's API did not answer ({e}) - used the public page instead. "
    info = _tidal_embed(typ, tid, url)
    if fallback_note:
        info["note"] = (fallback_note + info["note"]).strip()
    return info


def _tidal_embed(typ: str, tid: str, url: str) -> dict:
    page = net.get_text(f"https://embed.tidal.com/{typ}s/{tid}")
    meta = None
    i = page.find("tidalMediaSessionMetadata=")
    if i >= 0:
        js = re.split(r"[\r\n]", page[i + 26:], maxsplit=1)[0].strip().rstrip(";")
        try:
            meta = json.loads(js)
        except ValueError:
            meta = None
    tracks, seen = [], set()
    for row in re.finditer(r'product-id="(\d+)"\s+product-type="track"[^>]*>(.*?)</list-item>', page, re.S):
        pid = row.group(1)
        if pid in seen:
            continue
        seen.add(pid)
        body = row.group(2)
        tm = re.search(r'slot="title">(.*?)</span>', body, re.S)
        title = _strip_tags(tm.group(1)) if tm else ""
        dm = re.search(r'slot="duration">([\d:]+)<', body)
        info = (meta or {}).get(pid)
        if info:
            artist = info.get("artist")
        else:
            am = re.search(r'slot="artist">(.*?)</span>', body, re.S)
            artist = _strip_tags(am.group(1)) if am else ""
        if not title and info:
            title = info.get("title")
        dur = 0
        if dm:
            for p in dm.group(1).split(":"):
                dur = dur * 60 + int(p)
        tracks.append(Obj(title=title, artist=_clean_artists(artist), album=(info or {}).get("album", ""),
                          dur=dur, num=len(tracks) + 1, id=pid, cover=_tidal_image(info), site="td"))
    if not tracks and meta:
        dm = re.search(r"<tidal-duration-time>([\d.]+)</tidal-duration-time>", page)
        for pid, info in meta.items():
            tracks.append(Obj(title=info.get("title"), artist=_clean_artists(info.get("artist")),
                              album=info.get("album", ""), dur=to_float(dm.group(1)) if dm else 0,
                              num=len(tracks) + 1, id=pid, cover=_tidal_image(info), site="td"))
    if typ == "track":
        tracks = tracks[:1]
    if not tracks:
        raise ValueError(f"TIDAL returned no tracks - is the {typ} public? {url}")
    name = ""
    if typ == "album":
        name = tracks[0].album or ""
    elif typ == "playlist":
        pm = re.search(r'tidal\.com/playlist/[0-9a-f-]+"[^>]*>([^<\s][^<]*)</a>', page)
        name = htmllib.unescape(pm.group(1).strip()) if pm else "TIDAL playlist"
    note = ("TIDAL only shows the first 12 songs of a playlist publicly - paste the track links to get the rest."
            if typ == "playlist" and len(tracks) >= 12 else "")
    return {"name": name, "type": typ, "tracks": tracks, "note": note}


# ---------------------------------------------------------------- song links / playlist files
_URI = re.compile(r"spotify:(track|album|playlist):([A-Za-z0-9]{22})")
_LINK = re.compile(r"https?://\S+")


def extract_links(text: str) -> list:
    """All links in a block of text. Spotify URIs (spotify:track:...) become open.spotify.com links."""
    text = _URI.sub(lambda m: f"https://open.spotify.com/{m.group(1)}/{m.group(2)}", text or "")
    out = []
    for u in _LINK.findall(text):
        u = u.strip("\"'<>(),;")
        if u not in out:
            out.append(u)
    return out


def _dur_value(v, header: str) -> float:
    v = str(v or "").strip()
    if not v:
        return 0.0
    if ":" in v:
        sec = 0.0
        for p in v.split(":"):
            sec = sec * 60 + to_float(p)
        return sec
    n = to_float(v)
    return n / 1000 if ("ms" in header or n > 20000) else n


def _pick(headers, *words, avoid=()):
    for want in words:
        for i, h in enumerate(headers):
            if want in h and not any(a in h for a in avoid):
                return i
    return None


def read_playlist_file(path: str) -> dict:
    """Reads a playlist export: CSV from Exportify / TuneMyMusic / Soundiiz / others, or a text file with
    one song link or "Artist - Title" per line. Returns {'name', 'type': 'file', 'tracks', 'links', 'note'}."""
    import csv
    from pathlib import Path
    p = Path(path)
    raw = p.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    text = text or raw.decode("utf-8", errors="replace")
    name = p.stem
    tracks, links = [], []
    first = text.splitlines()[0] if text.strip() else ""
    is_csv = p.suffix.lower() in (".csv", ".tsv") or ("," in first or ";" in first or "\t" in first) and re.search(
        r"(?i)title|track|name|artist", first)
    if is_csv:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(text.splitlines(), dialect))
        headers = [h.strip().lower() for h in rows[0]] if rows else []
        ti = _pick(headers, "track name", "song name", "title", "track", "song", "name", avoid=("uri", "id", "url", "number", "album", "playlist", "artist"))
        ai = _pick(headers, "artist name", "artist", avoid=("album artist", "uri", "id", "url"))
        bi = _pick(headers, "album name", "album", avoid=("artist", "uri", "id", "url", "date", "type"))
        di = _pick(headers, "duration", "length", "time")
        ii = _pick(headers, "isrc")
        ui = _pick(headers, "track uri", "spotify - id", "spotify id", "uri", "url", "link", "id", avoid=("album", "artist", "playlist"))
        pi = _pick(headers, "playlist name", "playlist")
        if ti is None:
            raise ValueError("This file has no title column - export it as CSV from Exportify, TuneMyMusic or Soundiiz.")
        for r in rows[1:]:
            cell = lambda i: r[i].strip() if i is not None and i < len(r) else ""  # noqa: E731
            title = cell(ti)
            if not title:
                continue
            ref = cell(ui)
            m = re.search(r"(?:spotify:track:|open\.spotify\.com/track/)?([A-Za-z0-9]{22})$", ref)
            sid = m.group(1) if m and (ref.startswith("spotify:") or "spotify" in ref or len(ref) == 22) else ""
            if pi is not None and cell(pi) and name == p.stem:
                name = cell(pi)
            artists = re.sub(r"\s*[;|]\s*", ", ", cell(ai))
            tracks.append(Obj(title=title, artist=_clean_artists(artists), album=cell(bi),
                              dur=_dur_value(cell(di), headers[di] if di is not None else ""), num=len(tracks) + 1,
                              id=sid, cover="", site="sp" if sid else "", isrc=cell(ii).upper()))
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            ls = extract_links(line)
            if ls:
                links += ls
                continue
            m = re.match(r"^(.+?)\s+[-\u2013]\s+(.+)$", line)
            artist, title = (m.group(1), m.group(2)) if m else ("", line)
            tracks.append(Obj(title=title, artist=_clean_artists(artist), album="", dur=0, num=len(tracks) + 1,
                              id="", cover="", site="", isrc=""))
    if not tracks and not links:
        raise ValueError("No songs found in this file.")
    return {"name": name, "type": "file", "tracks": tracks, "links": links, "note": ""}
