"""Retention guard, warn-only. Rules measured with Claude Code 2.1.357."""

import json
import os
import subprocess
import time

import pytest
from conftest import mode_is, posix
from fastapi.testclient import TestClient

from wellkept import cli, index
from wellkept.features import retention
from wellkept.homes import Home
from wellkept.server import create_app

NOW = 1_800_000_000.0
DAY = 86400


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), "/nonexistent/managed-settings.json"))


def make_home(tmp_path, hid="wsl", label="Test on WSL", windows=False) -> Home:
    root = tmp_path / hid
    (root / ".claude" / "projects").mkdir(parents=True)
    native = "C:\\Users\\user" if windows else "/home/user"
    return Home(hid, label, root, native, windows, root / ".claude")


@pytest.fixture
def wsl(tmp_path):
    return make_home(tmp_path)


@pytest.fixture
def win(tmp_path):
    return make_home(tmp_path, "windows", "Windows", True)


def age(path, days):
    t = NOW - days * DAY
    os.utime(path, (t, t))


def chat(h, name, days, folder="-home-user-app", cwd="/home/user/app"):
    p = h.config_dir / "projects" / folder / f"{name}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    # The date inside says "today": the cleanup must be predicted from the file's own date.
    line = {"type": "user", "uuid": name, "timestamp": "2027-01-15T08:00:00Z", "cwd": cwd, "message": {"role": "user", "content": f"about {name}"}}
    p.write_text(json.dumps(line) + "\n")
    age(p, days)
    return p


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


def user(h, value):
    put(h.config_dir / "settings.json", value)


def project(h, name, value, file="settings.json"):
    """A project under the home that has at least one chat, with its own settings file."""
    put(h.root / name / ".claude" / file, value)


def build(tmp_path, homes):
    db = tmp_path / "index.db"
    index.update(db, homes)
    return retention.build(homes, db, now=NOW)


def by_title(r):
    return {c["title"].removeprefix("about "): c for c in r["chats"]}


# --- which setting applies ---------------------------------------------------------------------


def test_no_setting_means_30_days_by_modified_time(tmp_path, wsl):
    chat(wsl, "old", 25)
    chat(wsl, "gone-soonest", 29.5)
    chat(wsl, "new", 1)
    r = build(tmp_path, [wsl])
    h = r["homes"][0]
    assert (h["days"], h["source"], h["paused"]) == (30, "default", None)
    assert [c["title"] for c in r["chats"]] == ["about gone-soonest", "about old", "about new"]
    assert by_title(r)["old"]["expires"] == pytest.approx(NOW + 5 * DAY)
    assert (h["chats"], h["soon"], h["due"]) == (3, 2, 0)


def test_past_its_date_is_due_at_the_next_cleanup(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 10})
    chat(wsl, "a", 10.1)
    chat(wsl, "b", 9.9)
    h = build(tmp_path, [wsl])["homes"][0]
    assert (h["days"], h["source"], h["due"], h["soon"]) == (10, "user", 1, 2)


def test_each_home_is_judged_by_its_own_setting(tmp_path, wsl, win):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "w", 28)
    chat(win, "x", 28, cwd="C:\\Users\\user\\app")
    a, b = build(tmp_path, [wsl, win])["homes"]
    assert (a["days"], a["soon"]) == (365, 0)
    assert (b["days"], b["source"], b["soon"]) == (30, "default", 1)


def test_managed_setting_beats_user_and_project(tmp_path, wsl, monkeypatch):
    m = tmp_path / "managed.json"
    put(m, {"cleanupPeriodDays": 90})
    monkeypatch.setattr(retention, "MANAGED", {"windows": str(m), "macos": str(m), "linux": str(m)})
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1)
    project(wsl, "app", {"cleanupPeriodDays": 5})
    r = build(tmp_path, [wsl])
    assert (r["homes"][0]["days"], r["homes"][0]["source"]) == (90, "managed")
    assert r["shorteners"] == []


@pytest.mark.parametrize("text", ['\ufeff{"cleanupPeriodDays": 10}', '{"cleanupPeriodDays": 10.0}'])
def test_a_bom_or_a_whole_float_still_counts(tmp_path, wsl, text):
    user(wsl, text)
    chat(wsl, "a", 1)
    h = build(tmp_path, [wsl])["homes"][0]
    assert (h["days"], h["paused"]) == (10, None)


# --- a project that shortens it for every chat ---------------------------------------------------


@pytest.mark.parametrize("file", ["settings.json", "settings.local.json"])
def test_a_shorter_project_setting_is_named_and_counts_every_project(tmp_path, wsl, file):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "here", 20)
    chat(wsl, "elsewhere", 40, folder="-home-user-other", cwd="/home/user/other")
    chat(wsl, "fresh", 2)
    project(wsl, "app", {"cleanupPeriodDays": 10}, file)
    r = build(tmp_path, [wsl])
    (s,) = r["shorteners"]
    assert (s["project"], s["file"], s["days"], s["home_days"]) == ("/home/user/app", f"~/app/.claude/{file}", 10, 365)
    assert s["deletes"] == 2  # chats of all projects, not just this one
    assert r["homes"][0]["days"] == 365  # the home's own answer stays its own


