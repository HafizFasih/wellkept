"""Copy one thing to the other side. Diff, backup, confirm, undo; which side changed since."""

import json
import os
import subprocess

import pytest
from conftest import mode_is, posix

from test_repo_memory import tree
from test_sync import HEAD, KEY, SKILL, Two
from test_wsl_gate import World
from wellkept import runfile, writes, wsl
from wellkept.features import global_edit, sync, sync_copy, trash
from wellkept.parse.memory import encode

SETTINGS = {"theme": "dark", "env": {"API": KEY}}


class Copy(Two):
    def __init__(self, tmp):
        super().__init__(tmp)
        self.store = writes.ConfirmStore()

    def row(self, name):
        return next(r for r in sync.build(self.homes, self.db)["rows"] if r["name"] == name)

    def look(self, name, to="windows"):
        return sync_copy.preview(self.homes, self.db, self.row(name)["id"], to, self.store)

    def go(self, name, to="windows", acks=None):
        p = self.look(name, to)
        acks = [w["code"] for w in p["warnings"]] if acks is None else acks
        return sync_copy.apply(self.homes, self.db, self.store, p["confirm_id"], acks)["undo_id"]

    def undo(self, uid):
        p = global_edit.undo_preview(self.homes, uid, self.store)
        global_edit.undo_apply(self.homes, self.store, p["confirm_id"])
        return p

    def read(self, h, rel):
        return (h.config_dir / rel).read_bytes()


