"""The music folder: one tidy archive with the best copy of every song, and a DJ folder of MP3 copies (no UI).

    <music folder>/                            (default: ~/Music/Ultimate DJ - can be an external drive)
        Archive/Artist/Album/01 Title.flac      one master per song: the best quality you have
        DJ copies/Artist/Album/01 Title.mp3     MP3 320 copies for rekordbox / rbxport: made once, never changed
        App data/                               which DJ copy belongs to which master, a copy of the playlists
                                                and settings (so a backup of this one folder has everything)

Upgrading a master (a FLAC replaces a 128 kbps download) only changes the Archive. The DJ copy rekordbox knows
stays where it is, so its cue points and beat grids are kept. Songs you already had in other folders can be
copied in: the originals stay where they are and count as their DJ copies (rekordbox already points at them).
"""

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from .library import AUDIO_EXTS, norm_key, read_cover, read_track, write_cover, write_tags

LOSSLESS = {".flac", ".wav", ".aif", ".aiff"}
TAG_FIELDS = ("title", "artist", "album", "albumartist", "genre", "year", "track", "comment")
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1F]')
_FEAT = re.compile(r"\s*[\(\[]?\b(feat\.?|ft\.?|featuring)\s.*$", re.I)


def default_root():
    return Path.home() / "Music" / "Ultimate DJ"


def clean(s, fallback):
    """A name that is safe as a file / folder name on Windows, macOS and USB sticks."""
    s = re.sub(r"\s+", " ", _BAD.sub("", str(s or ""))).strip().strip(".").strip()
    return s[:80].rstrip(" .") or fallback


def rank(t, fake=False):
    """Higher = better sound. Lossless beats every lossy file; lossy files by bitrate (Opus / AAC count a bit
    more than MP3 at the same bitrate). A file the quality check called fake counts as 128 kbps or less."""
    if not t:
        return 0
    ext = (t.get("ext") or Path(t.get("path", "")).suffix).lower()
    if fake:
        return 100
    if ext in LOSSLESS:
        return 10000 + (t.get("bits") or 16) * 10 + (t.get("sample_rate") or 44100) / 10000
    kb = (t.get("bitrate") or 0) / 1000
    if ext in (".opus", ".ogg"):
        kb *= 1.3
    elif ext in (".m4a", ".aac", ".mp4"):
        kb *= 1.15
    return kb


def is_low(t):
    """Worth upgrading: lossy and under ~256 kbps (YouTube without Premium, old MP3s)."""
    return bool(t) and rank(t) < 230 and (t.get("ext") or "").lower() not in LOSSLESS


def song_key(t):
    k = norm_key(t)
    return k if k and t.get("title") else ""