def test_shorter_than_the_default_counts_too(tmp_path, wsl):
    chat(wsl, "a", 1)
    project(wsl, "app", {"cleanupPeriodDays": 7})
    assert build(tmp_path, [wsl])["shorteners"][0]["home_days"] == 30


@pytest.mark.parametrize("days", [365, 400])
def test_same_or_longer_is_no_warning(tmp_path, wsl, days):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1)
    project(wsl, "app", {"cleanupPeriodDays": days})
    assert build(tmp_path, [wsl])["shorteners"] == []


def test_local_file_beats_the_shared_one(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1)
    project(wsl, "app", {"cleanupPeriodDays": 10})
    project(wsl, "app", {"cleanupPeriodDays": 365}, "settings.local.json")
    assert build(tmp_path, [wsl])["shorteners"] == []


def test_subfolder_of_a_repo_gets_the_roots_local_file_but_not_its_shared_one(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1, cwd="/home/user/repo/web")
    (wsl.root / "repo" / ".git").mkdir(parents=True)
    (wsl.root / "repo" / "web").mkdir()
    project(wsl, "repo", {"cleanupPeriodDays": 10})
    assert build(tmp_path, [wsl])["shorteners"] == []
    project(wsl, "repo", {"cleanupPeriodDays": 9}, "settings.local.json")
    (s,) = build(tmp_path, [wsl])["shorteners"]
    assert (s["days"], s["file"]) == (9, "~/repo/.claude/settings.local.json")


@pytest.mark.parametrize("root_days", [365, 9])
def test_on_windows_the_repo_roots_local_file_doesnt_count_in_a_subfolder(tmp_path, win, root_days):
    """There Claude Code keeps settings.local.json beside settings.json, never at the repo root (docs: settings,
    "Where Claude Code keeps the local file"). Trusting the root's 365 hid a subfolder that deletes after 10."""
    user(win, {"cleanupPeriodDays": 365})
    (win.root / "repo" / ".git").mkdir(parents=True)
    project(win, "repo", {"cleanupPeriodDays": root_days}, "settings.local.json")
    project(win, "repo/web", {"cleanupPeriodDays": 10})
    chat(win, "a", 1, folder="C--Users-user-repo-web", cwd="C:\\Users\\user\\repo\\web")
    s = build(tmp_path, [win])["shorteners"]
    assert [(x["days"], x["file"]) for x in s] == [(10, "C:\\Users\\user\\repo\\web\\.claude\\settings.json")]


def test_a_home_folder_that_is_a_repo_doesnt_lend_its_local_file(tmp_path, wsl):
    """The same rule when the repo root is the home folder (dotfiles kept in git)."""
    user(wsl, {"cleanupPeriodDays": 365})
    (wsl.root / ".git").mkdir()
    put(wsl.config_dir / "settings.local.json", {"cleanupPeriodDays": 365})
    project(wsl, "app", {"cleanupPeriodDays": 10})
    chat(wsl, "a", 1)
    assert [x["days"] for x in build(tmp_path, [wsl])["shorteners"]] == [10]


@pytest.mark.parametrize("part", ["", ".git", ".claude"])
def test_a_repo_owned_by_someone_else_doesnt_lend_its_local_file(tmp_path, wsl, monkeypatch, part):
    """Same docs rule: root, .git or .claude not owned by you (e.g. cloned with sudo)."""
    user(wsl, {"cleanupPeriodDays": 365})
    (wsl.root / "repo" / ".git").mkdir(parents=True)
    project(wsl, "repo", {"cleanupPeriodDays": 365}, "settings.local.json")
    project(wsl, "repo/web", {"cleanupPeriodDays": 10})
    chat(wsl, "a", 1, folder="-home-user-repo-web", cwd="/home/user/repo/web")
    theirs = wsl.root / "repo" / part
    monkeypatch.setattr(retention, "_owner", lambda p: 0 if p == theirs else 1000, raising=False)
    assert [x["days"] for x in build(tmp_path, [wsl])["shorteners"]] == [10]


