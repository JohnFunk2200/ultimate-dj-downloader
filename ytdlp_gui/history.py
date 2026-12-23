"""Downloaded: one entry per download (a link, an album, a search) - where it went and what happened to each song.

Kept in the app's settings folder, so it is the same list in both modes ('Keep a library' and 'Just download')."""

import json
import time
import uuid
from pathlib import Path

from .paths import CONFIG_DIR

HISTORY_FILE = CONFIG_DIR / "downloaded.json"
KEEP = 400

# what happened to one song -> (short text, color name)
WHAT = {
    "new": ("New", "Success"), "upgraded": ("Upgraded", "Accent"), "had": ("You had it", "Sub"),
    "copied": ("Copied from your music", "Sub"), "skipped": ("Skipped", "Muted"), "missing": ("Not found", "Danger"),
    "failed": ("Download failed", "Danger"), "look": ("Downloaded - check it", "Warn"),
    "fake": ("Downloaded - fake quality", "Danger"), "done": ("Downloaded", "Success"),
}


class History:
    def __init__(self, file=None):
        self.file = Path(file or HISTORY_FILE)
        self.items = []
        self.load()

    def load(self):
        try:
            data = json.loads(self.file.read_text("utf-8"))
            self.items = [e for e in data.get("items", []) if isinstance(e, dict) and e.get("id")]
        except (OSError, ValueError, AttributeError):
            self.items = []

    def save(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "items": self.items[:KEEP]}, indent=1), "utf-8")
            tmp.replace(self.file)
        except OSError:
            pass

    def add(self, entry):
        entry = dict(entry)
        entry.setdefault("id", uuid.uuid4().hex[:12])
        entry.setdefault("when", time.time())
        # the same link again (Update, Get the new songs): the newest run replaces the older one at the top,
        # but keeps the songs the older run got
        url = entry.get("url") or ""
        old = next((e for e in self.items if url and e.get("url") == url and e.get("dest") == entry.get("dest")), None)
        if old is not None:
            self.items.remove(old)
            if entry.get("songs") is not None and old.get("songs"):
                have = {s.get("t") for s in entry["songs"]}
                entry["songs"] += [s for s in old["songs"] if s.get("t") not in have and s.get("w") != "missing"]
            entry["first"] = old.get("first") or old.get("when")
        self.items.insert(0, entry)
        del self.items[KEEP:]
        self.save()
        return entry

    def get(self, hid):
        return next((e for e in self.items if e.get("id") == hid), None)

    def remove(self, hid):
        self.items = [e for e in self.items if e.get("id") != hid]
        self.save()

    def clear(self):
        self.items = []
        self.save()

    def path_moved(self, old, new):
        changed = False
        for e in self.items:
            for s in e.get("songs") or []:
                if s.get("p") == old:
                    s["p"] = new
                    changed = True
        if changed:
            self.save()


def counts(entry):
    n = {}
    for s in entry.get("songs") or []:
        w = s.get("w") or "done"
        n[w] = n.get(w, 0) + 1
    return n


def summary(entry):
    """'16 new · 4 you had · 1 not found' for one download."""
    n = counts(entry)
    parts = []
    got = n.get("new", 0) + n.get("done", 0)
    if got:
        parts.append(f"{got} new" if entry.get("dest") == "library" else f"{got} downloaded")
    if n.get("upgraded"):
        parts.append(f"{n['upgraded']} upgraded")
    if n.get("look") or n.get("fake"):
        parts.append(f"{n.get('look', 0) + n.get('fake', 0)} to check")
    if n.get("had"):
        parts.append(f"{n['had']} you had")
    if n.get("copied"):
        parts.append(f"{n['copied']} copied from your music")
    if n.get("skipped"):
        parts.append(f"{n['skipped']} skipped")
    if n.get("missing"):
        parts.append(f"{n['missing']} not found")
    if n.get("failed"):
        parts.append(f"{n['failed']} failed")
    return " \u00b7 ".join(parts) or entry.get("status") or ""


def when_text(ts):
    """'Today 14:02', 'Yesterday', '18 Dec', '18 Dec 2025'."""
    import datetime as dt
    d = dt.datetime.fromtimestamp(ts or 0)
    now = dt.datetime.now()
    if d.date() == now.date():
        return f"Today {d:%H:%M}"
    if (now.date() - d.date()).days == 1:
        return "Yesterday"
    if d.year == now.year:
        return f"{d.day} {d:%b}"
    return f"{d.day} {d:%b %Y}"


def group_of(ts):
    import datetime as dt
    d = dt.datetime.fromtimestamp(ts or 0).date()
    today = dt.date.today()
    if d == today:
        return "Today"
    if (today - d).days < 7:
        return "This week"
    if d.year == today.year and d.month == today.month:
        return "This month"
    return "Earlier"