class MusicFolder:
    def __init__(self, root=None):
        self.root = Path(root) if root else default_root()
        self.keys = {}               # song key -> master path (the archive's masters)
        self.index = {"version": 1, "dj": {}}
        self.trash = lambda p: False  # set by the window (moves a file to the Trash, True when it worked)
        self.load()

    # ------------------------------------------------------------ places
    @property
    def archive(self):
        return self.root / "Archive"

    @property
    def dj(self):
        return self.root / "DJ copies"

    @property
    def data(self):
        return self.root / "App data"

    @property
    def available(self):
        """False when the folder is on a drive that isn't plugged in (a folder that doesn't exist yet but could
        be made - like ~/Music/Ultimate DJ on the first start - is fine)."""
        p = self.root
        while not p.exists():
            if p.parent == p:
                return False
            p = p.parent
        if p == self.root:
            return True
        # macOS / Linux drives mount under /Volumes, /media, /mnt, /run/media: the drive itself must be there
        parts = self.root.parts
        for base in ("/Volumes", "/media", "/mnt", "/run/media"):
            bp = Path(base).parts
            if parts[:len(bp)] == bp and len(parts) > len(bp):
                mount = Path(*parts[:len(bp) + (2 if base in ("/media", "/run/media") else 1)])
                return mount.exists()
        if os.name == "nt":
            return Path(self.root.anchor).exists()
        return True

    def ensure(self):
        for d in (self.archive, self.dj, self.data):
            d.mkdir(parents=True, exist_ok=True)

    def new_incoming(self):
        """A fresh folder for one download run, on the same drive as the archive (so filing is a quick move)."""
        d = self.data / "Incoming" / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def in_archive(self, path):
        return _under(path, self.archive)

    def in_root(self, path):
        return _under(path, self.root)

    # ------------------------------------------------------------ index (which DJ copy belongs to which master)
    def _index_file(self):
        return self.data / "archive.json"

    def load(self):
        try:
            data = json.loads(self._index_file().read_text("utf-8"))
            if isinstance(data.get("dj"), dict):
                self.index = {"version": 1, "dj": data["dj"]}
        except (OSError, ValueError):
            self.index = {"version": 1, "dj": {}}

    def save(self):
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = self._index_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(self.index, indent=1), "utf-8")
            tmp.replace(self._index_file())
        except OSError:
            pass

    def _rel(self, master):
        return Path(master).resolve().relative_to(self.archive.resolve()).as_posix()

    def store(self, path):
        """A path as written in App data: '@/...' inside the music folder (moves with it), else absolute."""
        if _under(path, self.root):
            return "@/" + Path(path).resolve().relative_to(self.root.resolve()).as_posix()
        return str(path)

    def resolve(self, s):
        return str(self.root / s[2:]) if s.startswith("@/") else s

    def dj_of(self, master):
        try:
            s = self.index["dj"].get(self._rel(master))
        except ValueError:
            return None
        return self.resolve(s) if s else None

    def set_dj(self, master, dj_path):
        try:
            rel = self._rel(master)
        except ValueError:
            return
        if dj_path:
            self.index["dj"][rel] = self.store(dj_path)
        else:
            self.index["dj"].pop(rel, None)
        self.save()

    def _moved_master(self, old, new):
        try:
            s = self.index["dj"].pop(self._rel(old), None)
            if s:
                self.index["dj"][self._rel(new)] = s
        except ValueError:
            pass

    # ------------------------------------------------------------ masters
    def learn(self, tracks):
        """Remember the masters (from the Library's last scan: track dicts)."""
        for t in tracks:
            p = t.get("path", "")
            k = song_key(t)
            if k and self.in_archive(p):
                cur = self.keys.get(k)
                if not cur or not Path(cur).exists() or rank(t) > rank(read_track(cur)):
                    self.keys[k] = p

    def master_for(self, t):
        p = self.keys.get(song_key(t))
        return p if p and Path(p).exists() else None

    def plan(self, t, ext=None):
        """Where a song goes: Archive/Album artist/Album/01 Title.ext (compilations: 01 Artist - Title)."""
        artist = (t.get("artist") or "").strip()
        main = _FEAT.sub("", artist).strip() or artist
        folder_artist = clean(t.get("albumartist") or main, "Unknown Artist")
        album = clean(t.get("album"), "Singles")
        title = clean(t.get("title") or Path(t.get("path", "song")).stem, "Unknown")
        m = re.match(r"\s*(\d+)", str(t.get("track") or ""))
        num = int(m.group(1)) if m and 0 < int(m.group(1)) < 1000 else 0
        name = title
        if t.get("albumartist") and main and clean(main, "").lower() != folder_artist.lower():
            name = clean(f"{main} - {title}", title)
        if num:
            name = f"{num:02d} {name}"
        ext = (ext or t.get("ext") or Path(t.get("path", "")).suffix or ".mp3").lower()
        return self.archive / folder_artist / album / (name + ext)

    def file(self, path, fake=False, copy=False, as_is=False):
        """Put a finished download (or with copy=True: a song from another folder) into the archive.
        Returns (archive path, how, replaced master, track dict): how = 'new' | 'upgraded' | 'had'.
        'had' = the archive already has this song at least as good - the new file is dropped (not copied)."""
        path = Path(path)
        t = read_track(path) or {"path": str(path), "ext": path.suffix.lower(), "title": path.stem}
        if as_is:                     # a cut part of a mix: its own file, named as it was, never 'the same song'
            dest = self.plan(dict(t, title=path.stem, track=""), path.suffix)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                dest = _free_name(dest)
            try:
                os.replace(path, dest)
            except OSError:
                shutil.move(str(path), str(dest))
            return str(dest), "new", None, read_track(dest) or dict(t, path=str(dest))
        old = self.master_for(t)
        if old and Path(old).resolve() == path.resolve():
            return old, "had", None, t
        if old:
            if rank(t, fake) <= rank(read_track(old)):
                if not copy:
                    path.unlink(missing_ok=True)
                return old, "had", None, read_track(old) or t
        dest = self.plan(t, path.suffix)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if old:                       # upgrade: the old master goes to the Trash, its DJ copy stays as it is
            if not self.trash(old):   # no Trash here (some Linux setups): keep it in App data/Replaced instead
                keep = self.data / "Replaced" / Path(old).name
                keep.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(old, _free_name(keep) if keep.exists() else keep)
                except OSError:
                    shutil.move(old, str(_free_name(keep) if keep.exists() else keep))
        if dest.exists():
            dest = _free_name(dest)
        if copy:
            shutil.copy2(path, dest)
        else:
            try:
                os.replace(path, dest)
            except OSError:           # another drive
                shutil.move(str(path), str(dest))
        if old:
            self._moved_master(old, dest)
            self.save()
        k = song_key(t)
        if k:
            self.keys[k] = str(dest)
        nt = read_track(dest) or dict(t, path=str(dest))
        return str(dest), ("upgraded" if old else "new"), old, nt

    def clean_incoming(self):
        """Removes per-run download folders left behind (after a crash): only ones a day old with no song in them -
        a folder that still holds audio stays (returns those, so the app can say where they are)."""
        inc = self.data / "Incoming"
        kept = []
        if not inc.is_dir():
            return kept
        for d in inc.iterdir():
            try:
                if not d.is_dir():
                    continue
                if any(f.suffix.lower() in AUDIO_EXTS for f in d.rglob("*")):
                    kept.append(d)
                elif time.time() - d.stat().st_mtime > 86400 or not any(d.iterdir()):
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
        return kept

    # ------------------------------------------------------------ DJ copies
    def make_dj_copy(self, master, ffmpeg):
        """The master's DJ copy (made now if there's none yet): MP3s are copied as they are, everything else
        becomes MP3 320 with the same tags and cover. Files outside the archive are their own DJ copy."""
        master = str(master)
        if not self.in_archive(master):
            return master
        cur = self.dj_of(master)
        if cur and Path(cur).exists():
            return cur
        rel = Path(self._rel(master))
        dest = (self.dj / rel).with_suffix(".mp3")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = _free_name(dest)
        if Path(master).suffix.lower() == ".mp3":
            shutil.copy2(master, dest)
        else:
            to_mp3(master, dest, ffmpeg)
        self.set_dj(master, str(dest))
        return str(dest)

    # ------------------------------------------------------------ songs you already had elsewhere
    def bring_in_plan(self, tracks):
        """tracks: Library dicts of songs outside the music folder. Returns (to copy, already have, bytes):
        the best file of each song that the archive doesn't have as good already."""
        groups = {}
        for t in tracks:
            if self.in_root(t.get("path", "")) or not song_key(t):
                continue
            groups.setdefault(song_key(t), []).append(t)
        todo, have, size = [], [], 0
        for k, ts in groups.items():
            best = max(ts, key=rank)
            cur = self.keys.get(k)
            if cur and Path(cur).exists() and rank(read_track(cur)) >= rank(best):
                have.append(best)
                continue
            todo.append(best)
            size += best.get("size") or 0
        return todo, have, size

    def bring_in(self, todo, have=(), report=None, cancel=lambda: False):
        """Copies the songs in (originals stay). Each original counts as its master's DJ copy, unless the
        master has one already. Returns [(original, master)] for the playlists."""
        moved = []
        for i, t in enumerate(list(todo) + list(have), 1):
            if cancel():
                break
            if report:
                report(i, len(todo) + len(have))
            src = t["path"]
            if not Path(src).exists():
                continue
            try:
                dest, how, _, _ = self.file(src, copy=True)
            except OSError:
                continue
            cur = self.dj_of(dest)
            if not cur or not Path(cur).exists():
                self.set_dj(dest, src)
            moved.append((src, dest))
        self.save()
        return moved

    def old_copies(self):
        """The originals outside the music folder that now only serve as DJ copies (for 'Clean up')."""
        out = []
        for rel, s in self.index["dj"].items():
            p = self.resolve(s)
            if not s.startswith("@/") and Path(p).exists() and (self.archive / rel).exists():
                out.append((str(self.archive / rel), p))
        return out

    def own_dj_copy(self, master, src):
        """A DJ copy inside the music folder for a song whose DJ copy was a file elsewhere (rbxport doesn't know
        that file, so nothing relies on it): the same file, copied. Songs outside the archive go to 'Other'."""
        if self.in_archive(master):
            dest = self.dj / Path(self._rel(master)).with_suffix(Path(src).suffix.lower())
        else:
            dest = self.dj / "Other" / Path(src).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copy2(src, dest)
        if self.in_archive(master):
            self.set_dj(master, str(dest))
        return str(dest)

    def forget_dj(self, master):
        self.set_dj(master, None)

    def space(self):
        """(free bytes, bytes the archive uses) - for 'is there room?' before copying music in."""
        base = self.root if self.root.exists() else self.root.parent
        try:
            free = shutil.disk_usage(base).free
        except OSError:
            free = 0
        return free


