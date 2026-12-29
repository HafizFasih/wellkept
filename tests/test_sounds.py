"""wellkept's own popup sounds: made by scripts/make_sounds.py, shipped as small .wav files."""

import array
import io
import sys
import wave
from pathlib import Path

import pytest

from wellkept import popup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import make_sounds  # noqa: E402

RATE = 22050


def samples(data: bytes) -> array.array:
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
        a = array.array("h", w.readframes(w.getnframes()))
    if sys.byteorder == "big":
        a.byteswap()
    return a


def pitch(part, low=300, high=900) -> int:
    """The strongest frequency, in steps of 2 Hz."""
    import cmath

    def power(f):
        return abs(sum(x * cmath.exp(-2j * cmath.pi * f * i / RATE) for i, x in enumerate(part)))

    return max(range(low, high, 2), key=power)


@pytest.mark.parametrize("name", list(popup.WAVS))
def test_short_small_and_not_loud(name):
    data = popup.WAVS[name].read_bytes()
    a = samples(data)
    assert 0.3 <= len(a) / RATE <= 1.6 and len(data) < 75_000
    peak = max(map(abs, a)) / 32768
    assert 0.15 < peak <= 0.5  # Windows' own sound peaks at 0.32
    assert abs(a[0]) < 50 and max(map(abs, a[-50:])) < 50  # no click at either end


@pytest.mark.parametrize("name", list(popup.WAVS))
def test_the_shipped_file_is_what_the_script_makes(name):
    made, shipped = samples(make_sounds.wav(getattr(make_sounds, name)())), samples(popup.WAVS[name].read_bytes())
    assert len(made) == len(shipped) and all(abs(x - y) <= 1 for x, y in zip(made, shipped))


def test_knock_is_two_separate_knocks():
    a = samples(popup.WAVS["knock"].read_bytes())
    step = RATE // 50
    loud = [max(map(abs, a[i : i + step])) > 4000 for i in range(0, len(a), step)]
    assert sum(1 for x, y in zip([False] + loud, loud) if y and not x) == 2


def test_doorbell_is_two_notes_going_down():
    a = samples(popup.WAVS["doorbell"].read_bytes())
    first, second = pitch(a[int(0.12 * RATE) : int(0.22 * RATE)]), pitch(a[int(0.75 * RATE) : int(0.9 * RATE)])
    assert abs(first - 659) < 12 and abs(second - 523) < 12


def test_chime_goes_up_and_the_low_tone_is_low():
    a = samples(popup.WAVS["chime"].read_bytes())
    first, last = pitch(a[int(0.08 * RATE) : int(0.16 * RATE)]), pitch(a[int(0.6 * RATE) : int(0.8 * RATE)])
    assert last > first + 150
    b = samples(popup.WAVS["low"].read_bytes())
    assert pitch(b[int(0.45 * RATE) : int(0.6 * RATE)], 100, 900) < 260


def test_every_sound_of_ours_has_a_file_and_can_be_chosen():
    from wellkept import prefs

    assert set(popup.WAVS) == set(prefs.SOUNDS) - {"windows", "yours", "off"} and len(popup.WAVS) == 6
