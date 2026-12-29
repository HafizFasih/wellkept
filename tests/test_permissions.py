"""Every permission rule in one list, why it can't work, and which one wins.
What Claude Code does with each shape was measured with Claude Code 2.1.358."""

import json

import pytest

from wellkept.features import inventory, permissions, retention
from wellkept.homes import Home
from wellkept.parse.permissions import auto_mode_drops, covers, problem


@pytest.fixture(autouse=True)
def managed(tmp_path, monkeypatch):
    f = tmp_path / "managed" / "managed-settings.json"
    monkeypatch.setattr(retention, "MANAGED", dict.fromkeys(("windows", "macos", "linux"), str(f)))
    return f


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


class World:
    """One home with projects under it, each known to Claude Code."""

    def __init__(self, tmp_path, hid="wsl", windows=False):
        root = tmp_path / hid
        self.native = "C:\\Users\\user" if windows else "/home/user"
        self.home = Home(hid, hid, root, self.native, windows, root / ".claude")
        self.root, self.projects = root, {}
        put(root / ".claude" / "settings.json", {})
        self._known()

    def _known(self):
        put(self.root / ".claude.json", {"projects": {p: {} for p in self.projects}})

    def path(self, name):
        return self.native + ("\\" if self.home.windows else "/") + name.replace("/", "\\" if self.home.windows else "/")

    def user(self, **lists):
        put(self.root / ".claude" / "settings.json", {"permissions": lists})

    def project(self, name, file="settings.local.json", **lists):
        put(self.root / name / ".claude" / file, {"permissions": lists})
        self.know(name)

    def know(self, name):
        (self.root / name).mkdir(parents=True, exist_ok=True)
        self.projects[self.path(name)] = 1
        self._known()


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def rules(*worlds):
    return [i for i in inventory.build([x.home for x in worlds])["items"] if i["kind"] == "permission"]


def one(items, name, **kw):
    got = [i for i in items if i["name"] == name and all(i.get(k) == v or i["detail"].get(k) == v for k, v in kw.items())]
    assert len(got) == 1, (name, [(i["name"], i["scope"]) for i in items])
    return got[0]


# --- where rules come from ------------------------------------------------------------------------


def test_every_file_is_read_and_each_rule_says_where_it_lives(w, managed):
    put(managed, {"permissions": {"deny": ["Bash(sudo *)"]}})
    put(managed.parent / "managed-settings.d" / "10-net.json", {"permissions": {"deny": ["WebSearch"]}})
    w.user(allow=["Bash(ls *)"], ask=["Bash(git push *)"])
    w.project("app", "settings.json", deny=["Read(./.env)"])
    w.project("app", allow=["Bash(npm test)"])
    got = {(i["name"], i["detail"]["list"], i["scope"], i["project"]) for i in rules(w)}
    assert got == {
        ("Bash(sudo *)", "deny", "managed", None),
        ("WebSearch", "deny", "managed", None),
        ("Bash(ls *)", "allow", "user", None),
        ("Bash(git push *)", "ask", "user", None),
        ("Read(./.env)", "deny", "project", "/home/user/app"),
        ("Bash(npm test)", "allow", "local", "/home/user/app"),
    }


def test_a_bom_is_fine_and_broken_or_odd_files_never_crash(w):
    put(w.root / ".claude" / "settings.json", "\ufeff" + json.dumps({"permissions": {"allow": ["Bash(ls *)"]}}))
    for n, text in enumerate(["{", "[]", '{"permissions": 3}', '{"permissions": {"allow": "Bash"}}', '{"permissions": null}']):
        put(w.root / f"p{n}" / ".claude" / "settings.json", text)
        w.know(f"p{n}")
    w.project("odd", allow=[7, None, "WebSearch"])
    items = rules(w)
    assert sorted(i["name"] for i in items) == ["7", "Bash(ls *)", "WebSearch", "null"]
    assert "isn't text" in one(items, "7")["badges"][0]["text"]


def test_a_broken_managed_file_is_reported(w, managed):
    put(managed, "{")
    items = inventory.build([w.home])["items"]
    assert [i["badges"][0]["text"][:11] for i in items if i["scope"] == "managed"] == ["broken JSON"]


