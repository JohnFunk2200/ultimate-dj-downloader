"""Music library (no UI): scan folders, read / write tags and cover art in the files themselves,
duplicates, renaming, cover search, FLAC -> AIFF, rekordbox XML export.

Tags are written into the audio files (only tags + artwork are ever changed - never the audio):
  MP3 / AIFF / WAV  -> ID3        FLAC / OGG / Opus -> Vorbis comments        M4A -> MP4 atoms
"""

import base64
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

from . import net
from .paths import DATA_DIR

AUDIO_EXTS = {".mp3", ".m4a", ".mp4", ".aac", ".flac", ".ogg", ".opus", ".wav", ".aif", ".aiff"}
LOSSY = {".mp3", ".m4a", ".mp4", ".aac", ".ogg", ".opus"}
FIELDS = ("title", "artist", "album", "albumartist", "genre", "year", "track", "comment")
INDEX_FILE = DATA_DIR / "library.json"
SKIP_DIRS = {"node_modules", ".git", "$recycle.bin", "system volume information", "appdata", ".venv", "__pycache__"}

try:
    import mutagen
    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, COMM, ID3, TALB, TCON, TDRC, TIT2, TPE1, TRCK
    from mutagen.mp4 import MP4, MP4Cover
except Exception:  # pragma: no cover
    mutagen = None


# ---------------------------------------------------------------- reading
def _first(v):
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if hasattr(v, "text"):
        v = v.text[0] if v.text else ""
    return str(v or "").strip()


def _id3(f):
    """The ID3 tag object of an MP3 / AIFF / WAV file (or None)."""
    t = getattr(f, "tags", None)
    return t if isinstance(t, ID3) else None


def read_track(path):
    """Tags + audio info of one file as a dict (None if it can't be read)."""
    if not mutagen:
        return None
    p = Path(path)
    try:
        f = mutagen.File(str(p))
    except Exception:
        return None
    if f is None:
        return None
    d = {k: "" for k in FIELDS}
    d["albumartist"] = d["bpm"] = d["key"] = ""
    has_cover = False
    try:
        tags = f.tags
        if isinstance(f, MP4):
            if tags and "aART" in tags:
                d["albumartist"] = _first(tags["aART"])
            m = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "genre": "\xa9gen", "year": "\xa9day",
                 "comment": "\xa9cmt"}
            for k, atom in m.items():
                if tags and atom in tags:
                    d[k] = _first(tags[atom])
            if tags and "trkn" in tags and tags["trkn"]:
                d["track"] = str(tags["trkn"][0][0] or "")
            if tags and tags.get("tmpo"):
                d["bpm"] = str(tags["tmpo"][0] or "")
            for atom in ("----:com.apple.iTunes:initialkey", "----:com.apple.iTunes:KEY"):
                if tags and atom in tags:
                    v = tags[atom][0]
                    d["key"] = (bytes(v).decode("utf-8", "replace") if not isinstance(v, str) else v).strip()
                    break
            has_cover = bool(tags and tags.get("covr"))
        elif _id3(f) is not None:
            t = _id3(f)
            for k, fid in (("title", "TIT2"), ("artist", "TPE1"), ("album", "TALB"), ("genre", "TCON"),
                           ("year", "TDRC"), ("track", "TRCK")):
                if fid in t:
                    d[k] = _first(t[fid])
            if "TPE2" in t:
                d["albumartist"] = _first(t["TPE2"])
            if "TBPM" in t:
                d["bpm"] = _first(t["TBPM"])
            if "TKEY" in t:
                d["key"] = _first(t["TKEY"])
            comms = t.getall("COMM")
            if comms:
                d["comment"] = _first(comms[0])
            has_cover = bool(t.getall("APIC"))
        elif tags is not None:           # Vorbis comments (FLAC, OGG, Opus)
            for k, key in (("title", "title"), ("artist", "artist"), ("album", "album"), ("genre", "genre"),
                           ("year", "date"), ("track", "tracknumber"), ("comment", "comment")):
                if key in tags:
                    d[k] = _first(tags[key])
            for key in ("albumartist", "album artist", "album_artist"):
                if key in tags:
                    d["albumartist"] = _first(tags[key])
                    break
            if "bpm" in tags:
                d["bpm"] = _first(tags["bpm"])
            for key in ("initialkey", "key"):
                if key in tags:
                    d["key"] = _first(tags[key])
                    break
            has_cover = bool(getattr(f, "pictures", None)) or "metadata_block_picture" in tags
    except Exception:
        pass
    d["track"] = d["track"].split("/")[0]
    d["year"] = d["year"][:4]
    info = f.info
    st = p.stat()
    d.update(path=str(p), ext=p.suffix.lower(), size=st.st_size, mtime=st.st_mtime,
             length=float(getattr(info, "length", 0) or 0), bitrate=int(getattr(info, "bitrate", 0) or 0),
             sample_rate=int(getattr(info, "sample_rate", 0) or 0), bits=int(getattr(info, "bits_per_sample", 0) or 0),
             cover=has_cover)
    return d


