# Everything wellkept reads and writes, in detail

The Guide has the short version: [what it reads](../guide/reference/what-it-reads.mdx), [what it writes](../guide/reference/what-it-writes.mdx). Every new write gets a line here.

## What it reads

- **Both Claude Code homes:** the WSL `~/.claude`, and the Windows `C:\Users\<you>\.claude` reached through `/mnt/c`. From native Windows, it finds the WSL home the other way round. `CLAUDE_CONFIG_DIR` is respected.
- **Chats** (`projects/*/*.jsonl`), including each reply's `version`, `requestedModel`, model, `effort`, `promptCacheRequested` and `advisorModel` (never the account fields next to them), what hooks stopped and how long they took (a hook's command is kept only as a hash), **memory** (`projects/*/memory/`), **settings**, **skills**, **plugins**, **hooks**, **agents** and **CLAUDE.md** files.
- **For retention:** `cleanupPeriodDays` in the user, project, local and administrator (managed) settings, each chat file's modified time and size, and `.last-cleanup`.
- **From `~/.claude.json`, only the `mcpServers` keys** (user and project level) and the project paths they sit under. No other key in that file is read into the app, stored or shown.

## What it writes

Every write starts with a preview of exactly what will change (a diff, or the files that will move), waits for you to confirm, and offers **Undo** afterwards. A backup or the moved item is kept in wellkept's trash (`~/.wellkept/trash`), and nothing is deleted outright. A write is refused if the file changed after you opened or previewed it, for example because Claude Code wrote to it meanwhile.

The **Trash** page shows everything in there in three groups: what was deleted (Restore), what was changed (Undo), and what is finished. A row says what happened, for example that an MCP server was turned off. You can show one kind only, search, and sort. It can't delete anything for good.

