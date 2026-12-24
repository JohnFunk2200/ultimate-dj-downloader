"""Soulseek through sockseek (github.com/fiso64/sockseek): one run for a whole list of songs.

The app writes the songs that still need a file to a small CSV (artist, title, album, length) and runs sockseek
once for all of them: one Soulseek login, searches spaced out the way the network likes (sockseek's default of
34 searches per 220 s avoids the server's 30-minute bans). Files land in a temporary folder named by CSV row
("2.flac", "3.mp3"...), so every file maps back to its song; the app then moves, renames and tags them.

sockseek prints one JSON line per event with --progress-json; the ones used here:
  {"type": "search_start",   "data": {"artist", "title"}}
  {"type": "download_start", "data": {"artist", "title", "username", "filename", "size", "extension"}}
  {"type": "track_state",    "data": {"artist", "title", "lifecycleState": "Terminal",
                                      "terminalOutcome": "Succeeded" | "Failed" | ..., "failureReason",
                                      "downloadPath", "bitRate", "extension", "username"}}
"""

import csv
import json
import os
import re
from pathlib import Path

from .paths import CONFIG_DIR
from .services import to_float

CONF = CONFIG_DIR / "sockseek.conf"

QUALITY = {
    "FLAC first, then MP3 320  (recommended)": ["--pref-format", "flac,mp3", "--pref-min-bitrate", "320",
                                                "--min-bitrate", "192"],
    "MP3 320 first  (smaller files)": ["--pref-format", "mp3", "--pref-min-bitrate", "320", "--min-bitrate", "192"],
    "FLAC only": ["--format", "flac"],
    "Whatever is there  (fastest)": ["--pref-format", "flac,mp3"],
}


def has_login(prefs) -> bool:
    return bool(prefs.get("SlskUser")) and bool(prefs.get("SlskPass"))


def read_config():
    """(user, password) from sockseek.conf, or ('', ''). Versions before 3.2.1 forgot the login after a restart,
    but this file kept it."""
    try:
        vals = {k.strip(): v.strip() for k, v in (line.split("=", 1) for line in CONF.read_text("utf-8").splitlines()
                                                  if "=" in line)}
        return vals.get("username", ""), vals.get("password", "")
    except (OSError, ValueError):
        return "", ""


_WORDS = ("crate", "digger", "vinyl", "needle", "groove", "bassline", "tape", "deck", "loop", "echo", "dub",
          "tempo", "fader", "booth", "warehouse", "lowend", "basement", "afterhours", "sunrise", "selector")


def make_account():
    """A new Soulseek account: a made-up name like 'vinylbooth4821' and a strong random password. Soulseek
    creates the account the first time it logs in, so nothing needs signing up."""
    import secrets
    r = secrets.SystemRandom()
    a, b = r.sample(_WORDS, 2)
    return f"{a}{b}{r.randint(1000, 9999)}", secrets.token_urlsafe(14)


