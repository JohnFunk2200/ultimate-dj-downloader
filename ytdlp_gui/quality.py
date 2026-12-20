"""Real-quality check: is a "FLAC" or "320 kbps" file really what it says?

Lossy encoders (MP3, AAC, Opus) throw away the highest frequencies: above a fixed point the spectrum falls off a
cliff to almost nothing. Where that cliff sits gives the bitrate away (128 kbps MP3 ~16 kHz, 192 kbps ~19 kHz,
320 kbps ~20 kHz). A real lossless file has sound up to ~22 kHz, or rolls off gently.

So a FLAC with a cliff at 16 kHz was made from a 128 kbps MP3: same sound as the MP3, five times the size.

How: ffmpeg decodes 30 seconds from the middle of the song to mono 44.1 kHz, the average spectrum is taken
(1024-point FFT, ~200 frames), and the cliff is found as the steepest lasting drop between 13 and 21.5 kHz.
Quiet or very old recordings can have little treble anyway, so the result says "looks like", never "is".
"""

import math
import os
import subprocess
from pathlib import Path

from .analysis import N, RATE, fft_mag

HZ = RATE / N                    # 43 Hz per FFT bin
LOSSLESS = {".flac", ".wav", ".aif", ".aiff", ".alac"}
LOSSY = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".mp4", ".webm"}
FRAMES = 200


def _decode(path, ffmpeg, start, seconds=30):
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{start:.1f}", "-t", str(seconds), "-i", str(path),
                        "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True, timeout=120, **kw)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or b"could not decode").decode("utf-8", "replace")[-200:])
    import array
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


def spectrum(samples, frames=FRAMES):
    """Average power spectrum in dB (N/2 bins) of up to `frames` evenly spread FFT frames."""
    n = len(samples)
    if n < N * 4:
        return None
    count = min(frames, n // N)
    hop = (n - N) / max(1, count - 1)
    acc = [0.0] * (N // 2)
    used = 0
    for i in range(count):
        s = int(i * hop)
        block = samples[s:s + N]
        if max(block) - min(block) < 64:           # skip silence
            continue
        for k, m in enumerate(fft_mag(block)):
            acc[k] += m * m
        used += 1
    if not used:
        return None
    return [10 * math.log10(v / used + 1e-3) for v in acc]


def find_cutoff(db):
    """(cutoff_hz or None, drop_db): the steepest drop that stays down to the top of the spectrum."""
    sm = [sum(db[max(0, k - 2):k + 3]) / len(db[max(0, k - 2):k + 3]) for k in range(len(db))]
    top = len(sm) - 1
    best, best_k = 0.0, None
    for k in range(int(13000 / HZ), int(21500 / HZ)):
        below = sum(sm[k - 24:k - 4]) / 20                     # ~1 kHz just under the edge
        above_band = sm[k + 4:min(top, k + 40)]
        if not above_band:
            continue
        above = sum(above_band) / len(above_band)
        rest = max(sm[k + 4:top]) if k + 4 < top else above   # it must stay down all the way up
        drop = below - above
        if drop > best and rest < below - 12:
            best, best_k = drop, k
    if best_k is None or best < 22:
        return None, best
    return round(best_k * HZ), best


def verdict(ext, cutoff, bitrate_kbps=0):
    """(kind, text): kind 'ok' / 'suspect' / 'fake'."""
    ext = ext.lower()
    khz = f"{cutoff / 1000:.1f} kHz" if cutoff else ""
    if ext in LOSSLESS:
        if not cutoff or cutoff > 20800:
            return "ok", "real lossless - sound reaches the top of the spectrum"
        if cutoff <= 16500:
            return "fake", f"fake lossless - cut at {khz}, made from a ~128 kbps file"
        if cutoff <= 19300:
            return "fake", f"fake lossless - cut at {khz}, made from a ~160-192 kbps file"
        return "suspect", f"probably not real lossless - cut at {khz}, looks like a 256-320 kbps MP3/AAC"
    if ext in LOSSY:
        claimed = bitrate_kbps or 0
        if not cutoff or cutoff > 19300:
            return "ok", "OK" + (f" - full {round(claimed)} kbps quality" if claimed else "")
        if cutoff <= 16500 and claimed >= 192:
            return "fake", f"upscaled - cut at {khz}, really ~128 kbps (file says {round(claimed)} kbps)"
        if cutoff <= 18800 and claimed >= 256:
            return "suspect", f"probably upscaled - cut at {khz}, looks like ~160-192 kbps (file says {round(claimed)} kbps)"
        return "ok", f"OK for its bitrate (cut at {khz})"
    return "ok", "not checked (unknown format)"


def check_file(path, ffmpeg, duration=0.0, bitrate_kbps=0):
    """-> (kind, text, cutoff_hz). Blocking - call from a worker thread."""
    p = Path(path)
    start = max(0.0, duration * 0.35) if duration > 45 else 0.0
    db = spectrum(_decode(p, ffmpeg, start))
    if db is None:
        return "ok", "too short or silent to check", None
    cutoff, _ = find_cutoff(db)
    kind, text = verdict(p.suffix, cutoff, bitrate_kbps)
    return kind, text, cutoff