| Action | Where | What changes | Undo |
|---|---|---|---|
| Edit global instructions | Memory | That home's `~/.claude/CLAUDE.md` (created if the home has none). Line endings and BOM are kept | Puts the file back byte for byte (or removes a file it created) |
| Edit a memory note | Memory | The note's file | Puts it back byte for byte |
| ...and sync its exact copies (opt-in) | Memory | The same text in every exact copy of the note, in any project or home. Each copy keeps its own top block. All or nothing | Puts the note and every copy back |
| Keep a project's notes in its repo | Memory, one project | The notes move to `.claude/memory/` in the repo, byte for byte. One setting (`autoMemoryDirectory`) is added to that project's own `.claude/settings.local.json` (created if missing). If git doesn't ignore that file yet, also one line in the repo's own `.git/info/exclude`. The old folder moves to the trash. wellkept never commits | Moves the notes back as they are now, new ones too, and takes out only our setting and line. Byte for byte if nothing changed since |
| ...and notes an open chat left behind | Memory, one project | Every file saved in the old folder after the move goes to the repo too, with its lines in `MEMORY.md`. A taken name gets a number. Never over an existing file | Puts them back in the old folder and takes their lines out |
| Reconnect a project whose folder you moved | Memory | In that home's `~/.claude/projects/`, the chats and notes filed under the old path move to the new path's folder, unchanged. If the new place has notes already, both sets are joined and a taken name gets a number. If this machine's own `.claude/settings.local.json` in the project still sends notes to the old path (`autoMemoryDirectory`), that one setting is put right. Matched by name only, so you confirm every project. Your project's own files and `~/.claude.json` are never changed; the dialog names what only you can do | Moves the chats and notes back and puts the setting back. Byte for byte if nothing changed since; otherwise the notes come back as they are now, and chats started since stay |
| Copy the notes of a project that moved to the other side | Memory | The notes filed under the old folder in one home, and their lines in `MEMORY.md`, are written where the other home's Claude Code reads them. Nothing there is overwritten: a taken name gets `-2`, and both lines stay. The originals, chats and settings aren't touched. Each install (WSL, Windows) remembers only its own copies, so the other one may offer an edited or deleted note again; that never overwrites, at worst it adds a `-2` copy. Refused while a chat is open in the project on either side | Moves the copied notes to the trash and takes out only their lines, also when `MEMORY.md` changed since. Refused if a copied note was edited |
| Delete a memory note | Memory | The note moves to the trash, and its line is removed from `MEMORY.md` (a copy of `MEMORY.md` is kept first) | Puts both back, byte for byte if `MEMORY.md` hasn't changed since. Otherwise the line goes back where it was, shown to you first |
| Edit a skill, agent, command or instruction file | Inventory | That file (`SKILL.md`, an agent, a command, `CLAUDE.md` / `AGENTS.md`). Only your own: files synced from claude.ai or shipped by a plugin are read-only, since their source would overwrite them | Puts it back byte for byte |
| Add `@AGENTS.md` | Inventory, What loads | One line at the end of the `CLAUDE.md` that keeps `AGENTS.md` from loading. Line endings are kept | Puts the file back byte for byte |
| Delete a skill, agent or command | Inventory | The skill's whole folder (or the agent / command file) moves to the trash | Moves it back byte for byte |
| Copy one thing to the other side | Sync | A skill (all its files), agent, command, output style, instruction file, one setting, or a memory note with its line in `MEMORY.md`, written to the other home. Byte for byte, except that scripts for WSL get Linux line ends and may run. A file the source doesn't have is removed only if the preview lists it. Never `.env` or key files, and never `permissions.allow`. wellkept also notes a hash of the version both sides had, in `~/.wellkept/sync.json` | Puts every file back byte for byte, with its permissions |
| Remove a hook | Inventory | That one hook is taken out of the `settings.json` that holds it. Every other setting stays | Puts the file back byte for byte |
| Make a guard | Inventory, Guards | A small script `wellkept-….sh` in that home's `~/.claude/hooks/` and one entry in a settings file: your user `settings.json`, or one project's own `settings.local.json` (created if missing). If git doesn't ignore that project file yet, also one line in the repo's own `.git/info/exclude`, which is never committed. Only our lines are added; spacing and line endings stay. The script is tried before the settings entry is written | Puts every file back byte for byte. If a file changed since, only our part is taken out; the ignore line stays while another guard, or notes kept in that repo, need it |
| Update a guard an older wellkept made | Inventory, Guards | Its script only, tried before it counts. The settings entry stays as it is, so the guard is never off | Puts the old script back byte for byte |
| Turn a guard off / on | Inventory, a guard's page | One value in its settings entry: `matcher` becomes `wellkept-off`, a name no tool has, so Claude Code never starts the guard. Turning it on tries the guard first; if it doesn't work, nothing is changed | Puts the file back byte for byte |
| Remove a guard | Inventory, Guards | Its settings entry is taken out and its script moves to the trash | Brings both back |
| Fix a setting | Inventory, Settings files | One setting in the `settings.json` or `settings.local.json` you opened: its quotes are taken off (`"true"` becomes `true`), a misspelled name is put right, or a value Claude Code refuses is removed. Hooks, permission rules and sandbox settings are never removed this way. Every other setting stays | Puts the file back byte for byte |
| Remove a permission rule | Inventory, a rule's page | That one rule leaves the settings file it is in. A deny or ask rule needs a tick first. An organisation's rules are never changed | Puts the file back byte for byte |
| Turn a permission rule off / on | Inventory, a rule's page | The rule moves to a list named `wellkept-off` in the same settings file, which Claude Code leaves alone, and back. Not for a project's shared `settings.json` | Puts the file back byte for byte |
| Turn a plugin off / on | Inventory | `enabledPlugins` in your user `settings.json`. The plugin stays installed | Puts the file back byte for byte |
| Turn a skill off / on (your own, a project's, from claude.ai) | Inventory | `skillOverrides` in your user `settings.json`; for a project's skill in that project's own `.claude/settings.local.json` (created if missing), plus one line in `.git/info/exclude` if git doesn't ignore that file. The skill's files aren't touched | Puts the file back byte for byte |
| Turn an agent off / on (your own, a project's, a plugin's) | Inventory, an agent's page | One deny rule, `Agent(<name>)`, in your user `settings.json`; for a project's agent in that project's own `.claude/settings.local.json` (created if missing), plus one line in `.git/info/exclude` if git doesn't ignore that file. The agent's file isn't touched | Puts the file back byte for byte |
| Turn an MCP server off / on | Inventory, MCP servers | One entry in `deniedMcpServers` in that home's `~/.claude/settings.json` (created if missing). New chats there no longer get its tools or instructions, in any project. A claude.ai connector stays in your claude.ai chats | Puts the file back byte for byte (or removes a file it created) |
| Block / unblock one MCP tool | Inventory, an MCP server's page | One `deny` rule, `mcp__<server>__<tool>`, in the same file. It saves almost no tokens | The same |
| Turn a project's `.mcp.json` server off / on for you | Inventory | `disabledMcpjsonServers` in that project's own `.claude/settings.local.json` (created if missing). The shared `.mcp.json` is never changed, so teammates keep the server. One line in `.git/info/exclude` if git doesn't ignore that file | Puts the file back, or removes it if wellkept created it |
| Restore a kept chat | Retention | The chat Claude Code deleted is written back into its project folder under `~/.claude/projects/`, with its subagents and tool results, from wellkept's copy. Never over a file that's there. It gets today's date, so its days start again | Moves the chat to the trash. wellkept keeps its copy |
| Save a decision as a note | Chats: select any text in a chat | A new memory note and its line at the end of `MEMORY.md`, for that chat's project (in a git repo: the main folder's, as Claude Code does). Never over an existing note | The note moves to the trash and `MEMORY.md` goes back byte for byte. If it changed since, only the note's line is taken out |
| Delete a chat | Chats, a chat's page | The chat, its helper chats and tool results move from `~/.claude/projects/` to the trash. Refused while it is open. A pin goes with it; a "Keep forever" copy stays. An imported claude.ai chat: only wellkept's copy | Moves all of it back byte for byte. Its date moves on by its time in the trash, so Claude Code's cleanup doesn't take it at once |
| Fork a chat | Chats | A new chat file is added next to the original. The original is only read, and never opened in Claude Code | Moves the new chat file to the trash |

