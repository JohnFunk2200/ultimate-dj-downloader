"""Downloads, updates and locates the helper programs (yt-dlp, ffmpeg/ffprobe, deno).

They live in the user's own folder (see paths.TOOLS_DIR), outside the app itself, so they can be
replaced at any time without admin rights and without touching a signed .app / installed .exe.
Everything here is blocking - call it from a worker thread.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path

from . import net
from .paths import IS_MAC, IS_WIN, TOOLS_DIR

EXE = ".exe" if IS_WIN else ""
STATE_FILE = TOOLS_DIR / "state.json"


class ToolError(Exception):
    pass


# ---------------------------------------------------------------- platform
def arch() -> str:
    m = platform.machine().lower()
    if IS_MAC and m == "x86_64":
        # An Intel build running on Apple Silicon (Rosetta) still gets native arm64 tools
        rc, out = run_quiet(["sysctl", "-n", "sysctl.proc_translated"], 5)
        if out.strip() == "1":
            return "arm64"
    return "arm64" if m in ("arm64", "aarch64") else "x64"


def run_quiet(cmd, timeout=60):
    """Run a command without a console window; returns (exit_code, stdout+stderr)."""
    kw = {}
    if IS_WIN:
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        p = subprocess.run([str(c) for c in cmd], capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, **kw)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)


def _make_runnable(p: Path) -> None:
    if not IS_WIN:
        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if IS_MAC:
        run_quiet(["xattr", "-d", "com.apple.quarantine", str(p)], 10)


# ---------------------------------------------------------------- locating
FFMPEG_DIR = TOOLS_DIR / "ffmpeg"   # ffmpeg + ffprobe (+ their DLLs on Windows) in their own folder


YTDLP_DIR = TOOLS_DIR / "yt-dlp"     # yt-dlp's "folder" build: starts ~2.5x faster than the single-file one


def _ytdlp_exe(folder: Path) -> Path:
    """The launcher inside a yt-dlp folder build (yt-dlp.exe / yt-dlp_macos / yt-dlp_linux...)."""
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.is_file() and f.name.startswith("yt-dlp") and (f.suffix.lower() == ".exe" if IS_WIN else not f.suffix):
                return f
    return folder / ("yt-dlp.exe" if IS_WIN else ("yt-dlp_macos" if IS_MAC else "yt-dlp_linux"))


SOCKSEEK_DIR = TOOLS_DIR / "sockseek"  # Soulseek downloader (github.com/fiso64/sockseek), only fetched when used


def managed(name: str) -> Path:
    if name in ("ffmpeg", "ffprobe"):
        return FFMPEG_DIR / (name + EXE)
    if name == "sockseek":
        return SOCKSEEK_DIR / ("sockseek" + EXE)
    if name == "yt-dlp":
        return _ytdlp_exe(YTDLP_DIR)
    return TOOLS_DIR / (name + EXE)


def find(name: str):
    """Our own copy first, then one the user installed themselves (Homebrew, winget...)."""
    p = managed(name)
    if p.is_file():
        return str(p)
    return shutil.which(name)


def missing() -> list:
    out = []
    if not managed("yt-dlp").is_file():     # must be ours, so it can be kept up to date
        out.append("yt-dlp")
    if not (find("ffmpeg") and find("ffprobe")):
        out.append("ffmpeg")
    if not find("deno"):
        out.append("deno")
    return out


def version(name: str) -> str:
    exe = find(name)
    if not exe:
        return ""
    flag = "-version" if name in ("ffmpeg", "ffprobe") else "--version"
    rc, out = run_quiet([exe, flag], 60)
    if rc != 0 or not out.strip():
        return ""
    first = out.strip().splitlines()[0]
    if name == "yt-dlp":
        return first.strip()
    parts = first.split()
    if name in ("ffmpeg", "ffprobe") and len(parts) >= 3:
        return parts[2]
    if name == "sockseek":
        return first.strip()
    if name == "deno" and len(parts) >= 2:
        return parts[1]
    return first


def parse_ver(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


# ---------------------------------------------------------------- state (last update check)
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text("utf-8"))
    except Exception:
        return {}


def save_state(**kw) -> None:
    s = load_state()
    s.update(kw)
    try:
        STATE_FILE.write_text(json.dumps(s, indent=2), "utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- yt-dlp
def _ytdlp_asset() -> str:
    if IS_WIN:
        return "yt-dlp_win_arm64.zip" if arch() == "arm64" else "yt-dlp_win.zip"
    if IS_MAC:
        return "yt-dlp_macos.zip"     # universal (Intel + Apple Silicon)
    return "yt-dlp_linux_aarch64.zip" if arch() == "arm64" else "yt-dlp_linux.zip"


def latest_ytdlp() -> str:
    return net.get_json("https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest")["tag_name"]


def ytdlp_update_available():
    """Returns (installed, latest, newer?)."""
    cur = version("yt-dlp")
    new = latest_ytdlp()
    save_state(last_check=time.time())
    return cur, new, (not cur) or parse_ver(new) > parse_ver(cur)


def _unzip_with_modes(zpath: Path, dest: Path) -> None:
    """Extract a zip and keep the files' "executable" flags (Python's zipfile drops them)."""
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            target = dest / info.filename
            if not str(target.resolve()).startswith(str(dest.resolve())):
                raise ToolError("Unsafe path in the yt-dlp download")
            z.extract(info, dest)
            mode = (info.external_attr >> 16) & 0o777
            if mode and not IS_WIN and not info.is_dir():
                os.chmod(target, mode)


def install_ytdlp(progress=None, tag: str = "") -> str:
    """Download yt-dlp (folder build), check its SHA-256, test it, then swap it in.
    The previous version is kept next to it as a backup ("yt-dlp.old")."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    tag = tag or latest_ytdlp()
    asset = _ytdlp_asset()
    base = f"https://github.com/yt-dlp/yt-dlp/releases/download/{tag}/"
    expected = ""
    for line in net.get_text(base + "SHA2-256SUMS", net.APP_UA).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == asset:
            expected = parts[0].lower()
    zpath = TOOLS_DIR / "yt-dlp.download.zip"
    new = TOOLS_DIR / "yt-dlp.new"
    shutil.rmtree(new, ignore_errors=True)
    try:
        net.download(base + asset, zpath, (lambda d, t: progress("yt-dlp", d, t)) if progress else None)
        if expected and hashlib.sha256(zpath.read_bytes()).hexdigest() != expected:
            raise ToolError("The yt-dlp download was damaged (checksum mismatch). Try again.")
        if progress:
            progress("Unpacking yt-dlp", 0, 0)
        _unzip_with_modes(zpath, new)
        exe = _ytdlp_exe(new)
        _make_runnable(exe)
        if IS_MAC:
            run_quiet(["xattr", "-dr", "com.apple.quarantine", str(new)], 30)
        if progress:
            progress("Testing yt-dlp", 0, 0)
        rc, out = run_quiet([exe, "--version"], 180)
        if rc != 0:
            raise ToolError(f"The new yt-dlp would not start - kept the old one.\n{out[-400:]}")
        old = TOOLS_DIR / "yt-dlp.old"
        if YTDLP_DIR.is_file():
            # Single-file yt-dlp from v3.0. On macOS/Linux it has the same name as the new folder (EXE is "").
            YTDLP_DIR.unlink()
        if YTDLP_DIR.exists():
            if old.is_file():
                old.unlink()
            shutil.rmtree(old, ignore_errors=True)
            os.replace(YTDLP_DIR, old)
        os.replace(new, YTDLP_DIR)
        for legacy in (TOOLS_DIR / f"yt-dlp{EXE}", TOOLS_DIR / f"yt-dlp.old{EXE}"):   # single-file builds of v3.0
            # Without .exe these names are the yt-dlp folder and its backup, so only ever delete plain files
            if legacy.is_file():
                legacy.unlink()
    finally:
        zpath.unlink(missing_ok=True)
        shutil.rmtree(new, ignore_errors=True)
    save_state(last_check=time.time())
    return out.strip().splitlines()[0]


