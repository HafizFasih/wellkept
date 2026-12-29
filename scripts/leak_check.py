"""Fail if a fixture file, or any staged file, holds personal data or secrets.

Usage: python scripts/leak_check.py [DIR ...]   (default: tests/fixtures)
       python scripts/leak_check.py --staged    (every file staged for commit)

Two strictness levels:
- Fixtures (strict): only the placeholder "user" may appear in paths; personal
  patterns apply.
- Staged files (repo-wide): home paths with a real-looking name, emails and
  token-like strings. Placeholders (user, Jane Doe, <name>, ...) are fine, made-up
  jane@... emails are fine under tests/, and a line containing "leak-check: allow"
  is skipped (for deliberate fake leaks in tests). Personal patterns apply too,
  after masking the only allowed forms of my name (ALLOWED_NAMES, and in both
  levels the project's own public ADDRESS). The staged
  copy is checked, not the working tree.

Fails closed: generic patterns always run. Personal patterns (my username,
email, ...) come from ~/.wellkept/leak-patterns.txt, which is never committed;
if that file is missing the generic patterns still run and a warning is printed.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

PLACEHOLDER_UUID = "00000000-0000-0000-0000-000000000000"

GENERIC = {
    "email address": re.compile(
        r"[A-Za-z0-9._%+-]+@(?!example\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    ),
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    "Bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{16,}"),
    "long hex secret": re.compile(r"\b(?!0+\b)[0-9a-fA-F]{40,}\b"),
    "long mixed token": re.compile(
        r"\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{32,}\b"
    ),
    "/home/<name>": re.compile(r"/home/(?!user\b)[A-Za-z0-9._-]+"),
    "encoded -home-<name>-": re.compile(r"-home-(?!user-)[A-Za-z0-9]+-"),
    r"C:\Users\<name>": re.compile(
        r"[A-Za-z]:(?:\\\\|\\|/)+Users(?:\\\\|\\|/)+(?!user\b|Public\b)[^\\/\"\n]+"
    ),
    "/mnt/c/Users/<name>": re.compile(r"/mnt/[a-z]/Users/(?!user\b)[^/\"\n]+"),
    "encoded C--Users-<name>": re.compile(r"[A-Z]--Users-(?!user\b)[A-Za-z0-9]+"),
    "account identity": re.compile(
        r'"(?:accountUuid|organizationUuid)"\s*:\s*"(?!'
        + PLACEHOLDER_UUID
        + r'")[^"]*"'
    ),
}

# The only places the owner's GitHub name may stand: the project's two addresses, and what lies below them.
ADDRESSES = ("https://github.com/HafizFasih/wellkept", "https://hafizfasih.github.io/wellkept")
ADDRESS = re.compile(f"(?:{'|'.join(map(re.escape, ADDRESSES))})" + r"(?![\w-])")

PATTERNS_FILE = Path(
    os.environ.get("WELLKEPT_LEAK_PATTERNS")
    or Path.home() / ".wellkept" / "leak-patterns.txt"
)


def personal_patterns() -> list[str] | None:
    """Lines from the local patterns file, or None if the file is missing."""
    try:
        lines = PATTERNS_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    return [
        ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")
    ]


def scan_text(text: str, personal: list[str]) -> list[str]:
    """Names of the patterns found in text (never the matched values)."""
    hits = [name for name, rx in GENERIC.items() if rx.search(text)]
    low = ADDRESS.sub("", text).lower()
    hits += ["personal pattern" for p in personal if p.lower() in low]
    return sorted(set(hits))


def scan(dirs: list[Path]) -> list[tuple[str, list[str]]]:
    personal = personal_patterns()
    if personal is None:
        print(
            f"warning: {PATTERNS_FILE} missing; running generic patterns only",
            file=sys.stderr,
        )
        personal = []
    problems = []
    for d in dirs:
        for f in sorted(p for p in d.rglob("*") if p.is_file()):
            rel = str(f.relative_to(d))
            hits = scan_text(rel, personal)  # file and folder names count too
            try:
                hits += scan_text(
                    f.read_text(encoding="utf-8", errors="replace"), personal
                )
            except OSError:
                hits.append("unreadable file")
            if hits:
                problems.append((str(f), sorted(set(hits))))
    return problems


# --- repo-wide check on staged files -------------------------------------------------

PRAGMA = "leak-check: allow"
# Lockfile noise, ignored in lockfiles only: integrity hashes and registry URLs.
LOCKFILES = {"uv.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"}
HASHES = re.compile(
    r"sha(?:1|256|384|512)[-:][A-Za-z0-9+/=]+"
    r"|https://(?:files\.pythonhosted\.org|registry\.npmjs\.org)/[^\s\"']+"
)
ALLOWED_NAMES = re.compile(r"Hafiz Fasih|@hafizfasih", re.IGNORECASE)  # author, npm scope
PLACEHOLDER_NAMES = {"user", "jane", "janedoe", "jane doe", "public"}
PLACEHOLDER_EMAILS = {"jane", "jane.doe"}  # local parts, under tests/ only
FILE_TLDS = {"md", "py", "ts", "tsx", "js", "json", "txt", "toml"}
# A name starts alnum (skips <name>, *). It may hold spaces only when a path separator,
# quote or bracket closes it ("Jane Smith\\x"); otherwise it is one word ("user for ...").
_NAME = r"([A-Za-z0-9][\w.-]*(?: [\w.-]+)+(?=[\\/\"'`)\]]|$)|[A-Za-z0-9][\w.-]+)"
_SEP = r"(?:\\\\|\\|/)+"

REPO_PATHS = {
    "/home/<name>": re.compile(r"/home/([A-Za-z0-9][A-Za-z0-9._-]+)"),
    "encoded -home-<name>-": re.compile(r"-home-([A-Za-z0-9]{2,})-"),
    r"C:\Users\<name>": re.compile(r"[A-Za-z]:" + _SEP + "Users" + _SEP + _NAME),
    "/mnt/c/Users/<name>": re.compile(r"/mnt/[a-z]/Users/" + _NAME),
    "encoded C--Users-<name>": re.compile(r"[A-Z]--Users-([A-Za-z0-9]{2,})"),
}
TOKENS = ("Anthropic key", "GitHub token", "Bearer token", "long hex secret", "long mixed token", "account identity")
EMAIL = re.compile(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.([A-Za-z]{2,}))\b")


def _placeholder(name: str) -> bool:
    return name.lower().rstrip(".,;:") in PLACEHOLDER_NAMES


def scan_repo_text(text: str, path: str, personal: list[str] = ()) -> list[str]:
    """Pattern names found in a staged file's text (never the matched values)."""
    in_tests = path.startswith("tests/")
    hits = set()
    for line in text.splitlines() or [""]:
        if PRAGMA in line:
            continue
        if Path(path).name in LOCKFILES:
            line = HASHES.sub("", line)
        for name, rx in REPO_PATHS.items():
            if any(not _placeholder(m.group(1)) for m in rx.finditer(line)):
                hits.add(name)
        for m in EMAIL.finditer(line):
            local, domain, tld = m.group(1).lower(), m.group(2).lower(), m.group(3).lower()
            if (tld in FILE_TLDS and domain.count(".") == 1) or domain in ("example.com", "example.org", "example.net"):
                continue  # a bare "other.md" domain is a file name; "shop.com.py" is a real one
            if in_tests and local in PLACEHOLDER_EMAILS:
                continue
            hits.add("email address")
        hits.update(t for t in TOKENS if GENERIC[t].search(line))
        low = ALLOWED_NAMES.sub("", ADDRESS.sub("", line)).lower()
        if any(p.lower() in low for p in personal):
            hits.add("personal pattern")
    return sorted(hits)


