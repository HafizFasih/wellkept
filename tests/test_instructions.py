"""Which instruction files Claude Code loads, in which order, what it leaves out and why.
Every rule here was seen in the requests Claude Code 2.1.358 sent (measured)."""

import json
import types
from pathlib import Path

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from wellkept import fs
from wellkept.features import inventory
from wellkept.homes import Home
from wellkept.parse import instructions
from wellkept.server import create_app

P = "/home/user/projects/shop"


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


class Box:
    """One WSL home on scratch folders; "/" is an empty folder, so no real file is ever read."""

    def __init__(self, tmp: Path):
        self.root, self.fs = tmp / "home", tmp / "fs"
        self.fs.mkdir()
        self.home = Home("wsl", "WSL · Test", self.root, "/home/user", False, self.root / ".claude", posix_prefix=str(self.fs))
        self.put(".claude/CLAUDE.md", "user rules")
        self.projects(P)

    def put(self, path: str, text: str = "x") -> Path:
        f = self.home.local(path) if path.startswith("/") else self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def shop(self, **files: str) -> None:
        for name, text in files.items():
            self.put(f"projects/shop/{name}", text)

    def projects(self, *paths: str) -> None:
        self.put(".claude.json", json.dumps({"projects": {p: {} for p in paths}}))

    def read(self, start: str = P) -> dict:
        return instructions.loads(self.home, start)

    def names(self, start: str = P) -> list[str]:
        """Loaded files, in order, short: relative to the shop, else to the home."""
        return [f["path"].removeprefix("~/projects/shop/").removeprefix("~/") for f in self.read(start)["files"]]

    def start(self, project: str | None = P) -> dict | None:
        return next((i for i in inventory.build([self.home])["items"] if i["kind"] == "start" and i["project"] == project), None)


# --- what loads, in order ---------------------------------------------------------------------


def test_order_from_the_user_file_down_to_the_start_folder(box):
    box.put(".claude/CLAUDE.md", "user\n@mine.md\n")
    box.put(".claude/mine.md")
    box.put(".claude/rules/style.md")
    box.put("projects/CLAUDE.md", "above the repo")
    box.shop(**{"CLAUDE.md": "root\n@docs/a.md\n", "docs/a.md": "a", ".claude/CLAUDE.md": "dot", ".claude/rules/r.md": "r", ".claude/rules/deep/d.md": "d", "CLAUDE.local.md": "local", "api/CLAUDE.md": "api", "api/CLAUDE.local.md": "api local"})
    assert box.names(P + "/api") == [
        ".claude/CLAUDE.md", ".claude/mine.md", ".claude/rules/style.md", "projects/CLAUDE.md",
        "CLAUDE.md", ".claude/CLAUDE.md", ".claude/rules/deep/d.md", ".claude/rules/r.md", "CLAUDE.local.md", "api/CLAUDE.md", "api/CLAUDE.local.md",
    ]
    assert box.names()[4:6] == ["CLAUDE.md", "docs/a.md"]  # started in the repo's folder: the import too, right after its file


def test_imports_go_four_deep_and_each_file_loads_once(box):
    box.shop(**{"CLAUDE.md": "@d/1.md and again @d/1.md\n", **{f"d/{n}.md": f"@{n + 1}.md\n@1.md\n" for n in range(1, 7)}})
    got = box.read()["files"]
    assert [(f["path"].split("/")[-1], f["depth"]) for f in got[1:]] == [("CLAUDE.md", 0), ("1.md", 1), ("2.md", 2), ("3.md", 3), ("4.md", 4)]
    assert got[2]["by"] == "~/projects/shop/CLAUDE.md"


@pytest.mark.parametrize("text", ["see @d/x.md.", "**@d/x.md**", "- @d/x.md, and", "@./d/x.md", "@d/x.md;", "@~/projects/shop/d/x.md"])
def test_spellings_that_import(box, text):
    box.shop(**{"CLAUDE.md": text + "\n", "d/x.md": "x"})
    assert box.names()[-1] == "d/x.md"


