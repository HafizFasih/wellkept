"""Copy a raw folder (tests/fixtures-raw/...) to a committed fixture folder, scrubbed.

Usage: python scripts/sanitise_fixture.py SRC DEST

Keeps structure, file names, JSON keys and line types; replaces personal data:
usernames in paths, emails, tokens, account identity, env/header values, and
free text (message text, Markdown bodies). Runs the leak check on DEST and
deletes DEST if anything is left.
"""

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import leak_check  # noqa: E402

ZERO_UUID = leak_check.PLACEHOLDER_UUID
UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
IDENTITY_KEYS = {"accountUuid", "organizationUuid"}
DROP_KEYS = {"oauthAccount", "userID", "primaryApiKey", "customApiKeyResponses"}
SECRET_DICTS = {"env", "headers"}  # keep the names, never the values
FREE_TEXT_KEYS = {
    "text",
    "content",
    "thinking",
    "lastPrompt",
    "aiTitle",
    "toolUseResult",
    "summary",
}
TEXT_SUFFIXES = {
    ".json",
    ".jsonl",
    ".md",
    ".txt",
    ".sh",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".toml",
    ".yaml",
    ".yml",
    "",
}


def scrub_text(s: str, personal: list[str]) -> str:
    for p in sorted(personal, key=len, reverse=True):
        s = re.sub(re.escape(p), "user", s, flags=re.IGNORECASE)
    s = re.sub(r"(/home/)(?!user\b)[A-Za-z0-9._-]+", r"\1user", s)
    s = re.sub(r"-home-(?!user-)[A-Za-z0-9]+-", "-home-user-", s)
    s = re.sub(
        r"([A-Za-z]:(?:\\\\|\\|/)+Users(?:\\\\|\\|/)+)(?!user\b|Public\b)[^\\/\"\n]+",
        r"\1user",
        s,
    )
    s = re.sub(r"(/mnt/[a-z]/Users/)(?!user\b)[^/\"\n]+", r"\1user", s)
    s = re.sub(r"([A-Z]--Users-)(?!user\b)[A-Za-z0-9]+", r"\1user", s)
    s = leak_check.GENERIC["email address"].sub("user@example.com", s)
    for name in ("Anthropic key", "GitHub token", "Bearer token", "long mixed token"):
        s = leak_check.GENERIC[name].sub("REDACTED", s)
    s = leak_check.GENERIC["long hex secret"].sub(lambda m: "0" * len(m.group()), s)
    return s


def scrub_json(v, key: str | None = None):
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k in DROP_KEYS:
                continue
            if k in IDENTITY_KEYS:
                out[k] = ZERO_UUID
            elif k == "account" and isinstance(x, str):
                out[k] = "0" * len(x)
            elif k in SECRET_DICTS and isinstance(x, dict):
                out[k] = {name: "REDACTED" for name in x}
            else:
                out[k] = scrub_json(x, k)
        return out
    if isinstance(v, list):
        return [scrub_json(x, key) for x in v]
    if isinstance(v, str) and key in FREE_TEXT_KEYS:
        return "x" * len(v)  # same length, no content
    return v


# Transcripts (.jsonl): allowlist. Only these keys keep their string values; every
# other string (prompts, tool input, tool output, unknown future fields) becomes x's.
JSONL_SAFE_KEYS = {
    "type", "uuid", "parentUuid", "logicalParentUuid", "sessionId", "session_id", "timestamp",
    "version", "gitBranch", "cwd", "role", "model", "id", "tool_use_id", "name", "stop_reason",
    "permissionMode", "userType", "entrypoint", "requestId", "effort", "requestedModel",
    "subtype", "level", "operation", "media_type", "promptId", "sourceToolAssistantUUID",
    "sourceToolUseID", "messageId", "credential", "mode", "service_tier",
    "headUuid", "anchorUuid", "tailUuid", "agentId",  # compaction preservedSegment ids, subagent id
}


def scrub_jsonl_obj(v, key: str | None = None):
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k in DROP_KEYS:
                continue
            if k in IDENTITY_KEYS:
                out[k] = ZERO_UUID
            elif k == "account" and isinstance(x, str):
                out[k] = "0" * len(x)
            else:
                out[k] = scrub_jsonl_obj(x, k)
        return out
    if isinstance(v, list):
        return [scrub_jsonl_obj(x, key) for x in v]
    if isinstance(v, str) and key not in JSONL_SAFE_KEYS:
        return "x" * len(v)
    return v


def scrub_markdown(s: str) -> str:
    """Keep front matter, headings and @imports; drop the prose."""
    out, lines = [], s.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
        out, lines = lines[: end + 1], lines[end + 1 :]
    kept = [ln for ln in lines if ln.startswith("#") or ln.startswith("@")]
    return "\n".join(out + kept + ["(body removed by scrubber)", ""])


def scrub_file(src: Path, personal: list[str]) -> str:
    raw = src.read_text(encoding="utf-8", errors="replace")
    if src.suffix == ".json":
        try:
            raw = json.dumps(scrub_json(json.loads(raw)), indent=2)
        except json.JSONDecodeError:
            pass  # broken JSON stays broken (it is what we test badges with)
    elif src.suffix == ".jsonl":
        lines = []
        for ln in raw.splitlines():
            try:
                o = json.loads(ln)
            except json.JSONDecodeError:  # e.g. a half-written last line: keep its shape, not its text
                lines.append("x" * len(ln))
                continue
            if isinstance(o, dict) and o.get("type") == "api-request-blob":
                o = {k: o[k] for k in ("type", "uuid", "timestamp") if k in o}
            lines.append(json.dumps(scrub_jsonl_obj(o)))
        raw = "\n".join(lines) + "\n"
    elif src.suffix == ".md":
        raw = scrub_markdown(raw)
    return scrub_text(raw, personal)


def sanitise(src: Path, dest: Path) -> int:
    personal = leak_check.personal_patterns() or []
    if dest.exists():
        shutil.rmtree(dest)
    for f in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = scrub_text(UUID.sub(ZERO_UUID, str(f.relative_to(src))), personal)
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if f.suffix in TEXT_SUFFIXES:
            out.write_text(scrub_file(f, personal), encoding="utf-8")
        # binary files are skipped on purpose
    problems = leak_check.scan([dest])
    if problems:
        for f, hits in problems:
            print(f"LEAK {f}: {', '.join(hits)}", file=sys.stderr)
        shutil.rmtree(dest)
        print("scrubber: leak check failed, output deleted", file=sys.stderr)
        return 1
    print(f"scrubbed {src} -> {dest} (leak check clean)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(sanitise(Path(sys.argv[1]), Path(sys.argv[2])))