**Extra confirms** (a box to tick) appear when it matters:
- you pinned the chat you delete, or keep it forever;
- a chat is open in that project. For memory notes wellkept asks the running processes; where it can't, and for forks and restored chats, a chat changed in the last 5 minutes counts as maybe open;
- you delete, move, fork or restore something, or save a new note, on a Claude Code version wellkept wasn't tested with. Edits, switches, guards, permission rules and Sync copies don't check the version;
- a new note's text looks like it holds a key, or `MEMORY.md` is so long that Claude may not be sent the new line;
- notes that go into a repo look like they hold a key, are about you personally, or hold an email address (named, never shown);
- an edit breaks a skill's or agent's `---` header, so Claude Code would lose its description or skip the agent;
- a settings file is spaced unusually, so saving rewrites its spacing.

**In the Windows registry**, only if you choose "Show as wellkept" on the Settings page, with the same preview, confirm and Undo:

| Where | What | Undo |
|---|---|---|
| `HKEY_CURRENT_USER\Software\Classes\AppUserModelId\Wellkept.LocalDashboard.<code>` | `DisplayName` and `IconUri`: the name and logo Windows shows on wellkept's popups. Your own Windows user only, no administrator rights. Until then they come from "Windows PowerShell". The code is made from the logo: after a new logo you switch it on again, and the older key goes | Removes the key, and the two that Windows itself adds for a sender (`…\CurrentVersion\Notifications\Settings\Wellkept.LocalDashboard.<code>` and `…\PushNotifications\Backup\Wellkept.LocalDashboard.<code>`). Refused if someone else changed our key |

**wellkept's own files**, not in the table above because they aren't Claude Code's:

| Where | What |
|---|---|
| `~/.wellkept/` | The search index, pins, kept chats, the trash, the log, `settings.json` (which popups come, when, and their sounds; whether to look for a new wellkept), `told.json` (which pinned chats and guards a popup already told you about) and, only if you let it look, `update.json` (the newest version pypi.org named, and when). The Settings page shows its size. Light or dark is saved in the browser |
| `~/.wellkept/claude-ai/` | Only if you import your claude.ai export on the Chats page: one private file per chat, with keys hidden. wellkept opens only the zips named `conversations-…`; the export's other files (logins, payments, memories, projects) are never opened. Remove them in the same dialog |
| `~/.wellkept/sounds/<popup>.wav` | Only if you upload your own sound for a popup: wellkept's private copy, at most 5 seconds of it (a longer one fades out). The file you chose is never touched. **Remove** on the Settings page deletes the copy |
| `C:\Users\<you>\.wellkept\` | `popup-logo-<code>.png`, a small copy of wellkept's logo, written with the first notification or with "Show as wellkept": Windows can only show a picture from a Windows drive. Safe to delete; the next notification writes it again |

**Never written:**
- `~/.claude.json`, because it holds your login. To remove an MCP server kept there, the item page gives Claude Code's own command to copy, e.g. `claude mcp remove "veo" -s user`;
- `.credentials.json`;
- a project's shared `.mcp.json`;
- anything synced from claude.ai or shipped by a plugin.

**Diffs of settings files are masked:** values of `env` and headers, plus anything that looks like a key, are hidden in the preview and in the undo.

wellkept keeps its own data in `~/.wellkept/`: the search index, the trash, the fork records, your pinned chats (`pins.json`: chat ids, titles and file names), copies of chats you chose to keep forever (`archive/`, readable only by you: the full text of those chats), the run file and a log.

## Uninstall

```sh
wellkept uninstall
```

It asks about everything first, and changes nothing until your last "yes" (Ctrl+C or Enter there: nothing happened):

- **What wellkept put outside its own folder,** one by one, with the exact change to look at: its guards, MCP servers, MCP tools and plugins you turned off with it, notes it moved into a repo (they can come back), the line in a repo's own ignore list, and the popup's name and logo. These keep working without wellkept, so Enter keeps them.
- **`~/.wellkept`,** with what is in it. Enter keeps it. It is deleted only if you type `delete`; then every backup and Undo is gone too, and kept chats may be the only copies left.

Then it stops the server, takes out what you picked and uninstalls the program. If one step fails, the later ones don't happen.

- **It offers only what it can prove is its own.** Skills and agents you turned off stay off and aren't listed: turn them on first if you want them back. Permission rules you turned off are named and stay off. Your edits, notes, forks, restored chats and what you copied with Sync are yours and stay.
- **WSL and Windows each have their own wellkept.** What you switched off with the one on Windows is taken out by `wellkept uninstall` on Windows. Guards can be taken out from both sides.
- **On Windows** the prompt comes back first, and the result follows a few seconds later: a program that runs can't be deleted there. It is also in `%TEMP%\wellkept-uninstall.txt`, with the reason if it stopped. `.wellkept` is deleted last, only after the uninstall has succeeded.
- **Without a terminal** (a script, a pipe) it only lists what there is.

By hand it works too: `wellkept stop`, then `uv tool uninstall wellkept`. On Windows, `stop` must come first. If you forgot it, the uninstall fails with "Access is denied" and `wellkept` itself stops working. Install it again, then run the two lines.
