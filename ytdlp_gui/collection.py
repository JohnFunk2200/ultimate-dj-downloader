"""The listening side of the Library, without any Qt: albums and artists grouped from the Library index,
the play queue (Up Next, shuffle, repeat) and playlists. Kept plain so it is easy to test."""

import json
import os
import random
import re
import time
import uuid
from collections import Counter
from pathlib import Path

UNKNOWN_ALBUM = "Unknown Album"
VARIOUS = "Various Artists"

_FEAT = re.compile(r"\s*[\(\[]?\s*\b(?:featuring|feat\.?|ft\.?)(?=[\s.]|$).*$", re.I)
_SPLIT = re.compile(r"\s*(?:,|;|/|\s+x\s+|\s+vs\.?\s+|\s+&\s+)\s*", re.I)


def strip_feat(artist):
    """'Drake feat. Rihanna' -> 'Drake'."""
    a = (artist or "").strip()
    return _FEAT.sub("", a).strip() or a


def sort_key(s):
    """Sort like a music app: case-insensitive, 'The Beatles' under B."""
    s = (s or "").strip().lower()
    return s[4:] if s.startswith("the ") else s


def track_no(t):
    try:
        return int(str(t.get("track") or "0").split("/")[0] or 0)
    except ValueError:
        return 0


def main_artists(tracks):
    """{path: the artist a song is filed under}. Featured artists are dropped, and 'A, B' / 'A & B' / 'A x B'
    count as A - but only when A also has songs of their own, so band names like 'Earth, Wind & Fire' or
    'Simon & Garfunkel' stay whole."""
    base = {t["path"]: strip_feat(t.get("artist")) for t in tracks}
    known = {b.lower() for b in base.values() if b}
    out = {}
    for path, b in base.items():
        parts = _SPLIT.split(b) if b else [b]
        out[path] = parts[0] if len(parts) > 1 and parts[0].lower() in known else b
    return out


def _common(values):
    vals = [v for v in values if v]
    return Counter(vals).most_common(1)[0][0] if vals else ""


class Album:
    __slots__ = ("key", "title", "artist", "year", "genre", "tracks", "added", "cover", "length", "various")

    def __init__(self, tracks, artist, various=False):
        self.tracks = sorted(tracks, key=lambda t: (track_no(t) == 0, track_no(t), sort_key(t.get("title"))))
        self.title = _common(t.get("album", "").strip() for t in tracks) or UNKNOWN_ALBUM
        self.artist = artist or "Unknown Artist"
        self.various = various
        self.year = _common(str(t.get("year") or "")[:4] for t in tracks)
        self.genre = _common(t.get("genre", "") for t in tracks)
        self.added = max((t.get("added") or 0) for t in tracks)
        self.cover = next((t for t in self.tracks if t.get("cover")), self.tracks[0])
        self.length = sum(float(t.get("length") or 0) for t in tracks)
        self.key = f"{self.title.lower()}\x1f{self.artist.lower()}"

    @property
    def unknown(self):
        return self.title == UNKNOWN_ALBUM


