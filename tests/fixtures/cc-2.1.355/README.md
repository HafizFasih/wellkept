# Fixtures for Claude Code 2.1.355

`homes/wsl/` stands for `/home/user`, `homes/windows/` for `C:\Users\user`.

- **Real in shape, made up in content:** `.claude.json`, `.claude/settings.json`, `CLAUDE.md`, hooks, skills, plugins. The keys and folders are what Claude Code writes; names, addresses, scripts and descriptions are invented.
- **Synthetic** (edge cases for badges): `homes/wsl/projects/wellkept/` (missing `@import`, missing MCP command, broken settings JSON), `homes/wsl/.claude/projects/-home-user-projects-wellkept/memory/`, and in `homes/windows/.claude/settings.json` the `ghost@nowhere` plugin and the `Stop` hook pointing to a missing script.
- **Synthetic memory** (item 2): `-home-user-projects-wellkept` (healthy, resolved `[[link]]`), `-mnt-d-projects-shop` (dead index entry, entry listed twice, orphan, duplicate name, no front matter, unwritten `[[link]]`), `-home-user-projects-big` (index over 200 lines), and on Windows `D--projects-shop` (byte-order mark in `MEMORY.md`, older top-level `type`, same text as the WSL note, same project as the WSL one).
- **Transcripts** (item 4):
  - Real in shape (every text is `x`s; ids, project names and file names are invented): `homes/wsl/.claude/projects/-home-user-projects-bakery/` and `homes/windows/.claude/projects/C--Users-user/`. They test that the parser survives every real line type.
  - Synthetic, with known words: `-home-user-projects-wellkept/aaaa1111-…` (title changes, branch change, thinking, a tool result longer than the cap, api-request-blob, attachment, `isMeta`, compact summary, a bad line, and a subagent file), `-mnt-d-projects-shop/bbbb2222-…` (no ai-title), and on Windows `D--projects-shop/cccc3333-…` (text + image blocks). Words such as `thoughtword`, `blobword`, `metaword` and `tailword` must never be found.
