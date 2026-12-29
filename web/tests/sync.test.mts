// Run: npm test. The Sync page in words: what you can do with each thing.
import { test } from "node:test";
import assert from "node:assert/strict";
import { because, badLine, byFolder, copyLabel, copyWords, fileMark, groupOf, headingOf, headline, inGroup, isBad, KINDS, kindName, nameOf, nextStep, place, sub, viewsOf, type SyncFile, type SyncRow } from "../src/lib/sync.ts";

const row = (r: Partial<SyncRow>): SyncRow => ({ id: "x", kind: "skill", name: "n", state: "only", only: "wsl", can: "copy", why: null, flags: [], make: null, command: null, sides: [], copy_to: r.can && r.can !== "copy" ? [] : ["windows"], changed: null, since: null, ...r });
const bad = { to: "windows", level: "bad" as const, text: "t", effect: "silent" };
const toWsl = { only: "windows", copy_to: ["wsl"] };
const differs = { state: "different" as const, only: null, copy_to: ["wsl", "windows"] };
const same = { state: "same" as const, only: null, copy_to: [] };
const hook = { kind: "hook", can: "never" as const, copy_to: [], why: "Never." };

test("the headline says what you can do", () => {
  const all = [row({}), row({}), row(toWsl), row(differs), row(differs), row(same), row(hook)];
  assert.equal(headline(all), "2 things can be copied to Windows.");
  assert.equal(sub(all), "1 can be copied to WSL, and 2 are different.");
  assert.equal(headline([row({})]), "1 thing can be copied to Windows.");
  assert.equal(sub([row({})]), "");
  assert.equal(headline([row(toWsl), row(differs)]), "1 thing can be copied to WSL.");
  assert.equal(sub([row(toWsl), row(differs)]), "1 is different.");
  assert.equal(headline([row(differs), row(differs)]), "2 things are different.");
  assert.equal(headline([row(hook), row(same)]), "Nothing to copy.");
  assert.equal(sub([row(hook), row(same)]), "1 thing has to be set up by hand.");
  assert.equal(headline([row(same)]), "Both sides are the same.");
  assert.equal(headline([]), "Nothing to compare yet.");
});

test("three groups, by what you can do", () => {
  assert.equal(groupOf(row({})), "copy");
  assert.equal(groupOf(row(differs)), "copy");
  assert.equal(groupOf(row(hook)), "hand");
  assert.equal(groupOf(row({ state: "unsure", only: null, can: "look" })), "hand");
  assert.equal(groupOf(row(same)), "same");
  assert.equal(groupOf(row({ ...hook, ...same, flags: [bad] })), "hand"); // there on both sides, and it does nothing on one
});

test("red only for what is there and doesn't work", () => {
  assert.equal(isBad(row({ ...hook, flags: [bad] })), false); // not on Windows, so nothing is broken
  assert.equal(badLine([row({ ...hook, flags: [bad] })]), "");
  assert.equal(badLine([row({ ...hook, ...same, flags: [bad] })]), "1 hook doesn't work on Windows.");
  assert.equal(badLine([row({ ...hook, state: "different", only: null, flags: [bad] }), row({ ...hook, ...same, flags: [bad, bad] })]), "2 hooks don't work on Windows.");
  assert.equal(badLine([row({ kind: "mcp", state: "different", only: null, can: "never", flags: [bad] })]), ""); // the one there is another one
  assert.equal(badLine([row({ ...hook, only: "windows", make: "windows", flags: [bad] })]), "1 hook doesn't work on Windows."); // a guard with the other side's path
  assert.equal(badLine([row({ kind: "setting", name: "cleanupPeriodDays", flags: [{ ...bad, effect: "retention" }] })]), "");
});

test("one next step per row", () => {
  assert.deepEqual(nextStep(row({})), { label: "Copy to Windows", to: "copy" });
  assert.deepEqual(nextStep(row(toWsl)), { label: "Copy to WSL", to: "copy" });
  assert.deepEqual(nextStep(row(differs)), { label: "Compare", to: "open" });
  assert.deepEqual(nextStep(row({ ...hook, make: "windows" })), { label: "Make it on Windows", to: "guard" });
  assert.deepEqual(nextStep(row({ kind: "mcp", can: "never", command: "claude mcp add x" })), { label: "Show command", to: "open" });
  assert.deepEqual(nextStep(row(hook)), { label: "Why?", to: "open" });
  assert.deepEqual(nextStep(row({ ...hook, only: "windows", make: "windows", flags: [bad] })), { label: "Why?", to: "open" }); // broken: read first
  assert.equal(nextStep(row(same)), null);
});

