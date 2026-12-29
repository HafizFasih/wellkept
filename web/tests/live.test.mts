// Run: npm test. Helpers for the open chats bell.
import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { ago, afterMiss, bellLabel, bellText, says, SOON_COPIES, soonText, tab, untestedNote, POPUPS, SOUNDS, wavProblem, afterLabel, type LiveChat } from "../src/lib/live.ts";

const c = (o: Partial<LiveChat>): LiveChat => ({
  key: "wsl:1.json", home: "wsl", home_label: "Ubuntu on WSL", chat: 1, title: "Fix login", cwd: "/home/u/app", folder: "app",
  state: "working", need: null, why: null, seconds: 5, version: "2.1.357", untested: false, soon: null, ...o,
});

test("waiting time in plain words", () => {
  assert.equal(ago(null), "");
  assert.equal(ago(0), "just now");
  assert.equal(ago(59), "just now");
  assert.equal(ago(60), "1 min");
  assert.equal(ago(3599), "59 min");
  assert.equal(ago(3600), "1 h");
  assert.equal(ago(3900), "1 h 5 min");
  assert.equal(ago(200000), "2 days");
  assert.equal(ago(86400), "1 day");
});

test("what a chat says", () => {
  assert.equal(says(c({ state: "waiting", need: "approval" })), "Needs your approval");
  assert.equal(says(c({ state: "waiting", need: "answer" })), "Needs your answer");
  assert.equal(says(c({ state: "dialog" })), "A dialog is open");
  assert.equal(says(c({})), "Working");
  assert.equal(says(c({ state: "done" })), "Done");
  assert.equal(says(c({ state: "idle" })), "Idle");
  assert.equal(says(c({ state: "unknown" })), "Status unknown");
  assert.equal(says(c({ state: "brand-new" as LiveChat["state"] })), "Status unknown");
});

test("the bell says how many chats need you", () => {
  assert.equal(bellLabel([]), "Open chats");
  assert.equal(bellLabel([c({}), c({ state: "dialog" }), c({ state: "unknown" })]), "Open chats");
  assert.equal(bellLabel([c({ state: "waiting", need: "answer" }), c({})]), "Open chats, 1 needs you");
  assert.equal(bellLabel([c({ state: "waiting" }), c({ state: "waiting" })]), "Open chats, 2 need you");
});

test("one note for all untested versions, oldest first", () => {
  assert.equal(untestedNote([c({})]), "");
  const v = (version: string) => c({ version, untested: true });
  assert.equal(untestedNote([v("2.1.1000"), v("2.1.355"), v("2.1.355"), v("2.1.353")]), "wellkept isn't tested with Claude Code 2.1.353, 2.1.355, 2.1.1000 yet");
});

test("one failed refresh keeps the list, a second one says it can't tell", () => {
  const list = [c({})];
  assert.equal(afterMiss(list, 1), list);
  assert.equal(afterMiss(list, 2), null);
  assert.equal(afterMiss(null, 1), null);
  assert.equal(afterMiss(list, 1, true), null); // no more refreshes will come: never stay on "1 needs you"
});

test("the bell widens only while a chat waits for you", () => {
  const quiet = (["working", "done", "idle", "dialog", "unknown"] as const).map((state) => c({ state }));
  assert.equal(bellText([]), "");
  assert.equal(bellText(quiet), "");
  assert.equal(bellText([...quiet, c({ state: "waiting" })]), "1 needs you");
  assert.equal(bellText([c({ state: "waiting" }), c({ state: "waiting", need: "answer" })]), "2 need you");
});

test("the tab title carries the count, whichever is set first", () => {
  const doc = { title: "wellkept" };
  (globalThis as { document?: unknown }).document = doc;
  tab.waiting(0);
  assert.equal(doc.title, "wellkept");
  tab.waiting(1);
  assert.equal(doc.title, "(1) wellkept");
  tab.page("(3) ideas · wellkept"); // a chat's own title may start like a count
  assert.equal(doc.title, "(1) (3) ideas · wellkept");
  tab.waiting(2);
  assert.equal(doc.title, "(2) (3) ideas · wellkept");
  tab.waiting(0);
  assert.equal(doc.title, "(3) ideas · wellkept");
});

test("a file that can't work is refused before it is sent", () => {
  assert.equal(wavProblem({ name: "Ding.WAV", size: 5_000_000 }), "");
  assert.match(wavProblem({ name: "ding.mp3", size: 10 }), /\.wav/);
  assert.match(wavProblem({ name: "wav", size: 10 }), /\.wav/);
  assert.match(wavProblem({ name: "ding.wav", size: 5_000_001 }), /5 MB/);
  const page = readFileSync(new URL("../src/components/PopupRow.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("up to 5 MB, </span>first 5 s") && page.includes("The first 5 seconds play."));
});

test("a chat close to being compacted says so, and doesn't count as needing you", () => {
  assert.equal(soonText(c({})), "");
  assert.equal(soonText(c({ soon: 88 })), "Will be compacted soon (88%)");
  assert.equal(bellText([c({ soon: 88 })]), "");
});

test("before a compaction there are two things to copy: saving decisions first", () => {
  assert.deepEqual(SOON_COPIES.map((x) => x.name), ["Save decisions", "/compact keep:"]);
  const [save, compact] = SOON_COPIES.map((x) => x.text);
  assert.match(save, /decisions file, add them there\. Otherwise save them as memory notes/);
  assert.doesNotMatch(save, /\n/); // a new line would send it half-typed in some terminals
  assert.equal(compact, "/compact keep: ");
});

test("the page offers exactly the popups, sounds and times the server knows", () => {
  const py = readFileSync(new URL("../../src/wellkept/prefs.py", import.meta.url), "utf8");
  const words = (s: string) => [...s.matchAll(/"([a-z0-9]+)"/g)].map((m) => m[1]);
  assert.deepEqual(SOUNDS.map(([id]) => id), words(py.match(/^SOUNDS = \((.*)\)$/m)![1]));
  const kinds = [...py.split("KINDS = {")[1].split("\n}")[0].matchAll(/^ {4}"(\w+)": /gm)].map((m) => m[1]);
  assert.deepEqual(POPUPS.flatMap((g) => g.popups.map((p) => p.kind)), kinds);
  for (const p of POPUPS.flatMap((g) => g.popups)) {
    const mine = py.split("AFTER = {")[1].split("}")[0].match(new RegExp(`"${p.kind}": \\(([^)]*)\\)`));
    assert.deepEqual([...(p.after ?? [])].sort(), mine ? words(mine[1]).map(Number).sort() : [], p.kind);
  }
});

test("a time in words", () => {
  assert.equal(afterLabel(0), "0 minutes");
  assert.equal(afterLabel(1), "1 minute");
  assert.equal(afterLabel(10), "10 minutes");
});
