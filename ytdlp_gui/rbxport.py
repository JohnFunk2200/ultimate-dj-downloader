"""rbxport (rbxport.com, github.com/chrisle/rbxport): a free, open-source DJ library manager that analyses tracks
(BPM, grid, key) and writes USB sticks for Pioneer CDJs without rekordbox. It is a separate app: this module
finds it, installs it for you (its own signed download, from download.rbxport.com) and, on a Mac, hands it a
playlist through AppleScript - the app's documented way for other programs to drive it.

What "Send to rbxport" does (Mac):
  1. the playlist's songs get their DJ copies (MP3 320 in <music folder>/DJ, made once - see archive.py)
  2. rbxport imports the 'DJ copies' folder (songs it already has aren't added twice) and analyses the new
     ones; the playlist its folder import makes is removed again. Only that folder is ever imported, so no
     playlist of yours can clash with it
  3. a playlist with the same name and order is made in rbxport (or updated, the second time)
  4. optional: rbxport writes that playlist to a USB stick
rbxport won't change its library while rekordbox runs, and its 'Library Protection' (on by default) is turned
off for the few seconds this takes, then back on.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import net
from .paths import TEMP_DIR

FEED = "https://download.rbxport.com/latest.json"
BASE = "https://download.rbxport.com"
IS_MAC, IS_WIN = sys.platform == "darwin", sys.platform == "win32"


def find_app(pref=""):
    """The rbxport app (.app on a Mac, rbxport.exe on Windows), or ''."""
    cands = [pref] if pref else []
    if IS_MAC:
        cands += ["/Applications/rbxport.app", str(Path.home() / "Applications" / "rbxport.app"),
                  "/Applications/RBXport.app"]
    elif IS_WIN:
        for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env)
            if base:
                cands += [str(Path(base) / n / "rbxport.exe") for n in ("rbxport", "RBXport", "Programs\\rbxport")]
    else:
        cands += [shutil.which("rbxport") or ""]
    return next((c for c in cands if c and Path(c).exists()), "")


def _platform():
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if IS_MAC:
        return ("darwin-aarch64" if arm else "darwin-x86_64"), ".dmg"
    if IS_WIN:
        return "windows-x86_64", "-setup.exe"
    return "", ""


def latest():
    """(version, download url) of the current stable rbxport for this computer."""
    plat, suffix = _platform()
    if not plat:
        raise RuntimeError("rbxport's installer is for Mac and Windows here - on Linux see rbxport.com")
    feed = net.get_json(FEED)
    ver = str(feed.get("version") or "").lstrip("v")
    dl = (feed.get("downloads") or {}).get(plat) or {}
    url = dl.get("url") if isinstance(dl, dict) else ""
    if not url:
        if not ver:
            raise RuntimeError("rbxport's download page didn't say which version is current")
        url = f"{BASE}/rbxport-{ver}-{plat}{suffix}"
    return ver, url


def install(report=None):
    """Downloads and installs rbxport. Mac: into Applications (yours if the main one isn't writable).
    Windows: runs rbxport's own installer. Returns the app's path."""
    ver, url = latest()
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    dest = TEMP_DIR / url.rsplit("/", 1)[-1]
    net.download(url, dest, progress=(lambda d, t: report(d, t)) if report else None)
    if IS_MAC:
        mnt = TEMP_DIR / f"rbxport-dmg-{int(time.time())}"
        mnt.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-quiet", "-mountpoint", str(mnt), str(dest)],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise RuntimeError(f"could not open the rbxport download: {r.stderr.strip()[-200:]}")
        try:
            app = next((p for p in mnt.iterdir() if p.suffix == ".app"), None)
            if not app:
                raise RuntimeError("the rbxport download has no app inside")
            target_dir = Path("/Applications")
            if not os.access(target_dir, os.W_OK):
                target_dir = Path.home() / "Applications"
                target_dir.mkdir(exist_ok=True)
            target = target_dir / app.name
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            r = subprocess.run(["ditto", str(app), str(target)], capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                raise RuntimeError(f"could not copy rbxport to {target_dir}: {r.stderr.strip()[-200:]}")
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", str(mnt)], capture_output=True, timeout=120)
            dest.unlink(missing_ok=True)
        return str(target)
    if IS_WIN:
        subprocess.run([str(dest)], timeout=1800)       # rbxport's installer (it shows its own window)
        dest.unlink(missing_ok=True)
        app = find_app()
        if not app:
            raise RuntimeError("the rbxport installer finished, but rbxport wasn't found - was it cancelled?")
        return app
    raise RuntimeError("no installer for this system")


def open_app(app):
    if IS_MAC:
        subprocess.Popen(["open", app])
    else:
        subprocess.Popen([app], cwd=str(Path(app).parent))


# ---------------------------------------------------------------- AppleScript (Mac)
def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _osa(script, timeout=60):
    r = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        msg = (r.stderr or "").strip()
        if "-1743" in msg or "Not authorized" in msg:
            msg = ("macOS didn't allow the app to control rbxport. Allow it in System Settings > Privacy & Security "
                   "> Automation > Ultimate DJ Downloader > rbxport, then try again.")
        elif "-600" in msg or "isn't running" in msg:
            msg = "rbxport didn't start - open it once by hand, then try again."
        raise RuntimeError(msg.split("execution error: ")[-1][:400] or "rbxport didn't answer")
    return r.stdout.strip()


def devices():
    """Names of the USB sticks / drives rbxport can write to (Mac)."""
    out = _osa('tell application "rbxport" to get name of every device', timeout=60)
    return [d.strip() for d in out.split(", ") if d.strip()]


def missing(paths):
    """Which of these files rbxport doesn't have in its collection yet (Mac)."""
    if not paths:
        return []
    items = "{" + ", ".join(_q(p) for p in paths) + "}"
    out = _osa(f"""
tell application "rbxport"
    set wanted to {items}
    set found to {{}}
    repeat with p in wanted
        if not (exists (first track whose location is (POSIX file (contents of p)))) then set end of found to (contents of p)
    end repeat
end tell
set AppleScript's text item delimiters to linefeed
return found as text
""", timeout=300)
    return [x for x in out.splitlines() if x.strip()]


def send_playlist(name, paths, folders, old_id="", device="", timeout=1800):
    """Makes (or updates) the playlist `name` in rbxport with these files, in this order. folders: what to import
    for files rbxport doesn't have yet. Returns rbxport's id for the playlist (keep it for next time)."""
    items = "{" + ", ".join(_q(p) for p in paths) + "}"
    dirs = "{" + ", ".join(_q(d) for d in folders) + "}"
    export = ""
    if device:
        export = f"""
        with timeout of {timeout} seconds
            export pl to device {_q(device)}
        end timeout"""
    script = f"""
tell application "rbxport"
    if rekordbox running then error "Quit rekordbox first - rbxport can't change the library while rekordbox is open."
    set wanted to {items}
    set folders to {dirs}
    set prot to value of setting "advanced.protectLibrary"
    if prot then set value of setting "advanced.protectLibrary" to false
    try
        set need to {{}}
        repeat with p in wanted
            if not (exists (first track whose location is (POSIX file (contents of p)))) then set end of need to (contents of p)
        end repeat
        if (count of need) > 0 then
            set oldids to id of every playlist
            repeat with f in folders
                import (POSIX file (contents of f))
            end repeat
            set waited to 0
            repeat
                set remaining to 0
                repeat with p in need
                    if not (exists (first track whose location is (POSIX file (contents of p)))) then set remaining to remaining + 1
                end repeat
                if remaining = 0 then exit repeat
                if waited > {timeout} then error "rbxport is still importing - try again when its status bar is done."
                delay 2
                set waited to waited + 2
            end repeat
            repeat with pid in (id of every playlist)
                if oldids does not contain (contents of pid) then delete playlist id (contents of pid)
            end repeat
        end if
        set pl to missing value
        if {_q(old_id)} is not "" then
            if exists playlist id {_q(old_id)} then set pl to playlist id {_q(old_id)}
        end if
        if pl is missing value then
            set pl to make new playlist with properties {{name:{_q(name)}}}
        else
            set n to count of tracks of pl
            if n > 0 then remove (every track of pl) from pl
        end if
        repeat with p in wanted
            add (first track whose location is (POSIX file (contents of p))) to pl
        end repeat{export}
        set newid to id of pl
    on error msg
        if prot then set value of setting "advanced.protectLibrary" to true
        error msg
    end try
    if prot then set value of setting "advanced.protectLibrary" to true
    return newid
end tell
"""
    return _osa(script, timeout=timeout + 300)
