"""Putting one entry into a settings file, and taking it out, as text: every other byte stays."""

import copy
import json

import pytest

from wellkept import json_text as jt

E = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/sh", "args": ["-c", "x \"$0\"", "/a.sh"], "timeout": 5}]}
AT = ["hooks", "PreToolUse"]
OTHER = {"matcher": "Edit", "hooks": [{"type": "command", "command": "python3 \"$HOME/g.py\""}]}

FILES = {
    "standard": json.dumps({"a": 1, "hooks": {"PreToolUse": [OTHER], "Stop": []}, "z": "é"}, indent=2, ensure_ascii=False) + "\n",
    "no hooks": '{\n  "a": 1\n}\n',
    "other hooks": '{\n  "hooks": {\n    "Stop": [ ]\n  }\n}',
    "empty": "{}",
    "empty, spaced": "{\n}\n",
    "empty hooks": '{"hooks": {}, "a": [1,2]}',
    "empty list": '{\n\t"hooks": {\n\t\t"PreToolUse": []\n\t}\n}\n',
    "one line": '{"a":1,"hooks":{"PreToolUse":[{"matcher":"Edit","hooks":[]}]},"b":"}]"}',
    "tabs": '{\n\t"hooks": {\n\t\t"PreToolUse": [\n\t\t\t{\n\t\t\t\t"matcher": "X",\n\t\t\t\t"hooks": []\n\t\t\t}\n\t\t]\n\t}\n}\n',
    "own spacing": '{\n    "permissions": { "deny": ["Read(**/.env)"] },\n    "hooks": {\n        "PreToolUse": [ {"matcher":"Bash", "hooks":[ ]} ]\n    },\n\n    "u": "\\u00e9 \\" ]}"\n}\n',
}


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("crlf", [False, True])
def test_in_and_out_again(name, crlf):
    text = FILES[name].replace("\n", "\r\n") if crlf else FILES[name]
    new = jt.add(text, AT, E)
    want = copy.deepcopy(json.loads(text))
    want.setdefault("hooks", {}).setdefault("PreToolUse", []).append(E)
    assert json.loads(new) == want
    # Only an insertion: what was there before is still there, in order, around the new lines.
    i = next((k for k, (a, b) in enumerate(zip(text, new)) if a != b), len(text))
    assert new.endswith(text[i:]) or new[: i] == text[: i] and new.endswith(text[len(text) - 1 :])
    rest = iter(new)
    assert all(c in rest for c in text)
    if "\r\n" in text:
        assert "\n" not in new.replace("\r\n", "")
    back = jt.take_out(new, AT, E)
    got = json.loads(back)
    old = json.loads(text)
    for d in (got, old):  # an empty list or object that held only our entry goes with it
        if not d.get("hooks", {}).get("PreToolUse", 1):
            del d["hooks"]["PreToolUse"]
        if not d.get("hooks", 1):
            del d["hooks"]
    assert got == old


@pytest.mark.parametrize("name", ["standard", "no hooks", "other hooks", "tabs", "one line", "own spacing"])
def test_taking_out_gives_the_same_bytes_back(name):
    assert jt.take_out(jt.add(FILES[name], AT, E), AT, E) == FILES[name]


def test_new_lines_follow_the_files_own_indent():
    new = jt.add(FILES["tabs"], AT, E)
    assert '\n\t\t\t{\n\t\t\t\t"matcher": "Bash",' in new
    assert '\n      {\n        "matcher": "Bash",' in jt.add(FILES["standard"], AT, E)


def test_out_of_the_middle():
    text = jt.add(jt.add(FILES["standard"], AT, E), AT, OTHER)
    left = jt.take_out(text, AT, E)
    assert json.loads(left)["hooks"]["PreToolUse"] == [OTHER, OTHER]


def test_an_entry_that_is_not_there_or_was_changed():
    assert jt.take_out(FILES["standard"], AT, E) is None
    changed = json.loads(jt.add(FILES["standard"], AT, E))
    changed["hooks"]["PreToolUse"][-1]["matcher"] = "Edit"
    assert jt.take_out(json.dumps(changed), AT, E) is None


@pytest.mark.parametrize("text", ["", "[]", "{", '{"hooks": []}', '{"hooks": {"PreToolUse": {}}}', '{"hooks": null}', "{} x", '{"hooks":{},"hooks":{}}'])
def test_a_file_of_another_shape_is_refused(text):
    with pytest.raises(ValueError):
        jt.add(text, AT, E)


@pytest.mark.parametrize("name", ["standard", "no hooks", "other hooks", "tabs", "one line", "own spacing"])
def test_changing_one_value_of_an_entry_touches_nothing_else(name):
    text = jt.add(FILES[name], AT, E)
    new = jt.change(text, AT, E, "matcher", "none")
    assert json.loads(new)["hooks"]["PreToolUse"][-1] == {**E, "matcher": "none"}
    assert len(new) == len(text) - len('"Bash"') + len('"none"')
    assert jt.change(new, AT, {**E, "matcher": "none"}, "matcher", "Bash") == text


def test_changing_an_entry_that_is_not_there():
    assert jt.change(FILES["standard"], AT, E, "matcher", "none") is None
