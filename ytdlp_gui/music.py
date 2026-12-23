"""Audio playback for the whole app (miniaudio - small, no Qt Multimedia needed).

Engine plays one decoded track with smooth fades. Two are used:
  Music  - the background track, looping (the user's own file or ytdlp_gui/assets/music/*)
  Player - the Library player: play once, pause, seek
The visualizer reads whichever one is audible (see snapshot()).
"""

import array
import os
import threading
import time
from pathlib import Path

IMPORT_ERROR = ""
try:
    import miniaudio
except Exception as _e:  # pragma: no cover - missing on some systems: the app just stays quiet
    miniaudio = None
    IMPORT_ERROR = f"{type(_e).__name__}: {_e}"

ASSET_DIR = Path(__file__).resolve().parent / "assets" / "music"
AUDIO_EXTS = (".mp3", ".flac", ".wav", ".ogg")
RATE, CHANNELS = 44100, 2
LATENCY = 0.08            # seconds between "decoded" and "heard" (device buffer)
_NATIVE = (".mp3", ".flac", ".wav", ".ogg")   # miniaudio decodes these itself; the rest go through ffmpeg


def bundled_track(look=None):
    """The built-in track for a look: assets/music/<look>.mp3 (space / y2k), else the first one there."""
    if not ASSET_DIR.is_dir():
        return None
    files = sorted(f for f in ASSET_DIR.iterdir() if f.suffix.lower() in AUDIO_EXTS)
    own = [f for f in files if look and f.stem.lower() == look]
    return str((own or files)[0]) if files else None


