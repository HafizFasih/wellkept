"""One permission rule, e.g. `Bash(npm run *)`: can it match at all, does it cover another, and does
auto mode use it. Pure text rules, no files.

Measured with Claude Code 2.1.358 and checked against its docs (permissions, permission-modes,
errors). This is not a "would this command run?" simulator: when it isn't certain, it says nothing.
"""

import re
from difflib import get_close_matches
from fnmatch import fnmatchcase
from functools import lru_cache

CHECKED = "2.1.358"
# Tool names from the docs' tools reference, plus old names Claude Code still accepts.
TOOLS = set(
    "Agent Artifact AskUserQuestion Bash CodeHost CronCreate CronDelete CronList Edit EndConversation EnterPlanMode EnterWorktree "
    "ExitPlanMode ExitWorktree Glob Grep ListAgents ListConnectors ListMcpResourcesTool ListPlugins ListSkills LSP McpEvents Monitor "
    "NotebookEdit PowerShell propose_skills PushNotification Read ReadMcpResourceDirTool ReadMcpResourceTool ReadNotifications RemoteTrigger REPL "
    "ReportFindings ScheduleWakeup SearchMcpRegistry SearchPlugins SearchSkills SendFeedback SendMessage SendUserFile ShareOnboardingGuide "
    "Skill SubagentHandback SuggestConnectors SuggestPluginInstall SuggestSkills TaskCreate TaskGet TaskList TaskOutput TaskStop TaskUpdate "
    "TodoWrite ToolSearch WaitForMcpServers WebFetch WebSearch Workflow Write "
    "Cd Task MultiEdit NotebookRead LS BashOutput KillShell KillBash SlashCommand".split()
)
SHELLS = ("Bash", "PowerShell")
FILES = ("Read", "Edit", "Write", "NotebookEdit", "MultiEdit", "Glob", "Grep")
USE_INSTEAD = {"Write": "Edit", "NotebookEdit": "Edit", "MultiEdit": "Edit", "Glob": "Read", "Grep": "Read"}
MAIN_FIELD = {"Bash": "command", "PowerShell": "command", "Read": "file_path", "Edit": "file_path", "Write": "file_path",
              "Grep": "path", "Glob": "path", "NotebookEdit": "notebook_path", "WebFetch": "url"}
RULE = re.compile(r"([^()]+)(?:\((.*)\))?", re.DOTALL)
DISK = re.compile(r"/(?:home|Users|etc|mnt|tmp|var|opt|root|usr|c|d)/")


def split(rule: str) -> tuple[str, str | None] | None:
    """(tool, what's in the parentheses or None). None: not of the form Tool or Tool(…)."""
    m = RULE.fullmatch(rule)
    return (m[1], m[2]) if m else None


def _mcp(tool: str) -> tuple[str, str]:
    """(server, tool on it or "")."""
    server, _, name = tool.removeprefix("mcp__").partition("__")
    return server, name


def problem(lst: str, rule: str) -> str | None:
    """Why this rule can never match what it was meant for, in plain words. None: nothing wrong seen."""
    got = split(rule)
    if got is None:
        if "(" in rule and ")" not in rule[rule.index("("):]:
            return "Never matches: the closing ) is missing."
        if re.search(r"\)[^)]+$", rule):
            return "Never matches: there is text after the closing )."
        return "Never matches: a rule is written as Tool or Tool(…)."
    tool, spec = got
    if tool != tool.strip():
        return "Never matches: there is a space before the ( or around the tool's name."
    if tool.startswith("mcp__"):
        server, name = _mcp(tool)
        if lst == "allow" and "*" in server:
            return "Never matches: an allow rule must name the server, as in mcp__server__*."
        if spec is not None and lst == "allow":
            return f"Never matches: an allow rule for an MCP tool takes no (…). Write {tool}."
        if spec is not None and (not name or "*" in tool):
            return "Never matches: (…) works only on one tool, as in mcp__server__tool(name:value)."
        return None
    if "*" in tool:
        return "Never matches: an allow rule can use * in a tool's name only after a server, as in mcp__server__*." if lst == "allow" else None
    if tool not in TOOLS:
        if tool[:1].islower():
            return f"Never matches: a tool's name starts with a big letter, as in {tool[:1].upper() + tool[1:]}."
        near = [t for t in get_close_matches(tool, TOOLS, 1, 0.85) if abs(len(t) - len(tool)) < 2]  # one slip, not a shared word
        if near or " " in tool:
            return f"Never matches: there is no tool called {tool}." + (f" Did you mean {near[0]}?" if near else "")
    if spec is None:
        return None
    if not spec.strip():
        return f"Never matches: the parentheses are empty. For every use of the tool, write {tool}."
    if tool in SHELLS:
        if spec != spec.strip():
            return "Never matches: there is a space just inside the parentheses."
        if ":*" in spec[:-2]:
            return "Never matches the command you meant: :* works only at the very end. Use * instead."
    m = re.match(r"(\w+)\s*:\s*(.*)", spec, re.DOTALL)
    if m and MAIN_FIELD.get(tool) == m[1] and spec != "command:*":  # that one is the shell's own `command`
        if not m[2].strip(" *"):  # never advise a rule that opens everything
            return f"Never matches: {m[1]}: isn't used in a rule. Write only the {'command' if tool in SHELLS else 'domain' if tool == 'WebFetch' else 'path'} you mean."
        return f"Never matches: write {tool}({'domain:…' if tool == 'WebFetch' else m[2]}) instead."
    if tool == "WebFetch" and "://" in spec:
        host = re.match(r".*?://(?:[^/@]*@)?([^/:?#]*)", spec)[1]
        return f"Never matches: it takes a domain, not an address. Write WebFetch(domain:{host})."
    if tool in USE_INSTEAD and spec != "*" and not (lst != "allow" and m and len(m[1]) > 1):
        return f"Never matches: Claude Code checks files only against Read and Edit rules. Write {USE_INSTEAD[tool]}({spec})."
    return None