@pytest.fixture
def two(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    return Copy(tmp_path)


def refused(two, code, do):
    before = tree(two.tmp)
    with pytest.raises(writes.WriteRefused) as e:
        do()
    assert e.value.code == code, e.value
    assert tree(two.tmp) == before


# --- copying ------------------------------------------------------------------------------------


def test_only_the_chosen_setting_changes(two):
    two.settings(two.lin, cleanupPeriodDays=365, model="opus", env={"API": KEY})
    raw = b'\xef\xbb\xbf{\r\n  "theme": "dark",\r\n  "env": {\r\n    "API": "mine-1"\r\n  }\r\n}\r\n'
    two.put(two.win, "settings.json", raw)
    p = two.look("cleanupPeriodDays")
    assert "mine-1" not in json.dumps(p) and KEY not in json.dumps(p)
    assert [ln for f in p["files"] for ln in f["diff"] if "cleanupPeriodDays" in ln and ln[0] == "+"]
    assert two.read(two.win, "settings.json") == raw  # nothing before you confirm
    uid = two.go("cleanupPeriodDays")
    new = two.read(two.win, "settings.json")
    assert json.loads(new.decode("utf-8-sig")) == {"theme": "dark", "env": {"API": "mine-1"}, "cleanupPeriodDays": 365}
    assert new.startswith(b"\xef\xbb\xbf{\r\n")  # the file keeps its own style
    assert two.row("cleanupPeriodDays")["state"] == "same"
    two.undo(uid)
    assert two.read(two.win, "settings.json") == raw


def test_a_rule_list_inside_permissions(two):
    two.settings(two.lin, permissions={"deny": ["Read(**/.env)"], "defaultMode": "bypassPermissions"})
    two.settings(two.win, permissions={"ask": ["Bash(rm *)"]})
    two.go("permissions.deny")
    assert json.loads(two.read(two.win, "settings.json"))["permissions"] == {"ask": ["Bash(rm *)"], "deny": ["Read(**/.env)"]}


def test_a_home_without_settings_gets_the_file_and_undo_takes_it_out(two):
    two.settings(two.lin, cleanupPeriodDays=365)
    uid = two.go("cleanupPeriodDays")
    assert json.loads(two.read(two.win, "settings.json")) == {"cleanupPeriodDays": 365}
    two.undo(uid)
    assert not (two.win.config_dir / "settings.json").exists()


def test_a_whole_skill_and_undo(two):
    two.put(two.lin, "skills/s/SKILL.md", SKILL + "~/.claude/lib/x.md\n")
    two.put(two.lin, "lib/x.md", "x")
    two.put(two.lin, "skills/s/scripts/run.py", b"\xef\xbb\xbfprint(1)\r\n")
    two.put(two.lin, "skills/s/logo.png", b"\0\r\n1")
    two.put(two.lin, "skills/s/.env", f"K={KEY}\n")
    two.put(two.lin, "skills/s/.git/HEAD", "x")
    before = tree(two.tmp)
    p = two.look("s")
    assert {f["name"]: f["what"] for f in p["files"]} == {"SKILL.md": "new", "scripts/run.py": "new", "logo.png": "new"}
    assert p["left_out"] == [".env"] and any("lib/x.md" in n for n in p["notes"]) and KEY not in json.dumps(p)
    uid = two.go("s")
    for rel in ("SKILL.md", "scripts/run.py", "logo.png"):
        assert two.read(two.win, f"skills/s/{rel}") == two.read(two.lin, f"skills/s/{rel}")
    assert not (two.win.config_dir / "skills/s/.env").exists() and not (two.win.config_dir / "skills/s/.git").exists()
    r = two.row("s")
    assert r["state"] == "same"
    two.undo(uid)
    assert tree(two.tmp) == before


def test_a_different_skill_becomes_the_same_and_extra_files_are_listed(two):
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    two.put(two.win, "skills/s/SKILL.md", SKILL + "mine\n")
    two.put(two.win, "skills/s/old/notes.md", "old\n")
    two.put(two.win, "skills/s/.env", f"K={KEY}\n")
    before = tree(two.tmp)
    p = two.look("s")
    assert {f["name"]: f["what"] for f in p["files"]} == {"SKILL.md": "changed", "old/notes.md": "removed"}
    uid = two.go("s")
    assert not (two.win.config_dir / "skills/s/old/notes.md").exists()
    assert (two.win.config_dir / "skills/s/.env").exists()  # its own keys stay
    assert two.row("s")["state"] == "same"
    said = two.undo(uid)
    assert KEY not in json.dumps(said) and tree(two.tmp) == before


def test_the_other_capitals_on_windows_are_the_same_file(two):
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    two.put(two.lin, "skills/s/Readme.md", "new\n")
    two.put(two.win, "skills/s/SKILL.md", SKILL)
    two.put(two.win, "skills/s/README.md", "old\n")
    assert {f["name"]: f["what"] for f in two.look("s")["files"]} == {"README.md": "changed"}


@pytest.mark.parametrize("rel, kind", [("CLAUDE.md", "CLAUDE.md"), ("agents/rev.md", "rev"), ("commands/git/ship.md", "git/ship"), ("output-styles/short.md", "short"), ("rules/a/b.md", "rules/a/b.md")])
def test_single_files_both_ways(two, rel, kind):
    two.put(two.lin, rel, b"a\nb\n")
    before = tree(two.tmp)
    uid = two.go(kind)
    assert two.read(two.win, rel) == b"a\nb\n"
    two.undo(uid)
    assert tree(two.tmp) == before
    two.put(two.win, rel, b"c\n")
    two.go(kind, "wsl")
    assert two.read(two.lin, rel) == b"c\n"


@posix
def test_scripts_for_wsl_get_linux_lines_and_can_run(two):
    two.put(two.win, "skills/s/SKILL.md", SKILL.replace("\n", "\r\n"))
    two.put(two.win, "skills/s/run.sh", b"#!/bin/sh\r\necho ran\r\n")
    two.put(two.win, "skills/s/tool", b"#!/usr/bin/env python3\r\nprint(1)\r\n")
    two.go("s", "wsl")
    top = two.lin.config_dir / "skills/s"
    assert subprocess.run([str(top / "run.sh")], capture_output=True).stdout == b"ran\n"
    assert b"\r" not in (top / "tool").read_bytes() and (top / "SKILL.md").read_bytes().count(b"\r\n") == SKILL.count("\n")
    assert {p.name: oct(p.stat().st_mode & 0o777) for p in top.iterdir()} == {"SKILL.md": "0o600", "run.sh": "0o700", "tool": "0o700"}
    assert two.row("s")["state"] == "same"


def test_undo_gives_a_file_its_permissions_back(two):
    f = two.put(two.lin, "skills/s/run.sh", b"#!/bin/sh\necho old\n")
    extra = two.put(two.lin, "skills/s/more.sh", b"#!/bin/sh\n")
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    f.chmod(0o700)
    extra.chmod(0o750)
    two.put(two.win, "skills/s/SKILL.md", SKILL)
    two.put(two.win, "skills/s/run.sh", b"#!/bin/sh\r\necho new\r\n")
    uid = two.go("s", "wsl")
    assert mode_is(f, 0o700) and not extra.exists()
    two.undo(uid)
    assert mode_is(f, 0o700) and mode_is(extra, 0o750)


@posix
def test_from_windows_the_permissions_go_through_wsl(two, monkeypatch):
    ran = []
    monkeypatch.setattr(wsl, "distro_of", lambda p: "Ubuntu" if str(p).startswith(str(two.lin.root)) else None)
    monkeypatch.setattr(wsl, "check", lambda p: None)
    monkeypatch.setattr(wsl, "run", lambda distro, *argv: (ran.append(argv), "")[1])
    two.put(two.win, "skills/s/SKILL.md", SKILL)
    two.put(two.win, "skills/s/run.sh", b"#!/bin/sh\r\n")
    two.go("s", "wsl")
    folder = str(two.lin.config_dir / "skills/s")
    assert ("chmod", "--", "700", f"{folder}/run.sh") in ran and ("chmod", "--", "600", f"{folder}/SKILL.md") in ran


def shop(two):
    (two.tmp / "mnt/d/shop").mkdir(parents=True)
    two.lin.claude_json.write_text(json.dumps({"projects": {"/mnt/d/shop": {}}}))
    two.win.claude_json.write_text(json.dumps({"projects": {"D:/shop": {}}}))
    return f"projects/{encode('/mnt/d/shop')}/memory", f"projects/{encode('D:/shop')}/memory"


def test_a_note_comes_with_its_line_in_the_index(two):
    a, b = shop(two)
    two.put(two.lin, f"{a}/pay.md", "Stripe\n")
    two.put(two.lin, f"{a}/MEMORY.md", "- [Other](other.md) - o\n- [Pay](pay.md) - we use Stripe\n")
    two.put(two.win, f"{b}/MEMORY.md", b"- [Tax](tax.md) - t\r\n")
    before = tree(two.tmp)
    p = two.look("shop/pay.md")
    assert {f["name"]: f["what"] for f in p["files"]} == {"pay.md": "new", "MEMORY.md": "changed"}
    uid = two.go("shop/pay.md")
    assert two.read(two.win, f"{b}/MEMORY.md") == b"- [Tax](tax.md) - t\r\n- [Pay](pay.md) - we use Stripe\r\n"
    two.undo(uid)
    assert tree(two.tmp) == before


def test_a_changed_note_replaces_its_line(two):
    a, b = shop(two)
    two.put(two.lin, f"{a}/pay.md", "Paddle\n")
    two.put(two.lin, f"{a}/MEMORY.md", "- [Pay](pay.md) - Paddle\n")
    two.put(two.win, f"{b}/pay.md", "Stripe\n")
    two.put(two.win, f"{b}/MEMORY.md", "- [Pay](pay.md) - Stripe\n- [Tax](tax.md) - t\n")
    two.go("shop/pay.md")
    assert two.read(two.win, f"{b}/MEMORY.md") == b"- [Pay](pay.md) - Paddle\n- [Tax](tax.md) - t\n"


# --- which side changed -------------------------------------------------------------------------


def copied(two):
    two.put(two.lin, "CLAUDE.md", "one\n")
    return two.go("CLAUDE.md")


def changed(two):
    r = two.row("CLAUDE.md")
    return r["state"], r["changed"]


def test_which_side_changed_since_the_copy(two):
    copied(two)
    assert changed(two) == ("same", None)
    two.put(two.lin, "CLAUDE.md", "two\n")
    assert changed(two) == ("different", "wsl")
    two.put(two.win, "CLAUDE.md", "three\n")
    assert changed(two) == ("different", "both")
    two.put(two.lin, "CLAUDE.md", "one\r\n")
    assert changed(two) == ("different", "windows")


def test_without_a_copy_it_is_only_different(two):
    two.put(two.lin, "CLAUDE.md", "one\n")
    two.put(two.win, "CLAUDE.md", "two\n")
    assert changed(two) == ("different", None)
    assert not (runfile.home() / "sync.json").exists()  # looking writes nothing


@pytest.mark.parametrize("spoil", ["gone", "broken", "other-install", "other-folder", "odd", "newer"])
def test_a_baseline_that_is_not_ours_says_nothing(two, spoil):
    """Each install keeps its own list. One from the other install, or one that can't be read, is no evidence."""
    copied(two)
    two.put(two.lin, "CLAUDE.md", "two\n")
    f = runfile.home() / "sync.json"
    data = json.loads(f.read_text())
    if spoil == "gone":
        f.unlink()
    elif spoil == "broken":
        f.write_text("{oops")
    elif spoil == "other-install":  # the same two homes, seen from Windows
        data["pair"] = [["windows", "C:\\Users\\Jane Doe\\.claude"], ["wsl:Ubuntu", "\\\\wsl.localhost\\Ubuntu\\home\\user\\.claude"]]
    elif spoil == "other-folder":
        data["pair"][0][1] += "-2"
    elif spoil == "odd":
        data["rows"] = {k: ["x"] for k in data["rows"]}
    else:
        data["format"] = 99
    if spoil not in ("gone", "broken"):
        f.write_text(json.dumps(data))
    assert changed(two) == ("different", None)
    p = two.look("CLAUDE.md")
    assert p["warnings"] == []  # nor does the dialog claim anything


def test_a_copy_by_the_other_install_is_taken_over_when_seen(two):
    copied(two)
    two.put(two.lin, "CLAUDE.md", "two\n")
    two.put(two.win, "CLAUDE.md", "two\n")  # the other install, or by hand
    assert changed(two) == ("same", None)
    two.put(two.win, "CLAUDE.md", "three\n")
    assert changed(two) == ("different", "windows")


def test_undo_takes_the_baseline_back_too(two):
    two.put(two.lin, "CLAUDE.md", "one\n")
    two.put(two.win, "CLAUDE.md", "mine\n")
    uid = two.go("CLAUDE.md")
    two.undo(uid)
    assert changed(two) == ("different", None)  # not "changed on Windows": nobody changed it
    two.go("CLAUDE.md")
    two.put(two.lin, "CLAUDE.md", "two\n")
    uid = two.go("CLAUDE.md")
    two.undo(uid)
    assert changed(two) == ("different", "wsl")  # as before that second copy


def test_a_change_you_would_lose_needs_a_tick(two):
    copied(two)
    two.put(two.lin, "CLAUDE.md", "two\n")
    assert two.look("CLAUDE.md")["warnings"] == []
    [w] = two.look("CLAUDE.md", "wsl")["warnings"]  # backwards, over the newer one
    assert w["code"] == "changed"
    two.put(two.win, "CLAUDE.md", "three\n")
    [w] = two.look("CLAUDE.md")["warnings"]
    assert w["code"] == "changed" and "both sides" in w["text"]
    refused(two, "needs-ack", lambda: two.go("CLAUDE.md", acks=[]))
    two.go("CLAUDE.md")
    assert two.read(two.win, "CLAUDE.md") == b"two\n"


def test_shorter_retention_needs_a_tick(two):
    two.settings(two.lin, cleanupPeriodDays=7)
    [w] = two.look("cleanupPeriodDays")["warnings"]
    assert "7 days" in w["text"] and w["strong"]
    refused(two, "needs-ack", lambda: two.go("cleanupPeriodDays", acks=[]))


# --- what is refused ----------------------------------------------------------------------------


@posix
def test_what_can_never_be_copied(two):
    hook = {"type": "command", "command": "python x.py"}
    two.settings(two.lin, env={"API": KEY}, apiKeyHelper="x", statusLine={"type": "command", "command": "x"}, hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}, permissions={"defaultMode": "bypassPermissions"}, enabledPlugins={"a@m": True})
    two.lin.claude_json.write_text(json.dumps({"mcpServers": {"sor": {"type": "http", "url": "https://example.com/mcp"}}}))
    two.put(two.lin, "plugins/installed_plugins.json", json.dumps({"plugins": {"a@m": [{"scope": "user"}]}}))
    two.put(two.lin, "agents/a:b.md", "x")
    two.put(two.lin, "skills/k/SKILL.md", SKILL)
    two.put(two.lin, "skills/k/.credentials.json", "{}")
    out = two.put(two.lin, "real.md", "x")
    os.symlink(out, two.lin.config_dir / "CLAUDE.md")
    rows = sync.build(two.homes, two.db)["rows"]
    assert len(rows) == 11 and {k for r in rows for k in [r["kind"]]} >= {"hook", "mcp", "plugin", "setting"}
    before = tree(two.tmp)
    for r in rows:
        assert r["copy_to"] == [], r["name"]
        for to in ("windows", "wsl"):
            with pytest.raises((writes.WriteRefused, writes.NotFound)):
                sync_copy.preview(two.homes, two.db, r["id"], to, two.store)
    assert tree(two.tmp) == before