def to_mp3(src, dest, ffmpeg, kbps=320):
    """Any audio file -> MP3 (CBR, 44.1 / 48 kHz), then its tags and cover written with mutagen
    (works the same for FLAC, WAV, AIFF, M4A and Opus)."""
    import subprocess
    t = read_track(src) or {}
    sr = t.get("sample_rate") or 44100
    tmp = Path(str(dest) + ".part.mp3")
    a = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-map", "0:a:0", "-vn",
         "-map_metadata", "-1", "-c:a", "libmp3lame", "-b:a", f"{kbps}k"]
    if sr not in (44100, 48000):
        a += ["-ar", "48000" if sr % 48000 == 0 else "44100"]
    a.append(str(tmp))
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(a, capture_output=True, text=True, timeout=900, **kw)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError((r.stderr or "ffmpeg failed").strip()[-200:])
    tmp.replace(dest)
    tags = {k: t.get(k) for k in TAG_FIELDS if t.get(k)}
    if tags:
        try:
            write_tags(dest, tags)
        except Exception:  # noqa: BLE001 - odd source tags: the sound is what matters
            pass
    try:
        cov, _ = read_cover(src)
        if cov:
            write_cover(dest, cov)
    except Exception:  # noqa: BLE001
        pass
    return str(dest)


def _under(path, folder):
    try:
        Path(path).resolve().relative_to(Path(folder).resolve())
        return True
    except (ValueError, OSError):
        return False


def _free_name(p):
    p = Path(p)
    n = 2
    while True:
        q = p.with_name(f"{p.stem} ({n}){p.suffix}")
        if not q.exists():
            return q
        n += 1


def audio_files(folder):
    out = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        out += [os.path.join(dirpath, f) for f in filenames if Path(f).suffix.lower() in AUDIO_EXTS]
    return out
