// Run: npm test. The Trash page: which group and kind a row is in, and its words.
import { test } from "node:test";
import assert from "node:assert/strict";
import type { TrashEntry } from "../src/lib/api.ts";
import { dayOfRow, find, groupOf, headline, KINDS, kindOf, kindsIn, said, whyNot } from "../src/lib/trash.ts";

const row = (kind: string, more: Partial<TrashEntry> = {}) => ({ id: kind, kind, title: "T", where: null, home: "wsl", home_label: "WSL", size: 1, at: 1, undo: null, undone: false, blocked: false, more: 0, about: null, ...more }) as TrashEntry;

test("three groups: bring back, take back, and nothing to do", () => {
  for (const undo of ["memory", "item", "chat", "archive"] as const) assert.equal(groupOf(row("x", { undo })), "deleted", undo);
  for (const undo of ["edit", "new-note", "repo", "project"] as const) assert.equal(groupOf(row("x", { undo })), "changed", undo);
  assert.equal(groupOf(row("edit", { undone: true })), "finished");
  assert.equal(groupOf(row("fork")), "finished");
});

test("a row without a button says why, and where to go", () => {
  const mcp = { what: "mcp", name: "github", did: "turned off" };
  assert.equal(whyNot(row("edit", { undone: true })), "Already undone");
  assert.equal(whyNot(row("edit", { blocked: true, about: mcp })), "Its file changed later. Switch it in the Inventory");
  assert.equal(whyNot(row("edit", { blocked: true })), "Its file changed later or is gone, so it can't be undone");
  for (const did of ["removed", "added", "changed"]) assert.doesNotMatch(whyNot(row("edit", { blocked: true, about: { what: "hook", name: "Stop hook", did } })), /Inventory/); // nothing there to switch
  for (const did of ["turned on", "blocked", "allowed again"]) assert.match(whyNot(row("edit", { blocked: true, about: { ...mcp, did } })), /Inventory/);
  assert.equal(whyNot(row("fork")), "Fork the original chat again instead");
  assert.equal(whyNot(row("unknown")), "wellkept can't undo this one");
});

test("an edit belongs to what it changed, not to the file it is in", () => {
  const edit = (where: string, about: TrashEntry["about"] = null) => kindOf(row("edit", { where, about }));
  assert.equal(edit("~/.claude/settings.json", { what: "mcp", name: "github", did: "turned off" }), "mcp");
  assert.equal(edit("~/.claude/settings.json"), "setting");
  assert.equal(edit("~\\.claude\\settings.local.json"), "setting");
  assert.equal(edit("~/projects/app/CLAUDE.md"), "instructions");
  assert.equal(edit("~/.claude/projects/-home-user-app/memory/n.md"), "note");
  assert.equal(edit("~/.claude/skills/tidy/SKILL.md"), "skill");
  assert.equal(edit("~/.claude/agents/helper.md"), "agent");
  assert.equal(edit("~/.claude/commands/go.md"), "command");
  assert.equal(edit("~/.gitconfig"), "other");
  assert.deepEqual(["chat", "archive", "restored-chat", "fork", "note", "new-note", "moved-notes", "moved-project", "guard", "copy", "unknown", "from-the-future"].map((k) => kindOf(row(k))), ["chat", "chat", "chat", "chat", "note", "note", "note", "project", "guard", "copy", "other", "other"]);
  assert.ok(Object.values(KINDS).every((k) => k.one && k.many));
});

test("a row says what happened", () => {
  const words = (t: TrashEntry) => said(t).join(" ");
  assert.equal(words(row("edit", { title: "settings.json", about: { what: "mcp", name: "github", did: "turned off" } })), "github turned off");
  assert.equal(words(row("edit", { title: "settings.json" })), "settings.json edited");
  assert.equal(words(row("edit", { title: "n.md", more: 1 })), "n.md edited, with 1 copy");
  assert.equal(words(row("edit", { title: "n.md", more: 2 })), "n.md edited, with 2 copies");
  assert.equal(words(row("copy", { title: "tidy", more: 2 })), "tidy copied from the other side, 3 files");
  assert.equal(words(row("copy", { title: "tidy" })), "tidy copied from the other side");
  assert.equal(words(row("guard", { title: "Updated guard: Reading .env" })), "Reading .env updated");
  assert.equal(words(row("guard", { title: "Guard: Reading .env" })), "Reading .env added");
  assert.equal(words(row("guard", { title: "Guard turned off: Reading .env" })), "Reading .env turned off");
  assert.equal(words(row("guard", { title: "Removed guard: Reading .env" })), "Reading .env removed");
  assert.equal(words(row("guard", { title: "Something else" })), "Something else changed");
  assert.equal(words(row("new-note")), "T saved as a note");
  assert.equal(words(row("moved-notes")), "T notes moved into the repo");
  assert.equal(words(row("moved-project")), "T reconnected");
  assert.equal(words(row("chat")), "T ");
  assert.equal(words(row("archive")), "T the copy wellkept kept");
});

test("the heading counts what can still be done", () => {
  const d = row("chat", { undo: "chat" }), c = row("edit", { undo: "edit" }), f = row("fork");
  assert.equal(headline([d, d, d, c]), "3 things to restore.");
  assert.equal(headline([d]), "1 thing to restore.");
  assert.equal(headline([c, f]), "Nothing to restore.");
  assert.equal(headline([]), "The trash is empty.");
});

test("the filter offers only kinds that are there, the most first", () => {
  const list = [row("chat"), row("guard"), row("guard"), row("fork")];
  assert.deepEqual(kindsIn(list).map((k) => [k.value, k.count]), [["chat", 2], ["guard", 2]]);
});

test("search looks at the words you see, the place and the side", () => {
  const list = [row("edit", { id: "a", title: "settings.json", where: "~/projects/shop/.claude/settings.json", about: { what: "mcp", name: "github", did: "turned off" } }), row("chat", { id: "b", title: "Helmet price", home: "claude-ai" })];
  const ids = (q: string) => find(list, q).map((t) => t.id);
  assert.deepEqual(ids("github off"), ["a"]);
  assert.deepEqual(ids("shop"), ["a"]);
  assert.deepEqual(ids("mcp"), ["a"]);
  assert.deepEqual(ids("HELMET"), ["b"]);
  assert.deepEqual(ids("claude.ai chat"), ["b"]);
  assert.deepEqual(ids(" "), ["a", "b"]);
  assert.deepEqual(ids("nothing"), []);
});

test("a day is Today, Yesterday or its date", () => {
  const now = new Date(2026, 11, 28, 1, 0);
  const at = (...d: [number, number, number, number]) => new Date(...d).getTime() / 1000;
  assert.equal(dayOfRow(at(2026, 11, 28, 0), now, "en-US"), "Today");
  assert.equal(dayOfRow(at(2026, 11, 27, 23), now, "en-US"), "Yesterday");
  assert.equal(dayOfRow(at(2026, 11, 24, 9), now, "en-US"), "Thu, Dec 24");
  assert.equal(dayOfRow(at(2025, 11, 24, 9), now, "en-US"), "Wed, Dec 24, 2025");
});
