// Run: npm test. The Permissions section of the Inventory.
import { test } from "node:test";
import assert from "node:assert/strict";
import { bypassLine, matches, withoutGlobal, MEANS, ruleWords, status, summary } from "../src/lib/describe.ts";
import type { Item } from "../src/lib/api.ts";

const rule = (list: string, name: string, note: string | null = null, bad = "") =>
  ({ kind: "permission", name, source: "~/.claude/settings.json", project: null, badges: bad ? [{ level: "error", text: bad }] : [], detail: { list, note } }) as unknown as Item;

test("a rule says what it does in plain words", () => {
  assert.equal(summary(rule("allow", "Bash(ls *)")), "Runs without asking");
  assert.equal(summary(rule("ask", "Bash(git push *)")), "Always asks you first");
  assert.equal(summary(rule("deny", "Read(./.env)")), "Never runs");
  assert.deepEqual(Object.keys(MEANS), ["deny", "ask", "allow"]); // the order Claude Code looks at them
});

test("a rule that does nothing doesn't claim it does", () => {
  assert.equal(summary(rule("allow", "Bsh", null, "Never matches: there is no tool called Bsh.")), "");
  assert.equal(summary(rule("allow", "Bash(x ' *)", "Almost never matches: the command must go on with a space right after the quote.")), "");
});

test("search finds a rule by its list and its note", () => {
  const r = rule("allow", "Bash(npm run *)", "Not used in auto mode: too broad.");
  assert.ok(matches(r, "allow npm") && matches(r, "auto mode") && !matches(r, "deny"));
});

test("the bypass line counts chats and stays away at zero", () => {
  assert.equal(bypassLine(0), "");
  assert.equal(bypassLine(1), "1 chat ran without permission checks this week");
  assert.equal(bypassLine(2), "2 chats ran without permission checks this week");
});

const at = (home: string, scope: string, list: string, name: string) => ({ ...rule(list, name), home, scope, project: scope === "local" || scope === "project" ? "/home/user/app" : null }) as Item;

test("a home without global rules is named", () => {
  const items = [at("wsl", "user", "allow", "Bash(ls *)"), at("windows", "local", "allow", "WebSearch")];
  assert.deepEqual(withoutGlobal(items, [{ id: "wsl" }, { id: "windows" }]).map((h) => h.id), ["windows"]);
});

const full = (list: string, scope = "user", more: object = {}, badges: object[] = []) => ({ ...rule(list, "Bash(curl *)"), scope, badges, detail: { list, note: null, also: null, paused: false, ...more } }) as unknown as Item;

test("the Status column: on, off, or doing nothing", () => {
  assert.deepEqual(status(full("allow")), { text: "On", on: true });
  assert.deepEqual(status(full("allow", "user", { paused: true })), { text: "Off", on: false });
  assert.deepEqual(status(full("allow", "user", {}, [{ level: "error", text: "Never matches: x." }])), { text: "Does nothing", on: null, bad: true });
  assert.deepEqual(status(full("deny", "user", { off: "File is off" })), { text: "Not active", on: null, bad: true });
  assert.equal(summary(full("deny", "user", { paused: true })), ""); // it doesn't claim "Never runs"
  assert.deepEqual(withoutGlobal([{ ...full("allow", "user", { paused: true }), home: "wsl" } as Item], [{ id: "wsl" }]).length, 1);
});

test("taking protection away needs a tick, unless nothing is lost", () => {
  for (const a of ["permission-off", "permission-remove"] as const) {
    assert.match(ruleWords(full("deny"), a).tick!, /Without it, Claude can do this\./);
    assert.match(ruleWords(full("ask"), a).tick!, /without asking you first/);
    assert.equal(ruleWords(full("allow"), a).tick, undefined);
    assert.equal(ruleWords(full("deny", "user", { also: "Bash (x)" }), a).tick, undefined); // another rule still blocks it
    assert.equal(ruleWords(full("deny", "user", {}, [{ level: "error", text: "Never matches: x." }]), a).tick, undefined);
  }
  assert.equal(ruleWords(full("deny", "user", { paused: true }), "permission-remove").tick, undefined);
  assert.equal(ruleWords(full("deny", "user", { paused: true }), "permission-on").tick, undefined);
});

test("the words say what really changes", () => {
  assert.match(ruleWords(full("allow"), "permission-off").what, /no longer lets this through/);
  assert.match(ruleWords(full("allow", "user", { also: "Bash(c*) (~/x)" }), "permission-off").what, /Another rule still does the same: Bash\(c\*\) \(~\/x\)/);
  assert.match(ruleWords(full("allow", "project"), "permission-remove").what, /everyone who uses this repo/);
  assert.match(ruleWords(full("allow", "user", { paused: true }), "permission-remove").what, /It's off, so nothing changes for Claude/);
  assert.match(ruleWords(full("allow", "user", { paused: true }), "permission-on").what, /without asking/);
  assert.match(ruleWords(full("deny", "user", { paused: true }), "permission-on").what, /blocks this again/);
});
