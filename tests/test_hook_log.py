"""What hooks did: how often each guard stopped Claude, and how long each hook takes.

Read from what Claude Code wrote into the chats (Claude Code 2.1.358). No hook is ever started for it."""

import json
import os
import subprocess

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from wellkept import index
from wellkept.features import hook_log, inventory, retention
from wellkept.homes import Home
from wellkept.server import create_app

APP = "/home/user/projects/app"
KEY = "sk-" + "ant-api03-" + "SECRET" * 4
GUARD = "wellkept-secret-files-5e7137.sh"
NAMED = f"PreToolUse:Bash hook error: [/bin/sh -c trap '[ $? = 42 ] && exit 2; exit 0' EXIT; . \"$0\" /home/user/.claude/hooks/{GUARD}]: Don't print .env files.\n"
BY_HOOK = {"decision": "reject", "source": "hook", "reasonType": "hook", "reasonCode": "hook:PreToolUse"}


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLKEPT_HOME", str(tmp_path / "wk"))
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(tmp_path / "none")))


def make_home(tmp_path, hid="wsl") -> Home:
    root, win = tmp_path / hid, hid == "windows"
    (root / ".claude" / "projects").mkdir(parents=True)
    return Home(hid, "Windows" if win else "Test on WSL", root, "C:\\Users\\user" if win else "/home/user", win, root / ".claude")


@pytest.fixture
def wsl(tmp_path):
    return make_home(tmp_path)


def at(minute):
    return f"2026-12-25T10:{minute:02d}:00.000Z"


def asked(cwd=APP):
    return {"type": "user", "uuid": "p0", "timestamp": at(0), "cwd": cwd, "message": {"role": "user", "content": "hi"}}


def result(tool, minute, text=NAMED, decision=BY_HOOK, **extra):
    return {
        "type": "user", "uuid": f"r-{tool}", "timestamp": at(minute), "cwd": APP, "permissionDecision": decision,
        "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool, "is_error": True, "content": text}]}, **extra,
    }  # fmt: skip


def ran(tool, ms, command="python3 guard.py", event="PreToolUse", kind="hook_success", **extra):
    a = {"type": kind, "hookEvent": event, "hookName": f"{event}:Bash", "toolUseID": tool, "command": command, "durationMs": ms, **extra}
    return {"type": "attachment", "uuid": f"a-{tool}-{ms}", "timestamp": at(5), "cwd": APP, "attachment": a}


def stopped(uuid, *hooks):
    return {"type": "system", "subtype": "stop_hook_summary", "uuid": uuid, "timestamp": at(6), "cwd": APP, "hookInfos": [{"command": c, "durationMs": ms} for c, ms in hooks]}


def write(home, chat, lines, sub=None):
    p = home.config_dir / "projects" / "-home-user-projects-app" / (f"{chat}/subagents/agent-{sub}.jsonl" if sub else f"{chat}.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return p


def put_hooks(home, hooks, project=None):
    p = (home.local(project) if project else home.root) / ".claude" / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"hooks": hooks}))


def on(command, event="PreToolUse", matcher="Bash", **extra):
    return {event: [{"matcher": matcher, "hooks": [{"type": "command", "command": command, **extra}]}]}


def look(tmp_path, *homes):
    db = tmp_path / "i.db"
    index.update(db, list(homes))
    return hook_log.build(list(homes), db)


def speeds(tmp_path, home, *others):
    """Hook's first line of command -> what the page gets."""
    out = look(tmp_path, home, *others)["speeds"]
    return {i["detail"]["command"]: out.get(i["id"]) for i in inventory.build([home, *others])["items"] if i["kind"] == "hook"}


# ---- blocks


def test_a_guards_block_counts_with_its_time_and_chat(tmp_path, wsl):
    write(wsl, "s1", [asked(), result("t1", 1), result("t2", 9)])
    got = look(tmp_path, wsl)["blocks"]
    assert [(b["home"], b["script"], b["n"], b["last"]) for b in got] == [("wsl", GUARD, 2, at(9))]
    assert got[0]["session"] == "s1"