def test_where_a_row_can_go(two):
    two.put(two.lin, "agents/a.md", "x")
    two.put(two.win, "agents/b.md", "x")
    for h in two.homes:
        two.put(h, "agents/c.md", h.id)
        two.put(h, "agents/d.md", "x")
    assert {n: r["copy_to"] for (_, n), r in two.rows().items()} == {"a": ["windows"], "b": ["wsl"], "c": ["wsl", "windows"], "d": []}


@pytest.mark.parametrize("side", ["lin", "win"])
def test_a_file_that_changed_since_the_preview(two, side):
    two.put(two.lin, "CLAUDE.md", "one\n")
    two.put(two.win, "CLAUDE.md", "two\n")
    p = two.look("CLAUDE.md")
    two.put(getattr(two, side), "CLAUDE.md", "just now\n")
    refused(two, "changed", lambda: sync_copy.apply(two.homes, two.db, two.store, p["confirm_id"], []))


def test_a_new_file_in_the_skill_since_the_preview(two):
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    two.put(two.win, "skills/s/SKILL.md", "x")
    p = two.look("s")
    two.put(two.win, "skills/s/mine.md", "just now\n")
    refused(two, "changed", lambda: sync_copy.apply(two.homes, two.db, two.store, p["confirm_id"], []))


