"""Common key shapes are hidden everywhere wellkept shows text. The first rules caught 6 of these 18.

Every key here is made up, and put together from pieces so that no scanner mistakes it for a real one."""

import json

import pytest

from test_inventory import homes, pick  # noqa: F401  (fixture)
from wellkept import index, writes
from wellkept.features import inventory, memory_delete, memory_manager
from wellkept.features.memory_delete import diff
from wellkept.features.settings_edit import masked_diff
from wellkept.parse.common import capped, no_passwords, redact

BODY = "b3BlbnNzaC1rZXktdjE" + "AAAAABG5vbmUAAAAEbm9uZQ" + "AAAAAAAAABAAAAMwAAAAtzc2gt" + "/+" + "ZW"
KEYS = {  # name: (text around it, the secret itself)
    "anthropic": ("{}", "sk-" + "ant-api03-" + "a1" * 20),
    "openai project": ("{}", "sk-" + "proj-" + "aB3_" * 12),
    "openai old": ("{}", "sk-" + "a1B2" * 12),
    "github": ("{}", "gh" + "p_" + "a1" * 18),
    "github fine-grained": ("{}", "github" + "_pat_" + "11AB_" * 8),
    "aws id": ("{}", "AKI" + "AIOSFODNN7EXAMPLE"),
    "aws secret": ("{}", "wJalrXUtnFEMI" + "/K7MDENG/" + "bPxRfiCYEXAMPLEKEY"),
    "google": ("{}", "AI" + "za" + "Sy-a1_B" * 5),
    "stripe": ("{}", "sk" + "_live_" + "4eC39HqLyjWDarj"),
    "slack": ("{}", "xo" + "xb-123456789012-abcdefABCDEF"),
    "jwt": ("{}", "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0In0" + ".dozjgNryP4J3jVmN"),
    "private key": ("-----BEGIN OPENSSH " + "PRIVATE KEY-----\n{}\n-----END OPENSSH " + "PRIVATE KEY-----", BODY),
    "password: x": ("password: {}", "hunter2" + "pass"),
    "password=x": ("PASSWORD={}", "hunter2" + "pass"),
    "password is x": ("the password is `{}`", "hunter2" + "pass"),
    "database address": ("postgres://u:{}@h/db", "pw12345"),
    "bearer": ("Bearer {}", "abcdefghijklmnop123"),
    "telegram": ("{}", "123456789" + ":AAH" + "d-Fg7" * 6),
}
every_key = pytest.mark.parametrize("name", KEYS)


def sample(name: str) -> tuple[str, str]:
    around, secret = KEYS[name]
    return around.format(secret), secret


def test_there_are_18_examples():
    assert len(KEYS) == 18


@every_key
@pytest.mark.parametrize("around", ["{}", "use {} here.", "KEY='{}'", '{{"x": "{}"}}', "- [Key](k.md) — {}", "`{}`,"])
def test_hidden_in_any_text(name, around):
    text, secret = sample(name)
    for hide in (redact, no_passwords):
        shown = hide(around.format(text))
        assert secret not in shown and "•••" in shown
        assert hide(shown) == shown  # hiding twice changes nothing


@every_key
def test_hidden_in_a_tools_input(name):
    text, secret = sample(name)
    shown = capped(json.dumps({"command": f"echo {text}\nnext line"}), 4000)
    assert secret not in shown and "next line" in shown


@every_key
def test_hidden_in_both_kinds_of_diff(name):
    text, secret = sample(name)
    assert secret not in "\n".join(diff(b"a\n", f"a\n{text}\nb\n".encode()))
    assert secret not in "\n".join(diff(f"a\n{text}\nb\n".encode(), None))
    assert secret not in "\n".join(masked_diff({"permissions": {}}, {"permissions": {"allow": [f"Bash(x {text})"]}}))


def test_hidden_on_the_memory_page_inventory_and_in_chats(homes, tmp_path):  # noqa: F811
    h = homes[0]
    texts = [sample(n)[0] for n in KEYS]
    secrets = [s for _, s in KEYS.values()]
    lines = "\n".join(t for t in texts if "\n" not in t)
    (h.config_dir / "CLAUDE.md").write_text("\n\n".join(texts) + "\n")
    mem = next(h.config_dir.glob("projects/*/memory"))
    (mem / "keys.md").write_text("---\nname: keys\ndescription: " + " ".join(lines.split("\n")) + "\n---\n\n" + "\n\n".join(texts) + "\n")
    (mem / "MEMORY.md").write_text("".join(f"- [K](keys.md) — {t}\n" for t in lines.split("\n")))
    m = memory_manager.build(homes)
    n = next(n for n in m["notes"] if n["file"] == "keys.md")
    g = next(g for g in m["global"] if g["home"] == h.id)
    page = json.dumps([{k: v for k, v in n.items() if k != "text"}, g["shown"], m["folders"], m["issues"]], ensure_ascii=False)  # "text" is for the editor
    assert [s for s in secrets if s in page] == []

    d = json.loads((h.config_dir / "settings.json").read_text())
    d["permissions"] = {"allow": [f"Bash(run {t})" for t in texts]}
    (h.config_dir / "settings.json").write_text(json.dumps(d))
    cj = json.loads(h.claude_json.read_text())
    cj["mcpServers"] = {f"s{i}": {"command": "run", "args": [t]} for i, t in enumerate(texts)}
    h.claude_json.write_text(json.dumps(cj))
    page = json.dumps(inventory.build(homes), ensure_ascii=False)
    assert [s for s in secrets if s in page] == []

    f = h.config_dir / "projects" / "-home-user-x" / "aaaa.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": "2026-12-24T10:00:00Z", "cwd": "/home/user/x", "message": {"role": "user", "content": "\n".join(texts)}}) + "\n")
    db = tmp_path / "i.db"
    index.update(db, homes)
    con = index.connect(db)
    saved = str(con.execute("SELECT text FROM messages_fts").fetchall()) + str(con.execute("SELECT title, first_prompt FROM sessions").fetchall())
    con.close()
    assert [s for s in secrets if s in saved] == []
    assert index.SCHEMA >= 18  # chats saved before these rules are read again