def test_one_file_is_reported_once(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    (wsl.root / "repo" / ".git").mkdir(parents=True)
    for d in ("", "/web", "/api"):
        (wsl.root / f"repo{d}").mkdir(exist_ok=True)
        chat(wsl, f"c{d.strip('/')}", 1, cwd=f"/home/user/repo{d}")
    project(wsl, "repo", {"cleanupPeriodDays": 9}, "settings.local.json")
    assert len(build(tmp_path, [wsl])["shorteners"]) == 1


def test_projects_known_only_from_claude_json_are_checked(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    put(wsl.claude_json, {"oauthAccount": {"emailAddress": "x@y.z"}, "projects": {"/home/user/app": {}}})
    project(wsl, "app", {"cleanupPeriodDays": 10})
    r = build(tmp_path, [wsl])
    assert len(r["shorteners"]) == 1 and "x@y.z" not in json.dumps(r)


def test_a_project_on_another_drive_is_named_the_windows_way(tmp_path):
    h = make_home(tmp_path, "windows", "Windows", True)
    h = Home(h.id, h.label, h.root, h.native_root, True, h.config_dir, drive_prefix=str(tmp_path / "mnt"))
    chat(h, "a", 1, cwd="D:\\work\\app")
    put(tmp_path / "mnt" / "d" / "work" / "app" / ".claude" / "settings.json", {"cleanupPeriodDays": 3})
    r = build(tmp_path, [h])
    assert r["shorteners"][0]["file"] == "D:\\work\\app\\.claude\\settings.json"
    assert str(tmp_path) not in json.dumps(r)


def test_the_home_folder_as_a_project_is_not_a_shortener(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 10})
    chat(wsl, "a", 1, cwd="/home/user")
    assert build(tmp_path, [wsl])["shorteners"] == []


# --- cleanup paused --------------------------------------------------------------------------------


@pytest.mark.parametrize("value,says", [('{"cleanupPeriodDays": 10,', "broken JSON"), ("", "broken JSON"), *[({"cleanupPeriodDays": v}, "whole number") for v in (0, -1, "365", 10.5, None, True)]])
def test_broken_or_invalid_user_settings_pause_the_cleanup(tmp_path, wsl, value, says):
    user(wsl, value)
    chat(wsl, "a", 400)
    project(wsl, "app", {"cleanupPeriodDays": 5})
    r = build(tmp_path, [wsl])
    h = r["homes"][0]
    assert says in h["paused"] and "settings.json" in h["paused"]
    assert (h["due"], h["soon"]) == (0, 0)
    assert r["chats"][0]["expires"] is None
    assert r["shorteners"] == []  # nothing is deleted while it's paused


@pytest.mark.parametrize("value", ["{", {"cleanupPeriodDays": 0}])
def test_a_project_can_pause_it_only_for_chats_started_there(tmp_path, wsl, value):
    chat(wsl, "a", 40)
    project(wsl, "app", value)
    r = build(tmp_path, [wsl])
    assert r["homes"][0]["paused"] is None and r["homes"][0]["due"] == 1
    assert [p["file"] for p in r["paused_projects"]] == ["~/app/.claude/settings.json"]


# --- details of a chat --------------------------------------------------------------------------------


def test_size_includes_the_chats_own_folder_and_links_to_the_chat(tmp_path, wsl):
    p = chat(wsl, "a", 1)
    put(p.with_suffix("") / "tool-results" / "r.txt", "x" * 1000)
    c = build(tmp_path, [wsl])["chats"][0]
    assert c["size"] == p.stat().st_size + 1000
    assert isinstance(c["chat"], int) and c["cwd"] == "/home/user/app"


def test_works_before_the_index_exists(tmp_path, wsl):
    chat(wsl, "a", 29)
    r = retention.build([wsl], tmp_path / "missing.db", now=NOW)
    assert r["homes"][0]["soon"] == 1 and r["chats"][0]["chat"] is None


def test_last_cleanup_is_read_defensively(tmp_path, wsl):
    f = wsl.config_dir / ".last-cleanup"
    assert build(tmp_path, [wsl])["homes"][0]["last_cleanup"] is None
    f.write_text("nonsense")
    assert build(tmp_path, [wsl])["homes"][0]["last_cleanup"] is None
    f.write_text("2026-12-22T16:34:47.031Z")
    assert build(tmp_path, [wsl])["homes"][0]["last_cleanup"] == pytest.approx(1797957287.031)


# --- pins -----------------------------------------------------------------------------------------------


def test_pin_is_kept_in_wellkepts_folder_and_never_touches_the_chat(tmp_path, wsl):
    p = chat(wsl, "a", 29)
    before = (p.read_bytes(), p.stat().st_mtime_ns)
    r = build(tmp_path, [wsl])
    retention.set_pin([wsl], tmp_path / "index.db", r["chats"][0]["id"], True)
    r = build(tmp_path, [wsl])
    assert r["chats"][0]["pinned"] and r["homes"][0]["pinned_soon"] == 1
    assert (p.read_bytes(), p.stat().st_mtime_ns) == before
    assert mode_is(tmp_path / "wk" / "pins.json", 0o600)
    retention.set_pin([wsl], tmp_path / "index.db", r["chats"][0]["id"], False)
    assert not build(tmp_path, [wsl])["chats"][0]["pinned"]


def test_a_pin_survives_new_messages_and_reports_a_lost_chat(tmp_path, wsl):
    p = chat(wsl, "a", 29)
    cid = build(tmp_path, [wsl])["chats"][0]["id"]
    retention.set_pin([wsl], tmp_path / "index.db", cid, True)
    with p.open("a") as f:
        f.write(json.dumps({"type": "user", "uuid": "n", "message": {"role": "user", "content": "more"}}) + "\n")
    assert build(tmp_path, [wsl])["chats"][0]["pinned"]
    p.unlink()
    r = build(tmp_path, [wsl])
    assert [x["title"] for x in r["lost_pins"]] == ["about a"]
    retention.set_pin([wsl], tmp_path / "index.db", cid, False)  # a lost pin can be dismissed
    assert build(tmp_path, [wsl])["lost_pins"] == []


def test_a_home_that_cant_be_reached_doesnt_lose_its_pins(tmp_path, wsl, win):
    chat(win, "a", 1)
    cid = build(tmp_path, [wsl, win])["chats"][0]["id"]
    retention.set_pin([wsl, win], tmp_path / "index.db", cid, True)
    assert build(tmp_path, [wsl])["lost_pins"] == []
    (win.config_dir / "projects").rename(win.config_dir / "elsewhere")
    assert build(tmp_path, [wsl, win])["lost_pins"] == []


def test_a_broken_pins_file_is_never_overwritten(tmp_path, wsl):
    chat(wsl, "a", 1)
    cid = build(tmp_path, [wsl])["chats"][0]["id"]
    put(tmp_path / "wk" / "pins.json", "{broken")
    assert build(tmp_path, [wsl])["chats"][0]["pinned"] is False
    with pytest.raises(retention.WriteRefused):
        retention.set_pin([wsl], tmp_path / "index.db", cid, True)
    assert (tmp_path / "wk" / "pins.json").read_text() == "{broken"


# --- API and `wellkept start` ----------------------------------------------------------------------------


def test_api_needs_the_token_and_takes_no_paths(tmp_path, wsl):
    chat(wsl, "a", 1)
    db = tmp_path / "index.db"
    index.update(db, [wsl])
    c = TestClient(create_app("tok", 1234, homes=[wsl], db_path=db), base_url="http://127.0.0.1:1234")
    assert c.get("/api/retention").status_code == 401
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:1234"}
    r = c.get("/api/retention", headers=head)
    assert r.status_code == 200 and str(tmp_path) not in r.text
    cid = r.json()["chats"][0]["id"]
    assert c.post("/api/retention/pin", json={"chat": cid, "pinned": True}, headers=head).status_code == 200
    assert c.get("/api/retention", headers=head).json()["chats"][0]["pinned"] is True
    assert c.post("/api/retention/pin", json={"chat": "../../x", "pinned": True}, headers=head).status_code == 404
    bad = {"X-Wellkept-Token": "tok", "Origin": "http://evil.example"}
    assert c.post("/api/retention/pin", json={"chat": cid, "pinned": False}, headers=bad).status_code == 403


def test_start_warning_puts_the_project_file_first(tmp_path, wsl, win):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 20)
    project(wsl, "app", {"cleanupPeriodDays": 10})
    chat(win, "b", 28)
    lines = cli.retention_lines(build(tmp_path, [wsl, win]))
    assert "~/app/.claude/settings.json" in lines[0] and "10 days" in lines[0] and "every project" in lines[0]
    assert any("Windows" in x and "1 chat " in x for x in lines[1:])