class Collection:
    """Everything the Listening page browses, built from the Library's track dicts."""

    def __init__(self, tracks=(), hidden=()):
        self.tracks = list(tracks)
        self.by_path = {t["path"]: t for t in list(hidden) + self.tracks}   # hidden doubles still play in playlists
        self.artist_of = main_artists(self.tracks)
        self.albums = []
        self.artists = {}                 # lower name -> {"name", "albums": [(Album, [tracks of this artist])]}
        self._group()

    def _group(self):
        by_name = {}
        for t in self.tracks:
            by_name.setdefault((t.get("album") or "").strip().lower(), []).append(t)
        for name, ts in by_name.items():
            if name:
                ts = self._by_album_artist(ts)            # the album artist tag decides first
                if not ts:
                    continue
            groups = {}
            for t in ts:
                groups.setdefault(self.artist_of[t["path"]].lower(), []).append(t)
            if not name or len(groups) == 1:
                for g in groups.values():
                    self.albums.append(Album(g, _common(self.artist_of[t["path"]] for t in g)))
                continue
            top, n = Counter(self.artist_of[t["path"]] for t in ts).most_common(1)[0]
            if len(groups) >= 3 and n * 2 <= len(ts):
                self.albums.append(Album(ts, VARIOUS, various=True))       # a compilation
            elif self._one_release(ts):
                self.albums.append(Album(ts, top))        # one release with guests ('Immortal': MJ + Jackson 5)
            else:
                for g in groups.values():                 # the same name, different albums ('Greatest Hits')
                    self.albums.append(Album(g, _common(self.artist_of[t["path"]] for t in g)))
        self.albums.sort(key=lambda a: (sort_key(a.artist), a.unknown, sort_key(a.title)))
        self.album_by_path = {t["path"]: a for a in self.albums for t in a.tracks}
        for a in self.albums:
            mine = {}
            for t in a.tracks:
                mine.setdefault(self.artist_of[t["path"]].lower() or "unknown artist", []).append(t)
            for low, ts in mine.items():
                e = self.artists.setdefault(low, {"name": "", "names": [], "albums": []})
                e["names"].extend(self.artist_of[t["path"]] or "Unknown Artist" for t in ts)
                e["albums"].append((a, ts))
        for e in self.artists.values():
            e["name"] = _common(e["names"])
            e["albums"].sort(key=lambda x: (x[0].unknown, -(int(x[0].year) if x[0].year.isdigit() else 0),
                                            sort_key(x[0].title)))
            e["count"] = sum(len(ts) for _, ts in e["albums"])
            del e["names"]

    def _by_album_artist(self, ts):
        """Songs with an album artist tag form that artist's album ('Various Artists' = a compilation). Returns
        the songs without one."""
        by_aa, rest = {}, []
        for t in ts:
            aa = strip_feat(t.get("albumartist") or "")
            if aa:
                by_aa.setdefault(aa.lower(), []).append(t)
            else:
                rest.append(t)
        for low, g in by_aa.items():
            various = low in ("various artists", "various", "va", "v.a.", "v/a")
            artist = _common(strip_feat(t.get("albumartist")) for t in g)
            # songs of the same album without the tag join in when they don't clash (same track number)
            taken = {track_no(t) for t in g if track_no(t)}
            same = [t for t in rest if track_no(t) and track_no(t) not in taken and
                    (self.artist_of[t["path"]].lower() == low or various or Path(t["path"]).parent in
                     {Path(x["path"]).parent for x in g})]
            if len(by_aa) == 1 and same:
                g = g + same
                rest = [t for t in rest if t not in same]
            self.albums.append(Album(g, VARIOUS if various else artist, various=various))
        return rest

    @staticmethod
    def _one_release(ts):
        """Songs with the same album name but different artists: one release (a soundtrack, an album with guest
        acts) when their track numbers don't clash - or, without numbers, when they sit in one folder."""
        nums = [track_no(t) for t in ts]
        if all(nums):
            return len(set(nums)) == len(nums)
        folders = {Path(t["path"]).parent for t in ts}
        nz = [x for x in nums if x]
        years = {str(t.get("year") or "")[:4] for t in ts if t.get("year")}
        return len(folders) == 1 and len(set(nz)) == len(nz) and len(years) <= 1

    def artist_list(self):
        return sorted(self.artists.values(), key=lambda e: sort_key(e["name"]))

    def recently_added(self):
        return sorted(self.albums, key=lambda a: -a.added)

    def songs(self):
        return sorted(self.tracks, key=lambda t: (sort_key(t.get("title") or Path(t["path"]).stem),
                                                  sort_key(t.get("artist"))))

    def album_of(self, track):
        return self.album_by_path.get(track["path"]) if track else None

    def search(self, q):
        """(artists, albums, songs) whose names contain every word of q."""
        words = q.lower().split()
        if not words:
            return [], [], []
        hit = lambda s: all(w in s.lower() for w in words)  # noqa: E731
        arts = [e for e in self.artist_list() if hit(e["name"])]
        albs = [a for a in self.albums if not a.unknown and hit(f"{a.title} {a.artist}")]
        songs = [t for t in self.songs() if hit(" ".join((t.get("title", ""), t.get("artist", ""), t.get("album", ""),
                                                           Path(t["path"]).stem)))]
        return arts, albs, songs