def test_every_stop_of_a_guard_is_listed_newest_first(tmp_path, wsl):
    write(wsl, "s1", [asked(), result("t1", 1), result("t2", 9)])
    write(wsl, "s2", [asked(), result("t3", 5)])
    write(wsl, "a-fork", [asked(), result("t1", 1, forkedFrom={"sessionId": "s1", "messageUuid": "x"})])
    [b] = look(tmp_path, wsl)["blocks"]
    assert [(x["at"], x["session"]) for x in b["all"]] == [(at(9), "s1"), (at(5), "s2"), (at(1), "s1")]
    assert b["n"] == 3 and all(x["title"] for x in b["all"])
    assert (b["last"], b["session"]) == (b["all"][0]["at"], b["all"][0]["session"])


def test_a_long_list_of_stops_is_cut_but_all_are_counted(tmp_path, wsl):
    write(wsl, "s1", [asked(), *(result(f"t{n}", n % 50) for n in range(120))])
    [b] = look(tmp_path, wsl)["blocks"]
    assert b["n"] == 120 and len(b["all"]) == 100


@pytest.mark.parametrize("decision", [
    {"decision": "accept", "source": "user_temporary", "reasonCode": "hook:PreToolUse"},  # it asked, the user said yes
    {"decision": "reject", "source": "config", "reasonCode": "classifier:auto-mode"},
    {"decision": "reject", "source": "config", "reasonCode": "safetyCheck"},
    {"decision": "accept", "source": "config"},
    None, "reject", ["hook"],
])  # fmt: skip
def test_only_a_hooks_own_no_counts_whatever_the_text_says(tmp_path, wsl, decision):
    write(wsl, "s1", [asked(), result("t1", 1, decision=decision)])
    assert look(tmp_path, wsl)["blocks"] == []


def test_a_block_in_a_chat_and_its_fork_counts_once_for_the_original(tmp_path, wsl):
    write(wsl, "a-fork", [asked(), result("t1", 1, forkedFrom={"sessionId": "s1", "messageUuid": "x"})])
    write(wsl, "s1", [asked(), result("t1", 1)])
    [b] = look(tmp_path, wsl)["blocks"]
    assert b["n"] == 1
    assert b["session"] == "s1"


def test_a_forks_block_still_counts_when_the_original_is_gone(tmp_path, wsl):
    p = write(wsl, "s1", [asked(), result("t1", 1)])
    write(wsl, "a-fork", [asked(), result("t1", 1, forkedFrom={"sessionId": "s1", "messageUuid": "x"})])
    look(tmp_path, wsl)
    p.unlink()
    assert look(tmp_path, wsl)["blocks"][0]["n"] == 1


def test_a_subagents_block_counts_and_leads_to_its_chat(tmp_path, wsl):
    write(wsl, "s1", [asked()])
    sub = write(wsl, "s1", [result("t9", 3, isSidechain=True)], sub="a1")
    [b] = look(tmp_path, wsl)["blocks"]
    assert (b["script"], b["n"], b["session"]) == (GUARD, 1, "s1")
    write(wsl, "s1", [result("t9", 3, isSidechain=True), result("t10", 4, isSidechain=True)], sub="a1")
    assert look(tmp_path, wsl)["blocks"][0]["n"] == 2  # read again, not added to
    sub.unlink()
    assert look(tmp_path, wsl)["blocks"] == []


@pytest.mark.parametrize("text", [
    "PreToolUse:Bash hook error: [guard] Blocked: formatting a filesystem.",  # a hook that answers in JSON is never named
    f"PreToolUse:Bash hook error: use /home/user/.claude/hooks/{GUARD}]: instead",  # our name, but only in its words
    [{"type": "text", "text": "no"}], None, 7,
])  # fmt: skip
def test_a_block_that_names_no_guard_of_ours_is_another_hooks(tmp_path, wsl, text):
    write(wsl, "s1", [asked(), result("t1", 1, text=text)])
    [b] = look(tmp_path, wsl)["blocks"]
    assert (b["script"], b["n"]) == (None, 1)