def test_an_import_may_have_no_ending_or_a_space(box):
    box.shop(**{"CLAUDE.md": "@d/plain\n@d/two\\ words.md\n", "d/plain": "x", "d/two words.md": "x"})
    assert box.names()[-2:] == ["d/plain", "d/two words.md"]


@pytest.mark.parametrize("text", ["(@d/x.md)", "[x](@d/x.md)", '"@d/x.md"', "text:@d/x.md", "`@d/x.md`", "```\n@d/x.md\n```", "intro\n\n    @d/x.md", "<!-- @d/x.md -->"])
def test_spellings_that_dont_import(box, text):
    box.shop(**{"CLAUDE.md": text + "\n", "d/x.md": "x"})
    assert box.names()[-1] == "CLAUDE.md"


def test_the_inventory_doesnt_call_a_mention_in_brackets_a_missing_import(box):
    box.shop(**{"CLAUDE.md": "(@d/gone.md) and @d/really-gone.md\n"})
    file = next(i for i in inventory.build([box.home])["items"] if i["kind"] == "instructions" and i["scope"] == "project")
    assert [b["text"] for b in file["badges"]] == ["@import not found: d/really-gone.md"]


def test_a_rule_with_paths_loads_later(box):
    box.shop(**{"CLAUDE.md": "x", ".claude/rules/a.md": "---\npaths:\n  - \"src/**\"\n---\nx", ".claude/rules/b.md": "---\npaths: \"*.ts\"\n---\nx", ".claude/rules/c.md": "---\npaths:\n---\nx"})
    got = box.read()
    assert [f["path"].split("/")[-1] for f in got["files"]] == ["CLAUDE.md", "CLAUDE.md", "c.md"]
    assert [f["path"].split("/")[-1] for f in got["later"]] == ["a.md", "b.md"]


def test_size_leaves_out_what_claude_code_strips(box):
    box.shop(**{"CLAUDE.md": "<!-- " + "n" * 4000 + " -->\n" + "word" * 100})
    assert box.read()["files"][-1]["tokens"] == 100


def test_started_in_the_home_folder_the_user_file_counts_once(box):
    box.put("CLAUDE.md", "home folder")
    assert box.names("/home/user") == [".claude/CLAUDE.md", "CLAUDE.md"]


# --- AGENTS.md --------------------------------------------------------------------------------


def test_agents_alone_loads(box):
    box.shop(**{"AGENTS.md": "x\n@d/x.md\n", ".claude/AGENTS.md": "y", "d/x.md": "x"})
    got = box.read()
    assert box.names() == [".claude/CLAUDE.md", "AGENTS.md", "d/x.md", ".claude/AGENTS.md"] and got["ignored"] == []


@pytest.mark.parametrize("beside", ["CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"])
def test_agents_beside_a_claude_file_is_ignored(box, beside):
    box.shop(**{"AGENTS.md": "x", beside: "Read [AGENTS.md](./AGENTS.md) first."})
    got = box.read()
    assert [(i["path"], i["because"]) for i in got["ignored"]] == [("~/projects/shop/AGENTS.md", f"~/projects/shop/{beside}")]
    assert "AGENTS.md" not in box.names()


def test_a_claude_file_above_the_project_switches_agents_off_too(box):
    box.put("projects/CLAUDE.md", "x")
    box.shop(**{"AGENTS.md": "x"})
    assert box.read()["ignored"][0]["because"] == "~/projects/CLAUDE.md"


def test_agents_imported_or_linked_loads_once(box):
    box.shop(**{"AGENTS.md": "x", "CLAUDE.md": "@AGENTS.md\n"})
    assert box.names()[1:] == ["CLAUDE.md", "AGENTS.md"] and box.read()["ignored"] == []
    (box.root / "projects/shop/CLAUDE.md").unlink()
    (box.root / "projects/shop/CLAUDE.md").symlink_to("AGENTS.md")
    assert box.names()[1:] == ["CLAUDE.md"] and box.read()["ignored"] == []


