"""The leak check and scrubber protect committed fixtures."""

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import leak_check  # noqa: E402
import sanitise_fixture  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"

DIRTY = {
    "email": "contact jane.doe@gmail.com",
    "anthropic key": "key sk-ant-api03-abcdefghijklmnop",  # leak-check: allow
    "home path": "/home/janedoe/projects/x",
    "encoded home": "-home-janedoe-projects-x",
    "windows path": r"C:\Users\Jane Doe\.claude",
    "escaped windows path": '"C:\\\\Users\\\\JaneDoe\\\\.claude"',
    "mnt path": "/mnt/c/Users/Jane Doe/.claude",
    "encoded windows": "C--Users-JaneDoe-Downloads",
    "identity": '{"accountUuid": "12345678-1234-1234-1234-123456789abc"}',  # leak-check: allow
    "hex secret": "a" * 20 + "0123456789abcdef" * 2,
}


@pytest.fixture
def no_personal_file(tmp_path, monkeypatch):
    monkeypatch.setattr(leak_check, "PATTERNS_FILE", tmp_path / "missing.txt")


@pytest.mark.parametrize("name", DIRTY)
def test_generic_patterns_catch_leaks_without_personal_file(
    tmp_path, no_personal_file, name, capsys
):
    (tmp_path / "f.txt").write_text(DIRTY[name])
    assert leak_check.scan([tmp_path]), name
    assert "generic patterns only" in capsys.readouterr().err  # fails closed, loudly


def test_personal_patterns_are_used(tmp_path, monkeypatch):
    pf = tmp_path / "patterns.txt"
    pf.write_text("# comment\nZanzibarName\n")
    monkeypatch.setattr(leak_check, "PATTERNS_FILE", pf)
    d = tmp_path / "fx"
    d.mkdir()
    (d / "a.txt").write_text("hello zanzibarname")
    assert leak_check.scan([d])[0][1] == ["personal pattern"]


def test_file_names_are_checked_too(tmp_path, no_personal_file):
    (tmp_path / "-home-janedoe-proj").mkdir()
    (tmp_path / "-home-janedoe-proj" / "ok.txt").write_text("clean")
    assert leak_check.scan([tmp_path])


def test_clean_placeholders_pass(tmp_path, no_personal_file):
    (tmp_path / "f.json").write_text(
        json.dumps(
            {
                "p": "/home/user/x",
                "w": r"C:\Users\user\.claude",
                "e": "user@example.com",
                "accountUuid": leak_check.PLACEHOLDER_UUID,
                "sha": "0" * 40,
            }
        )
    )
    assert leak_check.scan([tmp_path]) == []


def test_scrubber_cleans_a_dirty_tree(tmp_path, no_personal_file):
    src, dest = tmp_path / "raw", tmp_path / "out"
    (src / ".claude" / "skills" / "s").mkdir(parents=True)
    (src / ".claude.json").write_text(
        json.dumps(
            {
                "oauthAccount": {"emailAddress": "jane@gmail.com"},
                "mcpServers": {
                    "x": {
                        "command": "/home/janedoe/bin/x",
                        "env": {"API_KEY": "sk-ant-secret123456"},  # leak-check: allow
                    }
                },
            }
        )
    )
    (src / ".claude" / "broken.json").write_text('{"a": 1,,}')
    (src / ".claude" / "skills" / "s" / "SKILL.md").write_text(
        "---\nname: s\n---\n# Title\nMy private notes about jane@gmail.com\n@other.md\n"
    )
    (src / "s.jsonl").write_text(
        json.dumps(
            {
                "type": "user",
                "accountUuid": "12345678-1234-1234-1234-123456789abc",  # leak-check: allow
                "message": {"content": "secret prompt"},
            }
        )
        + "\n"
    )
    assert sanitise_fixture.sanitise(src, dest) == 0

    cj = json.loads((dest / ".claude.json").read_text())
    assert "oauthAccount" not in cj
    assert cj["mcpServers"]["x"] == {
        "command": "/home/user/bin/x",
        "env": {"API_KEY": "REDACTED"},
    }
    assert (
        dest / ".claude" / "broken.json"
    ).read_text() == '{"a": 1,,}'  # stays broken
    skill = (dest / ".claude" / "skills" / "s" / "SKILL.md").read_text()
    assert "name: s" in skill and "@other.md" in skill and "private" not in skill
    line = json.loads((dest / "s.jsonl").read_text())
    assert (
        line["accountUuid"] == leak_check.PLACEHOLDER_UUID
        and line["message"]["content"] == "x" * 13
    )