def test_a_repo_roots_local_file_counts_in_its_subfolder_and_is_listed_once(w):
    (w.root / "repo" / ".git").mkdir(parents=True)
    w.project("repo", ask=["Bash(rm *)"])
    w.project("repo/web", allow=["Bash(rm old)"])
    items = rules(w)
    assert len(items) == 2
    assert "Bash(rm *)" in one(items, "Bash(rm old)")["badges"][0]["text"]


def test_a_repo_root_claude_code_was_never_started_in_is_still_read(w):
    (w.root / "repo" / ".git").mkdir(parents=True)
    put(w.root / "repo" / ".claude" / "settings.local.json", {"permissions": {"allow": ["Bash(make *)"]}})
    w.know("repo/web")
    assert one(rules(w), "Bash(make *)")["project"] == "/home/user/repo"


def test_the_same_file_seen_from_both_homes_config_folders_is_no_project(tmp_path):
    w = World(tmp_path)
    w.user(allow=["Bash(ls *)"])
    w.projects[w.native] = 1  # Claude Code was once started in the home folder itself
    w._known()
    assert [i["scope"] for i in rules(w)] == ["user"]


def test_ids_differ_for_twins_and_stay_when_another_rule_goes(w):
    w.user(allow=["Bash(a)", "Bash(b)", "Bash(b)"])
    before = {i["id"]: i["name"] for i in rules(w)}
    assert len(before) == 3
    w.user(allow=["Bash(b)", "Bash(b)"])
    assert {i["id"] for i in rules(w)} < set(before)


# --- rules that never match (measured) ------------------------------------------------------------------

BAD = [
    ("allow", "bash(touch z)", "big letter"),
    ("allow", "Bash(touch w) x", "after the closing"),
    ("allow", "Bash(touch s", "closing"),
    ("allow", "Bash (touch v)", "space before"),
    ("allow", "Bash()", "empty"),
    ("allow", "Bash( touch r )", "space"),
    ("allow", "Bash(touch q )", "space"),
    ("allow", "Bash(touch q:* z)", ":*"),
    ("deny", "Bash(command:rm *)", "Bash(rm *)"),
    ("allow", "Write(out/**)", "Edit(out/**)"),
    ("deny", "NotebookEdit(a.ipynb)", "Edit(a.ipynb)"),
    ("deny", "Glob(docs/**)", "Read(docs/**)"),
    ("deny", "Grep(docs/**)", "Read(docs/**)"),
    ("allow", "WebFetch(https://a.com/x)", "WebFetch(domain:a.com)"),
    ("allow", "mcp__*", "server"),
    ("allow", "*", "server"),
    ("allow", "mcp__gh__t(x:1)", "mcp__gh__t"),
    ("deny", "mcp__gh(repo:x)", "one tool"),
    ("deny", "Bsh", "Bash"),
    ("allow", "Bsh(ls)", "Bash"),
    ("deny", "Stop Task", "no tool"),
]
GOOD = [
    ("allow", r'Bash(python3 -c "print\(1\)")'),
    ("allow", 'Bash(python3 -c "print(2)")'),
    ("allow", "Bash(touch x:*)"),
    ("allow", "Bash(command:*)"),  # the shell's own `command`: it ran (measured)
    ("allow", "Bash(npm run *)"),
    ("allow", "Edit(./Finance (2024)/**)"),
    ("allow", "Write"),
    ("allow", "Write(*)"),
    ("deny", "Grep"),
    ("deny", "Grep(output_mode:content)"),
    ("deny", "Agent(model:opus)"),
    ("deny", "mcp__*"),
    ("deny", "*"),
    ("deny", "mcp__gh__create(repo:x*)"),
    ("allow", "mcp__gh__get_*"),
    ("allow", "mcp__plugin_n8n_n8n-mcp__n8n_test_workflow"),
    ("allow", "WebFetch(domain:*.a.com)"),
    ("allow", "Task"),
    ("allow", "TodoWrite"),
    ("deny", "Cd(~/code/**)"),
    ("allow", 'Bash(echo "exit=$?")'),
    ("allow", "Bash(curl -s http://localhost:3000)"),
    ("allow", "Skill(commit)"),
    ("deny", "propose_skills"),
]


@pytest.mark.parametrize("lst, rule, says", BAD)
def test_a_rule_that_never_matches_says_why(lst, rule, says):
    assert says in (problem(lst, rule) or "")


@pytest.mark.parametrize("lst, rule", GOOD)
def test_a_good_rule_that_looks_odd_stays_clean(lst, rule):
    assert problem(lst, rule) is None