def test_start_says_nothing_when_nothing_is_at_risk(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 20)
    assert cli.retention_lines(build(tmp_path, [wsl])) == []


def test_start_mentions_a_paused_cleanup_and_strips_control_characters(tmp_path, wsl):
    user(wsl, "{")
    assert "paused" in cli.retention_lines(build(tmp_path, [wsl]))[0]
    r = build(tmp_path, [wsl])
    r["homes"][0]["home_label"] = "x\x1b[31m"
    assert "\x1b" not in "".join(cli.retention_lines(r))


def test_start_prints_the_warning_and_survives_no_answer(monkeypatch, capsys, tmp_path, wsl):
    chat(wsl, "a", 29)
    report = build(tmp_path, [wsl])
    info = {"port": 1, "token": "t", "pid": 1}
    monkeypatch.setattr(cli, "_running", lambda: info)
    monkeypatch.setattr(cli, "_api", lambda i, m, p, timeout=1.5: report if p == "/api/retention" else {})
    assert cli.main(["start", "--no-browser"]) == 0
    assert "1 chat " in capsys.readouterr().out
    monkeypatch.setattr(cli, "_api", lambda *a, **k: None)
    assert cli.main(["start", "--no-browser"]) == 0
    assert "Retention page" in capsys.readouterr().out


# --- from /code-review (2026-12-23) ------------------------------------------------------------------------


def test_homes_are_found_once_when_two_threads_ask_at_the_same_time(tmp_path, wsl, monkeypatch):
    from wellkept import homes as homes_mod

    def slow_detect():
        time.sleep(0.3)
        return [wsl]

    monkeypatch.setattr(homes_mod, "detect", slow_detect)
    app = create_app("tok", 1234, db_path=tmp_path / "index.db", index_on_start=True)
    c = TestClient(app, base_url="http://127.0.0.1:1234")
    try:
        assert len(c.get("/api/retention", headers={"X-Wellkept-Token": "tok"}).json()["homes"]) == 1
    finally:
        app.close()


def test_the_other_homes_settings_shorten_it_when_started_there(tmp_path, wsl):
    """WSL Claude Code started in C:\\Users\\user: that folder's .claude is a project for it."""
    root = wsl.root / "winhome"
    (root / ".claude" / "projects").mkdir(parents=True)
    win = Home("windows", "Windows", root, "C:\\Users\\user", True, root / ".claude")
    user(wsl, {"cleanupPeriodDays": 365})
    user(win, {"cleanupPeriodDays": 10})
    chat(wsl, "a", 20, cwd="/home/user/winhome")
    r = build(tmp_path, [wsl, win])
    assert [(s["home"], s["days"], s["deletes"]) for s in r["shorteners"]] == [("wsl", 10, 1)]


def test_chats_not_read_yet_are_counted_and_start_says_the_check_is_incomplete(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1)
    r = retention.build([wsl], tmp_path / "missing.db", now=NOW)
    assert r["unread"] == 1
    assert any("not read yet" in x for x in cli.retention_lines(r))
    assert build(tmp_path, [wsl])["unread"] == 0