def test_scrubber_deletes_output_when_leak_remains(tmp_path, monkeypatch):
    pf = tmp_path / "patterns.txt"
    pf.write_text("plainword\n")
    monkeypatch.setattr(leak_check, "PATTERNS_FILE", pf)
    monkeypatch.setattr(sanitise_fixture, "scrub_text", lambda s, personal: s)  # a scrubber bug
    src, dest = tmp_path / "raw", tmp_path / "out"
    src.mkdir()
    (src / "a.txt").write_text("plainword here")
    assert sanitise_fixture.sanitise(src, dest) == 1
    assert not dest.exists()


def test_committed_fixtures_are_clean():
    """The real gate: nothing under tests/fixtures may leak (also run by the pre-commit hook)."""
    assert leak_check.scan([FIXTURES]) == []


def test_wsl_home_path_with_real_username_is_caught(tmp_path, monkeypatch):
    # The WSL username is a personal pattern: caught in a /home path, its encoded
    # project-folder form, and on its own, even where no generic pattern applies.
    pf = tmp_path / "patterns.txt"
    pf.write_text("zedwsl\n")  # leak-check: allow
    monkeypatch.setattr(leak_check, "PATTERNS_FILE", pf)
    for text in ['"native_root": "/home/zedwsl"', "-home-zedwsl-projects-x", "owner: ZedWSL"]:  # leak-check: allow
        d = tmp_path / str(abs(hash(text)))
        d.mkdir()
        (d / "f.py").write_text(text)
        assert "personal pattern" in leak_check.scan([d])[0][1], text


def test_real_patterns_file_lists_both_usernames():
    """The author's local file must hold both usernames, Windows and WSL (skipped on machines without it)."""
    personal = leak_check.personal_patterns()
    if personal is None:
        pytest.skip("no local leak-patterns.txt on this machine")
    import getpass

    assert getpass.getuser().lower() in {p.lower() for p in personal}


# --- repo-wide check on staged files ----------------------------------------------------

import subprocess  # noqa: E402


