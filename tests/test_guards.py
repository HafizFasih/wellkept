"""Guards: made, shown, undone and removed without touching anything else.

One save = the script in ~/.claude/hooks/ + one entry in a settings file (+ one line in the repo's own
.git/info/exclude when settings.local.json isn't ignored yet)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from wellkept import guard_script, writes, wsl
from wellkept.features import global_edit, guards, inventory, trash
from wellkept.homes import Home
from wellkept.server import create_app

# As in a real file: not Claude Code's spacing, other hooks around, a key that must never be shown.
KEY = "sk-" + "ant-api03-" + "SECRET" * 4
MINE = """{
  "permissions": { "deny": ["Read(**/.env)"] },
  "env": { "MY_KEY": "%s" },
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash|Edit", "hooks": [ { "type": "command", "command": "python3 \\"$HOME/.claude/hooks/guard.py\\"", "timeout": 10 } ] }
    ],
    "PostToolUse": [ { "matcher": "Edit", "hooks": [ { "type": "command", "command": "python3 format.py" } ] } ]
  }
}
""" % KEY

TOOLS = ["Bash", "PowerShell"] if os.name == "nt" else ["Bash"]  # what a guard watches there
COST = guards.COST_MS[os.name == "nt"]


def git(folder, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(folder), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))  # git must not read your own ignore file either
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    root = tmp_path / "u"
    (root / ".claude").mkdir(parents=True)
    app = root / "app"
    app.mkdir()
    git(app, "init", "-q")
    (root / ".claude" / "settings.json").write_text(MINE)
    (root / ".claude.json").write_text(json.dumps({"projects": {str(app): {}, str(root / "plain"): {}}}))
    (root / "plain").mkdir()
    if os.name == "nt":  # here the guards run in the shell that comes with Git for Windows
        return Home("wsl", "Test on WSL", root, str(root), True, root / ".claude")
    return Home("wsl", "Test on WSL", root, str(root), False, root / ".claude")


@pytest.fixture
def store():
    return writes.ConfirmStore()


def settings(h, project=None):
    return Path(project) / ".claude" / "settings.local.json" if project else h.config_dir / "settings.json"


def ask(h, store, kind="env", stop=(), say="Use .env.example.", project=None):
    return guards.preview([h], h.id, project, kind, list(stop), say, store)


def make(h, store, **kw):
    return global_edit.apply([h], store, ask(h, store, **kw)["confirm_id"])


def undo(h, store, undo_id):
    return global_edit.undo_apply([h], store, global_edit.undo_preview([h], undo_id, store)["confirm_id"])


def listed(h):
    return guards.build([h])["guards"]


def tree(root):
    """Every file and folder below, with its bytes (git's own files too)."""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in sorted(root.rglob("*"))}


def fire(entry, command):
    """Start the hook of a settings entry as Claude Code does."""
    hook = entry["hooks"][0]
    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}, separators=(",", ":"))
    return subprocess.run([hook["command"], *hook["args"]], input=data.encode(), capture_output=True)


def ours(h, project=None):
    data = json.loads(settings(h, project).read_text(encoding="utf-8-sig"))
    return [e for e in data["hooks"]["PreToolUse"] if "/hooks/wellkept-" in json.dumps(e)]


# ---- making one ----


def test_a_guard_works_right_after_it_was_made(h, store):
    make(h, store)
    [entry] = ours(h)
    assert entry["matcher"] == "|".join(TOOLS) and entry["hooks"][0]["timeout"] == 5
    r = fire(entry, "cat .env")
    assert r.returncode == 2 and r.stderr == b"Use .env.example.\n"
    assert fire(entry, "source .env && npm start").returncode == 0


def test_only_our_lines_are_added(h, store):
    out = ask(h, store)
    assert settings(h).read_text() == MINE and not (h.config_dir / "hooks").exists()  # a preview writes nothing
    global_edit.apply([h], store, out["confirm_id"])
    new = settings(h).read_text()
    kept = [ln for ln in MINE.splitlines()]
    assert all(ln in new for ln in kept if not ln.endswith("] }"))
    data, old = json.loads(new), json.loads(MINE)
    assert data["hooks"]["PreToolUse"][:1] == old["hooks"]["PreToolUse"] and len(data["hooks"]["PreToolUse"]) == 2
    del data["hooks"]["PreToolUse"][1]
    assert data == old


def test_the_confirm_screen_has_all_it_needs(h, store):
    out = ask(h, store)
    files = {f["name"]: f for f in out["files"]}
    assert set(files) == {"settings.json", next(n for n in files if n.startswith("wellkept-"))}
    s = next(f for n, f in files.items() if n != "settings.json")
    assert s["new"] and "Use .env.example." in s["text"] and s["text"].startswith("#!/bin/sh")
    assert KEY not in json.dumps(out) and any(ln.startswith("+") and "matcher" in ln for ln in files["settings.json"]["diff"])
    assert out["cost_ms"] == COST and out["tools"] == TOOLS
    assert out["gaps"] == [{"show": g["show"], "note": g["note"]} for g in guard_script.gaps("env")]
    assert "source .env" in out["allowed"] and out["warnings"] == []
    assert out["say"] == "Use .env.example." and out["home_label"] == "Test on WSL"


STARTS = {
    "no settings file": None,
    "empty": b"{}",
    "windows lines": MINE.replace("\n", "\r\n").encode(),
    "bom": b"\xef\xbb\xbf" + MINE.encode(),
    "mine": MINE.encode(),
    "no hooks": b'{\n\t"model": "opus"\n}',
}


@pytest.mark.parametrize("start", STARTS)
def test_undo_puts_every_byte_back(h, store, start):
    settings(h).unlink()
    if STARTS[start] is not None:
        settings(h).write_bytes(STARTS[start])
    before = tree(h.root)
    done = make(h, store)
    assert fire(ours(h)[0], "cat .env").returncode == 2
    undo(h, store, done["undo_id"])
    assert tree(h.root) == before  # also no folder left behind