def test_a_copy_that_fails_halfway_leaves_nothing(two, monkeypatch):
    for n in ("SKILL.md", "a.md", "b.md"):
        two.put(two.lin, f"skills/s/{n}", SKILL)
    two.put(two.win, "skills/s/SKILL.md", "old\n")
    two.put(two.win, "skills/s/extra.md", "extra\n")
    real, n = writes.create_new, []

    def failing(path, data, mode=None, was=None):
        if str(two.win.root) in str(path):
            n.append(path)
            if len(n) == 2:
                raise PermissionError("locked")
        return real(path, data)

    p = two.look("s")
    before = tree(two.tmp)
    monkeypatch.setattr(writes, "create_new", failing)
    with pytest.raises(OSError):
        sync_copy.apply(two.homes, two.db, two.store, p["confirm_id"], [])
    assert tree(two.tmp) == before and not (runfile.home() / "sync.json").exists()


def test_a_linked_folder_on_the_way_is_refused(two):
    two.put(two.lin, "agents/a.md", "x")
    out = two.tmp / "out"
    out.mkdir()
    os.symlink(out, two.win.config_dir / "agents")
    refused(two, "link", lambda: two.look("a"))
    assert list(out.iterdir()) == []


def test_the_trash_page_can_undo_it(two):
    uid = copied(two)
    [t] = trash.listing(two.homes, two.db)
    assert (t["id"], t["kind"], t["title"], t["undo"], t["home"]) == (uid, "copy", "CLAUDE.md", "edit", "windows")