def git_repo(tmp_path, files: dict[str, str | bytes]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name, body in files.items():
        f = repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(body if isinstance(body, bytes) else body.encode())
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    return repo


def staged_hits(repo: Path, personal: list[str] | None = ()) -> dict[str, list[str]]:
    return dict(leak_check.scan_files(leak_check.staged(repo), list(personal) if personal is not None else None))


REAL_USER = "zed" + "wsl"  # built at runtime so this file stays clean
REAL_WIN = "Zed " + "Lap"


@pytest.mark.parametrize(
    "text, pattern",
    [
        (f"cd /home/{REAL_USER}/projects/x", "/home/<name>"),
        (f"~/.claude/projects/-home-{REAL_USER}-x", "encoded -home-<name>-"),
        (f"C:\\Users\\{REAL_WIN}\\.claude", r"C:\Users\<name>"),
        (f'"C:\\\\Users\\\\{REAL_WIN}\\\\.claude"', r"C:\Users\<name>"),
        (f"/mnt/c/Users/{REAL_WIN}/.claude", "/mnt/c/Users/<name>"),
        (f"C--Users-{REAL_USER}-x", "encoded C--Users-<name>"),
        ("mail " + "zed" + "@gmail.com", "email address"),
        ("key sk-" + "ant-api03-abcdefghijklmnop", "Anthropic key"),
        ("tok " + "a1" * 20, "long mixed token"),
    ],
)
def test_staged_doc_with_real_data_is_caught(tmp_path, text, pattern):
    hits = staged_hits(git_repo(tmp_path, {"docs/notes.md": text}))
    assert pattern in hits.get("docs/notes.md", [])


def test_staged_placeholders_and_author_name_pass(tmp_path):
    doc = "\n".join([
        "Owner: Hafiz Fasih (solo founder).",
        "Windows home: C:\\Users\\Jane Doe\\.claude or /mnt/c/Users/Jane Doe/.claude",
        "Escaped: \"C:\\\\Users\\\\Jane Doe\" and C:\\Users\\user and /home/user/x",
        "Generic forms: /home/<name>, C:\\Users\\<name>, /mnt/c/Users/*, -home-x-, C--Users-x",
        "Contact user@example.com; imports like n@other.md are files.",
    ])
    lock = '"integrity": "sha512-' + "Ab1" * 30 + '=="\nhash = "sha256:' + "ab12" * 16 + '"\n'
    lock += 'url = "https://files.pythonhosted.org/packages/7f/c1/' + "9e6f" * 15 + '/x.whl"\n'
    repo = git_repo(tmp_path, {"CLAUDE.md": doc, "web/package-lock.json": lock, "uv.lock": lock})
    assert staged_hits(repo) == {}


def test_jane_emails_allowed_only_in_tests(tmp_path):
    repo = git_repo(tmp_path, {"tests/test_x.py": "e = 'jane.doe@gmail.com'", "docs/x.md": "jane@gmail.com"})
    assert staged_hits(repo) == {"docs/x.md": ["email address"]}


def test_pragma_skips_only_its_line(tmp_path):
    body = f"a = '/home/{REAL_USER}'  # leak-check: allow\nb = '/home/{REAL_USER}'\n"
    assert staged_hits(git_repo(tmp_path, {"tests/t.py": body})) == {"tests/t.py": ["/home/<name>"]}


def test_staged_copy_is_checked_not_working_tree(tmp_path):
    repo = git_repo(tmp_path, {"a.md": f"/home/{REAL_USER}"})
    (repo / "a.md").write_text("/home/user")  # fixed on disk but not staged
    assert "a.md" in staged_hits(repo)


def test_unstaged_and_binary_files_are_skipped(tmp_path):
    repo = git_repo(tmp_path, {"font.woff2": b"\x00\x01" + f"/home/{REAL_USER}".encode()})
    (repo / "notes.md").write_text(f"/home/{REAL_USER}")  # not staged
    assert staged_hits(repo) == {}


def test_staged_file_name_is_checked(tmp_path):
    repo = git_repo(tmp_path, {f"-home-{REAL_USER}-x/ok.md": "clean"})
    assert staged_hits(repo)


def test_every_tracked_file_passes_the_repo_check():
    root = Path(__file__).resolve().parent.parent
    names = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, check=True).stdout.decode().split("\0")
    files = [(n, (root / n).read_bytes()) for n in names if n and (root / n).is_file()]
    assert leak_check.scan_files(files) == []


def test_tokens_in_other_urls_still_caught(tmp_path):
    repo = git_repo(tmp_path, {"docs/x.md": "https://example.org/hook/" + "9e6f" * 15})
    assert "long hex secret" in staged_hits(repo)["docs/x.md"]