@pytest.mark.parametrize("mode, loaded, ignored", [("claude-md-and-agents-md", ["CLAUDE.md", "AGENTS.md"], 0), ("claude-md", ["CLAUDE.md"], 1), ("claude-md-or-agents-md", ["CLAUDE.md"], 1), ("something new", ["CLAUDE.md"], 1)])
def test_the_project_instructions_setting(box, mode, loaded, ignored):
    box.put(".claude/settings.json", json.dumps({"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": mode}}}}))
    box.shop(**{"AGENTS.md": "x", "CLAUDE.md": "y"})
    assert box.names()[1:] == loaded and len(box.read()["ignored"]) == ignored


# --- started in a subfolder: imports outside it are dropped -------------------------------------


def test_started_in_a_subfolder_the_roots_imports_are_dropped(box):
    box.shop(**{"CLAUDE.md": "@docs/a.md\n@api/own.md\n", "docs/a.md": "@b.md\n" + "word" * 10, "docs/b.md": "word" * 5, "api/own.md": "x", "api/CLAUDE.md": "x"})
    got = box.read(P + "/api")
    assert [(d["path"], d["by"]) for d in got["dropped"]] == [("~/projects/shop/docs/a.md", "~/projects/shop/CLAUDE.md")]
    assert "docs/a.md" not in box.names(P + "/api") and "api/own.md" in box.names(P + "/api")


def test_the_users_own_file_may_import_from_anywhere(box):
    box.put(".claude/CLAUDE.md", "@~/notes/n.md\n")
    box.put("notes/n.md")
    box.shop(**{"CLAUDE.md": "@~/notes/other.md\n"})
    box.put("notes/other.md")
    got = box.read()
    assert "notes/n.md" in box.names() and [d["path"] for d in got["dropped"]] == ["~/notes/other.md"]


def test_the_root_says_what_a_subfolder_start_would_lose(box):
    box.shop(**{"CLAUDE.md": "@docs/a.md\n", "docs/a.md": "@b.md\n", "docs/b.md": "word" * 50})
    sub = box.read()["subfolder"]
    assert sub["files"] == 2 and sub["tokens"] >= 50
    box.shop(**{"CLAUDE.md": "no imports"})
    assert box.read()["subfolder"] == {"files": 0, "tokens": 0}


# --- in the inventory -------------------------------------------------------------------------


def test_one_row_per_project_with_files_of_its_own(box):
    box.projects(P, "/home/user/projects/empty", "/home/user/projects/gone")
    (box.root / "projects/empty").mkdir(parents=True)
    box.shop(**{"CLAUDE.md": "word" * 10})
    rows = [i for i in inventory.build([box.home])["items"] if i["kind"] == "start"]
    assert [(i["project"], i["name"], i["scope"]) for i in rows] == [(None, "Projects with no own instructions (only your global file)", "user"), (P, "shop", "project")]
    assert rows[1]["detail"]["tokens"] == 10 + rows[0]["detail"]["tokens"]


def test_without_a_global_file_the_row_doesnt_claim_one(box):
    (box.root / ".claude/CLAUDE.md").unlink()
    assert box.start(None)["name"] == "Projects with no own instructions"


def test_warnings_are_badges_on_the_projects_row(box):
    box.projects(P, P + "/api")
    box.shop(**{"AGENTS.md": "x", "CLAUDE.md": "@docs/a.md\n", "docs/a.md": "x", "api/x": ""})
    assert [b["text"] for b in box.start()["badges"]] == ["AGENTS.md isn't loaded: CLAUDE.md is there and doesn't import it"]
    assert [b["text"] for b in box.start(P + "/api")["badges"]] == [
        "1 import can be dropped: it's outside this folder",
        "AGENTS.md isn't loaded: CLAUDE.md is there and doesn't import it",
    ]