def write_config(user: str, password: str) -> Path:
    """Login for sockseek, readable only by this user (never put on the command line, where other
    programs could see it)."""
    CONF.parent.mkdir(parents=True, exist_ok=True)
    text = f"username = {user}\npassword = {password}\n"
    fd = os.open(str(CONF), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        os.chmod(CONF, 0o600)
    except OSError:
        pass
    return CONF


def clean_title(title: str) -> str:
    """'Song - Remastered 2011' -> 'Song' (Soulseek file names rarely carry those parts)."""
    t = re.sub(r"\s+-\s+.*\b(remaster(ed)?|mono|stereo|single version|radio edit)\b.*$", "", title or "", flags=re.I)
    return t.strip() or (title or "").strip()


def first_artists(artist: str) -> str:
    """Only the main artist: Soulseek folder and file names rarely list the featured ones."""
    return re.split(r",\s*|\s+&\s+|\s+(?:feat\.?|ft\.?|featuring|x|vs\.?)\s+", (artist or "").strip(), flags=re.I)[0].strip()


def write_list(tracks, path) -> dict:
    """CSV for sockseek. Returns {row number: track}; row 1 is the header, so songs start at 2."""
    rows = {}
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Artist", "Title", "Album", "Length"])
        for i, tr in enumerate(tracks):
            d = to_float(tr.dur)
            w.writerow([first_artists(tr.artist), clean_title(tr.title), tr.album or "", str(round(d)) if d > 0 else ""])
            rows[i + 2] = tr
    return rows


def pick_of(item):
    """The file the check found ({'user', 'file'}) - downloaded straight away later, without searching again."""
    user = ((item or {}).get("User") or {}).get("Username") or ""
    name = ((item or {}).get("File") or {}).get("Filename") or ""
    return {"user": user, "file": name} if user and name and '"' not in name and '"' not in user else None


def write_links(tracks, path) -> dict:
    """A list file of the exact files the check found (slsk://user/path). Returns {line number: track}."""
    rows, lines = {}, []
    for tr in tracks:
        p = tr.slsk_pick or {}
        lines.append(f'"slsk://{p.get("user")}/{p.get("file")}"')
        rows[len(lines)] = tr
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


def link_args(list_file, out_dir, port=0) -> list:
    a = [str(list_file), "--input-type", "list", "--config", str(CONF), "-o", str(out_dir), "--name-format", "{line}",
         "--no-write-index", "--no-skip-existing", "--progress-json", "--no-progress", "--max-retries", "2"]
    if port:
        a += ["--listen-port", str(int(port))]
    return a


HARDER = ["--desperate", "--search-timeout", "15000"]   # 2nd try for songs with no result: looser + longer
CHECK_ONLY = ["--print", "json"]                         # search, print the matching files, download nothing


def args(list_csv, out_dir, quality, port=0, extra=()) -> list:
    a = [str(list_csv), "--input-type", "csv", "--config", str(CONF), "-o", str(out_dir),
         "--name-format", "{row}", "--no-write-index", "--no-skip-existing", "--progress-json", "--no-progress",
         "--remove-ft", "--length-tol", "5", "--pref-length-tol", "2", "--search-timeout", "8000"]
    a += list(quality or QUALITY["FLAC first, then MP3 320  (recommended)"])
    if port:
        a += ["--listen-port", str(int(port))]
    a += list(extra)
    if "--search-timeout" in extra:                      # the later value wins, but keep the line tidy
        i = a.index("--search-timeout")
        del a[i:i + 2]
    return a


def write_album(path, artist, album, count) -> None:
    """A one-row CSV that sockseek reads as an album job (no title = album): it downloads one whole folder with at
    least `count` songs (the same rip, the same quality)."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["artist", "title", "album", "trackcount"])
        w.writerow([first_artists(artist) or artist, "", album, f"{max(1, int(count))}+"])


def album_args(list_csv, out_dir, quality, port=0) -> list:
    """Like args(), but files keep the folder's own names (rows don't map to songs in an album job)."""
    a = args(list_csv, out_dir, quality, port)
    i = a.index("--name-format")
    del a[i:i + 2]
    return a


def loose(s) -> str:
    """For matching a file of an album folder to a song of the tracklist: lower case, no 'feat.', no '01 - '."""
    s = re.sub(r"^\s*\d{1,3}\s*[-._)]?\s+", "", str(s or ""))
    s = re.sub(r"\((feat|ft|with)[^)]*\)|\[(feat|ft)[^\]]*\]|\s(feat|ft)\.?\s.*$", "", s, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def is_login_error(text: str) -> bool:
    return bool(re.search(r"login failed|rejected login|INVALIDPASS|INVALIDUSERNAME|invalid (user|pass)", text or "", re.I))


def parse_results(line: str):
    """--print json: one JSON list of matching files per song, in list order (best first). -> list or None"""
    s = line.strip()
    if not s.startswith("["):
        return None
    try:
        v = json.loads(s)
    except ValueError:
        return None
    return v if isinstance(v, list) else None


def describe_result(item) -> tuple:
    """(quality, 'file name  (user)') for the Source / Match columns."""
    f = (item or {}).get("File") or {}
    user = ((item or {}).get("User") or {}).get("Username") or ""
    name = (f.get("Filename") or "").replace("\\", "/").split("/")[-1]
    ext = name.rsplit(".", 1)[-1].upper() if "." in name else ""
    if ext in ("FLAC", "WAV", "AIFF", "AIF", "ALAC"):
        bits = f.get("BitDepth")
        q = f"{ext} {bits}-bit" if bits else ext
    else:
        q = f"{ext} {f.get('Bitrate')} kbps" if f.get("Bitrate") else ext
    return q, f"{name}  ({user})" if user else name


def parse(line: str):
    """(type, data) for a JSON event line, else None."""
    s = line.strip()
    if not s.startswith("{"):
        return None
    try:
        ev = json.loads(s)
    except ValueError:
        return None
    if not isinstance(ev, dict) or "type" not in ev:
        return None
    return ev["type"], ev.get("data") or {}


def row_of(download_path: str):
    """'/x/.soulseek-1a2b/7.flac' -> 7"""
    stem = Path(download_path or "").stem
    return int(stem) if stem.isdigit() else None


def key(artist, title) -> str:
    """Loose match key for sockseek's events (it strips "feat." parts from titles before searching)."""
    t = re.sub(r"\((feat|ft|with)[^)]*\)|\[(feat|ft)[^\]]*\]|\s(feat|ft)\.?\s.*$", "", clean_title(title), flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", f"{first_artists(artist)} {t}".lower()).strip()


def describe(data) -> str:
    """'FLAC from someuser' / 'MP3 320 kbps from someuser'"""
    ext = (data.get("extension") or "").lstrip(".").upper()
    br = data.get("bitRate") or 0
    q = ext if ext in ("FLAC", "WAV", "AIFF", "AIF", "ALAC") or not br else f"{ext} {br} kbps"
    user = data.get("username") or ""
    return f"{q} from {user}" if user else q


LOGIN_WORDS = re.compile(r"login|log in|logged|credential|password|connect|timed? ?out|banned", re.I)
