// Run: npm test. The Guards section of the Inventory.
import { test } from "node:test";
import assert from "node:assert/strict";
import { matches, notActive, status, summary } from "../src/lib/describe.ts";
import { hasSwitch } from "../src/lib/where.ts";
import { asItem, costLine, headline, leakLine, splitStop, switchTo, stateLine, whatItDoes } from "../src/lib/guards.ts";
import type { GuardRow } from "../src/lib/guards.ts";

const g = (state: GuardRow["state"], problem: string | null = null, kind = "env") => ({ state, problem, kind, stop: ["npm"], tools: ["Bash"], cost_ms: 8 }) as unknown as GuardRow;

test("the headline never counts a guard that doesn't work as on", () => {
  assert.equal(headline([]), "No guards yet.");
  assert.equal(headline([g("ok")]), "1 guard is on.");
  assert.equal(headline([g("ok"), g("ok")]), "2 guards are on.");
  assert.equal(headline([g("ok"), g("broken", "script missing")]), "1 guard is on, 1 isn't working.");
  assert.equal(headline([g("broken", "x"), g("broken", "x")]), "2 guards aren't working.");
  assert.equal(headline([g("ok"), g("unknown", "x")]), "1 guard is on, 1 couldn't be checked.");
});

test("a broken guard says so and why", () => {
  assert.deepEqual(stateLine(g("ok")), null);
  assert.deepEqual(stateLine(g("broken", "script missing")), { bad: true, text: "Not working: script missing. Remove it and make it again." });
  assert.equal(stateLine(g("broken", "hooks are turned off (disableAllHooks in ~/.claude/settings.json)"))?.text, "Not working: hooks are turned off (disableAllHooks in ~/.claude/settings.json).");
  assert.equal(stateLine(g("broken", "Git for Windows is gone, and the guard needs its shell"))?.text, "Not working: Git for Windows is gone, and the guard needs its shell.");
  assert.deepEqual(stateLine(g("unknown", "wellkept couldn't try it from here")), { bad: false, text: "Not checked: wellkept couldn't try it from here." });
});

test("the cost names the tools it runs for", () => {
  assert.equal(costLine(8, ["Bash"]), "about 8 ms on every Bash command");
  assert.equal(costLine(80, ["Bash", "PowerShell"]), "about 80 ms on every Bash and PowerShell command");
});

test("several commands are written with commas", () => {
  assert.deepEqual(splitStop("npm, npx ,, git add -A "), ["npm", "npx", "git add -A"]);
  assert.deepEqual(splitStop("  "), []);
});

test("what a guard does, in words", () => {
  assert.equal(whatItDoes(g("ok")), "Claude can't print or commit .env files. Loading one still works.");
  assert.equal(whatItDoes(g("ok", null, "command")), "Claude can't run npm.");
  assert.equal(whatItDoes({ ...g("ok", null, "command"), stop: ["npm", "npx", "pip"] }), "Claude can't run npm, npx or pip.");
  assert.equal(whatItDoes(g("broken", "script missing", "unknown")), "");
});

test("an open .env file says what would happen", () => {
  const l = { home: "wsl", home_label: "WSL", project: "/home/u/pos", file: "web/.env" };
  assert.deepEqual(leakLine({ ...l, state: "not-ignored" }), { bad: true, text: "git doesn't ignore it, so git add . would take it.", fix: "web/.env" });
  assert.deepEqual(leakLine({ ...l, state: "in-git" }), { bad: false, text: "is already in git.", fix: null });
});

const row = (state: GuardRow["state"], more: object = {}) => ({ ...g(state, state === "ok" ? null : "script missing"), id: "wsl:guard:1", home: "wsl", project: null, file: "~/.claude/settings.json", name: "npm", say: "Use pnpm.", script: "wellkept-npm-0a1b2c.sh", stale: false, ...more }) as GuardRow;

test("a guard is an item like any other, so it gets the same table, switch and page", () => {
  const i = asItem(row("ok"));
  assert.deepEqual([i.id, i.kind, i.scope, i.name, i.source, i.badges], ["wsl:guard:1", "guard", "user", "npm", "~/.claude/settings.json", []]);
  assert.equal(asItem(row("ok", { project: "/home/user/shop", file: "~/shop/.claude/settings.local.json" })).scope, "local");
  assert.equal(asItem(row("ok", { project: "/home/user/shop", file: "~/shop/.claude/settings.json" })).scope, "project");
  assert.equal(asItem(row("broken", { file: null })).scope, "elsewhere"); // a script no settings file uses
  assert.deepEqual([i.can_edit, i.can_delete, i.can_read, i.can_reveal, i.actions], [false, false, false, false, []]); // Remove and Update are the guard's own
  for (const q of ["npm", "use pnpm", "wellkept-npm"]) assert.ok(matches(i, q), q);
  const all = [i, asItem(row("ok", { id: "2", project: "/home/user/shop", file: "~/shop/.claude/settings.local.json" }))];
  assert.equal(hasSwitch("guard", all.length), true);
});

test("its status never says On when it isn't sure", () => {
  assert.deepEqual(status(asItem(row("ok"))), { text: "On", on: true });
  assert.deepEqual(status(asItem(row("broken"))), { text: "Not working", on: null, bad: true });
  assert.deepEqual(status(asItem(row("off"))), { text: "Not active", on: null, bad: true });
  assert.deepEqual(status(asItem(row("paused"))), { text: "Off", on: false });
  assert.deepEqual([asItem(row("paused")).badges, notActive(asItem(row("paused")))], [[], ""]); // the user's choice, not a problem
  assert.deepEqual(status(asItem(row("unknown"))), { text: "Not checked", on: null });
  assert.equal(asItem(row("broken")).badges[0].text, "Not working: script missing. Remove it and make it again.");
  assert.equal(notActive(asItem(row("off"))), "script missing"); // its settings file is the one thing to fix
  assert.deepEqual(asItem(row("off")).badges, []);
  assert.match((asItem(row("unknown")).detail.notes as string[])[0], /^Not checked: script missing\.$/);
  assert.match(summary(asItem(row("ok", { stale: true }))), /older wellkept/);
});

test("a guard you turned off is counted apart, and only a guard that can be switched gets the button", () => {
  assert.equal(headline([row("ok"), row("paused")]), "1 guard is on, 1 is off.");
  assert.equal(headline([row("paused"), row("paused")]), "2 guards are off.");
  assert.deepEqual((["ok", "unknown", "paused", "broken", "off"] as const).map((s) => switchTo(row(s))), ["off", "off", "on", null, null]);
  assert.equal(switchTo(row("unknown", { file: null })), null); // no settings entry to change
});