def test_a_tool_wellkept_doesnt_know_is_a_note_not_a_problem(w):
    """Claude Code gets new tools often: only a near miss of a known name is called a typo."""
    w.user(allow=["HoloDeck"])
    i = one(rules(w), "HoloDeck")
    assert not i["badges"] and "doesn't know" in i["detail"]["note"]


def test_a_path_that_looks_absolute_but_isnt_gets_a_note(w):
    w.user(deny=["Read(/etc/secrets/**)", "Read(//etc/keys/**)", "Read(/src/**)"])
    items = rules(w)
    assert "//etc/secrets/**" in one(items, "Read(/etc/secrets/**)")["detail"]["note"]
    assert not one(items, "Read(//etc/keys/**)")["detail"]["note"] and not one(items, "Read(/src/**)")["detail"]["note"]


# --- one rule covering another --------------------------------------------------------------------


@pytest.mark.parametrize("a, b, yes", [
    ("Bash(ls *)", "Bash(ls -la)", True),
    ("Bash(ls *)", "Bash(ls)", True),
    ("Bash(ls *)", "Bash(lsof)", False),
    ("Bash(ls*)", "Bash(lsof)", True),
    ("Bash(ls:*)", "Bash(ls *)", True),
    ("Bash(curl *)", "Bash(curl -s *)", True),
    ("Bash(curl -s *)", "Bash(curl *)", False),
    ("Bash(git * main)", "Bash(git push main)", False),  # a * in the middle: not judged
    ("Bash(npm *)", "Bash(npm test && rm x)", False),  # each part needs its own rule
    ("Bash(find *)", "Bash(find build -type f -delete)", False),  # find is never covered (docs)
    ("Bash", "Bash(ls)", True),
    ("Bash(*)", "Bash(ls)", True),
    ("Bash", "PowerShell(ls)", False),
    ("Edit", "Edit(src/**)", True),
    ("Edit(*)", "Edit(//etc/x)", False),  # only the working folders
    ("Edit(src/**)", "Edit(src/a.ts)", False),  # paths aren't compared
    (r'Bash(python -c "print\(1\)")', 'Bash(python -c "print(1)")', True),
    ("mcp__gh__*", "mcp__gh__get", True),
    ("mcp__gh", "mcp__gh__get", True),
    ("mcp__gh", "mcp__gh__v2__get", False),  # could be a server named gh__v2
    ("mcp__gh", "mcp__ghost__get", False),
    ("WebFetch(domain:*)", "WebFetch(domain:a.com)", True),
    ("WebFetch(domain:*.a.com)", "WebFetch(domain:x.a.com)", True),
    ("WebFetch(domain:*.a.com)", "WebFetch(domain:a.com)", False),
    ("WebFetch", "WebFetch(domain:a.com)", False),  # the domain form also opens the sandbox
])
def test_covers_only_when_it_is_certain(a, b, yes):
    assert covers("allow", a, b) is yes


def test_deny_covers_more(w):
    assert covers("deny", "*", "Bash(ls)") and covers("deny", "mcp__*", "mcp__gh__get") and covers("deny", "Edit(*)", "Edit(//etc/x)") and covers("deny", "WebFetch", "WebFetch(domain:a.com)")


def test_a_wider_rule_makes_a_narrow_one_unneeded(w):
    w.project("app", allow=["Bash(curl *)", "Bash(curl -s http://localhost:3000)", "Bash(npm test)"])
    items = rules(w)
    assert "Bash(curl *)" in one(items, "Bash(curl -s http://localhost:3000)")["detail"]["note"]
    assert not one(items, "Bash(curl *)")["detail"]["note"] and not any(i["badges"] for i in items)


def test_a_duplicate_is_noted_once_and_only_where_both_apply(w):
    w.user(allow=["Bash(ls *)"])
    w.project("a", allow=["Bash(ls:*)", "WebSearch"])
    w.project("b", allow=["WebSearch"])
    items = rules(w)
    assert "~/.claude/settings.json" in one(items, "Bash(ls:*)")["detail"]["note"]
    assert not one(items, "Bash(ls *)")["detail"]["note"]
    assert not any(i["detail"]["note"] for i in items if i["name"] == "WebSearch")  # two projects: both needed


