"""The Guide page: how to use the app and what you get - sound quality per source, the YouTube login, VPNs and
Soulseek, plus the settings to use. Written for people who just want it to work. The "?" buttons next to the
settings open it at the right section."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QTextBrowser, QVBoxLayout, QWidget

from .theme import C, light, qc
from .widgets import button, card, hbox, label

# (anchor, title in the contents list, body). {A} = accent, {S} = sub text, {H} = hot, {B} = border colour.
SECTIONS = [
    ("start", "Quick start", """
<h1>Quick start</h1>
<ol>
<li><b>Paste a link</b> in the bar at the top - Spotify, TIDAL, SoundCloud, YouTube (a song, an album or a whole
playlist) and 1000+ other sites. <b>No link?</b> Type an artist, song or album and press GO (see
<a href="#search">Search</a>). <i>Recent</i> has what you had before; Cmd+V / Ctrl+V anywhere pastes a copied link.</li>
<li><b>A playlist is checked while you look at it.</b> Every song gets a verdict: <i>Ready</i>, <i>Needs a look</i>,
<i>Not found</i> or <i>You have it</i> (see <a href="#check">The check</a>). Fix what needs a look - or don't.</li>
<li><b>One line says what will happen</b>: where the songs come from, what is skipped and where they go.
<i>Change...</i> opens the options for this kind of link - Library, a folder or a zip, the format, logins.</li>
<li><b>Press Download.</b> Everything you download is listed under <a href="#downloaded">Downloaded</a>, with what
happened to each song.</li>
</ol>
<p class="note"><b>Spotify and TIDAL:</b> the app can't download from Spotify or TIDAL themselves. It reads the song
list and finds every song somewhere else - on Soulseek, YouTube Music or YouTube, in the order you pick under
<i>Change... &gt; Find the songs on</i>. So the sound quality is that of where the song was found.</p>
<p><b>Keep a library, or just download?</b> Settings has the choice. <i>Keep a library</i> sorts every song into one
<a href="#music">music folder</a> (one best copy each) and keeps downloaded playlists as playlists. <i>Just
download</i> puts files in a folder you pick - or a zip per playlist - and never moves them again.</p>
"""),
    ("check", "The check: Ready, Needs a look", """
<h1>The check: Ready, Needs a look, Not found, You have it</h1>
<p>A DJ wants the right version of every song before the set, not after. So a pasted playlist is looked up song by
song before anything is downloaded:</p>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td><b>Ready</b></td><td>Found, the right length, no odd words in its name.</td></tr>
<tr><td><b>Needs a look</b></td><td>Found, but something is off: much longer or shorter than the original (an extended
mix instead of the radio edit), 'live', 'remix', 'sped up'... in the name, or only on plain YouTube. These are
<b>left out</b> until you say so: select it, press <i>Listen</i>, then tick it - or pick another one with <i>Other
matches</i> or <i>Paste link</i>.</td></tr>
<tr><td><b>Not found</b></td><td>Not on any of the places it looked. Try <i>Other matches</i> or <i>Paste link</i>.</td></tr>
<tr><td><b>You have it</b></td><td>Already in your music (matched by artist, title and length - 'feat.', '(Official
Video)', '2008 Remaster' and the like don't count) - skipped.</td></tr>
</table>
<p>The tabs above the list show one kind at a time. <i>Download N ready</i> gets the ready ones - from Soulseek it
downloads the exact files the check found, without searching again (only a file that's gone by then, because its
owner went offline, is searched for anew). After the download
every file is checked again - its real quality and length - and anything odd is marked in Downloaded.</p>
"""),
    ("downloaded", "Downloaded", """
