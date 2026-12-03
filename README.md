# yt-dlp GUI

A Windows + macOS app for downloading from YouTube, SoundCloud, Spotify and TIDAL (via YouTube Music),
and for converting files with ffmpeg. It replaces the original Windows-only PowerShell version.

## For your friends

| | Download | First start |
|---|---|---|
| **Windows** | `yt-dlp-GUI-Setup.exe` | If "Windows protected your PC" appears, click **More info → Run anyway**. |
| **Mac (M1 or newer)** | `yt-dlp-GUI-macOS-arm64.dmg` | Drag the app to Applications. On first open, macOS blocks it: go to **System Settings → Privacy & Security**, scroll down, click **Open Anyway**. |
| **Mac (Intel)** | `yt-dlp-GUI-macOS-intel.dmg` | Same as above. |

On first start the app downloads its helper programs once (yt-dlp, ffmpeg, deno; about 150 MB).
Python does not need to be installed.

**Spotify playlists with more than 100 songs:** Spotify only shows the first 100 publicly. The app tells you
when that happens. Two ways to get all songs:

* In the Spotify desktop app, open the playlist, click a song, press Ctrl+A then Ctrl+C (Mac: Cmd+A, Cmd+C),
  and click **Paste** in the app. Every song link is read (about 8 seconds per 100 songs).
* Export the playlist at exportify.net (log in with Spotify), then click **Open file...** or drop the file on the page.
  CSV exports from TuneMyMusic and Soundiiz work too, for any service, as do text files with one link or
  "Artist - Title" per line.

## Updates

* **yt-dlp** is checked every time the app starts (at most every 3 hours) and updated quietly in the background.
  If a download fails in a way that looks like an old yt-dlp, the app updates it and tries again by itself.
  The previous version is kept, so **Tools & updates → Go back to the previous yt-dlp** can undo a bad update.
* **ffmpeg / deno** rarely need updates. Use the buttons in **Tools & updates**.
* **The app itself:** `APP_REPO` in `ytdlp_gui/__init__.py` points to `JohnFunk2200/ultimate-dj-downloader`. The app
  shows "New version X available" in the sidebar whenever a newer GitHub Release exists.

The tools are kept outside the app, in a folder in the user's profile:

* Windows: `%LOCALAPPDATA%\yt-dlp-gui\tools`
* macOS: `~/Library/Application Support/yt-dlp-gui/tools`

Logs are stored in the same `yt-dlp-gui` folder, and settings in `%APPDATA%\yt-dlp-gui` (Windows) or the same folder
(macOS). On Windows, the settings from the old PowerShell version are picked up automatically.

## Look, intro and music

* Four looks: **Hacker** (default), **Blade Runner**, **Y2K Webcore** and **Classic**. Click **LOOK** (top right) to
  see previews; picking one restarts the app with it. Each look has its own painted background, fonts, buttons and
  a sidebar music visualizer.
* One **Download** page: paste or drop anything in the bar at the top; the page switches to the right service's
  settings by itself (the YouTube / SoundCloud / Spotify / TIDAL buttons show a service's settings directly).
* The boot intro can be turned off in the same menu. A click or any key skips it.
* **Background music:** put the track in `ytdlp_gui/assets/music/` (MP3, FLAC, WAV or OGG) and it is built into the app.
  Users can mute it, change the volume, or pick their own track from the music button.
* Fonts: VT323 and JetBrains Mono (SIL Open Font License, see `ytdlp_gui/assets/fonts`).

## TIDAL key (whole playlists instead of a few songs)

TIDAL playlists, albums and tracks are read through TIDAL's official API, which has no song limit.
This needs a free developer key from developer.tidal.com (Dashboard → create an app → Client ID + Client Secret).
Without a key the app falls back to TIDAL's public page, which shows only part of a playlist.

* **Running from source:** put the key in `tidal_credentials.json` next to `run.py`:
  `{"client_id": "...", "client_secret": "..."}`. This file is excluded from git.
* **Builds:** `packaging/build.py` puts the key into the app. It reads `tidal_credentials.json`, or the
  `TIDAL_CLIENT_ID` / `TIDAL_CLIENT_SECRET` environment variables. On GitHub, add both as repository secrets
  (Settings → Secrets and variables → Actions). The key never ends up in the code on GitHub, but someone
  determined could dig it out of the built app.
* **A user's own key:** a `tidal_credentials.json` in the settings folder (`%APPDATA%\yt-dlp-gui` or
  `~/Library/Application Support/yt-dlp-gui`) takes priority over the built-in key.

## Run from source

```
python -m venv .venv
.venv\Scripts\activate          (Windows)   |   source .venv/bin/activate   (Mac)
pip install -r requirements.txt
python run.py
```

## Build the installers

**Easiest (builds Windows and Mac without needing a Mac):** put this folder in a GitHub repository, then

* Actions tab → **Build** → **Run workflow**. The files appear under the run's *Artifacts*, or
* create a version tag to also publish a GitHub Release with all three files:
  `git tag v3.0.0` then `git push --tags`. Bump `__version__` in `ytdlp_gui/__init__.py` first.

**On your own computer** (it builds only for the system you're on):

```
pip install -r requirements-build.txt
python packaging/build.py
```

On Windows this makes `dist/yt-dlp-GUI-Setup.exe` if [Inno Setup 6](https://jrsoftware.org/isdl.php) is installed,
otherwise `dist/yt-dlp-GUI-Windows.zip`. On a Mac it makes `dist/yt-dlp-GUI-macOS-<arch>.dmg`.

## Removing the security warnings (optional, paid)

* **macOS ($99/year, Apple Developer Program):** set `MACOS_SIGN_IDENTITY` to your "Developer ID Application" certificate
  name before building, then notarize the .dmg with `xcrun notarytool submit … --wait` and `xcrun stapler staple`.
  After that the app opens normally.
* **Windows (about $10/month, Azure Trusted Signing):** sign `yt-dlp-GUI-Setup.exe` and `yt-dlp GUI.exe` with `signtool`.
  The SmartScreen warning fades once the signed app has been downloaded enough times.

## Notes

* **Browser login (cookies):** on a Mac, Chrome asks for Keychain access. Safari needs Full Disk Access for the app.
  Firefox works best on both systems.
* **Project layout:** `ytdlp_gui/` is the app, `packaging/` holds the build scripts and installer recipe,
  and `.github/workflows/build.yml` is the automatic build.