def note(lst: str, rule: str) -> str | None:
    """Something worth knowing about a rule that can match."""
    tool, spec = split(rule)  # only asked when problem() is None
    if tool not in TOOLS and "_" not in tool and "*" not in tool:
        return f"wellkept doesn't know a tool called {tool} (its list is from Claude Code {CHECKED})."
    if tool in ("Read", "Edit") and spec and DISK.match(spec):
        return f"Starts at the project's folder (in your user settings: at ~/.claude), not at the top of the disk. For that, write {tool}(/{spec})."
    if tool in SHELLS and spec and re.search(r"['\"] \*$", spec) and (spec.count("'") % 2 or len(re.findall(r'(?<!\\)"', spec)) % 2):
        return "Almost never matches: the command must go on with a space right after the quote."
    return "Not used in auto mode: too broad." if lst == "allow" and auto_mode_drops(rule) else None


# --- one rule covering another --------------------------------------------------------------------

# Programs a rule with * never approves in every form (docs: "Exec wrappers and `find` actions").
NEVER_WHOLE = {"find", "watch", "setsid", "ionice", "flock"}
SEVERAL = re.compile(r"[;&|<>`\n]|\$\(")  # more than one command, or a file: each part is checked on its own


def from_its_folder(rule: str) -> bool:
    """Read(/x) or Edit(/x): a path that starts at the folder of the settings file, unlike //x."""
    got = split(rule)
    return got is not None and got[0] in ("Read", "Edit") and bool(re.match(r"/(?!/)", got[1] or ""))


@lru_cache(4096)
def plain(rule: str) -> tuple[str, str | None] | None:
    """The rule in one spelling: Claude Code itself writes ( as \\( and reads :* as a space and *."""
    got = split(rule)
    if got is None:
        return None
    tool, spec = {"Task": "Agent"}.get(got[0], got[0]), got[1]
    if spec is not None and tool in SHELLS:
        spec = re.sub(r"\\([()\\])", r"\1", spec)
        spec = spec[:-2] + " *" if spec.endswith(":*") else spec
    return tool, None if spec == "*" and tool not in FILES and tool != "WebFetch" else spec


def covers(lst: str, a: str, b: str) -> bool:
    """Rule a (in list `lst`) surely matches everything b matches."""
    x, y = plain(a), plain(b)
    if x is None or y is None:
        return False
    (tool, spec), (other, inner) = x, y
    if x == y:
        return True
    if lst != "allow" and "*" in tool and spec is None:
        return fnmatchcase(other, tool)
    if tool.startswith("mcp__") and other.startswith("mcp__") and spec is None:
        server, name = _mcp(tool)
        rest = other.removeprefix(f"mcp__{server}__")
        if rest == other or not rest:
            return False
        return name == "*" or (not name and "__" not in rest)
    if tool != other:
        return False
    if spec is None or (spec == "*" and lst != "allow"):
        return tool != "WebFetch" or lst != "allow"  # an allowed domain also opens the sandbox to it
    if inner is None:
        return False
    if tool == "WebFetch" and spec.startswith("domain:") and inner.startswith("domain:"):
        wide, narrow = spec[7:].lower(), inner[7:].lower()
        return wide == "*" or (wide.startswith("*.") and "*" not in wide[1:] and narrow.endswith(wide[1:]))
    if tool in SHELLS and spec.endswith("*") and "*" not in spec[:-1]:
        head = spec[:-1]
        if SEVERAL.search(inner) or head.split(" ")[0] in NEVER_WHOLE:
            return False
        return inner.startswith(head) or (head.endswith(" ") and inner == head[:-1])
    return False


# --- auto mode ------------------------------------------------------------------------------------

CODE = {"python", "python3", "node", "ruby", "perl", "php", "bash", "sh"}  # they run any code they are given
ALONE = {"bun", "npx", "ssh", "sudo", "env", "xargs", "eval", "timeout", "time", "nice", "nohup", "stdbuf", "command", "builtin", "noglob"}
RUNNERS = {("npm", "run"), ("pnpm", "run"), ("yarn", "run"), ("bun", "run"), ("deno", "run")}


def auto_mode_drops(rule: str) -> bool:
    """Auto mode sets this allow rule aside. Only shapes seen in its own debug log (measured) or named in its docs."""
    got = plain(rule)
    if got is None:
        return False
    tool, spec = got
    if tool in ("Agent", "Monitor"):
        return True
    if tool not in SHELLS:
        return False
    if spec is None:
        return True
    if not spec.endswith("*"):
        return spec.startswith("*")
    words = spec[:-1].split()
    if not words or words[0].startswith(("*", "$")):
        return True
    program = re.split(r"[\\/]", words[0])[-1]
    if program in CODE:
        return len(words) == 1 or words[1].startswith("-")
    return (len(words) == 1 and program in ALONE) or (len(words) == 2 and (program, words[1]) in RUNNERS)
