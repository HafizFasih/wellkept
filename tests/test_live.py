"""Live chats: Claude Code's own ~/.claude/sessions/<pid>.json, read defensively (measured)."""

import json
import os

import pytest

from wellkept.parse import live

SID = "e676d9c2-9599-4a77-a4d2-960009baeeac"
# The shape Claude Code 2.1.357 wrote, values made up.
SHAPE = {
    "pid": 4242, "sessionId": SID, "cwd": "/home/user/app", "startedAt": 1798030479601, "procStart": "7305013",
    "version": "2.1.357", "peerProtocol": 1, "peerFeatures": ["notify_idle"], "kind": "interactive", "entrypoint": "cli",
    "pidDomain": "linux:abc:pid:[4026531836]", "messagingSocketPath": "/tmp/cc-socks/4242.sock", "name": "app-5d",
    "status": "idle", "updatedAt": 1798030497196, "statusUpdatedAt": 1798030497196,
}


def put(folder, name=None, drop=(), **changes):
    d = {k: v for k, v in {**SHAPE, **changes}.items() if k not in drop}
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / (name or f"{d.get('pid', 4242)}.json")
    p.write_text(json.dumps(d))
    return p


@pytest.mark.parametrize(
    "status, waiting_for, state, need",
    [
        ("busy", None, "working", None),
        ("shell", None, "working", None),  # a background command still runs
        ("idle", None, "idle", None),
        ("waiting", "permission prompt", "waiting", "approval"),
        ("waiting", "input needed", "waiting", "answer"),
        ("waiting", "dialog open", "dialog", None),
    ],
)
def test_known_words(tmp_path, status, waiting_for, state, need):
    extra = {"waitingFor": waiting_for} if waiting_for else {}
    r = live.read(put(tmp_path, status=status, **extra))
    assert (r.state, r.need, r.why) == (state, need, None)
    assert (r.pid, r.session_id, r.cwd, r.proc_start, r.since) == (4242, SID, "/home/user/app", "7305013", 1798030497196)
    assert r.untested is False


@pytest.mark.parametrize(
    "changes, drop",
    [
        ({"status": "pondering"}, ()),
        ({"status": 3}, ()),
        ({"status": ["idle"]}, ()),  # not hashable: must not crash a lookup
        ({"status": "waiting", "waitingFor": "the moon"}, ()),
        ({"status": "waiting", "waitingFor": {"x": 1}}, ()),
        ({"status": "waiting"}, ()),  # doesn't say for what
        ({}, ("status",)),
        ({}, ("statusUpdatedAt",)),
        ({"statusUpdatedAt": "yesterday"}, ()),
        ({"statusUpdatedAt": float("nan")}, ()),
        ({"statusUpdatedAt": True}, ()),
        ({}, ("procStart",)),
        ({"procStart": 7305013}, ()),
        ({"procStart": "soon"}, ()),
        ({}, ("sessionId",)),
        ({"sessionId": "../../etc"}, ()),
        ({"cwd": None}, ()),
        ({"version": None}, ()),
        ({"pidDomain": 5}, ()),
        ({"pid": 1}, ()),  # not the pid in the file's name
        ({"pid": "4242"}, ()),
    ],
)
def test_anything_unknown_is_status_unknown_never_waiting(tmp_path, changes, drop):
    r = live.read(put(tmp_path, "4242.json", drop, **changes))
    assert r.state == "unknown" and r.need is None and r.why
    assert r.pid == 4242  # from the file's name, so it can still be found dead


@pytest.mark.parametrize("text", ["[]", "null", "3", '"idle"'])
def test_json_that_is_not_an_object(tmp_path, text):
    p = tmp_path / "7.json"
    p.write_text(text)
    assert live.read(p).state == "unknown"


@pytest.mark.parametrize("raw", [b"", b'{"pid": 42', b"\xff\xfe\x00", b"[" * 60_000])
def test_a_file_that_cannot_be_parsed_is_none(tmp_path, raw):
    """None = perhaps caught mid-write: the poller decides after a second look."""
    p = tmp_path / "7.json"
    p.write_bytes(raw)
    assert live.read(p) is None


def test_an_untested_version_is_trusted_by_its_shape_and_says_so(tmp_path):
    r = live.read(put(tmp_path, version="2.1.999", status="waiting", waitingFor="permission prompt", newField={"a": 1}))
    assert (r.state, r.need, r.untested) == ("waiting", "approval", True)


def test_only_number_json_files_are_status_files(tmp_path):
    put(tmp_path)
    (tmp_path / f"4242.{'a' * 64}.key").write_text('{"peerToken": "secret"}')
    for n in ("notes.json", "12.json.tmp", "-3.json", "1.2.json", "١٢.json"):
        (tmp_path / n).write_text("{}")
    (tmp_path / "55.json").mkdir()
    os.symlink(tmp_path / "4242.json", tmp_path / "66.json")
    assert sorted(live.files(tmp_path)) == ["4242.json"]
    assert live.files(tmp_path / "nope") == {}


def test_a_link_or_a_huge_file_is_never_read(tmp_path):
    (tmp_path / "secret").write_text(json.dumps(SHAPE))
    os.symlink(tmp_path / "secret", tmp_path / "4242.json")
    assert live.read(tmp_path / "4242.json") is None
    assert live.read(put(tmp_path, "99.json", pid=99, pad="x" * 70_000)) is None


def test_nothing_outside_the_allowlist_is_kept(tmp_path):
    r = live.read(put(tmp_path))
    assert "sock" not in repr(r) and "app-5d" not in repr(r) and "notify_idle" not in repr(r)