def staged(repo: Path) -> list[tuple[str, bytes]]:
    """(path, staged bytes) for every added/copied/modified/renamed/type-changed file."""
    git = ["git", "-C", str(repo)]
    names = subprocess.run(git + ["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT"],
                           capture_output=True, check=True).stdout.decode().split("\0")
    return [(n, subprocess.run(git + ["show", f":{n}"], capture_output=True, check=True).stdout)
            for n in names if n]


def scan_files(files: list[tuple[str, bytes]], personal: list[str] | None = None) -> list[tuple[str, list[str]]]:
    """personal=None loads the local patterns file (fails closed: warns, generic still run)."""
    if personal is None:
        personal = personal_patterns()
        if personal is None:
            print(f"warning: {PATTERNS_FILE} missing; running generic patterns only", file=sys.stderr)
            personal = []
    problems = []
    for path, data in files:
        hits = scan_repo_text(path, path, personal)  # names count too
        if b"\0" not in data[:8192]:  # skip binary (fonts, images)
            hits += scan_repo_text(data.decode("utf-8", errors="replace"), path, personal)
        if hits:
            problems.append((path, sorted(set(hits))))
    return problems


def main(argv: list[str]) -> int:
    if argv == ["--staged"]:
        problems = scan_files(staged(Path.cwd()))
        for f, hits in problems:
            print(f"LEAK {f}: {', '.join(hits)}")
        print("leak check (staged files): " + ("FAILED" if problems else "clean"))
        return 1 if problems else 0
    dirs = [Path(a) for a in argv] or [
        Path(__file__).resolve().parent.parent / "tests" / "fixtures"
    ]
    problems = scan([d for d in dirs if d.exists()])
    for f, hits in problems:
        print(f"LEAK {f}: {', '.join(hits)}")
    print("leak check: " + ("FAILED" if problems else "clean"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