def test_a_teams_shared_rule_doesnt_make_my_own_unneeded(w):
    """The shared file's allow rules wait until the folder is trusted, and the team can change them."""
    w.project("app", "settings.json", allow=["Bash(npm *)"])
    w.project("app", allow=["Bash(npm test)"])
    assert not one(rules(w), "Bash(npm test)")["detail"]["note"]


# --- which one wins -------------------------------------------------------------------------------


@pytest.mark.parametrize("strong, weak, word", [("deny", "allow", "deny"), ("ask", "allow", "ask"), ("deny", "ask", "deny")])
def test_deny_beats_ask_beats_allow_whatever_file(w, strong, weak, word):
    w.user(**{strong: ["Bash(git push *)"]})
    w.project("app", **{weak: ["Bash(git push origin main)"]})
    items = rules(w)
    text = one(items, "Bash(git push origin main)")["badges"][0]["text"]
    assert "never counts" in text.lower() and word in text and "Bash(git push *)" in text and "~/.claude/settings.json" in text
    assert not one(items, "Bash(git push *)")["badges"]


def test_an_exception_to_a_wide_allow_is_no_conflict(w):
    w.user(allow=["Bash(git *)"], deny=["Bash(git push *)"])
    assert not any(i["badges"] for i in rules(w))


def test_a_user_rule_beaten_in_one_project_names_that_project(w):
    w.user(allow=["WebSearch"])
    w.project("app", "settings.json", deny=["WebSearch"])
    w.know("other")
    i = one(rules(w), "WebSearch", scope="user")
    assert not i["badges"] and "In app" in i["detail"]["note"]  # it still works everywhere else


def test_different_projects_and_homes_never_conflict(tmp_path):
    a, b = World(tmp_path), World(tmp_path, "windows", True)
    a.project("x", allow=["WebSearch"])
    a.project("y", deny=["WebSearch"])
    b.user(deny=["WebSearch"])
    assert not any(i["badges"] or i["detail"]["note"] for i in rules(a, b))


def test_a_broken_rule_neither_wins_nor_covers(w):
    w.user(deny=["Bash (ls *)"], allow=["Bash(ls -la)"])
    assert not one(rules(w), "Bash(ls -la)")["badges"]


def test_an_organisation_can_switch_everyone_elses_rules_off(w, managed):
    put(managed, {"allowManagedPermissionRulesOnly": True, "permissions": {"allow": ["Bash(ls *)"]}})
    w.user(allow=["WebSearch"])
    items = rules(w)
    assert "organisation" in one(items, "WebSearch")["badges"][0]["text"] and not one(items, "Bash(ls *)")["badges"]


# --- auto mode (measured) ---------------------------------------------------------------------

DROPS = ["Bash", "Bash(*)", "PowerShell(*)", "Bash(python*)", "Bash(python3:*)", "Bash(python3 *)", "Bash(python -m *)", "Bash(python -m pytest *)", "Bash(python -c ' *)",
         "Bash(node *)", "Bash(node -e *)", "Bash(ruby *)", "Bash(perl *)", "Bash(php *)", "Bash(bash *)", "Bash(sh *)", "Bash(bash -c *)", "Bash(deno run *)", "Bash(bun *)",
         "Bash(bun run *)", "Bash(npx *)", "Bash(npm run *)", "Bash(pnpm run *)", "Bash(yarn run *)", "Bash(ssh *)", "Bash(sudo *)", "Bash(env *)", "Bash(xargs *)",
         "Bash(timeout *)", "Bash(* --version)", "Bash($HOME/bin/*)", "Bash(venv/bin/python *)", "Bash(eval *)", "Agent", "Agent(Explore)", "Task", "Monitor", "Monitor(ls *)"]
KEEPS = ["Bash(python3 script.py *)", r'Bash(python -c "print\(1\)")', "Bash(node server.js *)", "Bash(npx tsc *)", "Bash(npm *)", "Bash(npm run build)", "Bash(npm run build *)",
         "Bash(npm test *)", "Bash(npm install *)", "Bash(pnpm *)", "Bash(yarn *)", "Bash(uv run *)", "Bash(uv *)", "Bash(uvx *)", "Bash(pip install *)", "Bash(pip3 install *)",
         "Bash(make *)", "Bash(cargo run *)", "Bash(go run *)", "Bash(docker run *)", "Bash(docker run --rm -c ' *)", "Bash(docker exec *)", "Bash(timeout 30 npm test *)",
         "Bash(~/bin/x *)", "Bash(./run.sh *)", "Bash(/usr/bin/x *)", "Bash(git *)", "Bash(gh *)", "Bash(curl *)", "Bash(rm *)", "Bash(find *)", "Bash(source *)", "Bash(cat *)",
         "Bash(taskkill *)", "Write", "Edit", "WebFetch", "mcp__x__y", "Skill"]