def test_rules_are_listed_and_editable_like_other_instruction_files(box):
    box.put(".claude/rules/style.md")
    box.shop(**{".claude/rules/deep/api.md": "x"})
    got = {i["name"]: i for i in inventory.build([box.home])["items"] if i["kind"] == "instructions"}
    assert got["style.md"]["scope"] == "user" and got["api.md"]["scope"] == "project"
    assert got["style.md"]["can_edit"] and got["api.md"]["can_edit"]


def test_credentials_and_odd_imports_are_never_opened(box):
    box.put(".claude/.credentials.json", '{"secret": "x"}')
    box.shop(**{"CLAUDE.md": "@~/.claude/.credentials.json\n@d\n@\n", "d/x.md": "x"})
    got = box.read()
    assert box.names() == [".claude/CLAUDE.md", "CLAUDE.md"] and ".credentials.json" not in json.dumps(got, default=str)


def test_a_windows_project(tmp_path):
    root = tmp_path / "win"
    (root / "shop/api").mkdir(parents=True)
    (root / ".claude").mkdir()
    (root / "shop/CLAUDE.md").write_text("@docs/a.md\n")
    (root / "shop/docs").mkdir()
    (root / "shop/docs/a.md").write_text("x")
    h = Home("windows", "Windows", root, "C:\\Users\\user", True, root / ".claude", posix_prefix=str(tmp_path / "fs"), drive_prefix=str(tmp_path / "fs/mnt"))
    assert [f["path"] for f in instructions.loads(h, "c:/Users/user/shop")["files"]] == ["~/shop/CLAUDE.md", "~/shop/docs/a.md"]
    assert len(instructions.loads(h, "C:\\Users\\user\\shop\\api")["dropped"]) == 1


# --- files further down: only on request --------------------------------------------------------


def test_files_in_subfolders_load_when_claude_opens_a_file_there(box):
    box.shop(**{"CLAUDE.md": "x", "web/CLAUDE.md": "x", "web/AGENTS.md": "x", "app/AGENTS.md": "x", "node_modules/p/CLAUDE.md": "x", ".git/CLAUDE.md": "x"})
    got = instructions.below(box.home, P)
    assert [(f["path"].removeprefix("~/projects/shop/"), f["loads"]) for f in got["files"]] == [("app/AGENTS.md", False), ("web/AGENTS.md", False), ("web/CLAUDE.md", True)]
    assert got["whole"] is True


def test_below_without_a_claude_file_agents_load(box):
    box.shop(**{"AGENTS.md": "x", "web/AGENTS.md": "x"})
    assert [f["loads"] for f in instructions.below(box.home, P)["files"]] == [True]


def test_below_gives_up_on_a_huge_project(box, monkeypatch):
    monkeypatch.setattr(instructions, "MOST_FOLDERS", 3)
    box.shop(**{f"d{n}/x": "" for n in range(9)})
    assert instructions.below(box.home, P)["whole"] is False


