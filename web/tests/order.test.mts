// "Most tokens | By place | Latest | A–Z" above an Inventory table.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { arrange, changedLine, orderOf, ordersFor, sorted, usedLine } from "../src/lib/order.ts";

const item = (name: string, more: object = {}) => ({ kind: "plugin", name, badges: [], changed: null, detail: {}, ...more }) as never;
const names = (l: { name: string }[]) => l.map((i) => i.name);

test("each section has the orders that make sense there; the first is what it had before", () => {
  for (const k of ["mcp", "skill", "agent", "instructions", "start"]) assert.deepEqual(ordersFor(k), ["tokens", "latest", "name"], k);
  for (const k of ["plugin", "guard", "command", "memory", "settings"]) assert.deepEqual(ordersFor(k), ["place", "latest", "name"], k);
  for (const k of ["hook", "permission"]) assert.deepEqual(ordersFor(k), ["place", "name"], k); // they share a file, so no date of their own
  assert.deepEqual(ordersFor("attention"), []);
});

test("a choice goes along to other sections, and gives way where it isn't there", () => {
  assert.equal(orderOf("skill", "latest"), "latest");
  assert.equal(orderOf("hook", "latest"), "place");
  assert.equal(orderOf("memory", "tokens"), "place");
  assert.equal(orderOf("mcp", "rubbish"), "tokens");
  assert.equal(orderOf("attention", "latest"), "");
});

test("latest: newest first, the ones without a date last, by name", () => {
  const l = [item("z"), item("a"), item("old", { changed: 10 }), item("new", { changed: 20 })];
  assert.deepEqual(names(sorted(l, "latest", (i) => (i.changed ? i.changed * 1000 : null))), ["new", "old", "a", "z"]);
});

test("A–Z goes by the name you see, also for hooks", () => {
  const hook = (script: string) => item("PreToolUse · Bash", { kind: "hook", detail: { event: "PreToolUse", script, type: "command" } });
  assert.deepEqual(sorted([hook("b.sh"), hook("a.sh")], "name", () => null).map((i: { detail: { script: string } }) => i.detail.script), ["a.sh", "b.sh"]);
  assert.deepEqual(names(sorted([item("skill10"), item("Skill2"), item("apple")], "name", () => null)), ["apple", "Skill2", "skill10"]);
});

test("the date is said in words", () => {
  const now = new Date(2026, 11, 28, 12);
  const at = (y: number, m: number, d: number) => new Date(y, m, d, 9).getTime();
  assert.equal(changedLine("skill", at(2026, 11, 28), now), "Changed today");
  assert.match(changedLine("skill", at(2026, 11, 24), now), /^Changed .*24/);
  assert.match(changedLine("skill", at(2025, 11, 24), now), /2025/);
  assert.match(changedLine("plugin", at(2026, 11, 24), now), /^Updated /);
  assert.equal(changedLine("skill", null, now), "Date not known");
  assert.equal(changedLine("mcp", at(2026, 11, 24), now), ""); // it has a column for that
});

test("the other pages have their own choices, today's order first", () => {
  assert.deepEqual(ordersFor("chats"), ["latest", "messages", "name"]);
  assert.deepEqual(ordersFor("hits"), ["match", "latest"]);
  assert.deepEqual(ordersFor("notes"), ["latest", "name"]);
  assert.deepEqual(ordersFor("usage"), ["usage", "latest", "name"]);
  assert.deepEqual(ordersFor("retention"), ["soon", "size", "latest", "name"]);
  assert.deepEqual(ordersFor("trash"), ["latest", "size", "name"]);
  assert.equal(orderOf("hits", "messages"), "match"); // chosen in the list, then searched
});

test("any list: by date, by size, by name; its own order stays as it came", () => {
  const l = [{ n: "b", s: 1, t: 5 }, { n: "c", s: 3, t: null }, { n: "A", s: 2, t: 9 }];
  const by = { name: (x: (typeof l)[0]) => x.n, when: (x: (typeof l)[0]) => x.t, size: (x: (typeof l)[0]) => x.s };
  const got = (o: never) => arrange(l, o, by).map((x) => x.n).join("");
  assert.equal(got("latest" as never), "Abc");
  assert.equal(got("size" as never), "cAb");
  assert.equal(got("name" as never), "Abc");
  for (const o of ["usage", "soon", "match", "messages", ""]) assert.equal(got(o as never), "bcA", o);
  assert.equal(l.map((x) => x.n).join(""), "bcA"); // the list itself isn't changed
});

test("a chat's last use in words", () => {
  const now = new Date(2026, 11, 28, 12);
  assert.equal(usedLine(new Date(2026, 11, 28, 9).toISOString(), now), "last used today");
  assert.match(usedLine(new Date(2026, 11, 24, 9).toISOString(), now), /^last used .*24/);
});

test("every page with a list has the one switch, and keeps the choice in its address", () => {
  for (const f of ["inventory/Inventory", "chats/page", "memory/page", "usage/page", "retention/page", "trash/page"]) {
    const src = readFileSync(new URL(`../src/app/${f}.tsx`, import.meta.url), "utf8");
    assert.match(src, /from "@\/components\/OrderSwitch"/, f);
    assert.match(src, /"sort"/, f);
  }
});

test("on a phone the number a chat list is sorted by is there, though its column isn't", () => {
  const src = readFileSync(new URL("../src/app/chats/page.tsx", import.meta.url), "utf8");
  assert.match(src, /byMessages && <span className="[^"]*sm:hidden/);
});

test("on the Usage page the switch stands beside the list's heading, not up with the filters", () => {
  const src = readFileSync(new URL("../src/app/usage/page.tsx", import.meta.url), "utf8");
  assert.ok(!src.split("const filters = (")[1].split("\n  );")[0].includes("OrderSwitch"));
  assert.equal(src.match(/<OrderSwitch/g)?.length, 1);
  assert.equal(src.match(/sorter=\{/g)?.length, 3); // each of its lists; in a search only the first one gets it
});
