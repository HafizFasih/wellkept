// The Overview: what needs you, what every new chat starts with, and old Inventory links.
import { test } from "node:test";
import assert from "node:assert/strict";
import { costs, needs, oldLink, startedLine, usedMost, verdict, type Known } from "../src/lib/overview.ts";

const item = (kind: string, name: string, more = {}) => ({ id: `wsl:${kind}:${name}`, home: "wsl", kind, scope: "user", project: null, name, source: `~/${name}`, detail: {}, badges: [], ...more }) as never;
const bad = (text: string, level = "error") => ({ badges: [{ text, level }] });
const none: Known = { items: [], homes: [], guards: null, retention: null, memory: null };
const guards = (more: object) => ({ guards: [], leaks: [], ...more }) as never;
const retention = (soon: number) => ({ homes: [{ home: "wsl", soon, paused: null, kept_soon: 0 }], shorteners: [], soon_days: 7, index: { running: false }, unread: 0 }) as never;

test("nothing found: no lines", () => {
  assert.deepEqual(needs({ ...none, items: [item("skill", "pdf")], guards: guards({}), retention: retention(0) }, "all"), []);
});

test("the same problem is one line, with the names", () => {
  const why = "AGENTS.md isn't loaded";
  const got = needs({ ...none, items: [item("start", "shop", bad(why, "warn")), item("start", "blog", bad(why, "warn")), item("skill", "pdf", bad("SKILL.md missing"))] }, "all");
  assert.deepEqual(got.map((n) => [n.tone, n.title, n.text, n.href]), [
    ["bad", "pdf", "SKILL.md missing", "/inventory/?item=wsl%3Askill%3Apdf"], // red first
    ["warn", "shop and blog", why, "/inventory/?section=attention"],
  ]);
});

test("many different problems don't fill the page", () => {
  const got = needs({ ...none, items: Array.from({ length: 9 }, (_, i) => item("skill", `s${i}`, bad(`problem ${i}`))) }, "all");
  assert.equal(got.length, 4);
  assert.equal(got[3].title, "6 more things need attention");
  const same = needs({ ...none, items: Array.from({ length: 5 }, (_, i) => item("skill", `s${i}`, bad("the same"))) }, "all");
  assert.equal(same[0].title, "s0, s1 and 3 more");
});

test("a settings file that is off comes first", () => {
  const off = item("settings", "settings.json", { ...bad("off"), detail: { off: { hooks: 2, rules: 0 } } });
  const got = needs({ ...none, items: [item("skill", "pdf", bad("SKILL.md missing")), off] }, "all");
  assert.match(got[0].title, /is turned off by an error/);
  assert.equal(got.length, 2);
});

test("guards, chats, notes, moved and old projects each lead to their own page", () => {
  const known: Known = {
    items: [],
    homes: [{ id: "wsl", gone: [{ project: "/home/user/old", chats: 0, notes: 0, servers: 0 }] }] as never,
    guards: guards({ guards: [{ home: "wsl", state: "broken" }], leaks: [{ home: "wsl", state: "not-ignored" }] }),
    retention: retention(3),
    memory: { folders: [{ id: "f", home: "wsl" }], issues: [{ folder: "f", level: "warn" }, { folder: "f", level: "info" }], moved: [{ home: "wsl" }] } as never,
  };
  const got = needs(known, "wsl");
  assert.deepEqual(got.map((n) => [n.title, n.href]), [
    ["1 guard isn't working", "/inventory/?section=guard&home=wsl"],
    ["1 .env file git doesn't ignore", "/inventory/?section=guard&home=wsl"],
    ["3 chats will be deleted within 7 days.", "/retention/"],
    ["1 problem in your notes", "/memory/?list=problems&home=wsl"],
    ["1 project was moved", "/memory/?home=wsl"],
    ["1 old project folder is gone.", ""], // opens a list here
  ]);
  assert.deepEqual(needs(known, "windows"), []);
});

test("it never says all is well before everything was looked at", () => {
  assert.equal(verdict([], 1, []), "Still looking…");
  assert.equal(verdict([], 0, []), "Nothing needs you.");
  assert.equal(verdict([{ key: "gone", tone: "", title: "x", text: "", href: "" }], 0, []), "Nothing needs you.");
  assert.equal(verdict([], 0, ["guards", "chats"]), "wellkept couldn't check your guards and chats.");
  const line = { key: "a", tone: "bad" as const, title: "x", text: "", href: "/" };
  assert.equal(verdict([line], 1, []), "");
  assert.equal(verdict([line], 0, ["guards"]), "wellkept couldn't check your guards."); // also beside other lines
});

test("what you add to every new chat, for one side", () => {
  const items = [item("skill", "a", { detail: { tokens: 300, state: "on" } }), item("skill", "b", { project: "/home/user/x", scope: "project", detail: { tokens: 900 } }), item("start", "s", { detail: { tokens: 398 } }), item("start", "p", { project: "/home/user/x", scope: "project", detail: { tokens: 5000 } })];
  const mcp = (tokens: number | null, reading: string[] = []) => ({ running: false, reading, servers: [], totals: [{ home: "wsl", tokens, unused: [], unused_tokens: 0 }] }) as never;
  assert.deepEqual(costs(items, mcp(1000), "wsl"), { mcp: 1000, skill: 300, start: 398, total: 1698 });
  assert.deepEqual(costs(items, null, "wsl"), { mcp: undefined, skill: 300, start: 398, total: undefined }); // not known yet
  assert.equal(costs(items, mcp(1000, ["wsl"]), "wsl").mcp, undefined);
  assert.deepEqual(costs(items, mcp(null), "wsl"), { mcp: null, skill: 300, start: 398, total: null }); // can't be known
});

test("the projects that used the most, three of them, and the rest", () => {
  const p = (name: string, share: number | null) => ({ home: "wsl", cwd: `/home/user/${name}`, name, share, chats: [], reasons: [], unknown: [] });
  const got = usedMost([p("a", 0.1), p("b", 0.5), p("c", 0.2), p("d", 0.15), p("e", 0.05), p("f", null)]);
  assert.deepEqual(got.top.map((x) => x.name), ["b", "c", "d"]);
  assert.ok(Math.abs(got.rest - 0.15) < 1e-9 && got.others === 2);
});

test("links to the Inventory from before it moved still work", () => {
  assert.equal(oldLink("?section=skill"), "/inventory/?section=skill");
  assert.equal(oldLink("?home=wsl&item=wsl%3Askill%3Apdf"), "/inventory/?home=wsl&item=wsl%3Askill%3Apdf");
  assert.equal(oldLink("?home=wsl"), null); // the Overview has that too
  assert.equal(oldLink(""), null);
});

test("what chats really started with, as recorded", () => {
  assert.equal(startedLine({ home: "wsl", low: 24_356, high: 77_122, chats: 22 }), "On WSL, your chats of the last 7 days really started at 24,000 to 77,000 tokens.");
  assert.equal(startedLine({ home: "windows", low: 31_400, high: 31_400, chats: 1 }), "On Windows, your one chat of the last 7 days really started at 31,000 tokens.");
  assert.equal(startedLine({ home: "wsl", low: 24_100, high: 24_300, chats: 2 }), "On WSL, your chats of the last 7 days really started at 24,000 tokens.");
  assert.equal(startedLine({ home: "wsl", low: 400, high: 24_300, chats: 2 }), "On WSL, your chats of the last 7 days really started at 400 to 24,000 tokens.");
});