def test_below_is_asked_by_item_id_only(box, tmp_path):
    box.shop(**{"CLAUDE.md": "x", "web/CLAUDE.md": "x"})
    c = TestClient(create_app("tok", 46189, homes=[box.home], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:46189")
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"}
    ask = lambda item: c.post("/api/inventory/below", headers=head, json={"item": item})
    assert ask(box.start()["id"]).json()["files"][0]["path"] == "~/projects/shop/web/CLAUDE.md"
    assert ask(P).status_code == 404
    other = next(i for i in inventory.build([box.home])["items"] if i["kind"] == "instructions")
    assert ask(other["id"]).status_code == 404


def test_below_an_agents_file_its_neighbour_imports_does_load(box):
    box.shop(**{"CLAUDE.md": "x", "web/CLAUDE.md": "@AGENTS.md\n", "web/AGENTS.md": "x"})
    assert [f["loads"] for f in instructions.below(box.home, P)["files"]] == [True, True]


# --- the fix: add @AGENTS.md through the existing save --------------------------------------------


@pytest.mark.parametrize("beside, line", [("CLAUDE.md", "@AGENTS.md"), ("CLAUDE.local.md", "@AGENTS.md"), (".claude/CLAUDE.md", "@../AGENTS.md")])
def test_the_fix_names_the_file_and_the_line_that_loads_it(box, beside, line):
    box.shop(**{"AGENTS.md": "x", beside: "no newline at the end"})
    fix = box.start()["detail"]["ignored"][0]["fix"]
    file = next(i for i in inventory.build([box.home])["items"] if i["id"] == fix["item"])
    assert (file["kind"], file["name"], fix["line"]) == ("instructions", beside.split("/")[-1], line) and file["can_edit"]
    box.shop(**{beside: f"no newline at the end\n\n{line}\n"})
    assert "AGENTS.md" in box.names() and box.start()["badges"] == []


def test_no_fix_that_would_change_other_projects(box):
    box.put("projects/CLAUDE.md", "x")
    box.shop(**{"AGENTS.md": "x"})
    assert box.start()["detail"]["ignored"][0]["fix"] is None


def test_no_fix_when_the_settings_leave_agents_out(box):
    box.put(".claude/settings.json", json.dumps({"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": "claude-md"}}}}))
    box.shop(**{"AGENTS.md": "x"})
    assert box.start()["detail"]["ignored"][0]["fix"] is None


def test_files_that_arent_there_arent_asked_about(box, monkeypatch):
    # From Windows each look at a WSL file takes 4-16 ms; one listing answers for the whole folder.
    box.shop(**{"CLAUDE.md": "x", "api/x": ""})
    asked, real = [], fs.is_file
    monkeypatch.setattr(fs, "is_file", lambda p: asked.append(p) or real(p))
    with fs.one_read():
        box.read(P + "/api")
    assert [p for p in asked if box.root / "projects" in p.parents and not p.exists()] == []


# --- reading a listed file on the page ------------------------------------------------------------


@pytest.fixture
def show(box, tmp_path):
    c = TestClient(create_app("tok", 46189, homes=[box.home], db_path=tmp_path / "i.db"), base_url="http://127.0.0.1:46189")
    head = {"X-Wellkept-Token": "tok", "Origin": "http://127.0.0.1:46189"}
    return lambda path, item=None: c.post("/api/inventory/start/text", headers=head, json={"item": item or box.start()["id"], "path": path})


def test_every_listed_file_can_be_read(box, show):
    box.projects(P, P + "/api")
    box.shop(**{"CLAUDE.md": "root\n@docs/a.md\n", "docs/a.md": "imported", "AGENTS.md": "skipped", ".claude/rules/t.md": "---\npaths: \"*.ts\"\n---\nlater", "web/CLAUDE.md": "below", "api/x": ""})
    shop = "~/projects/shop/"
    for path, text in [("~/.claude/CLAUDE.md", "user rules"), (shop + "CLAUDE.md", "root"), (shop + "docs/a.md", "imported"), (shop + "AGENTS.md", "skipped"), (shop + ".claude/rules/t.md", "later"), (shop + "web/CLAUDE.md", "below")]:
        assert text in show(path).json()["shown"], path
    assert show(shop + "docs/a.md", box.start(P + "/api")["id"]).json()["shown"] == "imported"  # the dropped one
    assert show("~/.claude/CLAUDE.md", box.start(None)["id"]).status_code == 200


def test_only_listed_files_can_be_read(box, show):
    box.shop(**{"CLAUDE.md": "x", "notes.md": "private"})
    for path in ("~/projects/shop/notes.md", str(box.root / "projects/shop/notes.md"), "~/projects/shop/../shop/CLAUDE.md", "/etc/passwd", ""):
        assert show(path).status_code == 404, path
    assert show("~/projects/shop/CLAUDE.md", "no such item").status_code == 404