test("headings say where, what is broken comes first, and what you can finish here before the rest", () => {
  assert.equal(headingOf(row({})), "Only in WSL");
  assert.equal(headingOf(row({ only: "wsl:Ubuntu" })), "Only in WSL");
  assert.equal(headingOf(row(toWsl)), "Only on Windows");
  assert.equal(headingOf(row(differs)), "Different");
  assert.equal(headingOf(row({ state: "unsure", only: null, can: "look" })), "Can't be compared");
  assert.equal(headingOf(row({ ...hook, ...same, flags: [bad] })), "Doesn't work");
  assert.equal(headingOf(row(same)), "The same on both sides");
  const rows = [row({ ...hook, id: "why" }), row({ ...hook, id: "win", only: "windows" }), row({ kind: "mcp", can: "never", id: "cmd", command: "c" }), row({ ...hook, id: "make", make: "windows" }), row({ ...hook, ...same, id: "bad", flags: [bad] }), row({ id: "copy" })];
  assert.deepEqual(inGroup(rows, "hand").map((r) => r.id), ["bad", "make", "cmd", "why", "win"]);
  assert.deepEqual(inGroup(rows, "copy").map((r) => r.id), ["copy"]);
});

test("a row's second line: short, and only what is known", () => {
  assert.equal(because(row({})), "");
  assert.equal(because(row({ ...differs, changed: "wsl:Ubuntu" })), "Changed in WSL");
  assert.equal(because(row({ ...differs, changed: "windows" })), "Changed on Windows");
  assert.equal(because(row({ ...differs, changed: "both" })), "Changed on both sides");
  assert.equal(because(row({ ...hook, ...same, flags: [bad] })), "Doesn't work on Windows");
  assert.equal(because(row({ ...hook, flags: [bad] })), "As it is, it wouldn't work on Windows");
  assert.equal(because(row({ kind: "mcp", can: "never", flags: [{ ...bad, effect: "server" }] })), "As it is, it wouldn't work on Windows");
  assert.equal(because(row(hook)), "Hooks are never copied");
  assert.equal(because(row({ ...hook, make: "windows" })), "A guard is made new on each side");
  assert.equal(because(row({ kind: "mcp", can: "never" })), "You add it with Claude Code's own command");
  assert.equal(because(row({ kind: "setting", can: "look", why: "It is about one system only." })), "It is about one system only");
});

test("names a person can read, with the technical one kept", () => {
  assert.deepEqual(nameOf(row({ kind: "setting", name: "deniedMcpServers" })), ["MCP servers turned off", "deniedMcpServers"]);
  assert.deepEqual(nameOf(row({ kind: "setting", name: "somethingNew" })), ["somethingNew", ""]);
  assert.deepEqual(nameOf(row({ kind: "memory", name: "my-app/a/b.md" })), ["a/b.md", "in my-app"]);
  assert.deepEqual(nameOf(row({ kind: "hook", name: "Guard: Printing .env files" })), ["Printing .env files", ""]);
  assert.deepEqual(nameOf(row({ kind: "instructions", name: "rules/a.md" })), ["rules/a.md", ""]);
  assert.equal(kindName(row({ kind: "hook", name: "Guard: Printing .env files" })), "Guard");
  assert.equal(kindName(row({ kind: "memory" })), "Note");
  for (const k of Object.values(KINDS)) assert.ok(k.what.endsWith("."), k.one);
});

test("a skill's files: the top ones first, then folder by folder", () => {
  const f = (name: string, r: Partial<SyncFile> = {}): SyncFile => ({ name, homes: ["wsl"], same: false, keys: false, ...r });
  assert.deepEqual(byFolder([f("SKILL.md"), f("a/x.md"), f("b/c/y.py"), f("run.py")]).map((g) => [g.folder, g.files.map((x) => x.name)]), [["", ["SKILL.md", "run.py"]], ["a", ["a/x.md"]], ["b/c", ["b/c/y.py"]]]);
  const both = { homes: ["wsl", "windows"] };
  assert.deepEqual(viewsOf(f("a", both)), ["diff", "wsl", "windows"]);
  assert.deepEqual(viewsOf(f("a", { ...both, same: true })), ["wsl"]); // one text, so nothing to switch
  assert.deepEqual(viewsOf(f("a", { ...both, keys: true })), ["wsl"]);
  assert.deepEqual(viewsOf(f("a", { homes: ["windows"] })), ["windows"]);
  assert.equal(fileMark(row(differs), f("a", both)), "Different");
  assert.equal(fileMark(row(differs), f("a", { homes: ["windows"] })), "Only on Windows");
  assert.equal(fileMark(row(differs), f("a", { ...both, same: true })), "");
  assert.equal(fileMark(row({}), f("a")), ""); // the whole skill is only there: said once, at the top
});

test("the buttons that copy", () => {
  assert.equal(copyLabel(row({}), "windows"), "Copy to Windows");
  assert.equal(copyLabel(row(differs), "windows"), "Use WSL's on Windows");
  assert.equal(copyLabel(row(differs), "wsl"), "Use Windows' in WSL");
  assert.equal(place("wsl:Ubuntu"), "WSL");
});

test("what a copy does, in words", () => {
  const f = (name: string, what: "new" | "changed" | "removed") => ({ name, what, diff: [] });
  assert.equal(copyWords([f("a", "new")]), "1 new file.");
  assert.equal(copyWords([f("a", "new"), f("b", "new"), f("c", "changed"), f("d", "removed")]), "2 new files, 1 file changes, 1 file is removed.");
  assert.equal(copyWords([f("a", "changed"), f("b", "changed"), f("d", "removed"), f("e", "removed")]), "2 files change, 2 files are removed.");
});
