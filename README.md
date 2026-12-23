# yt-dlp GUI

A Windows + macOS app for downloading from YouTube, SoundCloud, Spotify and TIDAL (via YouTube Music or Soulseek),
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

* Two looks: **Space** (dark, default) - a calm nebula with soft glowing glass panels - and **Y2K Webcore** (light).
  The **LIGHT / DARK** button (top right) switches between them and restarts the app. Each look has its own painted
  background, fonts, buttons, intro and sidebar music visualizer. Space's visualizer works like the old iTunes one
  (Magnetosphere): glowing particles orbit invisible charges that listen to the bass, mids and highs, leaving light
  trails. (Older settings with the removed Hacker, Blade Runner or Classic looks open in Space.)
  Louder music makes the charges circle a little faster and pull a little harder.
* In Space the background drifts slowly forward through the stars, with a shooting star now and then (every
  18-45 s). It only moves while the app is the active window; turn it off in the music menu ("Moving space
  background").
* While a Library track is loaded, a small player with the track's cover art sits under the visualizer: pause,
  skip and scrub from any page; click the cover or title for the Now Playing screen. Timeline and volume bars jump
  to wherever you click.
* One **Download** page: paste or drop anything in the bar at the top and the options change to fit that link (the
  line under the bar says what's loaded: "SoundCloud set - Night Drive - 24 songs"). No tabs: a job running on
  another link shows as a small chip there instead. **Recent** has the last 15 links and albums. Typing a name
  instead of a link searches (see *Search by name*). A long download that finishes while you're in another app
  bounces the Dock icon / flashes the taskbar and shows a notification.
* The boot intro can be turned off in the music menu. A click or any key skips it.
* **Background music:** one track per look in `ytdlp_gui/assets/music/` (`space.mp3`, `y2k.mp3`), built into the app.
  Users can mute it, change the volume, or pick their own track for each look from the music button.
* **Welcome screen** on the first start (and once after updating to 3.3): pick the look, where the music folder
  goes, and a pointer to the Guide.
* Fonts: Orbitron, Varela Round, Silkscreen and JetBrains Mono (SIL Open Font License, see `ytdlp_gui/assets/fonts`).

## Music folder

Songs go into one folder (default `~/Music/Ultimate DJ`; an external drive is fine - when it isn't plugged in the
app says so instead of saving elsewhere). **Music to > Change...** on the Download page moves it.

* **Archive/** - `Artist / Album / 01 Title.ext`, **one master per song**: the best quality you have. A download of
  a song you already have at least as good is dropped; a better one replaces the old file (to the Trash).
  Playlists and tracks with an album get their real track numbers; playlist positions are never written as
  track numbers (the playlist keeps the order).
* **DJ copies/** - MP3 320 copies (MP3s copied as they are), made the first time a song is exported to rekordbox
  or sent to rbxport, and **never changed afterwards** - an upgraded master doesn't touch them, so cue points and
  beat grids stay.
* **App data/** - which DJ copy belongs to which master, a copy of the playlists (paths stored relative to the music
  folder, so they survive a move to another drive or computer) and the per-run download folders.

**Library > Music folder** (top right): open / move it, **Copy in music from other folders** (the best copy of each
song is copied in; the originals stay and count as the DJ copies rekordbox already uses; shows the space it needs
first), **Clean up the old folders** (afterwards: originals to the Trash), **Upgrade low-quality songs** (everything
under 256 kbps looked up on Soulseek; a better file replaces the master, the DJ copy stays) and **Find duplicates**.
The Library always shows the archive (never the DJ copies), plus any other folders you add.

## Playlists, rekordbox and rbxport

* A downloaded **playlist** (Spotify / TIDAL playlist, SoundCloud set, YouTube playlist) becomes a playlist in
  Library > Listening with the same name and order. Songs you already had are in it; songs that weren't found show
  greyed out. **Update** on the playlist reads the link again, downloads only what's new (songs you have are skipped)
  and tries the missing ones again. Albums and search results don't make playlists (they're in Albums anyway).
* The playlist's **...** menu: **Send to rbxport**, **Export to rekordbox (XML)** (with the DJ copies), **Export as
  folder** (the songs copied into one folder in playlist order, optionally MP3 320, with an M3U inside) and **Export
  as M3U**.
* **Send to rbxport**: [rbxport](https://rbxport.com) (open source, GPL) analyses songs and writes Pioneer USB sticks
  without rekordbox. It's a separate app; the app installs it with one click from rbxport's own download server.
  On a Mac the app drives it through rbxport's documented AppleScript interface: it imports the *DJ copies* folder
  (songs rbxport already has aren't added twice; the playlist the folder import makes is removed again), makes or
  updates the playlist, and can write it to a USB stick. rbxport's Library Protection is turned off for those
  seconds and back on, and it refuses while rekordbox runs. On Windows (rbxport has no scripting there) the app
  opens rbxport and the DJ copies folder to drag in.

## Search by name

Type an artist, song or album in the bar instead of a link: songs and albums come from Deezer's public catalog
(iTunes as a fallback), with real tags, track numbers, ISRC and covers. The chosen songs become a list on the
Spotify page and are found on Soulseek / YouTube Music as set under *Find the songs on*. **Download the album** asks
sockseek for **one whole album folder** first (a CSV album row: the same rip and quality for every song), matches its
files to the tracklist by title and length, and finds the gaps song by song. Spotify / TIDAL album links do the same.

## Guide (in the app)

**Guide** in the sidebar explains, in plain words, how to use the app and what you get: the sound quality of each
source (YouTube, YouTube Premium, SoundCloud, Soulseek), the YouTube login and its risks, VPNs, how Soulseek works,
and which settings to use. The small **?** buttons next to the YouTube login, *Find the songs on* and Soulseek
settings open it at the right section.

## Library: Tags & sorting and Listening

The switch at the top of the Library page has two views. **Tags & sorting** (opens first) is the tag editor: search,
filters, tags and cover art written into the files, renaming, rekordbox export. **Listening** plays your music the way
Apple Music / iTunes does:

* **Recently Added, Artists, Albums, Songs** and a search box (title, artist, album). Albums are grouped from the tags;
  an album with many different artists becomes a "Various Artists" compilation, and "feat." guests don't split an
  artist. Songs without an album tag sit under "Unknown Album" - **Look up their albums** (or right-click on the
  Tags & sorting page -> **Fill in missing albums**) finds them in the iTunes / Deezer catalogs and writes the album,
  plus the year and cover art when those are missing too.
* **Playlists**: New Playlist (type the name right away), drag songs or whole albums onto a playlist in the sidebar,
  drag to reorder inside it, Delete removes. Downloaded playlists appear by themselves (see above). Kept in
  `playlists.json` in the settings folder, with a copy in the music folder's App data.
* The timeline in the player bar and on Now Playing is the song's **waveform** (the part played in color); click or
  drag anywhere on it.
* **Up Next** (the list button, top right): Play Next / Add to Queue from any right-click menu, drag to reorder,
  double-click to jump. **Shuffle** and **Repeat** (off / all / one) are remembered.
* **Now Playing**: click the cover in the player bar (or the sidebar mini player) for the big cover, the controls and
  the visualizer filling the page.
* Space plays / pauses, Ctrl/Cmd+F searches. Songs can also be dragged out into rekordbox or Finder / Explorer.

Soulseek downloads keep the album tag from the file when the playlist doesn't know it (Spotify playlists don't), and
when neither has one the album is looked up online.

## Cut a part of a long video or mix

On the YouTube page, **Only a part** takes a start and an end time (`90`, `1:30`, `1:02:30` or `1h2m30s`; leave the
start empty for 0:00, the end empty for "to the end"). Only that part is downloaded (yt-dlp `--download-sections`),
cut to the exact second, and the file name gets `(part 1.02.30-1.10.00)` so several parts of one video don't overwrite
each other.

## Soulseek (Spotify / TIDAL lists, playlist files, SoundCloud)

Under **Find the songs on**, pick **Soulseek, then YouTube Music** or **Soulseek only**. On the SoundCloud page,
**Find the songs on** decides how Soulseek is used: *locked tracks from Soulseek, then YouTube Music* (default:
only Go+ / label tracks SoundCloud only previews), *Soulseek first* (every track; SoundCloud's own file when
Soulseek doesn't have it), *locked tracks from YouTube Music* or *SoundCloud only*. The app then:

* downloads [sockseek](https://github.com/fiso64/sockseek) once (about 45 MB, Tools & updates shows it) and makes a
  Soulseek account by itself the first time (a made-up name like "vinylbooth4821" and a random password - Soulseek
  creates accounts on their first login). It is kept and reused; to use your own, enter it under
  **Soulseek login...**. The login is kept in the app's settings folder only, never on the command line.
* looks up every song in one sockseek run by artist, title and length, preferring **FLAC first, then MP3 320**
  (or MP3 320 first / FLAC only / anything). Searches are spaced out the way Soulseek likes, so big lists take a while.
  Songs with no result get a second, harder try (looser search, longer wait).
* **Check** searches Soulseek too, without downloading: each song shows what Soulseek has (e.g. "FLAC 16-bit",
  the file and the user). With "Soulseek, then YouTube Music", the songs Soulseek doesn't have are then checked on
  YouTube Music.
* A wrong Soulseek password stops the run right away, says so and opens the login box; the song list stays as it
  was, so just press the button again. ("INVALIDPASS" means the user name exists with another password - pick a
  new name to make a new account. If the app made the name itself, it just makes a new one.)
* moves, renames and tags the files like the YouTube ones (Spotify / TIDAL tags + cover), keeps their own format
  (FLAC / MP3; AIFF mode turns FLAC into AIFF), and runs the real-quality check below on each one.
* sends what Soulseek doesn't have on to YouTube Music / YouTube (or lists it as not found).

sockseek doesn't share files. Many Soulseek users only upload to people who share, so share a folder with a normal
Soulseek client (SoulseekQt, Nicotine+) as well - with the same account, but not while the app downloads: Soulseek
allows one login per name, and the server disconnects the other one. Behind a VPN, enter the VPN's forwarded port in
**Soulseek login...**.
Only download music you are allowed to.

## YouTube says "confirm you're not a bot"

YouTube sometimes refuses to open videos for yt-dlp while its search still works - most often behind a VPN.
Check then still finds the song from the search list (marked "quality unknown") and says "YouTube blocked N
look-up(s)"; the log names the reason. Turn the VPN off for the download, or pick your browser under **Browser
login** so yt-dlp uses your YouTube login - any Google account gets past the bot check (a spare one is safest);
Premium only adds 256 kbps.

## Cutting on a Mac (FFmpeg 9)

Cutting a part makes yt-dlp hand the download to ffmpeg. FFmpeg 9 checks HTTPS certificates by default, and the
static Mac / Linux builds can't find the system's certificate list, so it failed with "certificate verify failed".
The app now passes certifi's list (`--downloader-args "ffmpeg_i:-ca_file ..."`); checking stays on.

## Real-quality check

Lossy files (MP3, AAC) lose their highest frequencies at a fixed point, and that point gives the real bitrate away
(128 kbps ~16 kHz, 192 kbps ~19 kHz, 320 kbps ~20 kHz). The app looks at the spectrum of 30 seconds of each Soulseek
download and flags a FLAC or "320 kbps" file that was really made from a smaller file. For any files: right-click them
on the Library page -> **Check real quality**. Old or quiet recordings can lack treble anyway, so it is a strong hint,
not proof.

## Skip songs you already have

**Skip songs I already have** (Spotify / TIDAL / SoundCloud) skips a song when it is anywhere in your Library (the
music folder and the folders on the Library page, as of its last scan) with the same artist and title. "feat."
guests (in the artist or the title) and "Remastered" don't count. A skipped song still goes in the playlist.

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

* **Release:** raise `__version__` in `ytdlp_gui/__init__.py` (e.g. 3.1.0 → 3.1.1) and push to `main`. GitHub then
  builds all three files and publishes the GitHub Release with the tag `v3.1.1` by itself (about 10 minutes).
  Pushes that don't change the version build nothing. Pushing a version tag by hand (`git tag v3.2.0`,
  `git push --tags`) still works too.
* **Test build, no release:** Actions tab → **Build** → **Run workflow**. The files appear under the run's *Artifacts*.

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
