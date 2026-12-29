import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addsLine, chatCost, costliestFirst, costPhone, emptyMemory, leftOut, scopeName, skillState, skillWhere, status, summary } from "../src/lib/describe.ts";

const s = (detail: object, more = {}) => ({ kind: "skill", scope: "user", project: null, detail, ...more }) as never;

test("a skill's state in plain words", () => {
  assert.equal(skillState(s({ state: "on" })), "");
  assert.equal(skillState(s({ state: "off" })), "Off");
  assert.equal(skillState(s({ state: "user-invocable-only" })), "Only when you type it");
  assert.equal(skillState(s({ state: "name-only" })), "Claude sees only its name");
  assert.equal(skillState(s({})), ""); // from a plugin
  assert.equal(skillState({ kind: "agent", detail: { state: "off" } } as never), "");
});

test("the dialog says where it counts", () => {
  assert.equal(skillWhere(s({}, { home: "wsl" })), "In all your projects on WSL,");
  assert.equal(skillWhere(s({}, { home: "windows" })), "In all your projects on Windows,");
  assert.equal(skillWhere(s({}, { home: "wsl", project: "/home/user/shop", scope: "project" })), "In the project shop, and only for you,");
});

const plugin = (detail: object) => ({ kind: "plugin", detail }) as never;

test("the Status column says something for every skill and plugin", () => {
  assert.deepEqual(status(s({ state: "on" })), { text: "On", on: true });
  assert.deepEqual(status(s({ state: "off" })), { text: "Off", on: false });
  assert.equal(status(s({ state: "name-only" })).text, "Claude sees only its name");
  assert.equal(status(s({ state: "on", typed: true })).text, "Only when you type it"); // its own file says so
  assert.equal(status(s({ state: "off", typed: true })).text, "Off");
  assert.equal(status(s({ plugin: "a@b", plugin_on: true })).text, "With its plugin");
  assert.equal(status(s({ plugin: "a@b", plugin_on: null })).text, "With its plugin");
  assert.deepEqual(status(s({ plugin: "a@b", plugin_on: false })), { text: "Off with its plugin", on: false });
  assert.deepEqual(status(plugin({ enabled: true, installs: [] })), { text: "On", on: true });
  assert.deepEqual(status(plugin({ enabled: false, installs: [] })), { text: "Off", on: false });
  assert.deepEqual(status(plugin({ enabled: true, off: "its file is turned off" })), { text: "Off", on: false });
  assert.equal(status(plugin({ enabled: null, installs: [{ scope: "local", project: "/home/user/shop" }] })).text, "In some projects");
  assert.equal(status(plugin({ enabled: null, installs: [{ scope: "user", project: null }] })).text, "Not set"); // nothing says
});

test("tokens per chat: nothing for one that is off, a plain 0 for one Claude never hears of", () => {
  assert.equal(chatCost(s({ state: "on", tokens: 243 })), "≈ 240");
  assert.equal(chatCost(s({ state: "off", tokens: 0 })), "");
  assert.equal(chatCost(s({ state: "user-invocable-only", tokens: 0 })), "0");
  assert.equal(chatCost(s({ state: "on", tokens: null })), "Not known");
});

test("what all of them add, for one side", () => {
  const all = [s({ tokens: 1500 }), s({ tokens: 520 }), s({ tokens: 0 }), s({ tokens: null })];
  assert.equal(addsLine(all, "skills", "WSL"), "Your skills add ≈ 2,000 tokens to every new chat on WSL.");
  assert.equal(addsLine([s({ tokens: 0 })], "skills", "WSL"), "");
});

const agent = (detail: object, badges: object[] = []) => ({ kind: "agent", name: "helper", scope: "user", project: null, badges, detail: { skipped: false, state: "on", tokens: 88, ...detail } }) as unknown as Item;

