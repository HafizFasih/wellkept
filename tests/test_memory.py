"""Memory view, index <-> files <-> [[links]] health, duplicates, orphans."""

import shutil
from pathlib import Path

import pytest
from conftest import posix
from fastapi.testclient import TestClient

from wellkept.features import memory_manager
from wellkept.homes import Home
from wellkept.server import create_app

FIX = Path(__file__).resolve().parent / "fixtures" / "cc-2.1.355" / "homes"


@pytest.fixture
def homes(tmp_path):
    shutil.copytree(FIX, tmp_path / "homes")
    fs = tmp_path / "fs"
    fs.mkdir()
    w, win = tmp_path / "homes" / "wsl", tmp_path / "homes" / "windows"
    return [
        Home(
            "wsl",
            "Test on WSL",
            w,
            "/home/user",
            False,
            w / ".claude",
            posix_prefix=str(fs),
        ),
        Home(
            "windows",
            "Windows",
            win,
            "C:\\Users\\user",
            True,
            win / ".claude",
            posix_prefix=str(fs),
            drive_prefix=str(fs / "mnt"),
        ),
    ]


def folder(mem, home, project):
    return next(
        f for f in mem["folders"] if f["home"] == home and f["project"] == project
    )


def notes_in(mem, f):
    return {n["file"]: n for n in mem["notes"] if n["folder"] == f["id"]}


def issues(mem, f, note=None):
    return sorted(
        (i["level"], i["code"])
        for i in mem["issues"]
        if i["folder"] == f["id"] and (note is None or i.get("note") == note["id"])
    )


# --- view --------------------------------------------------------------------------


def test_folders_from_both_homes_named_by_project(homes):
    mem = memory_manager.build(homes)
    names = {(f["home"], f["project"]) for f in mem["folders"]}
    assert ("wsl", "/home/user/projects/wellkept") in names
    assert ("wsl", "/mnt/d/projects/shop") in names and (
        "windows",
        "D:/projects/shop",
    ) in names
    assert (
        "wsl",
        "-home-user-projects-big",
    ) in names  # unknown to .claude.json: folder name


def test_notes_have_front_matter_type_and_body(homes):
    mem = memory_manager.build(homes)
    a = notes_in(mem, folder(mem, "wsl", "/home/user/projects/wellkept"))
    assert (
        a["note-b.md"]["name"] == "note-b" and a["note-b.md"]["type"] == "feedback"
    )  # metadata.type
    assert (
        a["note-a.md"]["body"].startswith("Note A body.")
        and "---" not in a["note-a.md"]["body"]
    )
    win = notes_in(mem, folder(mem, "windows", "D:/projects/shop"))
    assert win["profile.md"]["type"] == "user"  # older top-level type


def test_index_entries_parsed_with_bom_and_headings(homes):
    mem = memory_manager.build(homes)
    win = folder(mem, "windows", "D:/projects/shop")
    assert [e["file"] for e in win["index"]["entries"]] == ["profile.md"]  # BOM ignored
    shop = folder(mem, "wsl", "/mnt/d/projects/shop")
    assert [e["file"] for e in shop["index"]["entries"]] == [
        "profile.md",
        "gone.md",
        "profile.md",
        "twin.md",
    ]
    assert shop["index"]["entries"][0]["hook"] == "who the user is"


def test_links_resolve_to_notes(homes):
    mem = memory_manager.build(homes)
    a = notes_in(mem, folder(mem, "wsl", "/home/user/projects/wellkept"))
    link = a["note-a.md"]["links"][0]
    assert link["target"] == "note-b" and link["note"] == a["note-b.md"]["id"]


# --- health ------------------------------------------------------------------------


def test_healthy_folder_has_no_issues(homes):
    mem = memory_manager.build(homes)
    assert issues(mem, folder(mem, "wsl", "/home/user/projects/wellkept")) == []


def test_every_problem_in_the_shop_folder(homes):
    mem = memory_manager.build(homes)
    f = folder(mem, "wsl", "/mnt/d/projects/shop")
    n = notes_in(mem, f)
    assert ("error", "index-missing-file") in issues(mem, f)  # gone.md
    assert ("warn", "index-duplicate") in issues(mem, f)  # profile.md listed twice
    assert issues(mem, f, n["orphan.md"]) == [("warn", "orphan")]
    assert ("warn", "no-front-matter") in issues(mem, f, n["noname.md"])
    assert ("warn", "duplicate-name") in issues(mem, f, n["twin.md"])
    assert ("info", "unwritten-link") in issues(
        mem, f, n["profile.md"]
    )  # fine by Claude Code's own rules
    assert not [
        i
        for i in mem["issues"]
        if i["code"] == "unwritten-link" and i["level"] != "info"
    ]