def test_the_two_homes_are_counted_apart(tmp_path, wsl):
    win = make_home(tmp_path, "windows")
    write(wsl, "s1", [asked(), result("t1", 1)])
    write(win, "s2", [asked("C:\\code\\app"), result("t2", 1, text=NAMED.replace("/home/user", "C:/Users/user")), result("t3", 2, text=NAMED)])
    assert {b["home"]: b["n"] for b in look(tmp_path, wsl, win)["blocks"]} == {"wsl": 1, "windows": 2}


def test_no_index_yet_is_empty_not_an_error(tmp_path, wsl):
    assert hook_log.build([wsl], tmp_path / "none.db")["blocks"] == []


# ---- speeds


def test_a_hook_shows_the_middle_of_its_recorded_times(tmp_path, wsl):
    put_hooks(wsl, on("python3 guard.py"))
    write(wsl, "s1", [asked(), ran("t1", 35), ran("t2", 81), ran("t3", 277)])
    got = speeds(tmp_path, wsl)["python3 guard.py"]
    assert (got["ms"], got["runs"], got["min"], got["max"], got["timeouts"], got["every_run"]) == (81, 3, 35, 277, 0, False)


def test_failed_and_timed_out_runs_count_and_cancelled_ones_dont(tmp_path, wsl):
    put_hooks(wsl, on("slow.sh"))
    write(wsl, "s1", [
        asked(), ran("t1", 20, "slow.sh", kind="hook_non_blocking_error", exitCode=1),
        ran("t2", 1006, "slow.sh", kind="hook_cancelled", timedOut=True), ran("t3", 400, "slow.sh", kind="hook_cancelled"),
    ])  # fmt: skip
    got = speeds(tmp_path, wsl)["slow.sh"]
    assert (got["runs"], got["max"], got["timeouts"]) == (2, 1006, 1)


def test_a_stop_hook_is_timed_on_every_run_and_never_twice(tmp_path, wsl):
    put_hooks(wsl, on("stop.sh", "Stop"))
    write(wsl, "s1", [asked(), ran("x", 104, "stop.sh", "Stop"), stopped("u1", ("stop.sh", 104), ("other.sh", 9)), stopped("u2", ("stop.sh", 100))])
    got = speeds(tmp_path, wsl)["stop.sh"]
    assert (got["ms"], got["runs"], got["every_run"]) == (102, 2, True)


def test_a_forks_copied_times_count_once(tmp_path, wsl):
    put_hooks(wsl, on("python3 guard.py"))
    for chat in ("s1", "fork"):
        write(wsl, chat, [asked(), ran("t1", 10), ran("t2", 30)])
    assert speeds(tmp_path, wsl)["python3 guard.py"]["runs"] == 2


def test_the_same_command_for_another_event_isnt_mixed_in(tmp_path, wsl):
    put_hooks(wsl, {**on("h.sh"), **on("h.sh", "PostToolUse")})
    write(wsl, "s1", [asked(), ran("t1", 10, "h.sh"), ran("t1", 90, "h.sh", "PostToolUse")])
    out = look(tmp_path, wsl)["speeds"]
    by = {i["detail"]["event"]: out[i["id"]]["ms"] for i in inventory.build([wsl])["items"] if i["kind"] == "hook"}
    assert by == {"PreToolUse": 10, "PostToolUse": 90}


@posix
def test_a_projects_hook_counts_only_that_projects_chats(tmp_path, wsl):
    command = 'bash "$CLAUDE_PROJECT_DIR"/x.sh'
    (wsl.root / ".claude.json").write_text(json.dumps({"projects": {str(wsl.root / "app"): {}, str(wsl.root / "app2"): {}}}))
    for p in ("app", "app2"):
        put_hooks(wsl, on(command), str(wsl.root / p))
    write(wsl, "s1", [asked(str(wsl.root / "app")), ran("t1", 10, command)])
    write(wsl, "s2", [asked(str(wsl.root / "app2")), ran("t2", 50, command)])
    out = look(tmp_path, wsl)["speeds"]
    by = {i["project"][-4:]: out[i["id"]]["ms"] for i in inventory.build([wsl])["items"] if i["kind"] == "hook"}
    assert by == {"/app": 10, "app2": 50}


def test_a_hook_given_in_parts_is_found_too(tmp_path, wsl):
    put_hooks(wsl, on("/bin/sh", args=["-c", "echo x"]))
    write(wsl, "s1", [asked(), ran("t1", 12, "/bin/sh -c echo x")])
    assert speeds(tmp_path, wsl)["/bin/sh -c echo x"]["ms"] == 12