def has_backup() -> bool:
    return _ytdlp_exe(TOOLS_DIR / "yt-dlp.old").is_file()


def rollback_ytdlp() -> str:
    old, swap = TOOLS_DIR / "yt-dlp.old", TOOLS_DIR / "yt-dlp.swap"
    if not has_backup():
        raise ToolError("There is no previous yt-dlp version to go back to.")
    shutil.rmtree(swap, ignore_errors=True)
    if YTDLP_DIR.exists():
        os.replace(YTDLP_DIR, swap)
    os.replace(old, YTDLP_DIR)
    if swap.exists():
        os.replace(swap, old)
    return version("yt-dlp")


# ---------------------------------------------------------------- ffmpeg + ffprobe
def _extract(archive: Path, wanted: dict) -> None:
    """wanted = {basename_in_archive: destination Path}. Picks those files out of a zip / tar.xz."""
    found = set()
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                base = info.filename.rsplit("/", 1)[-1]
                if base in wanted and not info.is_dir():
                    with z.open(info) as src, open(wanted[base], "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    found.add(base)
    else:
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                base = m.name.rsplit("/", 1)[-1]
                if base in wanted and m.isfile():
                    with t.extractfile(m) as src, open(wanted[base], "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    found.add(base)
    lost = set(wanted) - found
    if lost:
        raise ToolError(f"{', '.join(sorted(lost))} not found in the download")


def install_ffmpeg(progress=None) -> str:
    """Windows/Linux: yt-dlp's FFmpeg builds (Windows = 'shared' build: half the download, needs its DLLs).
    macOS: static builds from ffmpeg.martin-riedl.de (Intel or Apple Silicon)."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    tmpdir = TOOLS_DIR / "ffmpeg.download"
    newdir = TOOLS_DIR / "ffmpeg.new"
    for d in (tmpdir, newdir):
        shutil.rmtree(d, ignore_errors=True)
    tmpdir.mkdir()
    newdir.mkdir()
    try:
        if IS_MAC:
            a = "arm64" if arch() == "arm64" else "amd64"
            for name in ("ffmpeg", "ffprobe"):
                zpath = tmpdir / f"{name}.zip"
                err = None
                for channel in ("release", "snapshot"):   # arm64 sometimes only has snapshot builds
                    try:
                        net.download(f"https://ffmpeg.martin-riedl.de/redirect/latest/macos/{a}/{channel}/{name}.zip",
                                     zpath, (lambda d, t, n=name: progress(n, d, t)) if progress else None)
                        err = None
                        break
                    except Exception as e:
                        err = e
                if err:
                    raise ToolError(f"Could not download {name}: {err}")
                _extract(zpath, {name: newdir / name})
        else:
            if IS_WIN:
                asset = f"ffmpeg-master-latest-{'winarm64' if arch() == 'arm64' else 'win64'}-gpl-shared.zip"
            else:
                asset = f"ffmpeg-master-latest-{'linuxarm64' if arch() == 'arm64' else 'linux64'}-gpl.tar.xz"
            apath = tmpdir / asset
            net.download("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/" + asset,
                         apath, (lambda d, t: progress("ffmpeg", d, t)) if progress else None)
            if progress:
                progress("Unpacking ffmpeg", 0, 0)
            wanted = {"ffmpeg" + EXE: newdir / ("ffmpeg" + EXE), "ffprobe" + EXE: newdir / ("ffprobe" + EXE)}
            if IS_WIN:
                with zipfile.ZipFile(apath) as z:
                    for n in z.namelist():
                        if "/bin/" in n and n.lower().endswith(".dll"):
                            base = n.rsplit("/", 1)[-1]
                            wanted[base] = newdir / base
            _extract(apath, wanted)
        for name in ("ffmpeg", "ffprobe"):
            _make_runnable(newdir / (name + EXE))
        rc, out = run_quiet([newdir / ("ffmpeg" + EXE), "-version"], 60)
        if rc != 0:
            raise ToolError("The downloaded ffmpeg would not start.\n" + out[-300:])
        shutil.rmtree(FFMPEG_DIR, ignore_errors=True)
        os.replace(newdir, FFMPEG_DIR)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        shutil.rmtree(newdir, ignore_errors=True)
    return version("ffmpeg")


# ---------------------------------------------------------------- deno (JavaScript runtime yt-dlp uses for YouTube)
def install_deno(progress=None) -> str:
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    if IS_WIN:
        triple = "x86_64-pc-windows-msvc"
    elif IS_MAC:
        triple = "aarch64-apple-darwin" if arch() == "arm64" else "x86_64-apple-darwin"
    else:
        triple = "aarch64-unknown-linux-gnu" if arch() == "arm64" else "x86_64-unknown-linux-gnu"
    zpath = TOOLS_DIR / "deno.download.zip"
    tmp = TOOLS_DIR / f"deno.new{EXE}"
    try:
        net.download(f"https://github.com/denoland/deno/releases/latest/download/deno-{triple}.zip",
                     zpath, (lambda d, t: progress("deno", d, t)) if progress else None)
        _extract(zpath, {"deno" + EXE: tmp})
        _make_runnable(tmp)
        os.replace(tmp, managed("deno"))
    finally:
        zpath.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return version("deno")


# ---------------------------------------------------------------- sockseek (Soulseek), optional
SOCKSEEK_API = "https://api.github.com/repos/fiso64/sockseek/releases/latest"


def _sockseek_asset(tag: str) -> str:
    ver = tag.lstrip("v")
    if IS_WIN:
        return f"sockseek_{ver}_win-x64.zip"           # also runs on Windows on ARM (x64 emulation)
    if IS_MAC:
        return f"sockseek_{ver}_osx-{'arm64' if arch() == 'arm64' else 'x64'}.tar.gz"
    return f"sockseek_{ver}_linux-{'arm' if arch() == 'arm64' else 'x64'}.tar.gz"


def latest_sockseek() -> str:
    return net.get_json(SOCKSEEK_API)["tag_name"]


def _sign_for_mac(p: Path) -> None:
    """Apple Silicon only runs signed programs. Builds made on Linux/Windows can lack even the free
    'ad-hoc' signature, so add one when the program doesn't already pass the check."""
    if IS_MAC:
        rc, _ = run_quiet(["codesign", "-v", str(p)], 20)
        if rc != 0:
            run_quiet(["codesign", "--force", "--sign", "-", str(p)], 60)


def install_sockseek(progress=None, tag: str = "") -> str:
    """Download sockseek for this system, test it, then swap it in."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    tag = tag or latest_sockseek()
    asset = _sockseek_asset(tag)
    apath = TOOLS_DIR / ("sockseek.download" + (".zip" if asset.endswith(".zip") else ".tar.gz"))
    newdir = TOOLS_DIR / "sockseek.new"
    shutil.rmtree(newdir, ignore_errors=True)
    newdir.mkdir()
    try:
        net.download(f"https://github.com/fiso64/sockseek/releases/download/{tag}/{asset}", apath,
                     (lambda d, t: progress("sockseek", d, t)) if progress else None)
        if progress:
            progress("Unpacking sockseek", 0, 0)
        exe = newdir / ("sockseek" + EXE)
        _extract(apath, {"sockseek" + EXE: exe})
        _make_runnable(exe)
        _sign_for_mac(exe)
        rc, out = run_quiet([exe, "--version"], 120)
        if rc != 0:
            raise ToolError("The downloaded sockseek would not start.\n" + out[-300:])
        shutil.rmtree(SOCKSEEK_DIR, ignore_errors=True)
        os.replace(newdir, SOCKSEEK_DIR)
    finally:
        apath.unlink(missing_ok=True)
        shutil.rmtree(newdir, ignore_errors=True)
    return version("sockseek")


INSTALLERS = {"yt-dlp": install_ytdlp, "ffmpeg": install_ffmpeg, "deno": install_deno, "sockseek": install_sockseek}


def tool_env() -> dict:
    """Environment for child processes: our tools folder first on PATH (yt-dlp finds ffmpeg + deno there)."""
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(TOOLS_DIR), str(FFMPEG_DIR), env.get("PATH", "")])
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env