def test_index_over_200_lines_is_flagged(homes):
    mem = memory_manager.build(homes)
    f = folder(mem, "wsl", "-home-user-projects-big")
    assert f["index"]["lines"] == 205 and ("warn", "index-too-long") in issues(mem, f)


def test_same_project_in_both_homes_and_same_text(homes):
    mem = memory_manager.build(homes)
    wsl, win = (
        folder(mem, "wsl", "/mnt/d/projects/shop"),
        folder(mem, "windows", "D:/projects/shop"),
    )
    assert wsl["twin_folders"] == [win["id"]] and win["twin_folders"] == [wsl["id"]]
    p_wsl, p_win = notes_in(mem, wsl)["profile.md"], notes_in(mem, win)["profile.md"]
    assert p_win["id"] in p_wsl["same_text_as"]  # whitespace differences ignored
    assert ("info", "same-text") in issues(mem, wsl, p_wsl)


def test_empty_memory_folder_is_listed_as_info(homes):
    (homes[0].config_dir / "projects" / "-home-user-projects-empty" / "memory").mkdir(
        parents=True
    )
    mem = memory_manager.build(homes)
    f = folder(mem, "wsl", "-home-user-projects-empty")
    assert issues(mem, f) == [("info", "empty")]


def test_summary_counts(homes):
    s = memory_manager.build(homes)["summary"]
    assert s["notes"] == 7 and s["folders"] == 4
    assert s["issues"]["error"] >= 1 and s["issues"]["warn"] >= 4


# --- API -----------------------------------------------------------------------------


def test_memory_api_needs_token(homes):
    c = TestClient(
        create_app("tok", 48123, homes=homes), base_url="http://127.0.0.1:48123"
    )
    assert c.get("/api/memory").status_code == 401
    r = c.get("/api/memory", headers={"X-Wellkept-Token": "tok"})
    assert r.status_code == 200 and r.json()["summary"]["notes"] == 7


def test_empty_twins_are_not_reported(homes):
    # Real-setup regression: both homes had an empty memory folder for the same project.
    for h, name in ((homes[0], "-mnt-d-projects-blank"), (homes[1], "D--projects-blank")):
        (h.config_dir / "projects" / name / "memory").mkdir(parents=True)
    mem = memory_manager.build(homes)
    blank = [f for f in mem["folders"] if f["key"] == "d--projects-blank"]
    assert len(blank) == 2 and not [i for i in mem["issues"] if i["code"] == "twin-home" and i["folder"] in {f["id"] for f in blank}]


# --- regressions from /code-review -----------------------------------------------------


def test_symlinked_note_to_credentials_is_never_read(homes):
    cfg = homes[0].config_dir
    (cfg / ".credentials.json").write_text('{"claudeAiOauth": {"accessToken": "SECRET-TOKEN"}}')  # leak-check: allow
    mem = cfg / "projects" / "-home-user-projects-wellkept" / "memory"
    (mem / "creds.md").symlink_to(cfg / ".credentials.json")
    out = memory_manager.build(homes)
    assert "SECRET-TOKEN" not in str(out)
    assert not [n for n in out["notes"] if n["file"] == "creds.md"]


def test_symlinked_note_to_any_outside_file_is_skipped(homes, tmp_path):
    (tmp_path / "private.txt").write_text("outside text")
    mem = homes[0].config_dir / "projects" / "-home-user-projects-wellkept" / "memory"
    (mem / "outside.md").symlink_to(tmp_path / "private.txt")
    assert "outside text" not in str(memory_manager.build(homes))


def test_index_entry_pointing_outside_folder_is_not_found(homes, tmp_path):
    (tmp_path / "secret.md").write_text("x")
    mem = homes[0].config_dir / "projects" / "-home-user-projects-wellkept" / "memory"
    with (mem / "MEMORY.md").open("a", encoding="utf-8") as f:
        f.write(f"- [Abs]({str(tmp_path / 'secret.md').replace(' ', '%20')}) — outside\n- [Up](../../../../secret.md) — outside\n")
    out = memory_manager.build(homes)
    f = folder(out, "wsl", "/home/user/projects/wellkept")
    assert [e["found"] for e in f["index"]["entries"][2:]] == [False, False]
    assert issues(out, f).count(("error", "index-missing-file")) == 2


