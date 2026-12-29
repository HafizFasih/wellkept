"""Make wellkept's popup sounds: uv run python scripts/make_sounds.py

Pure arithmetic with a fixed random seed, so nothing is downloaded or licensed and every run gives
the same files. Peaks stay near Windows' own notification sound (0.32 of full scale)."""

import array
import io
import math
import random
import sys
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parent.parent / "src" / "wellkept" / "assets"


def _strike(out: list[float], at: float, partials: list[tuple[float, float, float]], attack: float) -> None:
    """Add something struck at `at` seconds: each partial is (Hz, loudness, seconds until it fades to 1/e)."""
    start = int(at * RATE)
    for i in range(start, len(out)):
        t = (i - start) / RATE
        rise = min(1.0, t / attack)
        out[i] += rise * sum(a * math.exp(-t / fade) * math.sin(2 * math.pi * f * t) for f, a, fade in partials)


def knock() -> list[float]:
    """Two soft knuckle taps on wood, the second a little lighter."""
    out = [0.0] * int(0.75 * RATE)
    noise = random.Random(7)
    for at, loud in ((0.08, 1.0), (0.30, 0.85)):
        _strike(out, at, [(f, a * loud, fade) for f, a, fade in ((190, 1.0, 0.045), (415, 0.6, 0.030), (780, 0.25, 0.014))], 0.002)
        low = 0.0
        for i in range(int(0.012 * RATE)):  # the touch of the knuckle: a very short, dull hiss
            low += 0.25 * (noise.uniform(-1, 1) - low)
            out[int(at * RATE) + i] += 0.5 * loud * low * math.exp(-i / RATE / 0.004)
    return _finish(out, 0.45)


def doorbell() -> list[float]:
    """Ding-dong: E5, then C5, each a small bell."""
    out = [0.0] * int(1.25 * RATE)
    for at, hz, loud in ((0.06, 659.26, 0.9), (0.42, 523.25, 1.0)):
        _strike(out, at, [(hz, loud, 0.24), (hz * 2, 0.22 * loud, 0.14), (hz * 3.01, 0.08 * loud, 0.07)], 0.006)
    return _finish(out, 0.28)


def chime() -> list[float]:
    """Done: three light notes going up, C5, E5, G5."""
    out = [0.0] * int(1.3 * RATE)
    for at, hz, loud in ((0.04, 523.25, 0.8), (0.22, 659.26, 0.9), (0.40, 783.99, 1.0)):
        _strike(out, at, [(hz, loud, 0.26), (hz * 2, 0.18 * loud, 0.12)], 0.005)
    return _finish(out, 0.28)


def bell() -> list[float]:
    """One small bell, G5, that rings out."""
    out = [0.0] * int(1.5 * RATE)
    _strike(out, 0.04, [(783.99, 1.0, 0.42), (783.99 * 2.0, 0.35, 0.25), (783.99 * 2.76, 0.22, 0.14), (783.99 * 5.4, 0.07, 0.05)], 0.003)
    return _finish(out, 0.28)


def drop() -> list[float]:
    """A drop of water, twice: a short tone that slides up."""
    out = [0.0] * int(0.6 * RATE)
    for at, loud in ((0.04, 1.0), (0.22, 0.6)):
        turn, start = 0.0, int(at * RATE)
        for i in range(int(0.12 * RATE)):
            t = i / RATE
            turn += 2 * math.pi * (480 + 5200 * t) / RATE
            out[start + i] += loud * min(1.0, t / 0.004) * math.exp(-t / 0.035) * math.sin(turn)
    return _finish(out, 0.4)


def low() -> list[float]:
    """Something stopped: two low, round notes going down, C4, then A3."""
    out = [0.0] * int(1.0 * RATE)
    for at, hz in ((0.04, 261.63), (0.34, 220.0)):
        _strike(out, at, [(hz, 1.0, 0.20), (hz * 2, 0.30, 0.12), (hz * 3, 0.10, 0.06)], 0.012)
    return _finish(out, 0.42)


def _finish(out: list[float], peak: float) -> list[float]:
    """Set the loudness and fade the last 0.15 s to nothing."""
    top, tail = max(map(abs, out)), int(0.15 * RATE)
    return [x / top * peak * min(1.0, (len(out) - 1 - i) / tail) for i, x in enumerate(out)]


def wav(sound: list[float]) -> bytes:
    data = array.array("h", (round(x * 32767) for x in sound))
    if sys.byteorder == "big":
        data.byteswap()
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes(data.tobytes())
    return f.getvalue()


if __name__ == "__main__":
    for make in (knock, doorbell, chime, bell, drop, low):
        (OUT / f"{make.__name__}.wav").write_bytes(wav(make()))
        print(f"{make.__name__}.wav: {(OUT / f'{make.__name__}.wav').stat().st_size / 1000:.0f} KB")