@pytest.mark.parametrize("rule", DROPS)
def test_auto_mode_sets_broad_rules_aside(rule):
    assert auto_mode_drops(rule)


@pytest.mark.parametrize("rule", KEEPS)
def test_auto_mode_keeps_the_rest(rule):
    assert not auto_mode_drops(rule)


def test_only_allow_rules_are_set_aside(w):
    w.user(deny=["Bash(ssh *)"], allow=["Bash(python3 *)"])
    items = rules(w)
    assert "auto mode" in one(items, "Bash(python3 *)")["detail"]["note"] and not one(items, "Bash(ssh *)")["detail"]["note"]


def test_a_rule_cut_off_at_a_quote_gets_a_note(w):
    w.user(allow=["Bash(docker run x -c ' *)", "Bash(echo 'a' *)"])
    items = rules(w)
    assert "right after the quote" in one(items, "Bash(docker run x -c ' *)")["detail"]["note"]
    assert not one(items, "Bash(echo 'a' *)")["detail"]["note"]


# --- what leaves the server -----------------------------------------------------------------------


def test_keys_and_passwords_in_rules_never_leave(w):
    key, pw = "sk-ant-abcdefgh12345678", "hunter2-pw"  # leak-check: allow
    w.user(allow=[f"Bash(curl -H 'x-api-key: {key}' *)", f"Bash(psql postgres://me:{pw}@db.example.com/x)", f"Bash(psql postgres://me:{pw}@db.example.com/x *)"], deny=[f"Bash(curl -H 'x-api-key: {key}' https://x)"])
    out = json.dumps(inventory.build([w.home]), ensure_ascii=False)
    assert key not in out and pw not in out and "me:•••@db.example.com" in out


def test_a_rule_has_no_file_of_its_own_to_edit_or_delete(w):
    w.user(allow=["WebSearch"])
    i = one(rules(w), "WebSearch")
    assert not i["can_edit"] and not i["can_read"] and not i["can_delete"]


def test_windows_rules_are_read_too_and_the_repo_root_doesnt_lend_its_file(tmp_path):
    v = World(tmp_path, "windows", True)
    (v.root / "repo" / ".git").mkdir(parents=True)
    v.project("repo", deny=["WebSearch"])
    v.project("repo/web", allow=["WebSearch"])
    assert not any(i["badges"] for i in rules(v))  # on Windows the root's file doesn't count in web


def test_a_stopped_wsl_keeps_its_last_known_rules(tmp_path, monkeypatch):
    """Both a WSL home, and a project inside WSL that Windows Claude Code was started in."""
    from test_wsl_gate import World as Gate

    from wellkept import wsl

    wsl.forget_all()
    g = Gate(tmp_path, monkeypatch)
    put(g.share / "home/user/goose/.claude/settings.local.json", {"permissions": {"allow": ["WebSearch"]}})
    s = g.wsl.config_dir / "settings.json"
    put(s, {**json.loads(s.read_text()), "permissions": {"deny": ["Bash(rm *)"]}})

    def seen():
        return sorted((i["home"], i["name"]) for i in inventory.build([g.wsl, g.win])["items"] if i["kind"] == "permission" and i["name"] in ("WebSearch", "Bash(rm *)"))

    before = seen()
    assert before == [("windows", "WebSearch"), ("wsl:Ubuntu", "Bash(rm *)")]
    g.running = []
    wsl.reset_answer()
    assert seen() == before and g.touched == []


# --- chats that ran without permission checks (every prompt line has permissionMode) ------------


def line(kind, minute, mode=None, sid="chat", **more):
    d = {"type": kind, "uuid": f"{sid}{minute}{kind}", "sessionId": sid, "timestamp": f"2026-12-24T10:{minute:02}:00Z", "cwd": "/home/user/x",
         "message": {"role": kind, "content": f"{kind} {minute}", "id": f"m{sid}{minute}", "model": "claude-opus-5-6"}, **more}
    return {**d, "permissionMode": mode} if mode else d


def switch(mode, sid="chat"):  # Shift+Tab in the middle of a turn: a line of its own, without a time
    return {"type": "permission-mode", "permissionMode": mode, "sessionId": sid}