def test_api_says_whether_the_index_is_running(tmp_path, wsl):
    c = TestClient(create_app("tok", 1234, homes=[wsl], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:1234")
    assert "running" in c.get("/api/retention", headers={"X-Wellkept-Token": "tok"}).json()["index"]


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a folder we may not enter")
def test_a_settings_folder_we_may_not_enter_pauses_instead_of_crashing(tmp_path, wsl, monkeypatch):
    d = tmp_path / "locked"
    put(d / "managed-settings.json", {"cleanupPeriodDays": 5})
    monkeypatch.setattr(retention, "MANAGED", {"windows": "", "macos": "", "linux": str(d / "managed-settings.json")})
    chat(wsl, "a", 1)
    d.chmod(0)
    try:
        assert "can't be read" in build(tmp_path, [wsl])["homes"][0]["paused"]
    finally:
        d.chmod(0o700)


def test_macos_reads_its_own_administrator_file(tmp_path, monkeypatch):
    m = tmp_path / "mac.json"
    put(m, {"cleanupPeriodDays": 14})
    monkeypatch.setattr(retention, "MANAGED", {"windows": "", "linux": str(tmp_path / "none"), "macos": str(m)})
    monkeypatch.setattr("sys.platform", "darwin")
    h = make_home(tmp_path, "local", "This machine")
    assert build(tmp_path, [h])["homes"][0]["days"] == 14


def test_a_pinned_chat_that_cant_be_read_right_now_isnt_lost(tmp_path, wsl, monkeypatch):
    chat(wsl, "a", 1)
    cid = build(tmp_path, [wsl])["chats"][0]["id"]
    retention.set_pin([wsl], tmp_path / "index.db", cid, True)
    monkeypatch.setattr(index, "transcripts", lambda h: [])  # what a temporary I/O error looks like
    assert retention.build([wsl], tmp_path / "index.db", now=NOW)["lost_pins"] == []


@pytest.mark.parametrize("days", [999_999_999, 10**400])
def test_a_huge_keep_forever_value_still_gives_real_dates(tmp_path, wsl, days):
    user(wsl, '{"cleanupPeriodDays": %d}' % days)
    chat(wsl, "a", 1)
    r = build(tmp_path, [wsl])
    assert NOW + 50 * 365 * DAY < r["chats"][0]["expires"] < 8.64e12  # the last date JavaScript can hold
    assert r["homes"][0]["soon"] == 0


@pytest.mark.parametrize("root,sub,days", [(5, None, 5), (5, 365, 5), (365, 5, None), (None, 5, 5)])
def test_the_repo_roots_local_file_beats_the_subfolders_own(tmp_path, wsl, root, sub, days):
    """Measured: with both files, the root's value wins."""
    value = lambda v: {} if v is None else {"cleanupPeriodDays": v}
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1, cwd="/home/user/repo/web")
    (wsl.root / "repo" / ".git").mkdir(parents=True)
    project(wsl, "repo", value(root), "settings.local.json")
    project(wsl, "repo/web", value(sub), "settings.local.json")
    assert [s["days"] for s in build(tmp_path, [wsl])["shorteners"]] == ([days] if days else [])


def test_a_broken_local_file_at_the_repo_root_pauses_it_from_subfolders(tmp_path, wsl):
    chat(wsl, "a", 1, cwd="/home/user/repo/web")
    (wsl.root / "repo" / ".git").mkdir(parents=True)
    project(wsl, "repo", "{", "settings.local.json")
    project(wsl, "repo/web", {"cleanupPeriodDays": 5}, "settings.local.json")
    r = build(tmp_path, [wsl])
    assert r["shorteners"] == [] and [p["file"] for p in r["paused_projects"]] == ["~/repo/.claude/settings.local.json"]


# --- asked for after using it -----------------------------------------------------------------


def test_windows_settings_are_named_the_way_windows_writes_them(tmp_path, win):
    chat(win, "a", 1)
    assert build(tmp_path, [win])["homes"][0]["file"] == win.native_root + "\\.claude\\settings.json"
    user(win, "{")
    assert build(tmp_path, [win])["homes"][0]["paused"].startswith(win.native_root + "\\.claude\\settings.json: ")


def _no_cwd(h, folder):
    d = h.config_dir / "projects" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "x.jsonl").write_text('{"type":"user","uuid":"a","message":{"role":"user","content":"hi"}}\n')


@pytest.mark.parametrize("where", ["home folder", "known project", "parent of one", "unknown"])
def test_a_chat_that_doesnt_say_where_it_ran_shows_a_readable_project(tmp_path, win, where):
    from wellkept.features.memory_manager import encode

    want = {"home folder": win.native_root, "known project": "D:\\My Work", "parent of one": "D:\\My Work", "unknown": None}[where]
    if where != "home folder":
        known = "D:\\My Work\\app" if where == "parent of one" else "D:/My Work"
        (win.root / ".claude.json").write_text(json.dumps({"projects": {} if where == "unknown" else {known: {}}}))
    _no_cwd(win, encode(want or "D:\\Gone Now"))
    got = build(tmp_path, [win])["chats"][0]
    assert got["cwd"] == want  # C:\\ style, although ~/.claude.json writes C:/
    assert got["folder"] == encode(want or "D:\\Gone Now")


def _start(monkeypatch, capsys, report, tty):
    monkeypatch.setattr(cli, "_running", lambda: {"port": 1, "token": "t", "pid": 1})
    monkeypatch.setattr(cli, "_api", lambda i, m, p, timeout=1.5: report if p == "/api/retention" else {})
    monkeypatch.setattr("sys.stdout.isatty", lambda: tty, raising=False)
    cli.main(["start", "--no-browser"])
    return capsys.readouterr().out


