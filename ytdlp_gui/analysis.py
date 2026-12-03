"""Real-time spectrum for the visualizer: FFT of what you are hearing, split into log-spaced bands.

  - 1024-point FFT with a Hann window (43 Hz per bin, 23 ms per frame) - pure Python, ~1.5 ms per frame
  - bands spaced evenly on a log scale from 30 Hz to 16 kHz (like a graphic EQ / spectrum analyzer)
  - level in dB relative to a full-scale sine, with the usual +3 dB/octave tilt (pink-noise weighting)
    so a balanced mix shows as roughly flat instead of always bass-heavy
  - bars rise instantly and fall smoothly; peaks hold briefly then drop
"""

import cmath
import math

N = 1024                 # 23 ms of audio per frame: drum hits stay sharp
LOG2N = 10
RATE = 44100
F_LO, F_HI = 30.0, 16000.0
DB_FLOOR, DB_TOP = -72.0, -12.0      # shown range (relative to a full-scale sine)
TILT_DB_PER_OCT = 3.0
REF_HZ = 1000.0

_rev = [int(f"{i:0{LOG2N}b}"[::-1], 2) for i in range(N)]
_win = [0.5 - 0.5 * math.cos(2 * math.pi * i / (N - 1)) for i in range(N)]
_twiddles = []
_half = 1
for _s in range(LOG2N):
    _twiddles.append([cmath.exp(-1j * math.pi * k / _half) for k in range(_half)])
    _half *= 2
_FULL_SCALE = 32767 * N / 4          # FFT magnitude of a full-scale sine through a Hann window


def fft_mag(x):
    """|FFT| of the first N real samples (windowed). Returns N//2 magnitudes."""
    a = [complex(x[_rev[i]] * _win[_rev[i]]) for i in range(N)]
    half = 1
    for s in range(LOG2N):
        w = _twiddles[s]
        step = half * 2
        for start in range(0, N, step):
            for k in range(half):
                i = start + k
                j = i + half
                t = w[k] * a[j]
                u = a[i]
                a[i] = u + t
                a[j] = u - t
        half = step
    return [abs(a[k]) for k in range(N // 2)]


class Spectrum:
    def __init__(self, bands):
        self.bands = bands
        edges = [F_LO * (F_HI / F_LO) ** (i / bands) for i in range(bands + 1)]
        self.bins = []
        self.tilt = []
        hz = RATE / N
        for i in range(bands):
            centre = math.sqrt(edges[i] * edges[i + 1])
            # every FFT bin whose centre frequency lies inside the band; narrow bass bands that contain
            # no bin centre use the bin nearest to the band's centre
            ks = [k for k in range(1, N // 2) if edges[i] <= k * hz < edges[i + 1]]
            if not ks:
                ks = [max(1, round(centre / hz))]
            self.bins.append((ks[0], ks[-1] + 1))
            self.tilt.append(TILT_DB_PER_OCT * math.log2(centre / REF_HZ))
        self.edges = edges
        self.levels = [0.0] * bands
        self.peaks = [0.0] * bands
        self.peak_age = [0] * bands
        # beat detection: bass energy (kick drum range) against its own recent average
        self.bass = [i for i in range(bands) if edges[i + 1] <= 160] or [0]
        self.bass_avg = 0.0
        self.beat = 0.0           # 1.0 right on a beat, fades to 0 (the looks use it for flashes)
        self.last_beat = 0.0

    def analyse(self, samples, gain=1.0):
        """samples: >= N mono floats (or None for silence). Returns band levels 0..1 (smoothed)."""
        if samples and len(samples) >= N and gain > 0:
            mag = fft_mag(samples)
            new = []
            for (lo, hi), tilt in zip(self.bins, self.tilt):
                # strongest bin in the band: sharp peaks (kick, bass notes) read like on a real analyzer
                m = max(mag[lo:hi]) * gain
                db = 20 * math.log10(m / _FULL_SCALE + 1e-9) + tilt
                new.append(min(1.0, max(0.0, (db - DB_FLOOR) / (DB_TOP - DB_FLOOR))))
        else:
            new = [0.0] * self.bands
        import time as _t
        now = _t.perf_counter()
        bass = sum(new[i] for i in self.bass) / len(self.bass)
        self.beat *= 0.78
        if bass > 0.35 and bass > self.bass_avg * 1.18 + 0.04 and now - self.last_beat > 0.18:
            self.beat, self.last_beat = 1.0, now
        self.bass_avg = self.bass_avg * 0.92 + bass * 0.08
        for i, v in enumerate(new):
            self.levels[i] = v if v > self.levels[i] else self.levels[i] * 0.70 + v * 0.30   # instant up, quick fall
            if self.levels[i] >= self.peaks[i]:
                self.peaks[i], self.peak_age[i] = self.levels[i], 0
            else:
                self.peak_age[i] += 1
                if self.peak_age[i] > 9:                    # hold ~0.3 s, then fall
                    self.peaks[i] = max(self.levels[i], self.peaks[i] - 0.03)
        return self.levels
