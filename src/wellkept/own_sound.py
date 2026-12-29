"""Your own popup sounds: an uploaded .wav for each popup, kept as wellkept's private copy in ~/.wellkept/sounds/.

Only the file's bytes ever arrive here, never a path. What is saved is written anew from
the checked parts: a plain header and at most 5 seconds of sound."""

import os
import struct
from pathlib import Path

from wellkept import runfile
from wellkept.writes import WriteRefused, atomic_write

MAX_BYTES = 5_000_000  # more than SECONDS need (1.4 MB at 48 kHz, 24-bit stereo): a longer file is cut, not refused
SECONDS = 5
FADE = 0.2  # seconds, only when the sound is cut
TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"}
PCM, FLOAT, EXTENSIBLE = 1, 3, 0xFFFE


def path(kind: str) -> Path:
    """`kind`: one of prefs.KINDS, never text from outside."""
    return runfile.home() / "sounds" / f"{kind}.wav"


def too_big() -> WriteRefused:
    return WriteRefused("That file is over 5 MB. Choose a shorter one.", "too-big")


def clean(data: bytes) -> bytes:
    """The same sound as a plain WAV, or WriteRefused. Only formats tried on Windows' own player are let through."""
    not_wav = WriteRefused("That isn't a WAV file wellkept can read.", "not-wav")
    if len(data) > MAX_BYTES:
        raise too_big()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise not_wav
    fmt = sound = None
    at = 12
    while at + 8 <= len(data) and sound is None:
        name, size = data[at : at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if name == b"fmt ":
            fmt = data[at + 8 : at + 8 + size]
        elif name == b"data":
            sound = memoryview(data)[at + 8 : at + 8 + size]  # a wrong size just ends where the file does
        at += 8 + size + size % 2
    if fmt is None or len(fmt) < 16 or sound is None:
        raise not_wav
    tag, channels, rate, _, align, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == EXTENSIBLE and len(fmt) >= 26:
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if (tag, bits) not in {(PCM, 8), (PCM, 16), (PCM, 24), (PCM, 32), (FLOAT, 32)} or channels not in (1, 2) or not 8000 <= rate <= 192_000 or align != channels * bits // 8:
        raise WriteRefused("Windows may not play this kind of WAV. Save it as 16-bit PCM, mono or stereo, and try again.", "not-wav")
    frames = min(len(sound) // align, SECONDS * rate)
    if not frames:
        raise WriteRefused("That WAV file has no sound in it.", "not-wav")
    kept = bytes(sound[: frames * align])
    if len(sound) // align > frames:
        kept = _fade_out(kept, tag, bits // 8, channels, int(FADE * rate))
    kept += b"\0" * (len(kept) % 2)
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(kept), b"WAVE", b"fmt ", 16, tag, channels, rate, rate * align, align, bits, b"data", len(kept))
    return head + kept


def _fade_out(sound: bytes, tag: int, width: int, channels: int, frames: int) -> bytes:
    """Bring the last `frames` evenly down to silence, so a cut sound doesn't end with a click."""
    out = bytearray(sound)
    start = len(out) - frames * channels * width
    for i in range(frames * channels):
        at = start + i * width
        gain = (frames - 1 - i // channels) / (frames - 1)
        one = out[at : at + width]
        if tag == FLOAT:
            one = struct.pack("<f", struct.unpack("<f", one)[0] * gain)
        elif width == 1:  # 8-bit WAV has no sign: silence is 128
            one = bytes([128 + int((one[0] - 128) * gain)])
        else:
            one = int(int.from_bytes(one, "little", signed=True) * gain).to_bytes(width, "little", signed=True)
        out[at : at + width] = one
    return bytes(out)


def write(kind: str, wav: bytes) -> None:
    file = path(kind)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(file.parent, 0o700)
    atomic_write(file, wav)
    os.chmod(file, 0o600)


def save(kind: str, data: bytes) -> None:
    write(kind, clean(data))


def remove(kind: str) -> None:
    path(kind).unlink(missing_ok=True)  # wellkept's copy; the file you uploaded was never touched