def test_personal_patterns_run_repo_wide_with_only_author_and_scope_allowed(tmp_path):
    me = ["fa" + "sih"]
    ok = "Owner: Hafiz Fasih.\nnpm i @hafizfasih/wellkept\nAUTHOR: HAFIZ FASIH\n"
    leaks = {
        "a.md": "Greetings from " + "Fa" + "sih",  # name alone
        "b.md": "github.com/" + "hafiz" + "fa" + "sih" + "/wellkept",  # handle without @
        "c.md": "Hafiz " + "Fa" + "sih" + " and " + "fa" + "sih" + "-laptop",  # allowed form next to a leak
    }
    repo = git_repo(tmp_path, {"ok.md": ok, **leaks})
    assert staged_hits(repo, me) == {n: ["personal pattern"] for n in leaks}


def test_only_the_projects_own_public_address_may_hold_the_handle(tmp_path):
    handle = "Hafiz" + "Fa" + "sih"
    me, home = [handle.lower()], f"https://github.com/{handle}/wellkept"
    site = f"https://{handle.lower()}.github.io/wellkept"
    fine = f"git clone {home}.git\nSee {home}/issues, or [here]({home}).\nRead {site}/docs/install/.\n"
    leaks = {
        "a.md": f"https://github.com/{handle}",
        "b.md": f"{home}-private",
        "c.md": f"https://github.com/{handle}/other",
        "d.md": f"{home} by {handle}",  # next to the address
        "e.md": f"https://github.com.example.org/{handle}/wellkept",
        "f.md": f"https://{handle.lower()}.github.io/other",
    }
    repo = git_repo(tmp_path, {"ok.md": fine, **leaks})
    assert staged_hits(repo, me) == {n: ["personal pattern"] for n in leaks}
    assert leak_check.scan_text(fine, me) == []  # the Guide is read by the strict check
    assert all(leak_check.scan_text(t, me) == ["personal pattern"] for t in leaks.values())


# --- regressions from /code-review -----------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\Jane " + "Smith\\AppData",  # placeholder word + real surname
        "/mnt/c/Users/User " + "Account/.claude",
        '"C:\\\\Users\\\\Jane ' + 'Smith"',
    ],
)
def test_name_starting_with_placeholder_word_is_caught(tmp_path, text):
    assert staged_hits(git_repo(tmp_path, {"docs/x.md": text}))


def test_placeholder_in_prose_passes(tmp_path):
    doc = "Open C:\\Users\\user for details. Also C:\\Users\\Jane Doe.\n"
    assert staged_hits(git_repo(tmp_path, {"docs/x.md": doc})) == {}


def test_hash_prefix_hides_nothing_outside_lockfiles(tmp_path):
    secret = "webhook sha256:" + "9e6f" * 15
    hits = staged_hits(git_repo(tmp_path, {"docs/x.md": secret, "uv.lock": secret}))
    assert "long hex secret" in hits["docs/x.md"] and "uv.lock" not in hits


def test_real_country_domains_and_jane_prefixes_are_caught(tmp_path):
    repo = git_repo(tmp_path, {"docs/a.md": "maria" + "@empresa.com.py", "tests/b.py": "janet.k" + "@gmail.com"})
    assert staged_hits(repo) == {"docs/a.md": ["email address"], "tests/b.py": ["email address"]}


def test_type_changed_symlink_is_scanned(tmp_path):
    repo = git_repo(tmp_path, {"notes.md": "clean"})
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "commit", "-qm", "x"], check=True)
    (repo / "notes.md").unlink()
    (repo / "notes.md").symlink_to(f"/home/{REAL_USER}/notes.md")
    subprocess.run(["git", "-C", str(repo), "add", "notes.md"], check=True)
    assert "/home/<name>" in staged_hits(repo)["notes.md"]


def test_scrubber_blanks_broken_jsonl_lines(tmp_path, no_personal_file):
    src = tmp_path / "src"
    src.mkdir()
    (src / "chat.jsonl").write_text('{"type":"user","message":{"content":"fine"}}\n{"type":"user","message":{"content":"my private plan')
    dest = tmp_path / "dest"
    assert sanitise_fixture.sanitise(src, dest) == 0
    out = (dest / "chat.jsonl").read_text()
    assert "private" not in out and "plan" not in out