def read_cover(path):
    """(image bytes, mime) of the embedded picture, or (None, None)."""
    try:
        f = mutagen.File(str(path))
    except Exception:
        return None, None
    if f is None:
        return None, None
    try:
        if isinstance(f, MP4):
            c = (f.tags or {}).get("covr")
            if c:
                return bytes(c[0]), "image/png" if c[0].imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"
        elif _id3(f) is not None:
            a = _id3(f).getall("APIC")
            if a:
                front = [x for x in a if x.type == 3] or a
                return front[0].data, front[0].mime
        elif getattr(f, "pictures", None):
            return f.pictures[0].data, f.pictures[0].mime
        elif f.tags is not None and "metadata_block_picture" in f.tags:
            pic = Picture(base64.b64decode(f.tags["metadata_block_picture"][0]))
            return pic.data, pic.mime
    except Exception:
        pass
    return None, None


# ---------------------------------------------------------------- writing
def write_tags(path, values):
    """values: {field: text} - only the given fields change ("" clears a field)."""
    p = str(path)
    f = mutagen.File(p)
    if f is None:
        raise ValueError(f"Not an audio file: {path}")
    if isinstance(f, MP4):
        if f.tags is None:
            f.add_tags()
        m = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "genre": "\xa9gen", "year": "\xa9day",
             "comment": "\xa9cmt", "albumartist": "aART"}
        for k, v in values.items():
            if k == "track":
                if v.strip().isdigit():
                    f.tags["trkn"] = [(int(v), 0)]
                else:
                    f.tags.pop("trkn", None)
            elif k in m:
                if v:
                    f.tags[m[k]] = [v]
                else:
                    f.tags.pop(m[k], None)
        f.save()
        return
    if p.lower().endswith((".mp3", ".aif", ".aiff", ".wav")):
        if getattr(f, "tags", None) is None:
            f.add_tags()
        t = f.tags
        from mutagen.id3 import TPE2
        frames = {"title": TIT2, "artist": TPE1, "album": TALB, "genre": TCON, "year": TDRC, "track": TRCK,
                  "albumartist": TPE2}
        for k, v in values.items():
            if k == "comment":
                t.delall("COMM")
                if v:
                    t.add(COMM(encoding=3, lang="eng", desc="", text=[v]))
            elif k in frames:
                fid = frames[k].__name__
                t.delall(fid)
                if v:
                    t.add(frames[k](encoding=3, text=[v]))
        if p.lower().endswith(".mp3"):
            f.save(v2_version=3)
        else:
            f.save()
        return
    if f.tags is None:
        f.add_tags()
    keys = {"title": "title", "artist": "artist", "album": "album", "genre": "genre", "year": "date",
            "track": "tracknumber", "comment": "comment", "albumartist": "albumartist"}
    for k, v in values.items():
        if k in keys:
            if v:
                f.tags[keys[k]] = [v]
            elif keys[k] in f.tags:
                del f.tags[keys[k]]
    f.save()