def test_start_warns_in_colour_only_on_a_terminal(monkeypatch, capsys, tmp_path, wsl, win):
    for v in ("NO_COLOR", "TERM"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("WT_SESSION", "x")  # on Windows, colour is only for Windows Terminal
    user(wsl, {"cleanupPeriodDays": 365})
    project(wsl, "app", {"cleanupPeriodDays": 10})
    chat(wsl, "a", 1, cwd="/home/user/app")
    chat(win, "b", 28)
    r = build(tmp_path, [wsl, win])
    out = _start(monkeypatch, capsys, r, True).splitlines()
    assert next(x for x in out if "WARNING" in x).startswith("\x1b[31m")
    assert next(x for x in out if "within 7 days" in x).startswith("\x1b[33m")
    assert all(x.endswith("\x1b[0m") for x in out if "\x1b" in x) and not next(x for x in out if "Details" in x).startswith("\x1b")
    assert "\x1b" not in _start(monkeypatch, capsys, r, False)
    monkeypatch.setenv("NO_COLOR", "1")
    assert "\x1b" not in _start(monkeypatch, capsys, r, True)
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setenv("TERM", "dumb")
    assert "\x1b" not in _start(monkeypatch, capsys, r, True)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_the_log_is_private_even_if_it_was_readable_before(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.subprocess, "Popen", lambda *a, **k: None)
    home = tmp_path / "logs"
    home.mkdir()
    monkeypatch.setenv("WELLKEPT_HOME", str(home))
    old = os.umask(0o022)
    try:
        cli._spawn_server(0)
        assert mode_is(home / "log.txt", 0o600)
        (home / "log.txt").chmod(0o644)
        cli._spawn_server(0)
        assert mode_is(home / "log.txt", 0o600)
    finally:
        os.umask(old)


# --- the machine-wide fix: a command to copy (measured). wellkept never runs or writes it.


def managed_at(monkeypatch, path):
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(path)))


def fix(tmp_path, h):
    return build(tmp_path, [h])["homes"][0]["fix"]


def test_the_command_names_the_real_file_of_each_system(tmp_path, wsl, win, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(retention, "managed_files", lambda h: [])
    monkeypatch.setattr(retention, "system", lambda h: "windows" if h.windows else "linux")
    user(wsl, {"cleanupPeriodDays": 400})
    assert retention._fix(wsl, {"days": 400, "source": "user", "paused": None}) == {
        "state": "command", "days": 400, "file": "/etc/claude-code/managed-settings.json",
        "command": """sudo sh -c 'umask 022; set -C; mkdir -p /etc/claude-code && echo "{\\"cleanupPeriodDays\\": 400}" > /etc/claude-code/managed-settings.json'""",
    }  # fmt: skip
    got = retention._fix(win, {"days": None, "source": None, "paused": None})
    assert (got["days"], got["file"]) == (365, "C:\\Program Files\\ClaudeCode\\managed-settings.json")  # nothing set: not the default 30
    assert got["command"] == (
        "New-Item -ItemType Directory -Force 'C:\\Program Files\\ClaudeCode' | Out-Null; "
        "New-Item -ItemType File 'C:\\Program Files\\ClaudeCode\\managed-settings.json' -Value '{\"cleanupPeriodDays\": 365}'"
    )
    monkeypatch.setattr(retention, "system", lambda h: "macos")
    assert retention._fix(wsl, {"days": 400, "source": "user", "paused": None}) is None  # not tried on a Mac yet


@posix
def test_the_command_makes_a_file_everyone_can_read_and_never_overwrites_one(tmp_path, wsl, monkeypatch):
    f = tmp_path / "etc" / "claude-code" / "managed-settings.json"
    managed_at(monkeypatch, f)
    user(wsl, {"cleanupPeriodDays": 400})
    command = fix(tmp_path, wsl)["command"]
    assert not f.exists()  # building the page writes nothing

    def run():
        return subprocess.run(["bash", "-c", "umask 077; " + command.removeprefix("sudo ")], capture_output=True, text=True)

    assert run().returncode == 0
    assert json.loads(f.read_text()) == {"cleanupPeriodDays": 400}
    assert (f.stat().st_mode & 0o777, f.parent.stat().st_mode & 0o777) == (0o644, 0o755)  # unreadable, Claude Code may not start
    f.write_text('{"model": "opus"}')
    assert run().returncode != 0
    assert f.read_text() == '{"model": "opus"}'


def test_a_file_that_is_there_already_gets_a_line_to_add(tmp_path, wsl, monkeypatch):
    f = tmp_path / "m" / "managed-settings.json"
    managed_at(monkeypatch, f)
    put(f, {"model": "opus"})
    got = fix(tmp_path, wsl)
    assert (got["state"], got["command"], got["days"]) == ("add", '"cleanupPeriodDays": 365', 365)


def test_nothing_to_offer_once_it_is_set_and_no_project_shortens_any_more(tmp_path, wsl, monkeypatch):
    f = tmp_path / "m" / "managed-settings.json"
    managed_at(monkeypatch, f)
    user(wsl, {"cleanupPeriodDays": 365})
    chat(wsl, "a", 1)
    project(wsl, "app", {"cleanupPeriodDays": 5})
    r = build(tmp_path, [wsl])
    assert r["shorteners"] and r["homes"][0]["fix"]["state"] == "command"
    put(f, {"cleanupPeriodDays": 365})
    r = build(tmp_path, [wsl])
    assert (r["shorteners"], r["homes"][0]["fix"]) == ([], None)


def test_a_part_beside_the_file_that_sets_it_counts_as_set_and_a_broken_file_gets_no_advice(tmp_path, wsl, monkeypatch):
    f = tmp_path / "m" / "managed-settings.json"
    managed_at(monkeypatch, f)
    put(f.with_suffix(".d") / "10-days.json", {"cleanupPeriodDays": 90})
    assert fix(tmp_path, wsl) is None
    put(f.with_suffix(".d") / "10-days.json", {})
    assert fix(tmp_path, wsl)["state"] == "command"
    put(f, "{")
    assert fix(tmp_path, wsl) is None


@pytest.mark.parametrize("text", ['{"cleanupPeriodDays": 3650,}', '{"cleanupPeriodDays": "3650"}'])
def test_no_command_while_your_own_number_cant_be_read(tmp_path, wsl, text):
    user(wsl, text)  # 365 would beat the 3650 meant here, once the file is repaired
    assert fix(tmp_path, wsl) is None


# --- chats from the Desktop app (measured with Claude Code 2.1.358) ---------

DESKTOP = "desktopSessionCleanupPeriodDays"


def desktop_chat(h, name, days):
    p = chat(h, name, days)
    p.write_text(json.dumps({**json.loads(p.read_text()), "entrypoint": "claude-desktop"}) + "\n")
    age(p, days)


def managed(tmp_path, monkeypatch, value):
    put(tmp_path / "managed.json", value)
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(tmp_path / "managed.json")))