<h1>Downloaded</h1>
<p>Every download - a link, an album, a search - is one row, newest first: where it went (your Library, a folder or a
zip) and what happened (new, upgraded, you had it, not found). Click a row for <b>What happened</b> to each song.</p>
<ul>
<li><b>Get new songs</b> reads the link again and downloads only what you don't have - the same way as last time.</li>
<li><b>Show in Finder / Explorer</b> for folders and zips; <b>Add to Library</b> copies a downloaded folder into
your music folder.</li>
</ul>
<p>In <i>Just download</i> mode your latest downloads are in the sidebar too, and <i>Your music</i> lists the folders
with music you already have - only read, never changed: downloads skip what's in them, and the player plays them.</p>
"""),
    ("music", "Your music folder", """
<h1>Your music folder</h1>
<p>In <i>Keep a library</i> mode every song you download goes into one folder (Settings &gt; Your music folder; at
first <i>Music / Ultimate DJ</i> in your home folder). An external drive is fine - when it isn't plugged in, the app says so
instead of saving somewhere else. <i>Change...</i> moves it.</p>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td><b>Archive</b></td><td>Your songs, sorted: <i>Artist / Album / 01 Title</i>. <b>One copy per song</b> - the best
quality you have. Download a song you already have in better quality, and the new file is dropped; download it
in better quality, and it replaces the old one (which goes to the Trash).</td></tr>
<tr><td><b>DJ copies</b></td><td>MP3 320 copies for rekordbox and rbxport, made when you first export a song. They
<b>never change</b> - not even when the song in the Archive gets upgraded - so the cue points and beat grids you set in
your DJ app stay. (MP3 also plays on every CDJ, the old ones too.)</td></tr>
<tr><td><b>App data</b></td><td>A copy of your playlists and settings, so a backup of this one folder has
everything.</td></tr>
</table>
<h2>The Music folder menu (Settings)</h2>
<ul>
<li><b>Copy in music from other folders</b> - your songs from elsewhere are copied into the Archive (the best copy of
each). The originals stay where they are and rekordbox keeps using them: they count as those songs' DJ copies. It
shows how much room it needs first.</li>
<li><b>Clean up the old folders</b> - afterwards, when you're happy: moves those originals to the Trash. rekordbox then
shows them as missing, and the next export makes new DJ copies.</li>
<li><b>Upgrade low-quality songs</b> - everything under 256 kbps (mostly YouTube downloads) is looked up on Soulseek.
A better file replaces the one in the Archive; the DJ copy stays, so your cue points stay.</li>
<li><b>Find duplicates</b> - keeps the best copy of each song; playlists switch to it.</li>
</ul>
"""),
    ("playlists", "Playlists and DJ apps", """
<h1>Playlists and DJ apps</h1>
<p>Download a <b>playlist</b> (Spotify, TIDAL, SoundCloud set, YouTube playlist) and a playlist with the same name and
order appears under <i>Playlists</i> in the sidebar. Songs you already had are in it too. <b>Get new songs</b> gets
the songs added since last time - songs you have are skipped.</p>
<h2>Build playlists in here</h2>
<p>A playlist can hold songs you don't have yet: type a name in <i>Add a song</i> on the playlist, or press
<i>+ Playlist</i> on a search result. They show as <i>Not downloaded</i>. <b>Get the missing songs</b> checks and
downloads them, and they take their place in the playlist (in <i>Just download</i> mode into a folder named after
the playlist).</p>
<h2>Send to USB (on a playlist)</h2>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td><b>Send to rbxport</b></td><td>rbxport is a free, separate app (rbxport.com) that analyses songs (BPM, beat grid,
key) and writes USB sticks for Pioneer CDJs - no rekordbox needed. The app installs it for you the first time. On a
Mac it hands rbxport the playlist directly (and can write it to a USB stick); on Windows it opens rbxport and the
DJ copies folder - drag that folder onto Playlists. Quit rekordbox first.</td></tr>
<tr><td><b>Export to rekordbox (XML)</b></td><td>A file rekordbox reads (Preferences &gt; Advanced &gt; rekordbox xml),
with the songs as their DJ copies.</td></tr>
<tr><td><b>Copy to a folder or USB stick</b></td><td>All songs copied into one folder, numbered in playlist order (MP3
320 if you like) - for a USB stick, a car or a friend.</td></tr>
<tr><td><b>Export as M3U</b></td><td>A plain playlist file for other music apps.</td></tr>
</table>
<h2>Get Info</h2>
<p>Right-click songs (or Ctrl+I / Cmd+I) &gt; <i>Get Info</i> to fix title, artist, album, genre, year and the cover.
Several songs selected = edit them together. <i>Songs &gt; Show</i> lists the ones that need a fix (no cover, no
album, low quality).</p>
"""),
    ("search", "Search by name", """