def _image_info(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/jpeg"


def write_cover(path, data):
    """Replace the embedded front cover (data = JPEG/PNG bytes; None removes it)."""
    p = str(path)
    f = mutagen.File(p)
    if f is None:
        raise ValueError(f"Not an audio file: {path}")
    mime = _image_info(data) if data else ""
    if isinstance(f, MP4):
        if f.tags is None:
            f.add_tags()
        if data:
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            f.tags["covr"] = [MP4Cover(data, imageformat=fmt)]
        else:
            f.tags.pop("covr", None)
        f.save()
    elif p.lower().endswith((".mp3", ".aif", ".aiff", ".wav")):
        if getattr(f, "tags", None) is None:
            f.add_tags()
        f.tags.delall("APIC")
        if data:
            f.tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        if p.lower().endswith(".mp3"):
            f.save(v2_version=3)
        else:
            f.save()
    elif isinstance(f, FLAC):
        f.clear_pictures()
        if data:
            pic = Picture()
            pic.type, pic.mime, pic.desc, pic.data = 3, mime, "Cover", data
            f.add_picture(pic)
        f.save()
    else:                                  # OGG Vorbis / Opus
        if f.tags is None:
            f.add_tags()
        if "metadata_block_picture" in f.tags:
            del f.tags["metadata_block_picture"]
        if data:
            pic = Picture()
            pic.type, pic.mime, pic.desc, pic.data = 3, mime, "Cover", data
            f.tags["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        f.save()


# ---------------------------------------------------------------- library index (cached, so rescans are quick)
class Library:
    def __init__(self):
        self.tracks = {}          # path -> dict
        self.load()

    def load(self):
        try:
            data = json.loads(INDEX_FILE.read_text("utf-8"))
            self.tracks = {t["path"]: t for t in data.get("tracks", [])}
        except (OSError, ValueError, KeyError):
            self.tracks = {}

    def save(self):
        try:
            INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
            INDEX_FILE.write_text(json.dumps({"version": 1, "tracks": list(self.tracks.values())}), "utf-8")
        except OSError:
            pass

    def scan(self, folders, report=None, cancel=lambda: False, skip=()):
        """Finds audio files under the folders; reads tags only for new / changed files. skip: folders left out
        (the music folder's DJ copies and app data - they would show every song twice)."""
        found = []
        skip = {os.path.normcase(os.path.abspath(str(x))) for x in skip}
        for root in folders:
            root = Path(root)
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIRS
                               and os.path.normcase(os.path.abspath(os.path.join(dirpath, d))) not in skip]
                for fn in filenames:
                    if Path(fn).suffix.lower() in AUDIO_EXTS:
                        found.append(os.path.join(dirpath, fn))
                if len(found) > 60000 or cancel():
                    break
        found = list(dict.fromkeys(found))      # a folder inside another one: each file once
        fresh = {}
        n = len(found)
        for i, path in enumerate(found, 1):
            if cancel():
                break
            old = self.tracks.get(path)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if old and old.get("mtime") == st.st_mtime and old.get("size") == st.st_size and "bpm" in old:
                fresh[path] = old
            else:
                t = read_track(path)
                if t:
                    t["added"] = (old or {}).get("added") or time.time()
                    fresh[path] = t
            if report and (i % 50 == 0 or i == n):
                report(i, n)
        self.tracks = fresh
        self.save()
        return list(fresh.values())

    def refresh(self, path):
        t = read_track(path)
        if t:
            t["added"] = self.tracks.get(path, {}).get("added") or time.time()
            self.tracks[path] = t
        return t

    def move(self, old, new):
        t = self.tracks.pop(old, None)
        if t:
            t["path"] = new
            self.tracks[new] = t


# ---------------------------------------------------------------- helpers: duplicates, quality, renaming
_FEAT_PART = re.compile(r"\((feat|ft|with|featuring)\b[^)]*\)|\[(feat|ft|featuring)\b[^\]]*\]|\s\b(feat|ft|featuring)\b\.?\s.*$")
_REMASTER = re.compile(r"\s[-–]\s*(\d{4}\s*)?(digital\s*)?remaster(ed)?.*$|\((\d{4} )?(digital )?remaster(ed)?[^)]*\)"
                       r"|\[(\d{4} )?(digital )?remaster(ed)?[^\]]*\]")
# the same recording under another label: '(Official Video)', '- Single Version', '(Explicit)'... - but never
# 'Radio Edit', 'Extended Mix' or a remix: those are other versions to a DJ
_VERSION = re.compile(
    r"[(\[]\s*(official\s*)?(hd\s*|4k\s*)?(music\s*|lyric\s*)?(video|audio|visuali[sz]er|lyrics?)(\s*video)?\s*(hd|hq)?\s*[)\]]"
    r"|[(\[]\s*(hd|hq|4k|explicit|clean|explicit version|clean version|bonus track|mono|stereo)\s*[)\]]"
    r"|[(\[]\s*(single|album|lp|original)( version)?\s*[)\]]"
    r"|\s[-–]\s*(single|album|lp|mono|stereo|explicit|clean)( version)?\s*$")


def _plain(text):
    """Lower case, no accents, 'P.Y.T.' = 'PYT', '&' = 'and'."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"(?<=\b\w)\.(?=\w\b|\s|$)", "", text)            # P.Y.T. -> PYT
    text = re.sub(r"\s*&\s*|\s\+\s", " and ", text)
    return re.sub(r"['\u2019`]", "", text)                         # startin' = startin


def clean_title(title):
    t = _plain(title)
    for _ in range(3):                                               # '(Official Video) (Remastered 2009)'
        t2 = _VERSION.sub("", _REMASTER.sub("", _FEAT_PART.sub("", t))).strip()
        if t2 == t:
            break
        t = t2
    return t


def norm_key(t):
    """'Artist - Title' in a form that matches the same song from another source: lower case, no accents, no
    'feat. ...' (in the artist or the title), no 'remastered', '(Official Video)' or '- Single Version'. Artist
    and title are cleaned separately, so 'A feat. B' doesn't swallow the title."""
    if t.get("title"):
        artist = _FEAT_PART.sub("", _plain(t.get("artist")))
        s = f"{artist} - {clean_title(t['title'])}"
    else:
        s = clean_title(Path(t["path"]).stem)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def first_artist(artist):
    """'Michael Jackson, Paul McCartney' / 'A & B' / 'A x B' -> 'Michael Jackson' (for matching)."""
    a = re.split(r"\s*(?:,|;|/|\s&\s|\sx\s|\sand\s|\svs\.?\s|\sfeat\.?\s|\sft\.?\s)\s*", str(artist or ""),
                 maxsplit=1, flags=re.I)[0]
    return a.strip()


def one_per_song(tracks, prefer=""):
    """The Library shows each song once: the same song on the same album in two folders -> the best copy (the
    music folder's first). A song in the music folder also hides copies of it elsewhere (you copied it in).
    Returns (shown, hidden)."""
    from .archive import rank
    prefer = str(prefer or "")

    def mine(t):
        return bool(prefer) and t["path"].startswith(prefer)
    groups = {}
    for t in tracks:
        k = norm_key(t)
        groups.setdefault((k, (t.get("album") or "").strip().lower()) if k else ("", t["path"]), []).append(t)
    shown, hidden = [], []
    for ts in groups.values():
        if len(ts) > 1:
            ts.sort(key=lambda t: (mine(t), rank(t)), reverse=True)
        shown.append(ts[0])
        hidden.extend(ts[1:])
    if prefer:
        have = {norm_key(t) for t in shown if mine(t) and t.get("title")}
        keep = []
        for t in shown:
            (hidden if not mine(t) and t.get("title") and norm_key(t) in have else keep).append(t)
        shown = keep
    order = {t["path"]: i for i, t in enumerate(tracks)}
    shown.sort(key=lambda t: order.get(t["path"], 0))
    return shown, hidden


def duplicate_keys(tracks):
    seen = {}
    for t in tracks:
        seen.setdefault(norm_key(t), []).append(t)
    return {k for k, v in seen.items() if len(v) > 1 and k}


def low_quality(t):
    return t["ext"] in LOSSY and 0 < t.get("bitrate", 0) < 192000


def quality_text(t):
    ext = t["ext"].lstrip(".").upper().replace("AIF", "AIFF").replace("AIFFF", "AIFF")
    if t["ext"] in LOSSY:
        br = t.get("bitrate", 0)
        return f"{ext} {round(br / 1000)}k" if br else ext
    sr = t.get("sample_rate", 0)
    bits = t.get("bits", 0)
    return f"{ext} {bits or 16}-bit {sr / 1000:g}k" if sr else ext


_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1F]')