def test_an_import_that_isnt_markdown_isnt_shown(box, show):
    box.shop(**{"CLAUDE.md": "@.env\n@conf.json\n@link.md\n", ".env": "KEY=abc", "conf.json": '{"token": "abc"}'})
    (box.root / "projects/shop/link.md").symlink_to(".env")
    for name in (".env", "conf.json", "link.md"):
        r = show(f"~/projects/shop/{name}")
        assert r.status_code == 404 and "abc" not in r.text, name


def test_passwords_in_urls_are_hidden(box, show):
    box.shop(**{"CLAUDE.md": "db: postgres://me:hunter2@localhost/x\n"})
    r = show("~/projects/shop/CLAUDE.md")
    assert r.status_code == 200 and "hunter2" not in r.text


def test_a_claude_file_that_is_a_link_to_agents_shows_its_text(box, show):
    box.shop(**{"AGENTS.md": "the rules"})
    (box.root / "projects/shop/CLAUDE.md").symlink_to("AGENTS.md")
    assert show("~/projects/shop/CLAUDE.md").json()["shown"] == "the rules"


def test_no_real_path_leaves_the_server(box):
    box.projects(P, P + "/api")
    box.shop(**{"CLAUDE.md": "@docs/a.md\n", "docs/a.md": "x", "AGENTS.md": "x", "api/x": "", "web/CLAUDE.md": "x"})
    start = box.start()
    assert str(box.root) not in json.dumps([start["detail"], box.start(P + "/api")["detail"], inventory.below([box.home], start["id"])])


# --- /code-review, 2026-12-25 (what Claude Code does: sandbox cases k1-k7, m1-m4, e1) ---------------


def link(box, at: str, to: str) -> None:
    f = box.root / at
    f.parent.mkdir(parents=True, exist_ok=True)
    f.symlink_to(Path(to), target_is_directory=(f.parent / to).is_dir())  # Windows follows only its own kind of path


def test_no_fix_for_a_file_above_the_start_folder(box):
    box.projects(P, P + "/api")
    box.shop(**{"CLAUDE.md": "x", "AGENTS.md": "x", "api/x": ""})
    row = box.start(P + "/api")["detail"]["ignored"][0]
    assert row["fix"] is None and row["why"] == "above"
    assert box.start()["detail"]["ignored"][0]["fix"]


def test_no_fix_when_the_claude_file_is_a_link(box):
    box.put("dot/c.md", "x")
    box.shop(**{"AGENTS.md": "x"})
    link(box, "projects/shop/CLAUDE.md", "../../dot/c.md")
    row = box.start()["detail"]["ignored"][0]
    assert row["fix"] is None and row["why"] == "link"


def test_a_link_to_the_login_file_doesnt_break_the_page(box):
    box.put(".claude/.credentials.json", '{"token": "abc"}')
    box.shop(**{"CLAUDE.md": "x"})
    link(box, "projects/shop/.claude/rules/x.md", "../../../../.claude/.credentials.json")
    link(box, ".claude/rules/y.md", "../.credentials.json")
    got = json.dumps(inventory.build([box.home])["items"], default=str)
    assert box.start() and "abc" not in got and "x.md" not in got


def test_paths_may_be_a_list_without_indentation(box):
    box.shop(**{".claude/rules/a.md": '---\npaths:\n- "src/**"\n---\nx', "CLAUDE.md": "x"})
    assert [f["path"].split("/")[-1] for f in box.read()["later"]] == ["a.md"]


def test_rules_in_linked_folders_and_folders_with_a_dot(box):
    box.put("ush/u.md")
    link(box, ".claude/rules/lnk", "../../ush")
    box.shop(**{"shared/s.md": "x", ".claude/rules/next.js/n.md": "x", "app/r/a.md": "x"})
    link(box, "projects/shop/.claude/rules/in", "../../shared")
    link(box, "projects/shop/.claude/rules/loop", ".")
    names = [n.split("/")[-1] for n in box.names()]
    assert sorted(names) == ["CLAUDE.md", "n.md", "s.md", "u.md"]