<h1>Search by name</h1>
<p>Type an artist, song or album in the bar at the top (instead of a link) and press GO. <b>Online</b> shows songs and
albums from a music catalog (Deezer), with their covers and real tags; <b>Your library</b> shows what you already
have. Songs you have are marked.</p>
<ul>
<li><b>Get</b> checks and downloads a song. <b>+ Playlist</b> adds it to a playlist without downloading it yet.</li>
<li>Click an <b>album</b> to see its tracklist, checked like a pasted link - the songs you have are marked, and
Download gets only the rest. <b>Download</b> on the album gets it straight away.</li>
</ul>
<p>From Soulseek an album first comes as <b>one whole album folder</b> (the same rip and quality for every song),
checked against the tracklist; whatever is missing is found song by song.</p>
"""),
    ("quality", "What sound quality you get", """
<h1>What sound quality you get</h1>
<table width="100%" cellspacing="0" cellpadding="7">
<tr class="head"><td>Where the song comes from</td><td>What you get</td></tr>
<tr><td><b>YouTube / YouTube Music</b>, no login</td><td>Up to 128 kbps (YouTube's normal quality, AAC or Opus)</td></tr>
<tr><td><b>YouTube Music with a Premium login</b></td><td>Up to <b>256 kbps</b> (YouTube's "High" quality)</td></tr>
<tr><td><b>SoundCloud</b></td><td>What SoundCloud streams - usually 128 kbps MP3 or 160 kbps AAC (Check shows it).
Tracks with a <i>Free download</i> button: with your login you get the artist's own file, often WAV / AIFF / FLAC.</td></tr>
<tr><td><b>Soulseek</b></td><td>Whatever the person sharing it has - usually <b>FLAC</b> (lossless, CD quality) or
<b>MP3 320</b>. Every file is checked for fakes.</td></tr>
<tr><td><b>Spotify / TIDAL links</b></td><td>Depends on where the song was found: YouTube Music or Soulseek.</td></tr>
</table>
<p>YouTube has no lossless audio at all: 256 kbps with Premium is the best it gives. For lossless, use Soulseek.</p>
<h2>Picking FLAC, WAV or AIFF doesn't make a song sound better</h2>
<p>A song from YouTube at 128 kbps saved as FLAC / WAV / AIFF is just a bigger file with exactly the same 128 kbps
sound inside. "Lossless" only means something when the source is lossless (Soulseek FLACs, SoundCloud
original files). For YouTube downloads:</p>
<ul>
<li><b>Original (no re-encode)</b> keeps exactly what YouTube sends - the best you can get.</li>
<li><b>MP3</b> converts it once (a tiny extra loss) but plays everywhere, also on old CDJs and car stereos.</li>
<li><b>AIFF</b> is handy if you want one format for everything in rekordbox / Apple Music - just know a YouTube
song stays YouTube quality inside it.</li>
</ul>
<p class="note">For DJing on a big sound system, prefer FLAC / MP3 320 (Soulseek) or 256 kbps (YouTube Premium) over
128 kbps. To check any file: Library &gt; right-click &gt; <i>Check real quality</i>.</p>
"""),
    ("youtube", "YouTube login", """
<h1>YouTube login (the "Browser login" setting)</h1>
<p>The app doesn't ask for your Google password. It borrows the YouTube login from a web browser on this computer:
pick the browser under <i>YouTube login</i> / <i>Browser login</i>, and make sure you are logged in to YouTube in that
browser.</p>
<h2>When you need it</h2>
<ul>
<li><b>256 kbps audio</b> - only with a YouTube Premium (or YouTube Music Premium) account.</li>
<li>Age-restricted, private or members-only videos.</li>
<li>When YouTube says <i>"confirm you're not a bot"</i>, usually because of a VPN - any Google account gets you
past it, no Premium needed (see <a href="#vpn">VPN</a>).</li>
</ul>
<p>Without Premium and without those problems, leave it on <b>None</b> - you get the same 128 kbps either way.</p>
<h2>Which browser</h2>
<p><b>Firefox works best.</b> Chrome and the browsers built on it (Edge, Brave, Opera, Vivaldi) changed how they lock
away their logins, and the app often can't read them - mostly on Windows. Log in to YouTube in Firefox and pick
Firefox here. If Safari doesn't work on a Mac, use Firefox too.</p>
<h2>The catch</h2>
<p class="warn">The people who make yt-dlp (the download engine inside this app) warn that using your account with
it can get the account blocked, for a while or for good. So don't run huge downloads on your main Google account
every day. If you don't have Premium, there's no reason to log in - or use a spare Google account if YouTube keeps
blocking you.</p>
"""),
    ("vpn", "VPN", """
<h1>VPN</h1>
<h2>YouTube and VPNs</h2>
<p>YouTube blocks a lot of VPN addresses with <i>"Sign in to confirm you're not a bot"</i>. Its search still works,
so songs are found, but the download itself is refused. In the app that looks like:</p>
<ul>
<li>Check says <b>"YouTube blocked N look-up(s)"</b> and songs show <i>quality unknown</i>,</li>
<li>Search... finds results but the Quality column stays empty,</li>
<li>downloads fail, and the Log says why.</li>
</ul>
<p><b>Fix, easiest first:</b> turn the VPN off while you download from YouTube, or use the
<a href="#youtube">YouTube login</a>. <b>Any Google account works</b> for this (a spare one is safest) - Premium is
not needed to get past the bot check; Premium only adds the 256 kbps audio. Switching to a VPN server in your own
country sometimes helps too.</p>
<h2>Soulseek and VPNs</h2>
<p>Soulseek works through a VPN. But with a VPN, other people can't connect to you unless your VPN offers
<b>port forwarding</b> (Proton VPN does, on its paid plans). Downloads still work without it - an open port just
lets more people reach you, so more downloads start.</p>
<p>With Proton: turn on port forwarding, and put the port Proton shows into <i>Soulseek login... &gt; Listen
port</i>.</p>
"""),
    ("soulseek", "Soulseek: how it works", """
<h1>Soulseek: how it works</h1>
<p>Soulseek is a free network of music fans who share their own music folders. It isn't a shop or a streaming
service: every file is on someone's computer, and you download it straight from them. That's why it often has
FLAC and 320 kbps files - and why what you find depends on who is online.</p>
<h2>What the app does for every song</h2>
<ol>
<li>Searches everyone online for the artist and title.</li>
<li>Picks the best match: the right length, and your quality choice (FLAC first, then MP3 320).</li>
<li>Downloads it from that person. Songs it can't find get a second, harder search.</li>
<li>Checks the file really is the quality it claims - "FLACs" made from MP3s get flagged.</li>
<li>Adds title, artist, album and cover art, and saves it in your folder.</li>
<li>Still missing? With <i>Soulseek \u2192 YouTube Music \u2192 YouTube</i> it gets the song from YouTube Music (then
YouTube) instead.</li>
</ol>
<h2>The account</h2>
<p>Soulseek needs an account, but nobody has to sign up: the app makes one by itself the first time (a made-up name
like "vinylbooth4821") and keeps using it. Want your own name? Enter it under <i>Soulseek login...</i> - a new name
becomes a new account the first time it logs in.</p>
<h2>Things that are normal</h2>
<ul>
<li>A rare song isn't there today but is tomorrow - it depends on who is online.</li>
<li>Some downloads wait in a queue, or are slower than YouTube.</li>
<li>Some people only let others download if they share music back. The app can't share files yet, so now and
then a download is refused - the app just tries someone else.</li>
</ul>
<h2>Sharing anyway</h2>
<p>You can share with SoulseekQt (or Nicotine+) on the <b>same account</b>: put that account under <i>Soulseek
login...</i> here and share your folder there. Just <b>quit SoulseekQt while the app downloads</b> - Soulseek allows one
login per name at a time, so the two would keep logging each other out.</p>
<p class="warn">Only download music you are allowed to.</p>
"""),
    ("settings", "Settings to use", """
<h1>Settings to use</h1>
<h2>Spotify / TIDAL playlists (best quality)</h2>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td>Find the songs on</td><td><b>Soulseek \u2192 YouTube Music \u2192 YouTube</b> (in Change...)</td></tr>
<tr><td>Soulseek: prefer</td><td><b>FLAC first, then MP3 320 (recommended)</b></td></tr>
<tr><td>Keep the files as</td><td><b>MP3</b> with Audio quality <b>320 kbps</b> for small files that play anywhere, or
<b>AIFF</b> for one lossless format in rekordbox / Apple Music (Soulseek FLACs are converted, MP3s stay MP3)</td></tr>
<tr><td>Skip songs I already have</td><td><b>On</b></td></tr>
<tr><td>YouTube login</td><td><b>Your browser</b> if you have Premium, otherwise <b>None</b></td></tr>
</table>
<p>A pasted playlist is checked by itself: look at <i>Needs a look</i> before you press Download, and fix
missing songs with <i>Other matches...</i> or <i>Paste link...</i>.</p>
<h2>A YouTube video or DJ mix</h2>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td>Video / Audio</td><td><b>Audio</b> (next to Change...)</td></tr>
<tr><td>Audio format</td><td><b>Original (no re-encode)</b> for the best sound, or <b>MP3</b> at <b>320 kbps</b> if it
must play everywhere</td></tr>
<tr><td>Only a part of it</td><td>Fill in <i>start</i> and <i>end</i> (e.g. 1:02:30 - 1:10:00)</td></tr>
</table>
<h2>SoundCloud</h2>
<table width="100%" cellspacing="0" cellpadding="7">
<tr><td>Browser login</td><td>The browser where you're logged in to SoundCloud - needed for the artist's own files on
<i>Free download</i> tracks</td></tr>
<tr><td>Find the songs on</td><td><b>SoundCloud \u2192 locked tracks: Soulseek \u2192 YouTube Music \u2192 YouTube</b>: tracks SoundCloud
won't give you in full (Go+ / label releases, only a preview plays) come from Soulseek or YouTube Music.
<b>Soulseek first</b> tries Soulseek for every track (FLAC / 320 kbps) and only takes SoundCloud's file when Soulseek
doesn't have it - better sound, but edits and bootlegs are often only on SoundCloud.</td></tr>
</table>
<h2>Always</h2>
<ul>
<li>VPN <b>off</b> while downloading from YouTube - or a YouTube login, any Google account (see <a href="#vpn">VPN</a>).</li>
<li>Keep the tools up to date: <i>Settings &gt; Tools &amp; updates</i>. YouTube changes things often, and an old
yt-dlp is the most common reason downloads suddenly stop working.</li>
</ul>
"""),
]


def html():
    """All sections as one page, styled in the current look."""
    a, s, h, t, b = (qc(k).name() for k in ("Accent", "Sub", "Hot", "Text", "Border"))
    head_bg = qc("Input").name() if light() else "#1A2148"
    note_bg = "#EEF4FF" if light() else "#141B3D"
    warn = qc("Warn").name() if "Warn" in C else h          # noqa: F841 (h used when there's no Warn colour)
    css = f"""
body {{ color: {t}; font-size: 14px; }}
h1 {{ color: {a}; font-size: 21px; font-weight: 600; margin-top: 26px; margin-bottom: 6px; }}
h2 {{ color: {t}; font-size: 15px; font-weight: 600; margin-top: 16px; margin-bottom: 2px; }}
p, li {{ line-height: 140%; }}
a {{ color: {a}; text-decoration: none; }}
td {{ border-bottom: 1px solid {b}; vertical-align: top; }}
tr.head td {{ background: {head_bg}; color: {s}; font-weight: 600; }}
p.note {{ background: {note_bg}; color: {t}; padding: 8px; }}
p.warn {{ color: {warn}; }}
"""
    body = "".join(f'<a name="{k}"></a>{v}' for k, _t, v in SECTIONS)
    return f"<html><head><style>{css}</style></head><body>{body}</body></html>"


class GuidePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 14, 24, 16)
        v.setSpacing(10)
        v.addLayout(hbox(label("Guide", "title"), 12,
                         label("How to use the app, and what sound quality you get", "small"), "stretch"))
        h = QHBoxLayout()
        h.setSpacing(10)
        toc_card, tl = card(margins=(8, 10, 8, 10), spacing=4)
        toc_card.setFixedWidth(230)
        self.toc = QListWidget()
        self.toc.setFrameShape(QFrame.NoFrame)
        self.toc.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.toc.setStyleSheet(f"""QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 8px; color: {qc('Text').name()}; }}