def render_name(pattern, t):
    """'{artist} - {title}' -> file name (without extension). Empty fields are dropped neatly."""
    vals = {k: (t.get(k) or "").strip() for k in FIELDS}
    if vals["track"].isdigit():
        vals["track"] = f"{int(vals['track']):02d}"
    out = pattern
    for k, v in vals.items():
        out = out.replace("{" + k + "}", v)
    out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
    out = re.sub(r"^\s*[-_.]\s*|\s*[-_.]\s*$", "", out)
    out = re.sub(r"\s+-\s+-\s+", " - ", out)
    out = _BAD.sub("_", out)
    out = re.sub(r"\s+", " ", out).strip(" .")
    return out[:180]


def rename_plan(tracks, pattern):
    """[(old_path, new_path)] for files whose name would change (never overwrites another file)."""
    plan, taken = [], set()
    for t in tracks:
        if not (t.get("title") or t.get("artist")):
            continue
        name = render_name(pattern, t)
        if not name:
            continue
        old = Path(t["path"])
        new = old.with_name(name + old.suffix)
        n = 2
        while (new.exists() and new != old) or str(new).lower() in taken:
            new = old.with_name(f"{name} ({n}){old.suffix}")
            n += 1
        taken.add(str(new).lower())
        if new != old:
            plan.append((str(old), str(new)))
    return plan