# ---------------------------------------------------------------- play queue
class PlayQueue:
    """What plays next, like Apple Music:
    - the context: the list you started playing from (an album, a playlist, all songs...)
    - 'Play Next' / 'Add to Queue' songs, which play before the rest of the context
    - shuffle (mixes the rest of the context), repeat off / all / one
    Positions are indexes into the context, so the same song can be in a playlist twice."""

    REPEATS = ("off", "all", "one")

    def __init__(self, rnd=None):
        self.rnd = rnd or random.Random()
        self.context, self.order, self.pos = [], [], -1
        self.user = []                       # queued by hand
        self.current, self.from_user = None, False
        self.history = []                    # (path, pos, from_user) of the songs before
        self.shuffle, self.repeat = False, "off"
        self.source = ""

    # -- starting
    def start(self, paths, index=0, source="", shuffle=None):
        """Play paths[index] (index None = a random one when shuffling, else the first). Returns the path."""
        self.context = list(paths)
        self.source = source
        if shuffle is not None:
            self.shuffle = shuffle
        if not self.context:
            self.current, self.pos, self.order = None, -1, []
            return None
        if index is None:
            index = self.rnd.randrange(len(self.context)) if self.shuffle else 0
        index = max(0, min(index, len(self.context) - 1))
        if self.current:
            self.history.append((self.current, self.pos, self.from_user))
        self._reorder(index)
        self.current, self.from_user = self.context[index], False
        return self.current

    def _reorder(self, cur):
        """Play order with context index cur at self.pos."""
        if self.shuffle:
            rest = [i for i in range(len(self.context)) if i != cur]
            self.rnd.shuffle(rest)
            self.order, self.pos = [cur] + rest, 0
        else:
            self.order, self.pos = list(range(len(self.context))), cur

    # -- moving
    def next(self, auto=False):
        """The next song (None = the end). auto: the song ended by itself (repeat one replays it)."""
        if auto and self.repeat == "one" and self.current:
            return self.current
        if self.current:
            self.history.append((self.current, self.pos, self.from_user))
            del self.history[:-500]
        if self.user:
            self.current, self.from_user = self.user.pop(0), True
            return self.current
        if self.pos + 1 < len(self.order):
            self.pos += 1
        elif self.repeat in ("all", "one") and self.order:
            if self.shuffle:
                self.rnd.shuffle(self.order)
            self.pos = 0
        else:
            self.current, self.from_user = None, False
            self.pos = len(self.order)
            return None
        self.current, self.from_user = self.context[self.order[self.pos]], False
        return self.current

    def prev(self):
        """The song before (the same one again at the very start)."""
        if self.history:
            if self.from_user and self.current:
                self.user.insert(0, self.current)                # it comes up again on Next
            self.current, self.pos, self.from_user = self.history.pop()
            return self.current
        if not self.from_user and self.pos > 0:
            self.pos -= 1
            self.current = self.context[self.order[self.pos]]
        return self.current

    def stop(self):
        if self.current:
            self.history.append((self.current, self.pos, self.from_user))
        self.current, self.from_user = None, False

    # -- Up Next
    def play_next(self, paths):
        self.user[0:0] = list(paths)

    def add(self, paths):
        self.user.extend(paths)

    def upcoming(self):
        """(queued by hand, rest of the context)."""
        rest = [self.context[i] for i in self.order[self.pos + 1:]] if self.order else []
        return list(self.user), rest

    def jump(self, section, i):
        """Play item i of the Up Next list (section 'user' or 'context'); the songs above it are skipped."""
        if self.current:
            self.history.append((self.current, self.pos, self.from_user))
        if section == "user" and 0 <= i < len(self.user):
            self.current, self.from_user = self.user[i], True
            del self.user[:i + 1]
        elif section == "context" and 0 <= self.pos + 1 + i < len(self.order):
            self.user.clear()
            self.pos += 1 + i
            self.current, self.from_user = self.context[self.order[self.pos]], False
        return self.current

    def remove(self, section, i):
        if section == "user" and 0 <= i < len(self.user):
            del self.user[i]
        elif section == "context" and 0 <= self.pos + 1 + i < len(self.order):
            del self.order[self.pos + 1 + i]

    def move_user(self, frm, to):
        if 0 <= frm < len(self.user):
            p = self.user.pop(frm)
            self.user.insert(max(0, min(to, len(self.user))), p)

    def clear_upcoming(self):
        self.user.clear()
        if self.order:
            del self.order[self.pos + 1:]

    # -- modes
    def set_shuffle(self, on):
        if on == self.shuffle:
            return
        self.shuffle = on
        if not self.order:
            return
        cur = self.order[self.pos] if 0 <= self.pos < len(self.order) else 0
        self._reorder(cur)                   # off: carry on in album / list order from the current song

    def cycle_repeat(self):
        self.repeat = self.REPEATS[(self.REPEATS.index(self.repeat) + 1) % 3]
        return self.repeat

    def path_moved(self, old, new):
        sw = lambda p: new if p == old else p  # noqa: E731
        self.context = [sw(p) for p in self.context]
        self.user = [sw(p) for p in self.user]
        self.history = [(sw(p), i, u) for p, i, u in self.history]
        self.current = sw(self.current)


