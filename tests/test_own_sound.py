"""Your own popup sound: uploaded bytes only, checked, and kept as wellkept's private copy."""

import json
import struct

import pytest
from conftest import mode_is
from fastapi.testclient import TestClient

from wellkept import own_sound, popup, prefs
from wellkept.server import create_app

GUID = bytes.fromhex("000000001000800000aa00389b71")


def make(secs=1.0, ch=1, rate=8000, bits=16, tag=1, extra=b"", claim=None, ext=False, align=None):
    align = align or ch * bits // 8
    data = bytes(i % 251 for i in range(int(rate * secs) * align))
    fmt = struct.pack("<HHIIHH", 0xFFFE if ext else tag, ch, rate, rate * align, align, bits)
    if ext:
        fmt += struct.pack("<HHI", 22, bits, 0) + struct.pack("<H", tag) + GUID
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + extra + b"data" + struct.pack("<I", len(data) if claim is None else claim) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def parts(wav):
    """(tag, channels, rate, bits, sound bytes) of a plain 44-byte-header file."""
    assert wav[:4] == b"RIFF" and wav[8:16] == b"WAVEfmt " and wav[36:40] == b"data"
    assert struct.unpack("<I", wav[4:8])[0] == len(wav) - 8 and struct.unpack("<I", wav[40:44])[0] == len(wav) - 44
    tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", wav[20:36])
    return tag, ch, rate, bits, wav[44:]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(popup, "supported", lambda: True)
    c = TestClient(create_app("tok", 1234, homes=[], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:1234")
    c.headers.update({"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"})
    c.up = lambda data, kind="audio/wav", **h: c.post("/api/live/sound/own?kind=approval", content=data, headers={"Content-Type": kind, **h})
    c.file = tmp_path / "wk" / "sounds" / "approval.wav"
    return c


@pytest.mark.parametrize("kw", [{}, {"ch": 2, "bits": 24}, {"bits": 8}, {"bits": 32}, {"bits": 32, "tag": 3}, {"ext": True, "bits": 24}, {"extra": b"LIST\x03\0\0\0abc\0"}])
def test_real_wav_files_are_taken_and_the_sound_is_unchanged(kw):
    data = make(**kw)
    tag, ch, rate, bits, sound = parts(own_sound.clean(data))
    assert (tag, ch, rate, bits) == (kw.get("tag", 1), kw.get("ch", 1), 8000, kw.get("bits", 16))
    assert data.endswith(sound) and len(sound) == 8000 * ch * bits // 8


def test_only_the_first_five_seconds_are_kept():
    data = make(secs=20, ch=2)
    assert len(parts(own_sound.clean(data))[4]) == 5 * 8000 * 4


@pytest.mark.parametrize("bits", [16, 24])
def test_five_seconds_of_ordinary_stereo_fit(bits):
    data = make(secs=5, ch=2, rate=48_000, bits=bits)
    assert own_sound.clean(data) == data


def test_a_header_that_claims_too_much_is_cut_to_what_is_there():
    assert len(parts(own_sound.clean(make(claim=0xFFFFFFFF)))[4]) == 16000


@pytest.mark.parametrize(
    "data",
    [
        b"", b"RIFF", b"ID3\x04 an mp3", b"/home/u/ding.wav", rb"C:\Users\u\ding.wav", b'{"path": "/etc/passwd"}',
        b"RIFF\x04\0\0\0WAVE", make()[:30], make(secs=0), make()[:44], b"RIFX" + make()[4:], make().replace(b"WAVE", b"AVI "),
        make(ch=6), make(ch=0, align=2), make(rate=0), make(rate=1_000_000), make(bits=12, align=2), make(tag=85), make(tag=3), make(align=7),
        b"RIFF\xff\xff\xff\xffWAVE" + b"JUNK\0\0\0\0" * 50_000,
    ],
)  # fmt: skip
def test_anything_else_is_refused(data):
    with pytest.raises(own_sound.WriteRefused):
        own_sound.clean(data)


def test_upload_saves_a_private_copy_and_selects_it(web):
    assert web.get("/api/settings").json()["popup"]["approval"]["yours"] is False
    data = make()
    assert web.up(data).json() == {"sound": "yours"}
    assert web.file.read_bytes() == own_sound.clean(data)
    assert mode_is(web.file, 0o600) and mode_is(web.file.parent, 0o700)
    assert [f.name for f in web.file.parent.iterdir()] == ["approval.wav"]
    r = web.get("/api/settings").json()["popup"]["approval"]
    assert (r["sound"], r["yours"]) == ("yours", True)
    assert web.up(make(secs=2)).status_code == 200 and len(web.file.read_bytes()) == 44 + 32000  # replaced


@pytest.mark.parametrize(
    "data,kind,code",
    [
        (make(secs=330), "audio/wav", "too-big"),
        (b"ID3 not a wav", "audio/wav", "not-wav"),
        (make(), "audio/mpeg", "wrong-type"),
        (make(), "", "wrong-type"),
        (b'{"path": "/home/u/ding.wav"}', "application/json", "wrong-type"),
        (b"/home/u/ding.wav", "audio/wav", "not-wav"),
    ],
    ids=["too big", "not a wav", "mp3 type", "no type", "a path as json", "a path as the file"],
)
def test_a_refused_upload_changes_nothing(web, data, kind, code):
    web.up(make())
    prefs.save(sound_approval="knock")
    before = web.file.read_bytes()
    r = web.up(data, kind)
    assert (r.status_code, r.json()["code"]) == (409, code) and r.json()["detail"]
    assert web.file.read_bytes() == before and web.get("/api/settings").json()["popup"]["approval"]["sound"] == "knock"


def test_five_megabytes_exactly_is_fine_and_one_more_byte_is_not(web):
    data = make()
    assert web.up(data + b"\0" * (5_000_000 - len(data))).status_code == 200
    assert web.up(data + b"\0" * (5_000_001 - len(data))).json()["code"] == "too-big"


def test_too_big_stops_reading_even_when_the_length_is_not_told(web):
    sent = []

    def chunks():
        for _ in range(500):
            sent.append(1)
            yield b"\0" * 100_000

    assert web.up(chunks()).json()["code"] == "too-big"


def test_a_path_is_never_accepted(web, tmp_path):
    real = tmp_path / "ding.wav"
    real.write_bytes(make())
    for p in (str(real), f"file://{real}", "../sounds/approval.wav", "approval.wav"):
        assert web.post("/api/live/sound", json={"kind": "approval", "sound": p}).status_code == 422
        assert web.post("/api/live/sound/play", json={"kind": "approval", "sound": p}).status_code == 422
    web.post(f"/api/live/sound/own?kind=approval&path={real}", content=b"", headers={"Content-Type": "audio/wav"})
    assert not web.file.exists() and real.read_bytes() == make()


def test_needs_the_key_and_our_own_page(web):
    assert web.up(make(), **{"X-Wellkept-Token": "no"}).status_code == 401
    assert web.up(make(), Origin="http://evil.example").status_code == 403
    assert web.post("/api/live/sound/own/remove", json={"kind": "approval"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert not web.file.exists()


def test_yours_cannot_be_chosen_before_there_is_one(web):
    r = web.post("/api/live/sound", json={"kind": "approval", "sound": "yours"})
    assert r.status_code == 409 and web.get("/api/settings").json()["popup"]["approval"]["sound"] == "knock"


def test_remove_goes_back_to_its_usual_sound(web):
    web.up(make())
    assert web.post("/api/live/sound/own/remove", json={"kind": "approval"}).json() == {"sound": "knock"}
    assert not web.file.exists() and web.get("/api/settings").json()["popup"]["approval"]["yours"] is False
    assert json.loads((web.file.parent.parent / "settings.json").read_text()) == {"sound_approval": "knock"}
    assert web.post("/api/live/sound/own/remove", json={"kind": "approval"}).json() == {"sound": "knock"}  # twice is fine


def test_popup_and_preview_play_it(web, monkeypatch):
    calls = []
    monkeypatch.setattr(popup, "_run", lambda script, wav, env=None: calls.append((wav, env and env["WELLKEPT_SOUND"])))
    web.up(make())
    kept = web.file.read_bytes()
    popup.show("a", "b", "approval").join(5)
    assert web.post("/api/live/sound/play", json={"kind": "approval", "sound": "yours"}).json() == {"played": True}
    assert calls == [(kept, "own"), (kept, None)]
    web.file.unlink()  # gone behind our back: the popup still makes a sound, the preview says so
    popup.show("a", "b", "approval").join(5)
    assert calls[2] == (b"", "windows")
    assert web.post("/api/live/sound/play", json={"kind": "approval", "sound": "yours"}).json() == {"played": False}


def loud(secs, bits, tag=1, ch=2, rate=8000):
    """Every sample at the same loud level, so a fade is easy to see."""
    one = {8: b"\xe4", 16: struct.pack("<h", 25000), 24: (6_000_000).to_bytes(3, "little"), 32: struct.pack("<f", 0.75) if tag == 3 else struct.pack("<i", 1_500_000_000)}[bits]
    data = one * int(rate * secs) * ch
    fmt = struct.pack("<HHIIHH", tag, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits)
    return b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data


def levels(wav):
    """Each sample from -1 to 1."""
    tag, _, _, bits, s = parts(wav)
    n = bits // 8
    cut = [s[i : i + n] for i in range(0, len(s), n)]
    if tag == 3:
        return [struct.unpack("<f", x)[0] for x in cut]
    if bits == 8:
        return [(x[0] - 128) / 128 for x in cut]
    return [int.from_bytes(x, "little", signed=True) / 2 ** (bits - 1) for x in cut]


@pytest.mark.parametrize("bits,tag", [(8, 1), (16, 1), (24, 1), (32, 1), (32, 3)])
def test_a_cut_sound_fades_out_over_the_last_fifth_of_a_second(bits, tag):
    a = levels(own_sound.clean(loud(6, bits, tag)))
    full, fade = a[0], a[-1600 * 2 :]  # 0.2 s of stereo
    assert len(a) == 5 * 8000 * 2 and full > 0.6
    assert a[: -1600 * 2] == [full] * (len(a) - 3200)  # nothing before it changes
    assert all(x >= y >= 0 for x, y in zip(fade, fade[1:])) and fade[-1] == 0
    assert abs(fade[1600] - full / 2) < 0.02 and fade[::2] == fade[1::2]  # halfway down, both sides alike


@pytest.mark.parametrize("secs", [1, 5])
def test_a_sound_that_fits_is_not_faded(secs):
    data = loud(secs, 16)
    assert own_sound.clean(data) == data


def test_each_popup_has_its_own_file(web):
    a, b = make(), make(secs=2)
    web.up(a)
    web.post("/api/live/sound/own?kind=finished", content=b, headers={"Content-Type": "audio/wav"})
    folder = web.file.parent
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == {"approval.wav": own_sound.clean(a), "finished.wav": own_sound.clean(b)}
    web.post("/api/live/sound/own/remove", json={"kind": "finished"})
    assert [f.name for f in folder.iterdir()] == ["approval.wav"]
    for bad in ("../../x", "yours", ""):
        assert web.post(f"/api/live/sound/own?kind={bad}", content=a, headers={"Content-Type": "audio/wav"}).status_code == 422