# ---------------------------------------------------------------- cover search (free catalogs, no keys)
def search_covers(query, limit=12):
    """[(thumb_url, full_url, 'Artist - Album (source)')] from iTunes and Deezer."""
    out, seen = [], set()
    q = urllib.parse.quote(query)
    try:
        d = net.get_json(f"https://itunes.apple.com/search?term={q}&entity=song&limit={limit}")
        for r in d.get("results", []):
            art = r.get("artworkUrl100")
            if art and r.get("collectionName") not in seen:
                seen.add(r.get("collectionName"))
                out.append((art.replace("100x100bb", "300x300bb"), art.replace("100x100bb", "1200x1200bb"),
                            f"{r.get('artistName', '')} - {r.get('collectionName', '')}  (Apple)"))
    except Exception:
        pass
    try:
        d = net.get_json(f"https://api.deezer.com/search?q={q}&limit={limit}")
        for r in d.get("data", []):
            alb = r.get("album") or {}
            if alb.get("cover_xl") and alb.get("title") not in seen:
                seen.add(alb.get("title"))
                out.append((alb.get("cover_medium") or alb["cover_xl"], alb["cover_xl"],
                            f"{(r.get('artist') or {}).get('name', '')} - {alb.get('title', '')}  (Deezer)"))
    except Exception:
        pass
    return out