# ---------------------------------------------------------------- playlists
class Playlists:
    """Your playlists, kept in a small JSON file next to the settings: [{id, name, paths, created}] (downloaded ones
    also remember source / service / updated). Songs in the music folder are stored relative to it ('@/Archive/...')
    so the playlists keep working when the folder moves (another drive, another computer); a copy is kept in the
    music folder's 'App data' for backups. 'missing:Artist - Title' = a song of a downloaded playlist that
    wasn't found."""

    def __init__(self, file, root=None, mirror=None):
        self.file = Path(file)
        self.root, self.mirror = (str(Path(root)) if root else None), (Path(mirror) if mirror else None)
        self.items = []
        self.load()

    def set_root(self, root, mirror=None):
        self.root, self.mirror = (str(Path(root)) if root else None), (Path(mirror) if mirror else None)
        self.load()

    def _out(self, p):
        r = self.root
        if r and p.startswith(r + os.sep):
            return "@/" + Path(p[len(r) + 1:]).as_posix()
        return p

    def _in(self, p):
        if p.startswith("@/") and self.root:
            return str(Path(self.root) / p[2:])
        return p

    def load(self):
        data = None
        for f in (self.file, self.mirror):      # the mirror in the music folder: a new computer / reinstall
            if f is None:
                continue
            try:
                data = json.loads(f.read_text("utf-8"))
                break
            except (OSError, ValueError):
                continue
        self.items = [p for p in (data or {}).get("playlists", []) if isinstance(p, dict) and p.get("id")]
        for p in self.items:
            p["paths"] = [self._in(x) for x in p.get("paths") or [] if isinstance(x, str)]

    def save(self):
        out = [dict(p, paths=[self._out(x) for x in p["paths"]]) for p in self.items]
        text = json.dumps({"version": 1, "playlists": out}, indent=1)
        for f in (self.file, self.mirror):
            if f is None or (f is self.mirror and not Path(self.root or "").is_dir()):
                continue
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(text, "utf-8")
                tmp.replace(f)
            except OSError:
                pass

    def by_source(self, source):
        return next((p for p in self.items if source and p.get("source") == source), None)

    def get(self, pid):
        return next((p for p in self.items if p["id"] == pid), None)

    def unique_name(self, base="New Playlist"):
        names = {p["name"].lower() for p in self.items}
        if base.lower() not in names:
            return base
        n = 2
        while f"{base} {n}".lower() in names:
            n += 1
        return f"{base} {n}"

    def create(self, name="", paths=()):
        p = {"id": uuid.uuid4().hex[:12], "name": self.unique_name(name.strip() or "New Playlist"),
             "paths": list(paths), "created": time.time()}
        self.items.append(p)
        self.save()
        return p

    def add(self, pid, paths, at=None):
        p = self.get(pid)
        if p is None:
            return 0
        paths = list(paths)
        if at is None or not 0 <= at <= len(p["paths"]):
            p["paths"].extend(paths)
        else:
            p["paths"][at:at] = paths
        self.save()
        return len(paths)

    def remove_rows(self, pid, rows):
        p = self.get(pid)
        if p:
            for r in sorted(set(rows), reverse=True):
                if 0 <= r < len(p["paths"]):
                    del p["paths"][r]
            self.save()

    def move_rows(self, pid, rows, to):
        """Move the songs at rows so they sit where row `to` was (drag and drop)."""
        p = self.get(pid)
        if not p:
            return
        rows = sorted(r for r in set(rows) if 0 <= r < len(p["paths"]))
        moving = [p["paths"][r] for r in rows]
        to -= sum(1 for r in rows if r < to)
        for r in reversed(rows):
            del p["paths"][r]
        to = max(0, min(to, len(p["paths"])))
        p["paths"][to:to] = moving
        self.save()

    def rename(self, pid, name):
        p = self.get(pid)
        if p and name.strip() and name.strip() != p["name"]:
            p["name"] = self.unique_name(name.strip())
            self.save()

    def delete(self, pid):
        self.items = [p for p in self.items if p["id"] != pid]
        self.save()

    def path_moved(self, old, new):
        changed = False
        for p in self.items:
            if old in p["paths"]:
                p["paths"] = [new if x == old else x for x in p["paths"]]
                changed = True
        if changed:
            self.save()