test("an agent has a status like a skill", () => {
  assert.deepEqual(status(agent({})), { text: "On", on: true });
  assert.deepEqual(status(agent({ state: "off", tokens: 0 })), { text: "Off", on: false });
  assert.deepEqual(status(agent({ skipped: true, state: undefined, tokens: 0 }, [{ level: "error", text: "Claude Code skips this agent" }])), { text: "Skipped", on: null, bad: true });
  assert.deepEqual(status(agent({ skipped: true, state: undefined, tokens: 0 })), { text: "Skipped", on: null }); // notes beside the agents: nothing is wrong
  assert.deepEqual(status(agent({ plugin: "kit", plugin_on: false, tokens: 0 })), { text: "Off with its plugin", on: false });
  assert.deepEqual(status(agent({ plugin: "kit", plugin_on: true })), { text: "On", on: true }); // unlike a plugin's skill, it has its own switch
  assert.deepEqual(status(agent({ plugin: "kit", plugin_on: null })), { text: "With its plugin", on: null });
  assert.deepEqual(status(agent({ plugin: "kit", plugin_on: true, state: "off" })), { text: "Off", on: false });
});

test("tokens per chat of agents and instruction files", () => {
  assert.equal(chatCost(agent({})), "≈ 88");
  assert.equal(chatCost(agent({ state: "off", tokens: 0 })), "");
  assert.equal(chatCost(agent({ skipped: true, tokens: 0 })), "0");
  const file = (load: string | null, tokens: number | null) => ({ kind: "instructions", name: "CLAUDE.md", badges: [], detail: { load, tokens } }) as unknown as Item;
  assert.equal(chatCost(file("yes", 1234)), "≈ 1,200");
  assert.equal(chatCost(file("no", 0)), "Not loaded");
  assert.equal(chatCost(file("later", 0)), "Only for some files");
  assert.equal(chatCost(file("twin", 0)), "Counted once");
  assert.equal(chatCost(file(null, null)), "Not known");
  assert.deepEqual([file("yes", 1234), file("no", 0), file(null, null)].map(costPhone), ["≈ 1,200 tokens per chat", "Not loaded", "Tokens not known"]);
  assert.equal(addsLine([file("yes", 500), file("no", 0)], "instruction files", "Windows"), "Your instruction files add ≈ 500 tokens to every new chat on Windows.");
  assert.deepEqual(costliestFirst([file("no", 0), file("yes", 5)]).map((i) => i.detail.load), ["yes", "no"]);
});

test("What loads: tokens in their own column, and which projects leave something out", () => {
  const start = (detail: object) => ({ kind: "start", name: "shop", scope: "project", badges: [], detail: { files: [{}, {}], dropped: [], ignored: [], later: [], tokens: 5212, ...detail } }) as unknown as Item;
  assert.equal(summary(start({})), "2 files"); // the number is in the column
  assert.equal(summary(start({ files: [{}] })), "1 file");
  assert.equal(chatCost(start({})), "≈ 5,200");
  assert.equal(costPhone(start({})), "≈ 5,200 tokens per chat");
  const none = start({ files: [], tokens: 0 });
  assert.deepEqual([summary(none), chatCost(none)], ["No instruction files load", "0"]);
  assert.equal(leftOut(start({ later: [{}] })), false); // a rule for certain files isn't left out
  assert.equal(leftOut(start({ ignored: [{}] })), true);
  assert.equal(leftOut(start({ dropped: [{}] })), true);
});

test("memory folders: yours alone, and an index is only missed when there are notes", () => {
  const mem = (files: number, has_index: boolean) => summary({ kind: "memory", detail: { files, has_index } } as unknown as Item);
  assert.deepEqual([mem(2, true), mem(1, false), mem(0, true)], ["2 notes", "1 note, no MEMORY.md index", "No notes, only a MEMORY.md"]);
  assert.equal(scopeName("memory", "project"), "One project"); // on this computer only
  assert.equal(scopeName("agent", "project"), "One project, shared");
  assert.equal(emptyMemory([{ empty_memory: 9 }, { empty_memory: 5 }]), "14 empty memory folders not shown.");
  assert.equal(emptyMemory([{ empty_memory: 1 }]), "1 empty memory folder not shown.");
  assert.equal(emptyMemory([{ empty_memory: 0 }]), "");
});

test("an open filter list is no wider than its button on a phone", () => {
  assert.match(readFileSync(new URL("../src/components/Picker.tsx", import.meta.url), "utf8"), /w-\[24rem\] [^"]*max-\[760px\]:w-full/);
});