def test_a_linked_rules_folder(box):
    box.shop(**{"shared/s.md": "x", ".claude/x": ""})
    link(box, "projects/shop/.claude/rules", "../shared")
    assert box.names()[-1] == ".claude/rules/s.md"


def test_a_linked_rule_outside_the_start_folder_is_like_an_outside_import(box):
    box.put("out/o.md")
    box.shop(**{"CLAUDE.md": "x", "shared/s.md": "x", "app/r/a.md": "x", ".claude/rules/own.md": "x"})
    link(box, "projects/shop/.claude/rules/out", "../../../../out")
    link(box, "projects/shop/.claude/rules/in", "../../shared")
    link(box, "projects/shop/.claude/rules/app", "../../app/r")
    last = lambda rows: sorted(f["path"].split("/")[-1] for f in rows)
    assert last(box.read()["dropped"]) == ["o.md"]
    got = box.read(P + "/app")
    assert last(got["dropped"]) == ["o.md", "s.md"] and "own.md" in last(got["files"]) and "a.md" in last(got["files"])


def test_imports_of_a_linked_file_start_at_the_real_file(box):
    box.put("projects/shop/dot/c.md", "@imp.md\n")
    box.shop(**{"dot/imp.md": "real", "imp.md": "wrong"})
    link(box, "projects/shop/CLAUDE.md", "dot/c.md")
    assert box.names()[1:] == ["CLAUDE.md", "dot/imp.md"]


def test_below_a_dot_claude_file_counts_like_the_plain_one(box):
    box.shop(**{"AGENTS.md": "x", "web/CLAUDE.md": "x", "web/ui/AGENTS.md": "x", "api/.claude/CLAUDE.md": "x", "api/AGENTS.md": "x", "api/.claude/rules/r.md": "x", "api/.claude/rules/p.md": "---\npaths: \"*.ts\"\n---\nx", "lib/.claude/AGENTS.md": "x"})
    got = {f["path"].removeprefix("~/projects/shop/"): (f["loads"], f["rule"]) for f in instructions.below(box.home, P)["files"]}
    assert got == {
        "web/CLAUDE.md": (True, False), "web/ui/AGENTS.md": (True, False),  # a CLAUDE.md above it doesn't switch it off
        "api/.claude/CLAUDE.md": (True, False), "api/AGENTS.md": (False, False), "lib/.claude/AGENTS.md": (True, False),
        "api/.claude/rules/r.md": (True, False), "api/.claude/rules/p.md": (True, True),
    }


def mode(box, value: str) -> None:
    box.put(".claude/settings.json", json.dumps({"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": value}}}}))


def test_below_with_the_setting_that_loads_both(box):
    mode(box, "claude-md-and-agents-md")
    box.shop(**{"CLAUDE.md": "x", "web/CLAUDE.md": "x", "web/AGENTS.md": "x"})
    assert [f["loads"] for f in instructions.below(box.home, P)["files"]] == [True, True]


def test_managed_only_names_the_setting_and_offers_no_fix(box):
    mode(box, "managed-only")
    box.shop(**{"CLAUDE.md": "@AGENTS.md\n", "AGENTS.md": "x", "web/CLAUDE.md": "x"})
    row = box.start()["detail"]["ignored"][0]
    assert row["because"] is None and row["fix"] is None and box.names() == []
    assert box.start()["badges"][0]["text"] == "AGENTS.md isn't loaded: your settings leave it out"
    assert instructions.below(box.home, P)["files"] == []