@pytest.mark.parametrize("text", [
    "const token: string = props.token2",
    "password: str | None = None",
    "tokens: 44000 of 200000",
    "The token is 32 characters long",
    "password: required, at least 8 characters",
    "password: ${DB_PASSWORD_2}",
    "password: <your-password-1>",
    "secret: process.env.SECRET_2",
    "api key: $API_KEY_1",
    "commit 9612386 and .sk-loading-skeleton-item",
    "src/wellkept/features/memory_manager.py:177",
    "/api/v1/Users/ProfilePictures/Large200x2",
    "task-1234567890-abcdefghij-klmnop",
    "pk_live_" + "a1b2c3d4e5f6g7h8i9",  # a publishable key is public
    "write -----BEGIN " + "PRIVATE KEY----- at the top of the file, then the text below it stays",
    "the password is wrong",
    "hf_transfer and npm_config_registry_for_this_project",
])
def test_ordinary_text_stays(text):
    assert redact(text) == text and no_passwords(text) == text


def test_a_commit_id_stays_in_a_file_on_show():
    commit = "a94a8fe5ccb1" + "9ba61c4c0873d391e987982fbbd3"
    assert no_passwords(f"fixed in {commit}") == f"fixed in {commit}"


def test_a_private_key_keeps_its_lines():
    """The page numbers lines, and a diff compares them."""
    text = "a\n-----BEGIN RSA " + "PRIVATE KEY-----\n" + (BODY + "\n") * 3 + "abc=\n-----END RSA " + "PRIVATE KEY-----\nb\n"
    shown = redact(text)
    assert shown.count("\n") == text.count("\n") and "abc=" not in shown and shown.endswith("-----\nb\n")


# --- after /code-review -------------------------------------------------------------------------


@every_key
@pytest.mark.parametrize("before", ["\n", "\t", "\r\n", "—", "key_"])
def test_hidden_at_the_start_of_a_line_in_a_tools_input(name, before):
    """Tool inputs are masked as JSON: a line break there is a backslash and an n, right against the key."""
    text, secret = sample(name)
    if (name, before) == ("aws secret", "key_"):
        return  # no shape of its own: only 40 characters that stand alone
    for ascii_only in (True, False):
        shown = capped(json.dumps({"command": f"cat <<EOF{before}{text}\nEOF"}, ensure_ascii=ascii_only), 4000)
        assert secret not in shown and shown.endswith('EOF"}')


def test_an_anthropic_key_against_other_letters():
    key = KEYS["anthropic"][1]
    assert key not in redact(f"KEY{key}")


PEM = ["Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0A1B2C3D4E5F", "", BODY, BODY[::-1], "abc="]


@pytest.mark.parametrize("line", ["{t}", "> {t}", "    {t}", "{n:>6}→{t}", "{n}\t{t}", "> > {t}"])
@pytest.mark.parametrize("end", [True, False])
@pytest.mark.parametrize("as_json", [True, False])
def test_a_private_key_in_every_layout(line, end, as_json):
    rows = ["-----BEGIN RSA " + "PRIVATE KEY-----", *PEM, *(["-----END RSA " + "PRIVATE KEY-----", "after it"] if end else [])]
    text = "\n".join(line.format(n=i, t=t) for i, t in enumerate(rows, 1))
    if as_json:
        text = json.dumps(text, ensure_ascii=False)
    for hide in (redact, no_passwords):
        shown = hide(text)
        assert not [t for t in (BODY, BODY[::-1], "0A1B2C3D4E5F", "abc=") if t in shown], shown
        assert shown.count("\\n" if as_json else "\n") == len(rows) - 1 and ("after it" in shown) == end and hide(shown) == shown


def test_two_headings_far_apart_hide_nothing_between_them():
    prose = "a line of ordinary text\n" * 800
    text = "-----BEGIN " + "PRIVATE KEY-----\n" + prose + "-----END " + "PRIVATE KEY-----"
    assert redact(text) == text


def test_a_key_in_a_notes_name(homes):  # noqa: F811
    mem = next(homes[0].config_dir.glob("projects/*/memory"))
    secret = KEYS["github"][1]
    (mem / "named.md").write_text(f"---\nname: {secret}\ndescription: d\n---\n\nx\n")
    (mem / "link.md").write_text(f"---\nname: link\ndescription: d\n---\n\n[[{secret}]]\n")
    m = memory_manager.build(homes)
    page = json.dumps([[{k: v for k, v in n.items() if k != "text"} for n in m["notes"]], m["folders"], m["issues"]])
    assert secret not in page
    named = next(n for n in m["notes"] if n["file"] == "named.md")
    assert named["name"] == "•••" and next(n for n in m["notes"] if n["file"] == "link.md")["links"][0]["note"] == named["id"]  # the link still works
    store = writes.ConfirmStore()
    assert secret not in json.dumps(memory_delete.preview_delete(homes, named["id"], store))