# --- What Claude knows about you everywhere: each home's global CLAUDE.md -------------------------


def test_global_instructions_per_home(homes):
    g = {x["home"]: x for x in memory_manager.build(homes)["global"]}
    assert g["wsl"]["exists"] and "# Global instructions" in g["wsl"]["text"]
    assert g["wsl"]["file"] == "~/.claude/CLAUDE.md" and g["wsl"]["lines"] == 3
    assert g["windows"] == {**g["windows"], "exists": False, "text": None, "imports": []}


@posix
def test_global_imports_show_only_md_files_inside_the_home(homes, tmp_path):
    w = homes[0]
    (w.config_dir / "notes").mkdir()
    (w.config_dir / "notes" / "me.md").write_text("I am a founder.\n")
    (w.root / ".ssh").mkdir()
    (w.root / ".ssh" / "key.pem").write_text("SECRET KEY")
    (w.root / ".ssh" / "key.txt").write_text("SECRET KEY")
    (w.config_dir / ".credentials.json").write_text('{"token": "SECRET"}')
    (tmp_path / "outside.md").write_text("SECRET outside")
    refs = ["notes/me.md", "~/.ssh/key.pem", "~/.ssh/key.txt", ".credentials.json", str(tmp_path / "outside.md"), "missing.md"]
    lines = ["# Me", *("@" + r for r in refs), "Ignored in code: `@notes/me.md`"]
    (w.config_dir / "CLAUDE.md").write_text("\n".join(lines) + "\n")
    g = next(x for x in memory_manager.build(homes)["global"] if x["home"] == "wsl")
    imp = {i["ref"]: i for i in g["imports"]}
    assert imp["notes/me.md"] == {"ref": "notes/me.md", "found": True, "text": "I am a founder.\n"}
    assert imp["~/.ssh/key.txt"]["found"] and imp["~/.ssh/key.txt"]["text"] is None
    assert "~/.ssh/key.pem" not in imp  # Claude Code doesn't import files with this ending
    assert imp[".credentials.json"]["text"] is None
    assert imp[str(tmp_path / "outside.md")]["text"] is None
    assert imp["missing.md"] == {"ref": "missing.md", "found": False, "text": None}
    assert len(g["imports"]) == 5  # the one in inline code is ignored, like Claude Code does
    assert "SECRET" not in str(memory_manager.build(homes))


@pytest.mark.parametrize(
    "raw, want",
    [
        (r'"give an example (e.g. \"Ali…\") first"', 'give an example (e.g. "Ali…") first'),
        (r"'it''s plain'", "it's plain"),
        ("no quotes at all", "no quotes at all"),
        (r'"a \\ backslash and a \t tab"', "a \\ backslash and a \t tab"),
        ('"unclosed', '"unclosed'),
        ("'unclosed", "'unclosed"),
    ],
)
def test_quoted_front_matter_values_are_unescaped(raw, want):
    fields, _ = memory_manager.front_matter(f"---\ndescription: {raw}\n---\nbody\n")
    assert fields["description"] == want


# --- Real paths are slow through \\wsl.localhost, and one bad import mustn't take the page down ---


def test_each_real_path_is_worked_out_once(homes, monkeypatch):
    seen = []
    real = Path.resolve

    def resolve(self, *a, **kw):
        seen.append(str(self))
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "resolve", resolve)
    mem = memory_manager.build(homes)
    paths = [p for p in seen if f"{Path('/')}memory" in p]
    assert mem["notes"] and paths
    assert sorted(paths) == sorted(set(paths))


def test_import_that_cant_be_checked_is_shown_without_text(homes, monkeypatch):
    path = homes[0].config_dir / "CLAUDE.md"
    path.write_text("@~/linked.md\n")
    for check in ("stat",):
        def look(self, _old=getattr(Path, check), **kw):
            if self.name == "linked.md":
                raise OSError(22, "The file cannot be accessed by the system", str(self))
            return _old(self, **kw)

        monkeypatch.setattr(Path, check, look)
    got = memory_manager.build(homes)["global"][0]["imports"]
    assert got == [{"ref": "~/linked.md", "found": True, "text": None}]