def _loose(s):
    s = (s or "").lower()
    s = re.sub(r"\((feat|ft|with)[^)]*\)|\[(feat|ft)[^\]]*\]|\b(feat|ft)\.? .*$", "", s)
    s = re.sub(r"[-\u2013]\s*(\d{4}\s*)?remaster(ed)?.*$|\((\d{4} )?remaster(ed)?[^)]*\)", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def lookup_album(artist, title):
    """{'album', 'year', 'cover'} for a song from the iTunes / Deezer catalogs (free, no keys), or None.
    Only accepts a result whose title and (main) artist really match - better no album than a wrong one."""
    main = re.split(r",\s*|\s+&\s+|\s+(?:feat\.?|ft\.?|x)\s+", (artist or "").strip(), flags=re.I)[0]
    want_t, want_a = _loose(title), _loose(main)
    if not want_t or not want_a:
        return None
    q = urllib.parse.quote(f"{main} {title}")

    def ok(t, a):
        lt, la = _loose(t), _loose(a)
        return bool(lt) and (lt == want_t or lt.startswith(want_t) or want_t.startswith(lt)) and \
            (want_a in la or la in want_a)

    try:
        d = net.get_json(f"https://itunes.apple.com/search?term={q}&entity=song&limit=10")
        for r in d.get("results", []):
            if ok(r.get("trackName"), r.get("artistName")) and r.get("collectionName"):
                art = r.get("artworkUrl100") or ""
                return {"album": r["collectionName"], "year": (r.get("releaseDate") or "")[:4],
                        "cover": art.replace("100x100bb", "1200x1200bb")}
    except Exception:
        pass
    try:
        d = net.get_json(f"https://api.deezer.com/search?q={q}&limit=10")
        for r in d.get("data", []):
            alb = r.get("album") or {}
            if ok(r.get("title"), (r.get("artist") or {}).get("name")) and alb.get("title"):
                return {"album": alb["title"], "year": "", "cover": alb.get("cover_xl") or ""}
    except Exception:
        pass
    return None


def fill_missing_album(path, cover_too=True):
    """Look up and write the album (and year / cover when missing) for a file that has none.
    Returns the album written, or '' when nothing was found or the file already had one."""
    t = read_track(path)
    if not t or t.get("album") or not t.get("title"):
        return ""
    hit = lookup_album(t.get("artist"), t.get("title"))
    if not hit:
        return ""
    vals = {"album": hit["album"]}
    if hit.get("year") and not t.get("year"):
        vals["year"] = hit["year"]
    write_tags(path, vals)
    if cover_too and hit.get("cover") and not t.get("cover"):
        try:
            write_cover(path, fetch_bytes(hit["cover"]))
        except Exception:
            pass
    return hit["album"]


def fetch_bytes(url):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": net.APP_UA})
    with urllib.request.urlopen(req, timeout=30, context=net.SSL_CTX) as r:
        return r.read()


# ---------------------------------------------------------------- FLAC -> AIFF (keeps tags + cover)
def flac_to_aiff(flac_path, ffmpeg):
    """Converts a FLAC to AIFF next to it, copies tags + artwork, deletes the FLAC. Returns the new path."""
    from .tools import run_quiet
    src = Path(flac_path)
    dst = src.with_suffix(".aiff")
    n = 2
    while dst.exists():                      # never overwrite another file
        dst = src.with_name(f"{src.stem} ({n}).aiff")
        n += 1
    t = read_track(src) or {}
    # 16-bit / 44.1 kHz: the DJ standard every CDJ and controller plays (sources here are streaming audio,
    # so more bits / a higher rate would only make the file bigger)
    rc, out = run_quiet([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(src),
                         "-map", "0:a", "-c:a", "pcm_s16be", "-ar", "44100", str(dst)], 600)
    if rc != 0 or not dst.exists():
        dst.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg could not make an AIFF: {out[-300:]}")
    write_tags(dst, {k: t.get(k, "") for k in FIELDS})
    cover, _ = read_cover(src)
    if cover:
        write_cover(dst, cover)
    src.unlink(missing_ok=True)
    return str(dst)


# ---------------------------------------------------------------- rekordbox XML (optional, for rekordbox users)
def _location(path):
    p = Path(path).resolve().as_posix()
    if not p.startswith("/"):
        p = "/" + p
    return "file://localhost" + urllib.parse.quote(p, safe="/:")


def rekordbox_xml(playlists, out_path):
    """playlists: {name: [track dicts]}. Writes a rekordbox collection XML (File > Import in rekordbox)."""
    from xml.sax.saxutils import quoteattr
    from . import __version__
    ids, rows = {}, []
    for tracks in playlists.values():
        for t in tracks:
            if t["path"] in ids:
                continue
            tid = len(ids) + 1
            ids[t["path"]] = tid
            kind = {".mp3": "MP3 File", ".m4a": "M4A File", ".aif": "AIFF File", ".aiff": "AIFF File",
                    ".wav": "WAV File", ".flac": "FLAC File"}.get(t["ext"], "Audio File")
            attrs = {"TrackID": tid, "Name": t.get("title") or Path(t["path"]).stem, "Artist": t.get("artist", ""),
                     "Album": t.get("album", ""), "Genre": t.get("genre", ""), "Kind": kind, "Size": t.get("size", 0),
                     "TotalTime": int(round(t.get("length", 0))), "Year": t.get("year", ""),
                     "TrackNumber": t.get("track", "") or 0, "Comments": t.get("comment", ""),
                     "BitRate": int(t.get("bitrate", 0) / 1000), "SampleRate": t.get("sample_rate", 0),
                     "Location": _location(t["path"])}
            rows.append("    <TRACK " + " ".join(f"{k}={quoteattr(str(v))}" for k, v in attrs.items()) + " />")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<DJ_PLAYLISTS Version="1.0.0">',
             f'  <PRODUCT Name="Ultimate DJ Downloader" Version="{__version__}" Company="" />',
             f'  <COLLECTION Entries="{len(rows)}">', *rows, "  </COLLECTION>", "  <PLAYLISTS>",
             f'    <NODE Type="0" Name="ROOT" Count="{len(playlists)}">']
    for name, tracks in playlists.items():
        lines.append(f'      <NODE Name={quoteattr(name)} Type="1" KeyType="0" Entries="{len(tracks)}">')
        lines += [f'        <TRACK Key="{ids[t["path"]]}" />' for t in tracks]
        lines.append("      </NODE>")
    lines += ["    </NODE>", "  </PLAYLISTS>", "</DJ_PLAYLISTS>"]
    Path(out_path).write_text("\n".join(lines) + "\n", "utf-8")
    return len(rows)