def bypassed(w, tmp_path, now="2026-12-24T12:00:00Z", **chats):
    from wellkept import index

    for sid, lines in chats.items():
        f = w.home.config_dir / "projects" / "-home-user-x" / f"{sid}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("".join(json.dumps(x) + "\n" for x in lines))
    index.update(tmp_path / "i.db", [w.home])
    return [(c["title"], c["home"]) for c in permissions.bypassed(tmp_path / "i.db", now)]


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "plan", "auto", "dontAsk", None, "somethingNew"])
def test_only_bypass_counts(w, tmp_path, mode):
    assert bypassed(w, tmp_path, chat=[line("user", 1, mode), line("assistant", 2)]) == []


def test_a_chat_that_ran_in_bypass_is_listed(w, tmp_path):
    assert bypassed(w, tmp_path, chat=[line("user", 1, "bypassPermissions"), line("assistant", 2)]) == [("user 1", "wsl")]


def test_switched_on_in_the_middle_of_a_turn(w, tmp_path):
    assert len(bypassed(w, tmp_path, chat=[line("user", 1, "auto"), line("assistant", 2), switch("bypassPermissions"), line("assistant", 3)])) == 1


def test_switched_on_and_off_again_before_anything_ran(w, tmp_path):
    lines = [line("user", 1, "auto"), line("assistant", 2), switch("bypassPermissions"), switch("auto"), line("assistant", 3)]
    resumed = [line("user", 1, "auto"), line("assistant", 2), switch("bypassPermissions"), line("user", 3, "auto"), line("assistant", 4)]
    assert bypassed(w, tmp_path, chat=lines, other=resumed) == []


def test_a_forks_copied_messages_dont_count_again(w, tmp_path):
    old = [line("user", 1, "bypassPermissions"), line("assistant", 2)]
    copied = [{**x, "sessionId": "fork", "forkedFrom": {"sessionId": "chat", "messageUuid": x["uuid"]}} for x in old]
    continued = [*old, line("user", 5, "auto", sid="next"), line("assistant", 6, sid="next")]  # the old id stays on the line
    assert len(bypassed(w, tmp_path, chat=old, fork=[*copied, line("user", 5, "auto", sid="fork"), line("assistant", 6, sid="fork")], next=continued)) == 1


def test_only_the_last_seven_days(w, tmp_path):
    chat = [line("user", 1, "bypassPermissions"), line("assistant", 2)]
    assert bypassed(w, tmp_path, "2026-12-31T10:01:00Z", chat=chat) and not bypassed(w, tmp_path, "2026-12-31T10:03:00Z", chat=chat)


def test_the_api_lists_them_and_needs_the_token(w, tmp_path):
    from fastapi.testclient import TestClient

    from wellkept.server import create_app

    assert permissions.bypassed(tmp_path / "none.db") == []
    app = create_app("tok", 48123, homes=[w.home], db_path=tmp_path / "i.db")
    c = TestClient(app, base_url="http://127.0.0.1:48123")
    assert c.get("/api/permissions/bypass").status_code == 401
    r = c.get("/api/permissions/bypass", headers={"X-Wellkept-Token": "tok"})
    assert r.status_code == 200 and r.json()["chats"] == []
    app.close()


# --- found by /code-review ------------------------------------------------------------------------


def test_the_home_folders_own_local_file_is_listed(w):
    """Claude Code started in the home folder saves "don't ask again" in ~/.claude/settings.local.json."""
    w.user(allow=["WebSearch"], deny=["Bash(rm *)"])
    put(w.root / ".claude" / "settings.local.json", {"permissions": {"allow": ["Bash(rm x)"]}})
    w.projects[w.native] = 1
    w._known()
    items = rules(w)
    assert len(items) == 3
    i = one(items, "Bash(rm x)", scope="local")
    assert i["project"] == "/home/user" and "Bash(rm *)" in i["badges"][0]["text"]


def test_an_organisations_only_rules_are_judged_among_themselves(w, managed):
    put(managed, {"allowManagedPermissionRulesOnly": True, "permissions": {"allow": ["WebSearch", "Bash(ls *)"]}})
    w.user(deny=["WebSearch"])
    w.project("app", deny=["Bash(ls *)"])
    items = rules(w)
    for name in ("WebSearch", "Bash(ls *)"):
        i = one(items, name, scope="managed")
        assert not i["badges"] and not i["detail"]["note"]
        assert "organisation" in next(x for x in items if x["name"] == name and x["scope"] != "managed")["badges"][0]["text"]