@pytest.mark.parametrize("ms", [None, "12", True, -5, float("nan")])
def test_an_odd_time_is_no_time(tmp_path, wsl, ms):
    put_hooks(wsl, on("h.sh"))
    write(wsl, "s1", [asked(), ran("t1", ms, "h.sh"), stopped("u", ("h.sh", ms))])
    assert speeds(tmp_path, wsl)["h.sh"]["ms"] is None


def test_a_key_in_a_hooks_command_is_never_stored_or_sent(tmp_path, wsl):
    command = f"notify --token {KEY}"
    put_hooks(wsl, on(command))
    write(wsl, "s1", [asked(), ran("t1", 12, command)])
    out = look(tmp_path, wsl)
    assert [s["ms"] for s in out["speeds"].values()] == [12]
    assert KEY not in json.dumps(out)
    con = index.connect(tmp_path / "i.db")
    assert KEY not in json.dumps(con.execute("SELECT * FROM hooks").fetchall())
    con.close()


# ---- hooks without a recorded time


def test_a_hook_is_never_started(tmp_path, wsl):
    trace = tmp_path / "it-ran"
    put_hooks(wsl, {**on(f"touch {trace}"), "Stop": on(f"python3 -c \"open('{trace}','w')\"", "Stop")["Stop"], "SessionStart": on("bash", "SessionStart", args=["-c", f"touch {trace}"])["SessionStart"]})
    write(wsl, "s1", [asked()])
    assert all(s["ms"] is None for s in look(tmp_path, wsl)["speeds"].values())
    assert not trace.exists()


@posix
def test_only_a_known_program_is_started_and_with_an_empty_program(tmp_path, wsl, monkeypatch):
    put_hooks(wsl, {
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": c} for c in (
            'python3 "$HOME/x.py"', "/opt/mine/python3 x.py", "./node x.js", "npx thing", 'X=1 python3 y.py', 'python3 "unclosed')]}],
    })  # fmt: skip
    write(wsl, "s1", [asked()])
    seen, real = [], subprocess.run
    monkeypatch.setenv("PYTHONSTARTUP", "/x")
    monkeypatch.setattr(hook_log.subprocess, "run", lambda argv, **kw: seen.append((argv, kw)) or real(argv, **kw))
    hook_log.start_ms.cache_clear()
    got = speeds(tmp_path, wsl)
    assert got['python3 "$HOME/x.py"']["program"] == "Python" and got['python3 "$HOME/x.py"']["start_ms"] > 0
    assert all(s["start_ms"] is None for c, s in got.items() if c != 'python3 "$HOME/x.py"')
    assert seen and all(argv[1:] == ["-I", "-c", ""] and os.path.isabs(argv[0]) and "PYTHONSTARTUP" not in kw["env"] for argv, kw in seen)
    seen.clear()
    speeds(tmp_path, wsl)
    assert seen == []  # measured once per run of wellkept


def test_a_program_on_the_other_side_isnt_measured_from_here(tmp_path):
    other = make_home(tmp_path, "wsl" if os.name == "nt" else "windows")
    put_hooks(other, on("python3 x.py"))
    write(other, "s1", [asked("/code/app" if os.name == "nt" else "C:\\code\\app")])
    assert speeds(tmp_path, other)["python3 x.py"]["start_ms"] is None


def test_our_own_guards_are_left_to_the_guards_page(tmp_path, wsl):
    put_hooks(wsl, on("/bin/sh", args=["-c", "x", f"/home/user/.claude/hooks/{GUARD}"]))
    write(wsl, "s1", [asked()])
    assert look(tmp_path, wsl)["speeds"] == {}


# ---- the endpoint