def test_a_package_version_isnt_a_missing_import(box):
    box.shop(**{"CLAUDE.md": "use @scope/pkg@1.2.3 and @types/node@20 and @docs/gone.md\n"})
    file = next(i for i in inventory.build([box.home])["items"] if i["kind"] == "instructions" and i["scope"] == "project")
    assert [b["text"] for b in file["badges"]] == ["@import not found: docs/gone.md"]


def test_only_the_endings_claude_code_imports(box):
    names = ["logo.png", "a.pdf", "a.mdx", "a.weird", "a.MD", "a.json", "a.tsx", "Dockerfile", ".env"]
    box.shop(**{"CLAUDE.md": "\n".join(f"@d/{n}" for n in names), **{f"d/{n}": "x" for n in names}})
    assert box.names()[2:] == ["d/a.MD", "d/a.json", "d/a.tsx", "d/Dockerfile", "d/.env"]


def test_an_import_of_a_heading_loads_the_file(box):
    box.shop(**{"CLAUDE.md": "@d/a.md#setup\n", "d/a.md": "x"})
    assert box.names()[-1] == "d/a.md"


def test_below_finds_files_far_down(box):
    box.shop(**{"CLAUDE.md": "x", "a/b/c/d/e/f/CLAUDE.md": "x"})
    got = instructions.below(box.home, P)
    assert len(got["files"]) == 1 and got["whole"]


def test_below_a_claude_file_that_is_a_link_to_agents(box):
    box.shop(**{"CLAUDE.md": "x", "web/AGENTS.md": "x"})
    link(box, "projects/shop/web/CLAUDE.md", "AGENTS.md")
    assert [f["loads"] for f in instructions.below(box.home, P)["files"]] == [True, True]


def test_a_file_that_loads_anyway_isnt_called_dropped(box):
    box.put("projects/CLAUDE.md", "@shop/CLAUDE.md\n")
    box.shop(**{"CLAUDE.md": "x", "api/x": ""})
    got = box.read(P + "/api")
    assert got["dropped"] == [] and box.names(P + "/api")[-1] == "CLAUDE.md"


@posix
def test_on_a_windows_drive_a_name_is_the_same_in_any_case(box, monkeypatch):
    # Linux has both files here; on Windows they are one, found under either name.
    box.shop(**{"CLAUDE.md": "@agents.md\n", "agents.md": "x", "AGENTS.md": "x"})
    assert box.read()["ignored"]
    monkeypatch.setattr(instructions, "any_case", lambda p: True)
    assert box.read()["ignored"] == []


@pytest.mark.parametrize("path, same", [("/mnt/c/x", True), ("/home/user/x", False), ("/mnt/data/x", False), ("C:\\x", True), ("\\\\wsl.localhost\\Ubuntu\\x", False)])
def test_which_paths_ignore_case(path, same):
    assert instructions.any_case(path) is same


@posix
def test_the_administrators_file_on_each_system(box, monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    mac = Home("local", "Mac", box.root, "/home/user", False, box.root / ".claude", posix_prefix=str(box.fs))
    box.put("/Library/Application Support/ClaudeCode/CLAUDE.md", "mac")
    box.put("/etc/claude-code/CLAUDE.md", "linux")
    assert instructions.loads(mac, None)["files"][0]["path"].endswith("ClaudeCode/CLAUDE.md")
    assert box.read()["files"][0]["path"].endswith("claude-code/CLAUDE.md")


def test_a_windows_project_inside_wsl_never_asks_for_a_distro_that_isnt_one(box):
    """Its top "folder" was \\\\wsl.localhost itself, so a file in it was taken for a stopped distro, and
    the page showed neither the project nor the truth about Ubuntu."""
    asked = []
    h = types.SimpleNamespace(local=lambda p: asked.append(p) or Path(p))
    instructions.folders(h, "//wsl.localhost/Ubuntu/home/jane/app")
    assert asked == ["//wsl.localhost/Ubuntu/home", "//wsl.localhost/Ubuntu/home/jane", "//wsl.localhost/Ubuntu/home/jane/app"]
