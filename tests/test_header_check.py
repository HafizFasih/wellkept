"""Health badges for skills and agents. The fixture holds 103 headers, each as a skill and as an
agent, with what Claude Code 2.1.358 sent to Claude for it in a sandbox (measured). None: not listed."""

import json
from pathlib import Path

import pytest

from wellkept.features import global_edit
from wellkept.homes import Home
from wellkept.parse import agents_skills
from wellkept.parse.header import problem, read

CASES = json.loads((Path(__file__).parent / "fixtures" / "headers-2.1.358.json").read_text())
HIDDEN = ("s-manual", "s-manualstr", "s-withpaths")  # left out of the list on purpose, by their own setting
NOTES = ("a-nofm", "a-readme")  # plain text beside the agents: Claude Code calls it documentation


def lost(c):
    """Did Claude get the description that was written?"""
    if c["kind"] == "agent":
        return c["sent"] is None
    return c["sent"] in ("---", "----", "Skill", "B") or c["sent"].startswith(("BODY", "Heading", "How these"))


@pytest.mark.parametrize("c", [c for c in CASES if c["name"] not in HIDDEN + NOTES], ids=lambda c: c["name"])
def test_a_problem_is_named_exactly_when_claude_misses_the_description(c):
    assert bool(problem(c["kind"], c["text"])) == lost(c)


@pytest.mark.parametrize("c", [c for c in CASES if c["name"] in HIDDEN + NOTES], ids=lambda c: c["name"])
def test_what_is_left_out_on_purpose_is_no_problem(c):
    assert problem(c["kind"], c["text"]) is None


@pytest.mark.parametrize("name", ["s-dqmulti", "s-keyspace", "s-bom", "s-quotedkey", "s-dqcmt", "s-colonhash", "s-folded", "s-ok"])
def test_the_description_shown_is_the_one_claude_gets(name):
    c = next(c for c in CASES if c["name"] == name)
    assert read(c["text"])[0]["description"].strip() == c["sent"]


def test_the_words_say_what_to_do():
    assert problem("skill", "\n---\nname: a\ndescription: b\n---\n") == "Claude can't see its description: the --- must be on line 1"
    assert "isn't closed" in problem("skill", "---\ndescription: b\nText")
    assert "line 3" in problem("skill", '---\nname: a\ndescription: "b" c\n---\n')
    assert problem("agent", "---\nname: a\n---\n") == "Claude Code skips this agent: it has no description"
    assert problem("agent", "---\ndescription: a\n---\n") == "Claude Code skips this agent: it has no name"


def test_a_plugins_agent_loads_without_a_name():
    assert problem("agent", "---\ndescription: a\n---\n", plugin=True) is None


@pytest.mark.parametrize("c", [c for c in CASES if c["name"] not in NOTES], ids=lambda c: c["name"])
def test_the_editor_and_the_inventory_say_the_same(c):
    assert bool(global_edit.header_warnings(c["kind"], c["text"])) == bool(problem(c["kind"], c["text"]))


def test_two_agents_in_one_folder_with_the_same_name(tmp_path):
    h = Home("wsl", "Test", tmp_path, str(tmp_path), False, tmp_path)
    a = tmp_path / "agents"
    a.mkdir()
    for f, name in (("one", "x"), ("two", "x"), ("three", "y")):
        (a / f"{f}.md").write_text(f"---\nname: {name}\ndescription: d\n---\n")
    got = {Path(i["_path"]).stem: [b["text"] for b in i["badges"]] for i in agents_skills.agents(h, a, "user")}
    assert got["three"] == []
    assert got["one"] == ['Another agent here is also named "x" (two.md): Claude Code loads only one of them']


@pytest.mark.parametrize("value", ["1.0", "true", "text"])
def test_a_value_on_the_next_line_breaks_nothing(value):
    text = f"---\nname: a\nversion:\n  {value}\ndescription: d\n---\n"
    assert problem("skill", text) is None and problem("agent", text) is None
    assert problem("agent", f"---\nname: a\ndescription:\n  {value}\n---\n") is None or value != "text"


def test_an_agents_tools_written_as_a_list_are_shown(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("---\nname: a\ndescription: d\ntools:\n  - Read\n  - Bash\n---\n")
    assert agents_skills.agent(Home("wsl", "Test", tmp_path, str(tmp_path), False, tmp_path), f, "user")["detail"]["tools"] == "Read, Bash"