def test_desktop_chats_are_kept_past_the_days_and_never_counted_as_leaving(tmp_path, wsl):
    chat(wsl, "cli", 40)
    desktop_chat(wsl, "desk", 40)
    r = build(tmp_path, [wsl])
    c = by_title(r)
    assert (c["desk"]["expires"], c["desk"]["stays"], c["desk"]["app"]) == (None, True, "desktop")
    assert c["cli"]["expires"] is not None and c["cli"]["stays"] is False
    h = r["homes"][0]
    assert (h["chats"], h["soon"], h["due"], h["desktop"]) == (2, 1, 1, 1)


@pytest.mark.parametrize(
    "value, days",  # days: when it goes; None: never
    [
        ({"cleanupPeriodDays": 30, DESKTOP: 90}, 90),
        ({"cleanupPeriodDays": 90, DESKTOP: 30}, 90),  # the longer one counts
        ({DESKTOP: 45}, 45),
        ({DESKTOP: 0}, None),  # 0 = no limit
    ],
)
def test_their_own_limit(tmp_path, wsl, value, days):
    user(wsl, value)
    desktop_chat(wsl, "desk", 10)
    c = by_title(build(tmp_path, [wsl]))["desk"]
    assert c["expires"] == (None if days is None else pytest.approx(NOW + (days - 10) * DAY))
    assert c["stays"] is (days is None)


def test_an_administrators_days_count_for_desktop_chats_too(tmp_path, wsl, monkeypatch):
    user(wsl, {DESKTOP: 90})
    managed(tmp_path, monkeypatch, {"cleanupPeriodDays": 30, DESKTOP: 90})
    desktop_chat(wsl, "desk", 10)
    assert by_title(build(tmp_path, [wsl]))["desk"]["expires"] == pytest.approx(NOW + 20 * DAY)


def test_an_administrators_desktop_limit_beats_yours(tmp_path, wsl, monkeypatch):
    user(wsl, {DESKTOP: 40})
    managed(tmp_path, monkeypatch, {DESKTOP: 90})
    desktop_chat(wsl, "desk", 10)
    assert by_title(build(tmp_path, [wsl]))["desk"]["expires"] == pytest.approx(NOW + 80 * DAY)


def test_a_project_never_shortens_desktop_chats(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365})
    project(wsl, "app", {"cleanupPeriodDays": 10, DESKTOP: 10})
    chat(wsl, "cli", 60)
    desktop_chat(wsl, "desk", 60)
    r = build(tmp_path, [wsl])
    assert [s["deletes"] for s in r["shorteners"]] == [1]
    assert by_title(r)["desk"]["stays"] is True


def test_a_project_shorter_than_the_desktop_limit_deletes_them_only_at_that_limit(tmp_path, wsl):
    user(wsl, {"cleanupPeriodDays": 365, DESKTOP: 30})
    project(wsl, "app", {"cleanupPeriodDays": 10})
    desktop_chat(wsl, "young", 20)
    desktop_chat(wsl, "old", 60)
    assert [s["deletes"] for s in build(tmp_path, [wsl])["shorteners"]] == [1]


def test_a_paused_cleanup_says_paused_for_desktop_chats_too(tmp_path, wsl):
    user(wsl, "{broken")
    desktop_chat(wsl, "desk", 60)
    c = by_title(build(tmp_path, [wsl]))["desk"]
    assert (c["expires"], c["stays"]) == (None, False)


# --- found in review, 2026-12-26: every case below was run in a sandbox (2.1.358)


