// Run: npm test. Health badges.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fixLabel, isRed, matches, notActive, offFiles, offLine, summary, scopeName } from "../src/lib/describe.ts";
import { headline, stateLine, type GuardRow } from "../src/lib/guards.ts";
import type { Item } from "../src/lib/api.ts";

const OFF = "Not active: ~/.claude/settings.json is turned off by an error";
const file = (hooks: number | null, rules: number | null, source = "~/.claude/settings.json") => ({ kind: "settings", name: "settings.json", source, project: null, badges: [{ level: "error", text: "x" }], detail: { off: { hooks, rules } } }) as unknown as Item;
const rule = { kind: "permission", name: "Read(**/.env)", source: "", project: null, badges: [], detail: { list: "deny", off: OFF } } as unknown as Item;

test("the top line says which file is off and what that costs", () => {
  assert.equal(offLine([]), "");
  assert.equal(offLine([file(2, 14)]), "~/.claude/settings.json is turned off by an error: its 2 hooks (guards included) and 14 permission rules aren't active.");
  assert.equal(offLine([file(0, 1)]), "~/.claude/settings.json is turned off by an error: its 1 permission rule isn't active.");
  assert.equal(offLine([file(0, 0)]), "~/.claude/settings.json is turned off by an error.");
  assert.equal(offLine([file(null, null)]), "~/.claude/settings.json is turned off by an error: its hooks, guards and permission rules aren't active.");
  assert.equal(offLine([file(1, 1), file(0, 2)]), "2 settings files are turned off by an error: their 1 hook (guards included) and 3 permission rules aren't active.");
});

test("a rule in a file that is off never claims to work", () => {
  assert.equal(notActive(rule), OFF);
  assert.equal(summary(rule), "");
  assert.ok(isRed(rule) && matches(rule, "not active"));
  assert.deepEqual(offFiles([rule, file(0, 0)]).length, 1);
  assert.equal(notActive(file(1, 1)), "");
});

test("a guard in a file that is off isn't counted as on", () => {
  const g = { state: "off", problem: OFF } as GuardRow;
  assert.equal(headline([g]), "1 guard isn't active.");
  assert.deepEqual(stateLine(g), { bad: true, text: `${OFF}.` });
});

test("amber only when nothing is red", () => {
  const hook = (level: string) => ({ kind: "hook", badges: [{ level, text: "x" }], detail: {} }) as unknown as Item;
  assert.ok(!isRed(hook("warn")) && isRed(hook("error")));
});

test("a fix says what it does", () => {
  assert.equal(fixLabel({ key: "verbose", text: "", fix: "unquote", to: null }), "Take the quotes off verbose");
  assert.equal(fixLabel({ key: "permissions.alow", text: "", fix: "rename", to: "allow" }), "Rename alow to allow");
  assert.equal(fixLabel({ key: "model", text: "", fix: "remove", to: null }), "Remove model");
});

test("an MCP server's type says who it comes from", () => {
  assert.equal(scopeName("mcp", "user"), "You, in all projects");
  assert.equal(scopeName("mcp", "local"), "You, in one project");
  assert.equal(scopeName("mcp", "project"), "A project, shared");
  assert.equal(scopeName("mcp", "claude.ai"), "Synced from claude.ai");
  assert.equal(scopeName("skill", "user"), "All projects");
  assert.equal(scopeName("mcp", "new-kind"), "new-kind");
});