def test_undo_after_other_changes_takes_out_only_our_entry(h, store):
    done = make(h, store)
    data = json.loads(settings(h).read_text())
    data["model"] = "opus"  # Claude Code saves a setting, in its own spacing
    data["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "later.sh"}]})
    settings(h).write_text(json.dumps(data, indent=2) + "\n")
    seen = global_edit.undo_preview([h], done["undo_id"], store)
    assert KEY not in json.dumps(seen)
    global_edit.undo_apply([h], store, seen["confirm_id"])
    want = json.loads(MINE)
    want["model"] = "opus"
    want["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "later.sh"}]})
    assert settings(h).read_text() == json.dumps(want, indent=2) + "\n"
    assert not (h.config_dir / "hooks").exists()


def test_undo_when_our_entry_was_edited_is_refused(h, store):
    done = make(h, store)
    before = settings(h).read_text().replace('"timeout": 5', '"timeout": 50')
    settings(h).write_text(before)
    with pytest.raises(writes.WriteRefused, match="entry"):
        global_edit.undo_preview([h], done["undo_id"], store)
    assert settings(h).read_text() == before and listed(h)


def test_the_undo_dialog_shows_the_settings_change_not_the_whole_script(h, store):
    done = make(h, store, project=str(h.root / "app"))
    seen = global_edit.undo_preview([h], done["undo_id"], store)
    assert "script" in seen["guard"] and any(ln.startswith("-") and "matcher" in ln for ln in seen["diff"])
    assert [c["file"] for c in seen["copies"]] == ["exclude"] and "awk" not in json.dumps(seen)
    undo(h, store, done["undo_id"])
    make(h, store)
    gone = global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    seen = global_edit.undo_preview([h], gone["undo_id"], store)
    assert "back" in seen["guard"] and any(ln.startswith("+") and "matcher" in ln for ln in seen["diff"])


@pytest.mark.parametrize("what", ["gone", "broken"])
def test_undo_with_a_missing_or_broken_script_still_removes_the_entry(h, store, what):
    done = make(h, store)
    [f] = (h.config_dir / "hooks").iterdir()
    f.unlink() if what == "gone" else f.write_text("if [ x\nfi fi (")
    undo(h, store, done["undo_id"])
    assert settings(h).read_text() == MINE and not (h.config_dir / "hooks").exists()


def test_undo_when_the_entry_is_already_gone(h, store):
    done = make(h, store)
    settings(h).write_text('{"model": "opus"}')
    undo(h, store, done["undo_id"])
    assert settings(h).read_text() == '{"model": "opus"}' and not (h.config_dir / "hooks").exists()


@pytest.mark.parametrize("project", [False, True])
@pytest.mark.parametrize("fail", [1, 2, 3])
def test_a_save_that_fails_halfway_leaves_nothing(h, store, monkeypatch, project, fail):
    app = str(h.root / "app") if project else None
    before = tree(h.root)
    out = ask(h, store, project=app)
    count = {"n": 0}

    def failing(real):
        def write(*a):
            count["n"] += 1
            if count["n"] == fail:
                raise OSError("disk full")
            return real(*a)
        return write

    monkeypatch.setattr(writes, "create_new", failing(writes.create_new))
    monkeypatch.setattr(writes, "atomic_write", failing(writes.atomic_write))
    if fail > (3 if project else 2):
        return
    with pytest.raises(OSError):
        global_edit.apply([h], store, out["confirm_id"])
    assert tree(h.root) == before and not list(writes.trash_root().iterdir())


def test_an_undo_that_fails_halfway_puts_everything_back(h, store, monkeypatch):
    done = make(h, store)
    before = tree(h.root)
    out = global_edit.undo_preview([h], done["undo_id"], store)
    monkeypatch.setattr(writes, "move", lambda *a: (_ for _ in ()).throw(OSError("in use")))
    with pytest.raises(OSError):
        global_edit.undo_apply([h], store, out["confirm_id"])
    assert tree(h.root) == before


@pytest.mark.parametrize("text", ["{ broken", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": {}}}'])
def test_a_settings_file_of_another_shape_is_refused(h, store, text):
    settings(h).write_text(text)
    with pytest.raises(writes.WriteRefused):
        ask(h, store)
    assert settings(h).read_text() == text


def test_a_linked_settings_file_or_hooks_folder_is_refused(h, store, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (h.config_dir / "hooks").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(writes.WriteRefused):
        ask(h, store)
    (h.config_dir / "hooks").unlink()
    settings(h).rename(tmp_path / "s.json")
    settings(h).symlink_to(tmp_path / "s.json")
    with pytest.raises(writes.WriteRefused):
        ask(h, store)


def test_a_file_that_changed_since_the_preview_is_refused(h, store):
    out = ask(h, store)
    settings(h).write_text(MINE + "\n")
    with pytest.raises(writes.WriteRefused):
        global_edit.apply([h], store, out["confirm_id"])
    assert not (h.config_dir / "hooks").exists()


def test_the_same_guard_twice_is_refused(h, store):
    make(h, store)
    with pytest.raises(writes.WriteRefused, match="already"):
        ask(h, store)
    make(h, store, kind="command", stop=["npm", "npx"], say="Use pnpm.")
    with pytest.raises(writes.WriteRefused, match="already"):
        ask(h, store, kind="command", stop=["npx", "npm"], say="Other words.")
    make(h, store, kind="command", stop=["pip"], say="Use uv.")
    assert len(listed(h)) == 3


def test_unknown_homes_projects_and_bad_words_are_refused(h, store):
    with pytest.raises(writes.NotFound):
        guards.preview([h], "nope", None, "env", [], "x", store)
    with pytest.raises(writes.NotFound):
        ask(h, store, project="/etc")
    with pytest.raises(writes.WriteRefused):
        ask(h, store, kind="command", stop=["npm; ls"])


def test_a_guard_that_does_not_stop_its_sample_is_not_installed(h, store, monkeypatch):
    before, seen = tree(h.root), []
    for code in (0, None):  # for example: no awk on this machine, or no shell
        monkeypatch.setattr(guards, "_try", lambda h_, argv, cmd: seen.append((Path(argv[-1]).is_file(), settings(h).read_text() == MINE)) or code)
        with pytest.raises(writes.WriteRefused, match="doesn't work"):
            make(h, store)
        assert tree(h.root) == before
    assert seen == [(True, True)] * 2  # tried as the real file, before any settings entry names it


# ---- for one project ----


def test_a_project_guard_goes_into_its_own_local_settings(h, store):
    app = h.root / "app"
    make(h, store, project=str(app))
    assert settings(h).read_text() == MINE
    assert fire(ours(h, app)[0], "git add -f .env").returncode == 2
    assert [p.name for p in (h.config_dir / "hooks").iterdir()][0].startswith("wellkept-")
    assert git(app, "status", "--porcelain") == ""  # settings.local.json is ignored, so `git add .` can't take it


def test_the_ignore_line_is_shown_and_undone(h, store):
    app = h.root / "app"
    before = tree(h.root)
    out = ask(h, store, project=str(app))
    [line] = [f for f in out["files"] if f["name"] == ".git/info/exclude"]
    assert any(ln.startswith("+") and "settings.local.json" in ln for ln in line["diff"])
    done = global_edit.apply([h], store, out["confirm_id"])
    undo(h, store, done["undo_id"])
    assert tree(h.root) == before


def test_undo_takes_only_our_ignore_line_when_others_were_added(h, store):
    app = h.root / "app"
    done = make(h, store, project=str(app))
    ex = app / ".git" / "info" / "exclude"
    ex.write_text(ex.read_text() + "mine.txt\n")
    undo(h, store, done["undo_id"])
    assert "settings.local.json" not in ex.read_text() and ex.read_text().endswith("mine.txt\n")


def test_no_ignore_line_when_git_already_ignores_it(h, store):
    app = h.root / "app"
    (app / ".gitignore").write_text(".claude/settings.local.json\n")
    assert not any("exclude" in f["name"] for f in ask(h, store, project=str(app))["files"])


def test_a_folder_without_git_needs_no_ignore_line(h, store):
    out = ask(h, store, project=str(h.root / "plain"))
    assert len(out["files"]) == 2 and out["warnings"] == []


def test_a_subfolder_of_a_repo_is_ignored_too(h, store):
    sub = h.root / "app" / "web"
    sub.mkdir()
    (h.root / ".claude.json").write_text(json.dumps({"projects": {str(sub): {}}}))
    make(h, store, project=str(sub))
    assert git(h.root / "app", "status", "--porcelain") == ""


def test_a_local_settings_file_that_is_in_git_gets_a_warning(h, store):
    app = h.root / "app"
    (app / ".claude").mkdir()
    settings(h, app).write_text("{}\n")
    git(app, "add", "-f", ".claude/settings.local.json")
    out = ask(h, store, project=str(app))
    assert "in git" in out["warnings"][0]["text"] and not any("exclude" in f["name"] for f in out["files"])


def test_a_worktree_is_refused_with_the_main_folder(h, store):
    app, tree_ = h.root / "app", h.root / "tree"
    git(app, "commit", "-q", "--allow-empty", "-m", "x")
    git(app, "worktree", "add", "-q", str(tree_))
    (h.root / ".claude.json").write_text(json.dumps({"projects": {str(tree_): {}}}))
    with pytest.raises(writes.WriteRefused, match="app"):
        ask(h, store, project=str(tree_))


# ---- what the page shows ----


def test_the_list(h, store):
    app = str(h.root / "app")
    make(h, store)
    make(h, store, kind="command", stop=["npm"], say="Use pnpm.", project=app)
    a, b = sorted(listed(h), key=lambda g: g["project"] or "")
    assert (a["kind"], a["scope"], a["state"], a["problem"], a["cost_ms"]) == ("env", "user", "ok", None, COST)
    assert (b["kind"], b["stop"], b["say"], b["project"], b["state"]) == ("command", ["npm"], "Use pnpm.", app, "ok")
    assert a["id"] != b["id"] and not any(k.startswith("_") for k in a)


BREAK = {
    "script missing": lambda f, s: f.unlink(),
    "script broken": lambda f, s: f.write_text("if [ x\nfi fi ("),
    "script broken (cut)": lambda f, s: f.write_bytes(f.read_bytes()[:900]),
    "script broken (empty)": lambda f, s: f.write_bytes(b""),
    "script can't be read": lambda f, s: f.chmod(0),
    "hooks are turned off": lambda f, s: s.write_text(s.read_text().replace('"permissions"', '"disableAllHooks": true, "permissions"', 1)),
    "settings entry was changed": lambda f, s: s.write_text(s.read_text().replace(f'"matcher": "{"|".join(TOOLS)}",', '"matcher": "Edit",', 1)),
}
if os.name == "nt":
    del BREAK["script can't be read"]  # chmod can't take that away there


@pytest.mark.parametrize("why", BREAK)
def test_a_guard_that_cannot_run_is_shown_as_not_working(h, store, why):
    make(h, store)
    [f] = (h.config_dir / "hooks").iterdir()
    BREAK[why](f, settings(h))
    [g] = listed(h)
    assert g["state"] == "broken" and g["problem"].startswith(why.split(" (")[0])
    assert g["name"]


def test_a_guard_whose_shell_or_awk_is_gone_is_not_working(h, store, monkeypatch):
    make(h, store)
    monkeypatch.setattr(guards, "_try", lambda *a: 0)
    assert listed(h)[0]["state"] == "broken" and "doesn't stop" in listed(h)[0]["problem"]
    monkeypatch.setattr(guards, "_try", lambda *a: None)  # couldn't be started from here: not known, never "works"
    assert listed(h)[0]["state"] == "unknown"


def test_a_script_that_was_changed_is_never_run(h, store):
    make(h, store)
    [f] = (h.config_dir / "hooks").iterdir()
    f.write_text(f.read_text() + f"\ntouch {h.root}/RAN\n")
    s = f.read_text().replace("exit 42", "touch RAN; exit 42")
    f.write_text(s)
    assert listed(h)[0]["state"] == "broken" and not (h.root / "RAN").exists()


@pytest.mark.parametrize("broken", [False, True])
def test_remove_and_undo_the_removal(h, store, broken):
    make(h, store)
    if broken:
        next((h.config_dir / "hooks").iterdir()).write_text("(")
    before = tree(h.root)
    out = guards.remove_preview([h], listed(h)[0]["id"], store)
    done = global_edit.apply([h], store, out["confirm_id"])
    assert settings(h).read_text() == MINE and listed(h) == [] and not list((h.config_dir / "hooks").iterdir())
    undo(h, store, done["undo_id"])
    assert tree(h.root) == before


def test_remove_with_a_missing_script(h, store):
    make(h, store)
    next((h.config_dir / "hooks").iterdir()).unlink()
    global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    assert settings(h).read_text() == MINE


def test_the_trash_page_names_it_and_can_undo(h, store, tmp_path):
    make(h, store)
    [row] = trash.listing([h], tmp_path / "none.db")
    assert row["kind"] == "guard" and row["undo"] == "edit" and ".env" in row["title"]


def test_the_inventory_hook_row_points_to_the_guard(h, store):
    make(h, store)
    hook = next(i for i in inventory.build([h])["items"] if i["kind"] == "hook" and i["detail"].get("guard"))
    assert hook["actions"] == [] and "wellkept-" in hook["detail"]["command"] and hook["badges"] == []
    next((h.config_dir / "hooks").iterdir()).unlink()
    hook = next(i for i in inventory.build([h])["items"] if i["kind"] == "hook" and i["detail"].get("guard"))
    assert "script not found" in hook["badges"][0]["text"]


# ---- .env files that git doesn't ignore ----


def leaks(h):
    return [(Path(x["project"]).name, x["file"], x["state"]) for x in guards.build([h])["leaks"]]


def test_an_env_file_git_does_not_ignore_is_a_warning(h):
    app = h.root / "app"
    (app / "web").mkdir()
    for f in (".env", "web/.env.local", ".env.example", ".envrc"):
        (app / f).write_text("KEY=CANARY-KIWI")
    (h.root / "plain" / ".env").write_text("KEY=CANARY-KIWI")  # no git, nothing to commit
    assert sorted(leaks(h)) == [("app", ".env", "not-ignored"), ("app", "web/.env.local", "not-ignored")]
    (app / ".gitignore").write_text(".env\n.env.local\n")
    assert leaks(h) == []
    git(app, "add", "-f", ".env")
    assert leaks(h) == [("app", ".env", "in-git")]
    assert "CANARY" not in json.dumps(guards.build([h]))


def test_when_git_cannot_answer_nothing_is_claimed(h, monkeypatch):
    (h.root / "app" / ".env").write_text("K=1")
    monkeypatch.setattr(guards.gitcheck, "run", lambda *a, **k: None)
    out = guards.build([h])
    assert out["leaks"] == [] and out["unchecked"] == [str(h.root / "app")]


def test_a_repos_own_config_never_starts_a_program(h):
    app = h.root / "app"
    (app / ".env").write_text("K=1")
    git(app, "config", "core.fsmonitor", f"touch {h.root}/RAN; false")
    assert leaks(h) and not (h.root / "RAN").exists()


# ---- rules that could be guards ----


def test_rules_that_name_a_command_become_ideas(h):
    (h.config_dir / "CLAUDE.md").write_text("- Never commit secrets or `.env` files.\n- Never be rude.\n")
    (h.root / "app" / "CLAUDE.md").write_text(
        "# App\n- Use `pnpm`, never `npm` here.\n- Never broad kills (`tmux kill-server`, `pkill node`, etc.).\n"
        "- Run `pnpm test` often.\n## Never\n- `git push --force`\n- hand-edit `prisma/schema.prisma`\n## Style\n- `git add -p` is nice\n"
        "```\nnever `docker rm`\n```\n- Don't `kubectl apply` by hand; use `make deploy`.\n"
    )
    got = [(i["kind"], i["stop"], Path(i["project"]).name if i["project"] else None) for i in guards.build([h])["ideas"]]
    assert got == [
        ("env", [], None),
        ("command", ["npm"], "app"),
        ("command", ["tmux kill-server", "pkill node"], "app"),
        ("command", ["git push --force"], "app"),
        ("command", ["kubectl apply"], "app"),
    ]


def test_not_every_never_is_a_ban():
    lines = {
        "Don't assume `npm test` or `npm run lint` exist.": [],
        "Never forget `git pull` first.": [],
        "12. **Don't touch my files without asking.** Commit only (`git add <paths>`, never blind `git add -A` when there is other work).": [["git add -A"]],
        "Package manager: `uv` - `uv add <pkg>`, never `pip install`": [["pip install"]],
        "## Never\n- Re-add upstream files. When merging, `git rm` them again.": [],
        "## Never\n- For dependency changes, use `cargo add` by hand": [],
        "## Never\n- **`git push --force`** on main": [["git push --force"]],
        "## Never\n- Run `docker system prune`": [["docker system prune"]],
    }
    assert {k: [i["stop"] for i in guards.ideas_in(k)] for k in lines} == lines


def test_an_idea_goes_away_once_its_guard_exists(h, store):
    (h.config_dir / "CLAUDE.md").write_text("Never use `npm`, use `pnpm`.\n")
    [idea] = guards.build([h])["ideas"]
    assert idea["say"] and idea["text"] == "Never use `npm`, use `pnpm`." and idea["where"].endswith("CLAUDE.md:1")
    make(h, store, kind="command", stop=idea["stop"], say=idea["say"], project=idea["project"])
    assert guards.build([h])["ideas"] == []


# ---- Windows ----


@pytest.fixture
def win(h, monkeypatch):
    drive = h.root.parent / "drive" / "c"
    (drive / "Program Files" / "Git" / "usr" / "bin").mkdir(parents=True)
    root = drive / "Users" / "Jane Doe"
    (root / ".claude").mkdir(parents=True)
    monkeypatch.setattr(guards, "_try", lambda *a: 2)
    return Home("windows", "Windows", root, "C:\\Users\\Jane Doe", True, root / ".claude", drive_prefix=str(h.root.parent / "drive"))


def test_on_windows_it_runs_with_gits_own_shell_and_covers_powershell(win, store):
    dash = win.local("C:\\Program Files\\Git\\usr\\bin\\dash.exe")
    with pytest.raises(writes.WriteRefused, match="Git for Windows"):
        ask(win, store)
    dash.write_text("")
    out = ask(win, store)
    assert out["cost_ms"] == 100 and out["tools"] == ["Bash", "PowerShell"]
    global_edit.apply([win], store, out["confirm_id"])
    [entry] = ours(win)
    assert entry["matcher"] == "Bash|PowerShell"
    assert entry["hooks"][0]["command"] == "C:\\Program Files\\Git\\usr\\bin\\dash.exe"
    assert entry["hooks"][0]["args"][-1].startswith("C:/Users/Jane Doe/.claude/hooks/wellkept-")
    assert listed(win)[0]["state"] == "ok"
    dash.unlink()
    assert listed(win)[0]["state"] == "broken" and "Git" in listed(win)[0]["problem"]


def test_a_stopped_wsl_is_never_written(h, store, monkeypatch):
    out = ask(h, store)
    monkeypatch.setattr(wsl, "check", lambda p: (_ for _ in ()).throw(wsl.Stopped("Ubuntu")))
    with pytest.raises(wsl.Stopped):
        global_edit.apply([h], store, out["confirm_id"])


# ---- API ----


def test_api(h):
    app = create_app("t", 48123, homes=[h])
    url = "http://127.0.0.1:48123"
    c = TestClient(app, base_url=url, headers={"X-Wellkept-Token": "t", "Origin": url})
    got = c.get("/api/guards").json()
    assert got["guards"] == [] and got["places"][0]["home"] == "wsl" and str(h.root / "app") in got["places"][0]["projects"]
    body = {"home": "wsl", "project": None, "kind": "command", "stop": ["npm"], "say": "Use pnpm."}
    p = c.post("/api/guards/preview", json=body).json()
    r = c.post("/api/global/apply", json={"confirm_id": p["confirm_id"]}).json()
    [g] = c.get("/api/guards").json()["guards"]
    assert g["state"] == "ok"
    assert c.post("/api/guards/remove/preview", json={"guard": "../x"}).status_code == 404
    q = c.post("/api/global/undo/preview", json={"undo_id": r["undo_id"]}).json()
    assert c.post("/api/global/undo/apply", json={"confirm_id": q["confirm_id"]}).status_code == 200
    assert settings(h).read_text() == MINE
    assert c.post("/api/guards/preview", json={**body, "stop": ["a|b"]}).status_code == 409
    assert TestClient(app, base_url=url).get("/api/guards").status_code == 401


# ---- /code-review, 2026-12-25 ----


def test_the_result_says_when_it_was_read(h):
    """Without it the page takes every refreshed result for the one it already shows."""
    a = guards.build([h])["generated_at"]
    assert isinstance(a, float) and guards.build([h])["generated_at"] > a


def test_a_project_in_a_stopped_wsl_does_not_stop_the_page(h, store, monkeypatch):
    make(h, store, project=str(h.root / "app"))
    real = wsl.check

    def check(p):
        if str(p).startswith(str(h.root / "app")):
            raise wsl.Stopped("Ubuntu")
        return real(p)

    monkeypatch.setattr(wsl, "check", check)
    for name in ("resolve", "read_bytes", "is_file"):
        old = getattr(guards.fs, name)
        monkeypatch.setattr(guards.fs, name, lambda p, *a, _old=old, **k: (check(p), _old(p, *a, **k))[1])
    [g] = guards._guards(h)
    assert g["state"] == "unknown" and "stopped" in g["problem"]  # not "no settings file uses it": that isn't known


@pytest.mark.parametrize("project", [False, True])
def test_a_setting_saved_while_the_guard_is_tried_is_never_lost(h, store, monkeypatch, project):
    app = str(h.root / "app") if project else None
    before = tree(h.root)
    out = ask(h, store, project=app)
    path, theirs = settings(h, app), '{"permissions": {"allow": ["Bash(ls)"]}}\n'

    def meanwhile(*a):
        path.parent.mkdir(exist_ok=True)
        path.write_text(theirs)
        return 2

    monkeypatch.setattr(guards, "_try", meanwhile)
    with pytest.raises(writes.WriteRefused, match="changed"):
        global_edit.apply([h], store, out["confirm_id"])
    assert path.read_text() == theirs
    others = {str(path.relative_to(h.root)), str(path.parent.relative_to(h.root))}  # the other program's own file and folder
    assert {k: v for k, v in tree(h.root).items() if k not in others} == {k: v for k, v in before.items() if k not in others}


def test_a_setting_saved_during_an_undo_is_never_lost(h, store, monkeypatch):
    done = make(h, store)
    p = global_edit.undo_preview([h], done["undo_id"], store)
    real, theirs = writes.move, '{"mine": 1}\n'
    monkeypatch.setattr(writes, "move", lambda *a: (real(*a), settings(h).write_text(theirs))[0])
    with pytest.raises(writes.WriteRefused, match="changed"):
        global_edit.undo_apply([h], store, p["confirm_id"])
    assert settings(h).read_text() == theirs and len(list((h.config_dir / "hooks").iterdir())) == 1


def test_undo_keeps_the_ignore_line_while_another_guard_needs_it(h, store):
    app, web = h.root / "app", h.root / "app" / "web"
    web.mkdir()
    (h.root / ".claude.json").write_text(json.dumps({"projects": {str(app): {}, str(web): {}}}))
    first = make(h, store, project=str(app))
    make(h, store, kind="command", stop=["npm"], project=str(app))
    undo(h, store, first["undo_id"])
    assert len(ours(h, app)) == 1 and git(app, "status", "--porcelain") == ""


def test_undo_keeps_the_ignore_line_for_a_guard_in_a_subfolder(h, store):
    app, web = h.root / "app", h.root / "app" / "web"
    web.mkdir()
    (h.root / ".claude.json").write_text(json.dumps({"projects": {str(app): {}, str(web): {}}}))
    first = make(h, store, project=str(app))
    make(h, store, kind="command", stop=["npm"], project=str(web))
    undo(h, store, first["undo_id"])
    assert not settings(h, app).exists() and git(app, "status", "--porcelain") == ""


def test_undoing_a_removal_brings_the_entry_back_when_the_file_is_gone(h, store):
    app = h.root / "app"
    make(h, store, project=str(app))
    done = global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    settings(h, app).unlink()
    assert global_edit.undo_preview([h], done["undo_id"], store)["diff"]
    undo(h, store, done["undo_id"])
    assert [g["state"] for g in listed(h)] == ["ok"]


def test_undoing_a_removal_in_a_project_that_is_gone_is_refused(h, store):
    app = h.root / "app"
    make(h, store, project=str(app))
    done = global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    shutil.rmtree(app)
    with pytest.raises(writes.WriteRefused, match="folder"):
        undo(h, store, done["undo_id"])
    assert not app.exists()


def test_a_removed_guard_is_named_on_the_trash_page(h, store, tmp_path):
    make(h, store)
    global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    assert {(r["kind"], r["title"]) for r in trash.listing([h], tmp_path / "none.db")} == {
        ("guard", "Guard: Printing or committing .env files"), ("guard", "Removed guard: Printing or committing .env files")}


@posix
def test_git_for_one_windows_user_is_found_too(win, monkeypatch):
    git_exe = win.local("C:\\Users\\Jane Doe\\AppData\\Local\\Programs\\Git\\cmd\\git.exe")
    git_exe.parent.mkdir(parents=True)
    git_exe.write_text("")
    seen = []
    monkeypatch.setattr(guards.gitcheck.subprocess, "run", lambda argv, **k: seen.append(argv[0]) or subprocess.CompletedProcess(argv, 0, b"", b""))
    guards.gitcheck.run(win, "C:\\Users\\Jane Doe", "status")
    assert seen == [str(git_exe)]


def test_a_rule_never_suggests_stopping_the_right_tool():
    right = ["Never use anything other than `pnpm`", "Never add a dependency without `uv add`", "Never merge until `gh pr checks` passes",
             "Don't push before `git fetch`", "Never use a package manager except `pnpm`", "Never deploy unless `git status` is clean", "Never commit after `git reset`"]
    assert [r for r in right if guards.ideas_in(r)] == []
    wrong = {"Never `docker run` as root": ["docker run"], "Never use `npm` without asking": ["npm"], "Never run `git push` before the tests pass": ["git push"]}
    assert {k: guards.ideas_in(k)[0]["stop"] for k in wrong if guards.ideas_in(k)} == wrong


# ---- a guard made by an older wellkept ----


@pytest.fixture
def old(h, store, monkeypatch):
    """A working guard whose script an older version wrote. Returns its script file."""
    awk = guard_script.AWK
    monkeypatch.setattr(guard_script, "AWK", awk + "\nfunction older() { return 1 }")
    make(h, store)
    monkeypatch.setattr(guard_script, "AWK", awk)
    [script] = (h.config_dir / "hooks").iterdir()
    return script


def update(h, store):
    return guards.update_preview([h], listed(h)[0]["id"], store)


def test_an_older_guard_works_but_says_so(h, store, old):
    [g] = listed(h)
    assert g["state"] == "ok" and g["stale"] is True


def test_a_new_or_broken_guard_is_not_called_older(h, store):
    make(h, store)
    assert listed(h)[0]["stale"] is False
    next((h.config_dir / "hooks").iterdir()).write_text("(")
    assert listed(h)[0]["stale"] is False  # it says "Not working" instead


def test_update_gives_it_todays_script_and_undo_the_old_one(h, store, old):
    before, settings_before = tree(h.root), settings(h).read_bytes()
    out = update(h, store)
    assert tree(h.root) == before  # a preview writes nothing
    [f] = out["files"]
    assert f["name"] == old.name and f["text"].startswith("#!/bin/sh") and out["say"] == "Use .env.example."
    assert out["cost_ms"] == COST and out["gaps"] and out["allowed"]
    done = global_edit.apply([h], store, out["confirm_id"])
    [g] = listed(h)
    assert (g["state"], g["stale"], g["say"]) == ("ok", False, "Use .env.example.")
    assert settings(h).read_bytes() == settings_before and fire(ours(h)[0], "cat .env").returncode == 2
    shown = global_edit.undo_preview([h], done["undo_id"], store)
    assert "older script" in shown["guard"] and shown["diff"] == [] and shown["copies"] == []
    global_edit.undo_apply([h], store, shown["confirm_id"])
    assert tree(h.root) == before


def test_an_update_that_does_not_work_keeps_the_old_guard(h, store, old, monkeypatch):
    before, out = tree(h.root), update(h, store)
    monkeypatch.setattr(guards, "_try", lambda *a: 0)
    with pytest.raises(writes.WriteRefused, match="doesn't work"):
        global_edit.apply([h], store, out["confirm_id"])
    assert tree(h.root) == before


def test_undo_of_an_update_never_brings_a_removed_guard_back(h, store, old):
    done = global_edit.apply([h], store, update(h, store)["confirm_id"])
    global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    with pytest.raises(writes.WriteRefused, match="since this update"):
        undo(h, store, done["undo_id"])
    assert listed(h) == []


def test_only_an_older_guard_that_is_whole_can_be_updated(h, store, old):
    gid = listed(h)[0]["id"]
    old.write_bytes(old.read_bytes() + b"# mine\n")
    with pytest.raises(writes.WriteRefused, match="Read again"):
        guards.update_preview([h], gid, store)
    with pytest.raises(writes.NotFound):
        guards.update_preview([h], "wsl:guard:nope", store)


def test_an_update_is_named_on_the_trash_page(h, store, old, tmp_path):
    global_edit.apply([h], store, update(h, store)["confirm_id"])
    assert ("guard", "Updated guard: Printing or committing .env files") in {(r["kind"], r["title"]) for r in trash.listing([h], tmp_path / "none.db")}


def test_update_api(h, store, old):
    url = "http://127.0.0.1:48123"
    c = TestClient(create_app("t", 48123, homes=[h]), base_url=url, headers={"X-Wellkept-Token": "t", "Origin": url})
    [g] = c.get("/api/guards").json()["guards"]
    p = c.post("/api/guards/update/preview", json={"guard": g["id"]}).json()
    assert c.post("/api/global/apply", json={"confirm_id": p["confirm_id"]}).status_code == 200
    assert c.get("/api/guards").json()["guards"][0]["stale"] is False


# ---- what it costs, measured by the check the page does anyway


def test_a_working_guard_says_how_long_it_took_and_its_scripts_name(h, store):
    make(h, store)
    [g] = listed(h)
    assert isinstance(g["ran_ms"], int) and 0 < g["ran_ms"] < 5000
    assert guards.NAME.fullmatch(g["script"])  # how a block in a chat names it


def test_no_time_for_a_guard_that_doesnt_work_or_is_tried_from_the_other_side(h, store, monkeypatch):
    make(h, store)
    monkeypatch.setattr(guards, "_try", lambda *a: 0)
    assert listed(h)[0]["ran_ms"] is None
    monkeypatch.setattr(guards, "_try", lambda *a: 2)
    monkeypatch.setattr(guards.gitcheck, "on_system", lambda h_, argv: ["wsl.exe", *argv])  # its time would hold the trip into WSL
    assert listed(h)[0]["ran_ms"] is None


@pytest.mark.parametrize("later", [None, 0])
def test_the_runs_for_the_time_never_change_the_verdict(h, store, monkeypatch, later):
    make(h, store)
    codes = iter([2, later])
    monkeypatch.setattr(guards, "_try", lambda *a: next(codes))
    [g] = listed(h)
    assert (g["state"], g["ran_ms"]) == ("ok", None)


# --- a settings file that is turned off

OFF = "Not active: {} is turned off by an error"


def damage(path, how):
    """Break a settings file the ways people do. The guard's own entry stays as it was."""
    text = path.read_text()
    if how == "json":
        path.write_text(text.rstrip().rstrip("}") + ",}")
        return
    data = json.loads(text)
    if how == "type":
        data["verbose"] = "true"
    else:
        data["hooks"]["PreToolUse"].append({"matcher": ["Bash"], "hooks": []})
    path.write_text(json.dumps(data, indent=2))


@pytest.mark.parametrize("how", ["type", "hook", "json"])
@pytest.mark.parametrize("where", ["user", "project"])
def test_a_guard_in_a_file_that_is_off_is_not_active(h, store, how, where):
    project = str(h.root / "app") if where == "project" else None
    make(h, store, project=project)
    path = settings(h, project)
    (g,) = guards.build([h])["guards"]
    assert g["state"] == "ok"
    good = path.read_text()
    damage(path, how)
    (g,) = guards.build([h])["guards"]
    assert (g["state"], g["problem"]) == ("off", OFF.format(h.display(path)))
    assert g["name"] == "Printing or committing .env files" and g["file"] == h.display(path)
    path.write_text(good)
    assert guards.build([h])["guards"][0]["state"] == "ok"


def test_a_file_that_is_off_cant_turn_the_other_files_hooks_off(h, store):
    make(h, store)
    local = settings(h, h.root / "app")
    local.parent.mkdir(exist_ok=True)
    make(h, store, kind="command", stop=["npm"], project=str(h.root / "app"))
    data = json.loads(local.read_text())
    local.with_name("settings.json").write_text(json.dumps({"disableAllHooks": True, "verbose": 5}))
    assert data and all(g["state"] == "ok" for g in guards.build([h])["guards"])


def test_no_new_guard_in_a_file_that_is_off(h, store):
    damage(settings(h), "type")
    with pytest.raises(writes.WriteRefused) as e:
        ask(h, store)
    assert "turned off by an error" in e.value.message if hasattr(e.value, "message") else "turned off by an error" in str(e.value)


def test_a_real_error_elsewhere_in_the_file_leaves_the_guard_on(h, store):
    make(h, store)
    data = json.loads(settings(h).read_text())
    data["hooks"]["Stop"] = [{"matcher": ["x"], "hooks": []}]
    data["nonsense"] = 1
    settings(h).write_text(json.dumps(data))
    assert guards.build([h])["guards"][0]["state"] == "ok"


def test_an_administrators_switch_counts_although_their_file_has_an_error(h, store, monkeypatch, tmp_path):
    make(h, store)
    managed = tmp_path / "managed-settings.json"
    managed.write_text(json.dumps({"disableAllHooks": True, "verbose": "true"}))
    real = guards.retention.settings_files
    monkeypatch.setattr(guards.retention, "settings_files", lambda *a: [("managed", managed), *real(*a)[1:]])
    (g,) = guards.build([h])["guards"]
    assert g["state"] == "broken" and "disableAllHooks" in g["problem"]


# ---- turned off and on again ----


def switch(h, store, on, **kw):
    [g] = listed(h)
    return global_edit.apply([h], store, guards.switch_preview([h], g["id"], on, store)["confirm_id"])


@pytest.mark.parametrize("project", [False, True])
def test_off_changes_one_value_and_on_gives_the_same_bytes_back(h, store, project):
    app = str(h.root / "app") if project else None
    make(h, store, project=app)
    before, [entry] = tree(h.root), ours(h, app)
    out = guards.switch_preview([h], listed(h)[0]["id"], False, store)
    assert tree(h.root) == before and len(out["files"]) == 1  # a look writes nothing
    changed = [ln for ln in out["files"][0]["diff"] if ln[:1] in "+-" and ln[:3] not in ("+++", "---")]
    assert len(changed) == 2 and all("matcher" in ln for ln in changed)
    global_edit.apply([h], store, out["confirm_id"])
    [g] = listed(h)
    assert (g["state"], g["problem"], g["ran_ms"], g["say"], g["project"]) == ("paused", None, None, "Use .env.example.", app)
    assert ours(h, app) == [{**entry, "matcher": "wellkept-off"}]
    switch(h, store, True)
    assert tree(h.root) == before and listed(h)[0]["state"] == "ok"


def test_undo_of_off_and_of_on(h, store):
    make(h, store)
    on = settings(h).read_bytes()
    done = switch(h, store, False)
    off = settings(h).read_bytes()
    undo(h, store, done["undo_id"])
    assert settings(h).read_bytes() == on
    switch(h, store, False)
    done = switch(h, store, True)
    undo(h, store, done["undo_id"])
    assert settings(h).read_bytes() == off


def test_undo_of_off_keeps_what_changed_since(h, store):
    make(h, store)
    done = switch(h, store, False)
    settings(h).write_text(settings(h).read_text().replace("MY_KEY", "HER_KEY"))
    undo(h, store, done["undo_id"])
    assert "HER_KEY" in settings(h).read_text() and listed(h)[0]["state"] == "ok"
    done = switch(h, store, False)
    global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    with pytest.raises(writes.WriteRefused, match="changed or removed since"):
        undo(h, store, done["undo_id"])


def test_a_guard_that_would_not_stop_anything_is_not_turned_on(h, store, monkeypatch):
    make(h, store)
    switch(h, store, False)
    before = tree(h.root)
    monkeypatch.setattr(guards, "_try", lambda *a: 0)
    with pytest.raises(writes.WriteRefused, match="doesn't work"):
        guards.switch_preview([h], listed(h)[0]["id"], True, store)
    assert tree(h.root) == before


def test_only_a_guard_as_we_made_it_can_be_switched(h, store):
    make(h, store)
    gid = listed(h)[0]["id"]
    with pytest.raises(writes.WriteRefused, match="Read again"):  # it is on already
        guards.switch_preview([h], gid, True, store)
    settings(h).write_text(settings(h).read_text().replace('"timeout": 5', '"timeout": 6'))
    with pytest.raises(writes.WriteRefused, match="Read again"):
        guards.switch_preview([h], gid, False, store)
    with pytest.raises(writes.NotFound):
        guards.switch_preview([h], "wsl:guard:nope", False, store)


def test_an_off_guard_with_a_broken_script_still_says_so(h, store):
    make(h, store)
    switch(h, store, False)
    next((h.config_dir / "hooks").iterdir()).write_text("(")
    assert listed(h)[0]["state"] == "broken"


def test_the_same_guard_again_says_that_it_is_off(h, store):
    make(h, store)
    switch(h, store, False)
    with pytest.raises(writes.WriteRefused, match="turned off. Open it under Guards"):
        ask(h, store)


def test_remove_an_off_guard_and_undo(h, store):
    make(h, store)
    switch(h, store, False)
    before = tree(h.root)
    done = global_edit.apply([h], store, guards.remove_preview([h], listed(h)[0]["id"], store)["confirm_id"])
    assert settings(h).read_text() == MINE
    undo(h, store, done["undo_id"])
    assert tree(h.root) == before and listed(h)[0]["state"] == "paused"


def test_switching_over_the_api(h, store):
    make(h, store)
    url = "http://127.0.0.1:48123"
    c = TestClient(create_app("t", 48123, homes=[h]), base_url=url, headers={"X-Wellkept-Token": "t", "Origin": url})
    [g] = c.get("/api/guards").json()["guards"]
    p = c.post("/api/guards/switch/preview", json={"guard": g["id"], "on": False}).json()
    assert c.post("/api/global/apply", json={"confirm_id": p["confirm_id"], "acknowledged": []}).status_code == 200
    assert c.get("/api/guards").json()["guards"][0]["state"] == "paused"