def judged(tmp_path, h):
    r = build(tmp_path, [h])
    c = by_title(r)
    return r["homes"][0]["paused"] is not None, *(c[n]["expires"] is not None and c[n]["expires"] <= NOW for n in ("cli", "desk"))


def two(h):
    chat(h, "cli", 40)
    desktop_chat(h, "desk", 40)


@pytest.mark.parametrize("value", [{DESKTOP: 5, "permissions": "x"}, {DESKTOP: -1}, {DESKTOP: "abc"}])
def test_a_wrong_desktop_limit_of_yours_pauses_the_cleanup(tmp_path, wsl, value):
    two(wsl)
    user(wsl, value)
    assert judged(tmp_path, wsl) == (True, False, False)


@pytest.mark.parametrize("value", [{DESKTOP: 5, "permissions": "x"}, {DESKTOP: -1}])
def test_a_wrong_desktop_limit_of_a_project_pauses_nothing(tmp_path, wsl, value):
    two(wsl)
    project(wsl, "app", value)
    assert judged(tmp_path, wsl) == (False, True, False)
    assert build(tmp_path, [wsl])["paused_projects"] == []


@pytest.mark.parametrize(
    "main, part, yours, paused, cli, desk",
    [
        (None, {"cleanupPeriodDays": 365}, {}, False, False, False),
        (None, {"cleanupPeriodDays": 30}, {}, False, True, True),
        (None, {DESKTOP: 35}, {}, False, True, True),
        ({"cleanupPeriodDays": 365}, {"cleanupPeriodDays": 20}, {}, False, True, True),  # the last file wins
        ({"model": "opus"}, None, {}, False, True, False),
        # A wrong value of the administrator is left out, and Desktop chats lose their own days.
        ({DESKTOP: -1}, None, {}, False, True, True),
        ({DESKTOP: -1}, None, {DESKTOP: 90}, False, True, True),
        ({"cleanupPeriodDays": -1}, None, {}, False, True, True),
        ({"cleanupPeriodDays": -1}, None, {"cleanupPeriodDays": 365}, False, False, False),
        ({DESKTOP: 90}, {"cleanupPeriodDays": "x"}, {}, False, True, True),
        ({"cleanupPeriodDays": 365}, {"cleanupPeriodDays": -1}, {}, False, False, False),
        (None, "{broken", {}, True, False, False),
        # With the administrator's days, nothing of yours pauses the cleanup.
        ({"cleanupPeriodDays": 30}, None, {"cleanupPeriodDays": -1}, False, True, True),
        ({"cleanupPeriodDays": 30}, None, {DESKTOP: -1}, False, True, True),
        ({"cleanupPeriodDays": 30}, None, "{broken", False, True, True),
        ({DESKTOP: 60}, None, {DESKTOP: -1}, True, False, False),
    ],
)
def test_an_administrators_files_as_in_the_sandbox(tmp_path, wsl, monkeypatch, main, part, yours, paused, cli, desk):
    f = tmp_path / "m" / "managed-settings.json"
    managed_at(monkeypatch, f)
    for path, value in ((f, main), (f.with_suffix(".d") / "10-a.json", part)):
        if value is not None:
            put(path, value)
    two(wsl)
    user(wsl, yours)
    assert judged(tmp_path, wsl) == (paused, cli, desk)


def test_a_project_pauses_nothing_once_the_administrator_set_the_days(tmp_path, wsl, monkeypatch):
    managed(tmp_path, monkeypatch, {"cleanupPeriodDays": 30})
    project(wsl, "app", {"cleanupPeriodDays": -1})
    chat(wsl, "cli", 40)
    r = build(tmp_path, [wsl])
    assert (r["paused_projects"], r["shorteners"]) == ([], [])


def test_the_last_of_several_parts_wins(tmp_path, wsl, monkeypatch):
    f = tmp_path / "m" / "managed-settings.json"
    managed_at(monkeypatch, f)
    put(f.with_suffix(".d") / "10-a.json", {"cleanupPeriodDays": 365})
    put(f.with_suffix(".d") / "20-b.json", {"cleanupPeriodDays": 20})
    h = build(tmp_path, [wsl])["homes"][0]
    assert (h["days"], h["source"]) == (20, "managed") and h["file"].endswith("20-b.json")


@pytest.mark.parametrize("lines, app", [
    (["claude-desktop", None, "cli"], "desktop"),
    (["cli", None, "local-agent"], "cowork"),
    (["cli", "claude-desktop", "cli"], None),
    ([None, None], None),
])  # fmt: skip
def test_a_chat_that_isnt_read_yet_is_judged_by_its_own_lines(tmp_path, wsl, lines, app):
    """After an update the index is rebuilt, and `wellkept start` warns before that is done."""
    p = chat(wsl, "desk", 40)
    pad = [{"type": "last-prompt", "lastPrompt": "x" * 400_000}]
    rows = [{"type": "mode"}, *[{"type": "user", **({"entrypoint": e} if e else {})} for e in lines], *pad]
    p.write_text("".join(json.dumps(x) + "\n" for x in rows))
    age(p, 40)
    r = retention.build([wsl], tmp_path / "not-built.db", now=NOW)
    [c] = r["chats"]
    assert (c["chat"], c["app"], c["stays"], r["homes"][0]["due"]) == (None, app, app is not None, int(app is None))