def test_the_page_gets_it_and_nothing_is_written(tmp_path, wsl):
    put_hooks(wsl, on("python3 guard.py"))
    write(wsl, "s1", [asked(), result("t1", 1), ran("t2", 81)])
    before = {p: p.read_bytes() for p in wsl.root.rglob("*") if p.is_file()}
    index.update(tmp_path / "i.db", [wsl])
    url = "http://127.0.0.1:48123"
    c = TestClient(create_app("t", 48123, homes=[wsl], db_path=tmp_path / "i.db"), base_url=url)
    assert c.get("/api/hooks").status_code == 401
    r = c.get("/api/hooks", headers={"X-Wellkept-Token": "t"}).json()
    assert r["blocks"][0]["n"] == 1 and [s["ms"] for s in r["speeds"].values()] == [81]
    assert {p: p.read_bytes() for p in wsl.root.rglob("*") if p.is_file()} == before


@posix
def test_the_start_time_is_a_lower_limit_so_the_fastest_run_counts(monkeypatch):
    clock = iter([0, 0.019, 1, 1.003, 2, 2.050, 3, 3.004, 4, 4.009])
    monkeypatch.setattr(hook_log.time, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(hook_log.shutil, "which", lambda p: "/usr/bin/" + p)
    monkeypatch.setattr(hook_log.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    hook_log.start_ms.cache_clear()
    assert hook_log.start_ms("bash") == 3
    hook_log.start_ms.cache_clear()


def test_nothing_is_measured_while_chats_are_being_read(tmp_path, wsl, monkeypatch):
    put_hooks(wsl, on("python3 x.py"))
    write(wsl, "s1", [asked()])
    index.update(tmp_path / "i.db", [wsl])
    monkeypatch.setattr(hook_log, "start_ms", lambda p: pytest.fail("measured"))
    [s] = hook_log.build([wsl], tmp_path / "i.db", busy=True)["speeds"].values()
    assert (s["program"], s["start_ms"]) == ("Python", None)


# ---- after /code-review


def hook_items(*homes):
    return [i for i in inventory.build(list(homes))["items"] if i["kind"] == "hook"]


@pytest.mark.parametrize("matcher, takes", [
    ("Bash", {"Bash"}), ("Edit|Write", {"Edit", "Write"}), ("Edit, Write", {"Edit", "Write"}), ("Edit.*", {"Edit", "NotebookEdit"}), ("^Edit$", {"Edit"}),
    ("*", {"Bash", "Edit", "Write", "NotebookEdit"}), ("", {"Bash", "Edit", "Write", "NotebookEdit"}), ("mcp__x", set()), ("[", set()),
])  # fmt: skip
def test_a_time_belongs_to_the_hook_whose_matcher_took_the_tool(tmp_path, wsl, matcher, takes):
    put_hooks(wsl, on("g.sh", matcher=matcher))
    tools = ("Bash", "Edit", "Write", "NotebookEdit")
    write(wsl, "s1", [asked(), *(ran(f"t{n}", 10 + n, "g.sh", hookName=f"PreToolUse:{t}") for n, t in enumerate(tools))])
    [s] = look(tmp_path, wsl)["speeds"].values()
    assert s["runs"] == len(takes)


def test_two_matchers_with_one_command_keep_their_own_times(tmp_path, wsl):
    put_hooks(wsl, {"PreToolUse": [on("g.sh", matcher=m)["PreToolUse"][0] for m in ("Bash", "Edit")]})
    write(wsl, "s1", [asked(), ran("t1", 10, "g.sh"), ran("t2", 900, "g.sh", hookName="PreToolUse:Edit")])
    out = look(tmp_path, wsl)["speeds"]
    assert {i["detail"]["matcher"]: out[i["id"]]["ms"] for i in hook_items(wsl)} == {"Bash": 10, "Edit": 900}


def test_a_stop_hooks_matcher_is_ignored_as_claude_code_does(tmp_path, wsl):
    put_hooks(wsl, on("s.sh", "Stop", matcher="Bash"))
    write(wsl, "s1", [asked(), stopped("u", ("s.sh", 7))])
    assert [s["ms"] for s in look(tmp_path, wsl)["speeds"].values()] == [7]


def test_two_plugins_with_the_same_command_show_no_time(tmp_path, wsl):
    command = 'bash "${CLAUDE_PLUGIN_ROOT}/start.sh"'
    installs = {}
    for name in ("one", "two"):
        root = wsl.root / name
        (root / "hooks").mkdir(parents=True)
        (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": on(command, "SessionStart", "")}))
        installs[f"{name}@m"] = [{"scope": "user", "installPath": str(root)}]
    f = wsl.config_dir / "plugins" / "installed_plugins.json"
    f.parent.mkdir(parents=True)
    write(wsl, "s1", [asked(), ran("x", 10, command, "SessionStart", hookName="SessionStart:startup")])
    f.write_text(json.dumps({"version": 2, "plugins": {"one@m": installs["one@m"]}}))
    assert [(s["ms"], s["shared"]) for s in look(tmp_path, wsl)["speeds"].values()] == [(10, False)]
    f.write_text(json.dumps({"version": 2, "plugins": installs}))
    hook_items(wsl)  # the page reads the inventory first
    assert [(s["ms"], s["shared"]) for s in look(tmp_path, wsl)["speeds"].values()] == [(None, True)] * 2


def test_a_projects_settings_dont_count_for_a_project_inside_it(tmp_path, wsl):
    command = 'bash "$CLAUDE_PROJECT_DIR"/x.sh'
    app, web = wsl.root / "app", wsl.root / "app" / "web"
    (wsl.root / ".claude.json").write_text(json.dumps({"projects": {str(app): {}, str(web): {}}}))
    for p in (app, web):
        put_hooks(wsl, on(command), str(p))
    write(wsl, "s1", [asked(str(web)), ran("t1", 500, command)])
    out = look(tmp_path, wsl)["speeds"]
    assert {i["project"]: out[i["id"]]["ms"] for i in hook_items(wsl)} == {str(app): None, str(web): 500}


@pytest.mark.parametrize("repo", [True, False])
def test_your_own_local_settings_count_in_subfolders_only_where_claude_code_reads_them(tmp_path, wsl, repo):
    app = wsl.root / "app"
    (app / "web").mkdir(parents=True)
    if repo:
        (app / ".git").mkdir()
    (app / ".claude").mkdir()
    (app / ".claude" / "settings.local.json").write_text(json.dumps({"hooks": on("l.sh")}))
    (wsl.root / ".claude.json").write_text(json.dumps({"projects": {str(app): {}}}))
    write(wsl, "s1", [asked(str(app / "web")), ran("t1", 5, "l.sh")])
    assert [s["runs"] for s in look(tmp_path, wsl)["speeds"].values()] == [int(repo)]


def test_a_stop_hook_that_hit_its_limit_says_so(tmp_path, wsl):
    put_hooks(wsl, on("slow.sh", "Stop"))
    late = ran("stop-1", 1007, "slow.sh", "Stop", kind="hook_cancelled", timedOut=True)
    write(wsl, "s1", [asked(), late, {**stopped("u1", ("slow.sh", 1007), ("quick.sh", 3)), "toolUseID": "stop-1"}, {**stopped("u2", ("slow.sh", 20)), "toolUseID": "stop-2"}])
    [s] = look(tmp_path, wsl)["speeds"].values()
    assert (s["runs"], s["timeouts"]) == (2, 1)


def test_a_block_leads_to_its_chat_also_after_the_chat_was_read_again(tmp_path, wsl):
    write(wsl, "s0", [asked(), result("t0", 1)])
    write(wsl, "s1", [asked(), result("t1", 2)])
    [b] = look(tmp_path, wsl)["blocks"]
    assert (b["home"], b["session"]) == ("wsl", "s1") and "chat" not in b
    c = TestClient(create_app("t", 48123, homes=[wsl], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:48123", headers={"X-Wellkept-Token": "t"})
    where = lambda **p: c.get("/api/chats/locate", params=p)  # noqa: E731
    first = where(home="wsl", session="s1").json()
    write(wsl, "s1", [asked(), result("t1", 2), result("t2", 3)])
    write(wsl, "s0", [asked(), result("t0", 1), asked()])
    index.update(tmp_path / "i.db", [wsl])
    now = where(home="wsl", session="s1").json()
    assert first["turn"] == now["turn"] == 0
    assert c.get("/api/chats/turns", params={"chat": now["chat"]}).json()["session"]["session_id"] == "s1"
    assert where(home="windows", session="s1").status_code == where(home="wsl", session="nope").status_code == 404