def test_through_the_api(two):
    two.settings(two.lin, cleanupPeriodDays=365)
    c = two.client()
    [r] = c.get("/api/sync").json()["rows"]
    p = c.post("/api/sync/copy/preview", json={"row": r["id"], "to": "windows"}).json()
    done = c.post("/api/sync/copy/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}).json()
    assert c.get("/api/sync").json()["rows"][0]["state"] == "same"
    assert c.post("/api/sync/copy/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}).status_code == 409  # once
    u = c.post("/api/global/undo/preview", json={"undo_id": done["undo_id"]}).json()
    assert c.post("/api/global/undo/apply", json={"confirm_id": u["confirm_id"]}).status_code == 200
    assert not (two.win.config_dir / "settings.json").exists()
    assert c.post("/api/sync/copy/preview", json={"row": "nope", "to": "windows"}).status_code == 404
    assert c.post("/api/sync/copy/preview", json={"row": r["id"], "to": "../x"}).status_code == 404
    assert c.post("/api/sync/copy/preview", json={"row": r["id"], "to": "windows"}, headers={**HEAD, "Origin": "http://evil"}).status_code == 403


def test_a_stopped_ubuntu_is_not_started_for_a_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    wsl.forget_all()
    w = World(tmp_path, monkeypatch)
    c = w.client()
    rows = c.get("/api/sync", params={"fresh": True}).json()["rows"]
    r = next(r for r in rows if r["copy_to"])
    w.stop()
    got = c.post("/api/sync/copy/preview", json={"row": r["id"], "to": r["copy_to"][0]})
    assert got.status_code == 409 and got.json()["code"] == "stopped" and w.touched == []
    wsl.forget_all()


# --- /code-review -------------------------------------------------------------------------------


def test_allow_rules_are_never_copied_and_lost_rules_need_a_tick(two):
    two.settings(two.lin, permissions={"allow": ["Bash(*)"], "deny": ["Read(x)"], "ask": ["Bash(git push *)"]})
    two.settings(two.win, permissions={"deny": ["Read(x)", "Bash(rm *)", "Read(**/.env)"], "ask": []})
    r = two.row("permissions.allow")
    assert r["can"] == "look" and r["copy_to"] == [] and "without asking" in r["why"]
    [w] = [w for w in two.look("permissions.deny")["warnings"] if w.get("strong")]
    assert "Bash(rm *)" in w["text"] and "Read(**/.env)" in w["text"] and "Read(x)" not in w["text"]
    with pytest.raises(writes.WriteRefused):
        two.go("permissions.deny", acks=[])
    assert not [w for w in two.look("permissions.deny", "wsl")["warnings"] if w.get("strong")]  # only adds rules
    assert not [w for w in two.look("permissions.ask")["warnings"] if w.get("strong")]


def test_a_single_file_named_after_secrets_is_compared_but_not_copied(two):
    two.put(two.lin, "agents/secret-scanner.md", "a\n")
    two.put(two.win, "agents/secret-scanner.md", "b\n")
    two.put(two.lin, "rules/no-secrets.md", "x\n")
    r = two.row("secret-scanner")
    assert r["state"] == "different" and r["copy_to"] == [] and "keys" in r["why"]
    r = two.row("rules/no-secrets.md")
    assert r["state"] == "only" and r["copy_to"] == [] and "keys" in r["why"]


@pytest.mark.parametrize("to", ["windows", "wsl"])
def test_a_note_for_a_side_without_notes_there(two, to):
    a, b = shop(two)
    src, dst, mine, other = (two.lin, two.win, a, b) if to == "windows" else (two.win, two.lin, b, a)
    two.put(src, f"{mine}/pay.md", "Stripe\n")
    two.put(src, f"{mine}/MEMORY.md", "- [Pay](pay.md) - we use Stripe\n")
    before = tree(two.tmp)
    uid = two.go("shop/pay.md", to)
    assert two.read(dst, f"{other}/pay.md") == b"Stripe\n" and b"(pay.md)" in two.read(dst, f"{other}/MEMORY.md")
    assert two.row("shop/pay.md")["state"] == "same"
    two.undo(uid)
    assert tree(two.tmp) == before


@posix
def test_two_new_names_that_windows_takes_for_one(two):
    two.put(two.lin, "skills/s/SKILL.md", SKILL)
    two.put(two.lin, "skills/s/a.md", "1")
    two.put(two.lin, "skills/s/A.md", "2")
    refused(two, "name", lambda: two.look("s"))


@pytest.mark.parametrize("ours, theirs", [("docs/a.md", "docs"), ("docs", "docs/a.md"), ("docs", "docs/.env")])
def test_a_file_on_one_side_and_a_folder_on_the_other(two, ours, theirs):
    for h, rel in ((two.lin, ours), (two.win, theirs)):
        two.put(h, "skills/s/SKILL.md", SKILL)
        two.put(h, f"skills/s/{rel}", "x")
    refused(two, "shape", lambda: two.look("s"))


def test_an_empty_folder_where_a_file_goes(two):
    for h in (two.lin, two.win):
        two.put(h, "skills/s/SKILL.md", SKILL)
    two.put(two.lin, "skills/s/docs", "x")
    (two.win.config_dir / "skills/s/docs").mkdir()
    refused(two, "shape", lambda: two.look("s"))


def test_undo_of_a_note_keeps_what_claude_added_to_the_index(two):
    """Part C: the same for a line that was replaced."""
    a, b = shop(two)
    two.put(two.lin, f"{a}/pay.md", "Stripe\n")
    two.put(two.lin, f"{a}/MEMORY.md", "- [Pay](pay.md) - we use Stripe\n")
    two.put(two.win, f"{b}/pay.md", "PayPal\n")
    index = two.put(two.win, f"{b}/MEMORY.md", "- [Pay](pay.md) - we use PayPal\n")
    uid = two.go("shop/pay.md")
    index.write_bytes(index.read_bytes() + b"- [New](new.md) - n\n")
    two.undo(uid)
    assert index.read_bytes() == b"- [Pay](pay.md) - we use PayPal\n- [New](new.md) - n\n" and two.read(two.win, f"{b}/pay.md") == b"PayPal\n"


def test_undo_of_a_note_copied_before_its_folder_was_kept(two):
    a, b = shop(two)
    two.put(two.lin, f"{a}/pay.md", "Stripe\n")
    two.put(two.lin, f"{a}/MEMORY.md", "- [Pay](pay.md) - Stripe\n")
    uid = two.go("shop/pay.md")
    d = writes.trash_root() / uid
    m = writes.read_manifest(d)
    for f in m["files"]:
        del f["ref"]["sync"]["mem"]
    writes.write_manifest(d, m)
    two.undo(uid)
    assert not (two.win.config_dir / b / "pay.md").exists()