def test_a_slash_path_means_another_folder_in_another_file(w):
    """/x starts at ~/.claude in the user's file and at the project in the project's."""
    w.user(deny=["Edit(/secrets/**)", "Edit(//srv/**)"])
    w.project("app", allow=["Edit(/secrets/**)", "Edit(//srv/**)"])
    w.project("b", deny=["Edit(/secrets/**)"])
    items = rules(w)
    assert not one(items, "Edit(/secrets/**)", list="allow")["badges"]
    assert not one(items, "Edit(/secrets/**)", list="deny", scope="local")["detail"]["note"]
    assert one(items, "Edit(//srv/**)", list="allow")["badges"]  # // is the same place everywhere


def test_a_slash_path_is_the_same_place_in_one_projects_two_files(w):
    w.project("app", "settings.json", deny=["Edit(/secrets/**)"])
    w.project("app", allow=["Edit(/secrets/**)"])
    assert one(rules(w), "Edit(/secrets/**)", list="allow")["badges"]


def test_a_rule_auto_mode_drops_doesnt_make_a_kept_one_unneeded(w):
    w.user(allow=["Bash(npm run *)", "Bash(npm run build)", "Bash(npm run test *)", "Bash(curl *)", "Bash(curl -s x)"])
    items = rules(w)
    assert not one(items, "Bash(npm run build)")["detail"]["note"] and not one(items, "Bash(npm run test *)")["detail"]["note"]
    assert "Not needed" in one(items, "Bash(curl -s x)")["detail"]["note"]


def test_my_own_rule_doesnt_make_the_teams_unneeded(w):
    w.user(deny=["Read(./.env)"])
    w.project("app", "settings.json", deny=["Read(./.env)", "WebSearch", "WebSearch"])
    items = rules(w)
    assert not one(items, "Read(./.env)", scope="project")["detail"]["note"]
    assert sum(bool(i["detail"]["note"]) for i in items if i["name"] == "WebSearch") == 1  # twice in its own file: still said


def test_a_managed_folder_that_cant_be_entered_doesnt_break_the_page(w, managed, monkeypatch):
    from wellkept import fs

    real = fs.is_file

    def is_file(p):
        if str(p).startswith(str(managed.parent)):
            raise PermissionError(13, "Permission denied")
        return real(p)

    monkeypatch.setattr(fs, "is_file", is_file)
    w.user(allow=["WebSearch"])
    items = inventory.build([w.home])["items"]
    assert [i["badges"][0]["text"] for i in items if i["scope"] == "managed"] == ["unreadable"]
    assert [i["name"] for i in items if i["kind"] == "permission"] == ["WebSearch"]


@pytest.mark.parametrize("rule", ["Read(file_path:*)", "Bash(command: *)", "Edit(file_path: * )"])
def test_the_advice_never_opens_everything(rule):
    assert "(*)" not in (problem("allow", rule) or "")


@pytest.mark.parametrize("tool", ["TeamCreate", "SendUserMessage", "TaskPause", "WebBrowser"])
def test_a_tool_that_only_shares_a_word_is_no_typo(tool):
    assert problem("deny", tool) is None


@pytest.mark.parametrize("tool, meant", [("Bsh", "Bash"), ("WebFecth", "WebFetch"), ("WebSearh", "WebSearch"), ("Edits", "Edit")])
def test_a_near_miss_still_is(tool, meant):
    assert f"Did you mean {meant}?" in problem("deny", tool)


def test_each_rule_is_compared_with_the_global_ones_once(w, monkeypatch):
    """Counted, not timed: work grows with rules, not with rules x rules x projects."""
    from wellkept.parse import permissions as parser

    n, real = [0], parser.covers

    def counting(*a):
        n[0] += 1
        return real(*a)

    monkeypatch.setattr(parser, "covers", counting)
    w.user(allow=[f"Bash(tool{k} *)" for k in range(30)], deny=[f"Bash(no{k} *)" for k in range(10)])
    for k in range(20):
        w.project(f"p{k}", allow=[f"Bash(own{k} *)"])
    rules(w)
    assert n[0] < 4000  # 30x10 + 30x30 + 10x10 among the global ones, 40 for each project; it was over 20,000