def peaks(samples, n=600):
    """The waveform: n values 0..1 (the loudest sample in each slice of the song, both channels), for drawing.
    Strided slices keep it to a few milliseconds even for an hour-long mix."""
    if not samples:
        return []
    total = len(samples)
    n = max(1, min(n, total // 64 or 1))
    per = total / n
    step = max(2, int(per // 1500) * 2)          # an even step keeps left and right in step
    out = []
    for i in range(n):
        a, b = int(i * per), int((i + 1) * per)
        chunk = samples[a:b:step]
        if chunk:
            out.append(max(max(chunk), -min(chunk)))
        else:
            out.append(0)
    top = max(out) or 1
    return [min(1.0, (v / top) ** 0.8) for v in out]


def decode(path, ffmpeg=None):
    """Whole file -> 16-bit stereo 44.1 kHz samples (array 'h')."""
    p = str(path)
    if p.lower().endswith(_NATIVE):
        try:
            return miniaudio.decode_file(p, output_format=miniaudio.SampleFormat.SIGNED16,
                                         nchannels=CHANNELS, sample_rate=RATE).samples
        except Exception:  # noqa: BLE001 - odd file: let ffmpeg try
            if not ffmpeg:
                raise
    if not ffmpeg:
        raise RuntimeError("This format needs ffmpeg to play")
    import subprocess
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", p, "-vn", "-f", "s16le", "-ac", str(CHANNELS),
                        "-ar", str(RATE), "-"], capture_output=True, timeout=300, **kw)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError((r.stderr or b"could not decode").decode("utf-8", "replace")[-200:])
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


class _Cancelled(Exception):
    pass


class Engine:
    def __init__(self, loop=True):
        self.loop = loop
        self.dev = None
        self.samples = None
        self.pos = 0
        self.volume = 0.35
        self.level = 0.0          # what is playing right now (moves towards target for fades)
        self.target = 0.0
        self.paused = False
        self.ended = False
        self.lock = threading.Lock()
        self.path = None
        self.error = ""
        self.gen = 0              # every play()/stop() gets a new number; older loads cancel themselves
        self.loading = False
        self.ffmpeg = None
        self.cb_time = 0.0        # when the audio device last asked for data ...
        self.cb_pos = 0           # ... and how far into the track that data reached
        self.backends = None      # tests use [miniaudio.Backend.NULL] (no sound)
        if miniaudio and os.environ.get("UDD_SILENT"):
            self.backends = [miniaudio.Backend.NULL]

    @property
    def available(self):
        return miniaudio is not None

    @property
    def active(self):
        """Playing, or still loading the track."""
        return self.dev is not None or self.loading

    @property
    def audible(self):
        return self.dev is not None and not self.paused and not self.ended and self.level > 0.003

    @property
    def duration(self):
        s = self.samples
        return len(s) / (RATE * CHANNELS) if s else 0.0

    @property
    def position(self):
        return max(0.0, self.pos / (RATE * CHANNELS) - LATENCY) if self.samples else 0.0

    def play(self, path, on_ready=None, start=0.0):
        """Decode on a background thread, then start (with a fade-in)."""
        self.stop()
        if not (miniaudio and path and Path(path).is_file()):
            return
        with self.lock:
            self.gen += 1
            my = self.gen
            self.path, self.error, self.loading = path, "", True

        def work():
            dev = None
            try:
                samples = decode(path, self.ffmpeg)
                kw = {"backends": self.backends} if self.backends else {}
                dev = miniaudio.PlaybackDevice(output_format=miniaudio.SampleFormat.SIGNED16, nchannels=CHANNELS,
                                               sample_rate=RATE, buffersize_msec=int(LATENCY * 1000), **kw)
                with self.lock:
                    if my != self.gen:         # stopped or restarted while loading: don't play
                        raise _Cancelled()
                    self.samples = samples
                    self.pos = min(len(samples), int(start * RATE) * CHANNELS)
                    self.level, self.paused, self.ended = 0.0, False, False
                    self.target = self.volume
                    self.dev = dev
                    self.loading = False
                stream = self._stream()
                next(stream)
                dev.start(stream)
            except _Cancelled:
                if dev:
                    dev.close()
                return
            except Exception as e:  # noqa: BLE001 - bad file / no sound device
                self.error = str(e)
                with self.lock:
                    if my == self.gen:
                        self.loading = False
                        if self.dev is dev:
                            self.dev = None
                if dev:
                    try:
                        dev.close()
                    except Exception:  # noqa: BLE001
                        pass
            if on_ready:
                on_ready(self.error)
        threading.Thread(target=work, daemon=True).start()

    def _stream(self):
        frames = yield b""
        while True:
            n = frames * CHANNELS
            with self.lock:
                s = self.samples
                if not s or self.paused or self.ended:
                    out = None
                else:
                    out = s[self.pos:self.pos + n]
                    self.pos += n
                    self.cb_time, self.cb_pos = time.perf_counter(), self.pos
                    if len(out) < n:
                        if self.loop:                    # end of track: loop from the start
                            self.pos = n - len(out)
                            out = out + s[:self.pos]
                        else:                            # play once: pad with silence, mark as ended
                            self.pos = len(s)
                            self.ended = True
                            out = out + array.array("h", bytes((n - len(out)) * 2))
                    start, end = self.level, self.target
                    step = 0.33 * frames / RATE          # fades: ~1/3 of full volume per second
                    if abs(end - start) > step:
                        end = start + step if end > start else start - step
                    self.level = end
            if out is None:
                frames = yield array.array("h", bytes(n * 2))
                continue
            if start == end == 1.0:
                frames = yield out
            elif start == end:
                frames = yield array.array("h", (int(x * start) for x in out))
            else:
                d = (end - start) / max(1, len(out))
                frames = yield array.array("h", (int(x * (start + d * i)) for i, x in enumerate(out)))

    def snapshot(self, n):
        """(n mono samples of what is being heard right now, gain 0..1 relative to the chosen volume)."""
        with self.lock:
            s, lvl, vol = self.samples, self.level, self.volume
            cb_time, cb_pos = self.cb_time, self.cb_pos
            off = self.paused or self.ended
        if not s or off or lvl <= 0.003:
            return None, 0.0
        # The device asks for audio in chunks; between two requests the music keeps moving, so the playing
        # moment is "what was handed over last, minus what is still queued, plus the time since then".
        # This gives a fresh, in-sync position every frame instead of one that jumps once per chunk.
        since = min(LATENCY, time.perf_counter() - cb_time)
        heard = cb_pos - int((LATENCY - since) * RATE) * CHANNELS
        start = heard - n * CHANNELS
        if start < 0:
            start = start % len(s) if self.loop else 0
        chunk = s[start:start + n * CHANNELS]
        if len(chunk) < n * CHANNELS:
            chunk = chunk + s[: n * CHANNELS - len(chunk)]
        mono = [a + b for a, b in zip(chunk[0::2], chunk[1::2])]     # L+R (scale doesn't matter: the analyzer is in dB)
        mono = [x * 0.5 for x in mono]
        gain = min(1.0, lvl / vol) if vol > 0.001 else 0.0
        return mono, gain

    def set_volume(self, v, muted=False):
        with self.lock:
            self.volume = max(0.0, min(1.0, v))
            self.target = 0.0 if muted else self.volume

    def fade_to(self, v):
        with self.lock:
            self.target = max(0.0, min(1.0, v))

    def pause(self, paused=True):
        with self.lock:
            self.paused = paused

    def seek(self, sec):
        with self.lock:
            if self.samples:
                self.pos = max(0, min(len(self.samples), int(sec * RATE) * CHANNELS))
                self.ended = False

    def stop(self):
        """Stops playback (and cancels a track that is still loading). Safe to call any time."""
        with self.lock:
            self.gen += 1
            dev, self.dev = self.dev, None
            self.loading = False
            self.path = None
        if dev:
            try:
                dev.close()
            except Exception:  # noqa: BLE001
                pass
        with self.lock:
            self.samples = None
            self.ended = False
            self.paused = False


class Music(Engine):
    """The background track (loops)."""

    def __init__(self):
        super().__init__(loop=True)


class Player(Engine):
    """The Library player (plays once)."""

    def __init__(self):
        super().__init__(loop=False)
        self.volume = 0.8