QListWidget::item:hover {{ background: {qc('NavHover').name()}; }}
QListWidget::item:selected {{ background: {qc('Accent').name()}; color: {qc('OnAccent').name()}; }}""")
        for key, title, _body in SECTIONS:
            it = QListWidgetItem(title)
            it.setData(Qt.UserRole, key)
            it.setSizeHint(QSize(200, 34))
            self.toc.addItem(it)
        tl.addWidget(self.toc, 1)
        b_open = button("Open the README online", "ghost", h=30)
        b_open.clicked.connect(lambda: __import__("webbrowser").open(
            "https://github.com/JohnFunk2200/ultimate-dj-downloader#readme"))
        tl.addWidget(b_open)
        h.addWidget(toc_card)
        text_card, xl = card(margins=(18, 4, 8, 4), spacing=0)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setFrameShape(QFrame.NoFrame)
        self.text.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        self.text.document().setDocumentMargin(4)
        self.text.setHtml(html())
        xl.addWidget(self.text)
        h.addWidget(text_card, 1)
        v.addLayout(h, 1)
        self.toc.itemClicked.connect(lambda it: self.go(it.data(Qt.UserRole)))
        self.text.verticalScrollBar().valueChanged.connect(self._follow)
        self.text.anchorClicked.connect(lambda url: self.go(url.fragment()) if url.fragment() else None)

    def go(self, key):
        """Scroll to a section (also used by the '?' buttons next to the settings)."""
        self._jumping = True
        self.text.scrollToAnchor(key)
        for i in range(self.toc.count()):
            if self.toc.item(i).data(Qt.UserRole) == key:
                self.toc.setCurrentRow(i)
        self._jumping = False

    def _follow(self, *_):
        """Highlight the section you've scrolled to."""
        if getattr(self, "_jumping", False):
            return
        sb = self.text.verticalScrollBar()
        top = sb.value() + 40
        ys = self._anchor_ys()
        cur = 0
        for i, (key, _t, _b) in enumerate(SECTIONS):
            if ys.get(key, 1e9) <= top:
                cur = i
        if sb.value() >= sb.maximum() - 2:
            cur = len(SECTIONS) - 1                         # at the very end: the last section
        self.toc.blockSignals(True)
        self.toc.setCurrentRow(cur)
        self.toc.blockSignals(False)

    def _anchor_ys(self):
        """Where each section starts (measured by scrolling to it, once per width)."""
        w = self.text.viewport().width()
        if getattr(self, "_ys_w", None) != w:
            sb = self.text.verticalScrollBar()
            was = sb.value()
            sb.blockSignals(True)
            self._ys = {}
            for key, _t, _b in SECTIONS:
                self.text.scrollToAnchor(key)
                self._ys[key] = sb.value()
            sb.setValue(was)
            sb.blockSignals(False)
            self._ys_w = w
        return self._ys
