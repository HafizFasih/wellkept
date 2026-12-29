// Run: npm test. What hooks did and how long they take.
import { test } from "node:test";
import assert from "node:assert/strict";
import { chatLink, otherLine, programLine, speedLine, speedWhy, stopped, stoppedShort, stopTime } from "../src/lib/hooks.ts";
import type { Block, Speed } from "../src/lib/hooks.ts";

const b = (script: string | null, n: number, home = "wsl", last = "2026-12-25T09:57:32.783Z"): Block => ({ home, script, n, last, session: "s1", all: [{ at: last, session: "s1", title: "A chat" }] });
const speed = (x: Partial<Speed>): Speed => ({ ms: 81, runs: 201, min: 35, max: 277, timeouts: 0, every_run: false, program: null, start_ms: null, shared: false, ...x });
const now = new Date("2026-12-25T12:00:00Z");

test("a guard finds its own blocks, by home and script", () => {
  const all = [b("a.sh", 2), b("a.sh", 5, "windows"), b(null, 3)];
  assert.equal(stopped(all, { home: "windows", script: "a.sh" })?.n, 5);
  assert.equal(stopped(all, { home: "wsl", script: "b.sh" }), undefined);
});

test("a count says when it last happened", () => {
  assert.match(stoppedShort(b("a.sh", 1), now), /^1, last today$/);
  assert.match(stoppedShort(b("a.sh", 3, "wsl", "2026-12-01T09:00:00Z"), now), /^3, last (.*\D)?1(\D|$)/);
  assert.equal(stoppedShort(undefined, now), "Nothing yet");
});

test("each stop has its time, and its year when that isn't this one", () => {
  assert.match(stopTime("2026-12-01T09:00:00Z", now), /\d:\d\d/);
  assert.doesNotMatch(stopTime("2026-12-01T09:00:00Z", now), /2026/);
  assert.match(stopTime("2025-12-01T09:00:00Z", now), /2025/);
});

test("blocks by other hooks and by guards that are gone are one quiet line", () => {
  const guards = [{ home: "wsl", script: "a.sh" }];
  assert.equal(otherLine([b("a.sh", 2)], guards), "");
  assert.equal(otherLine([b(null, 3)], guards), "Hooks that aren't guards stopped Claude 3 times. Claude Code doesn't always record which one.");
  assert.equal(otherLine([b(null, 1)], guards), "Hooks that aren't guards stopped Claude once. Claude Code doesn't always record which one.");
  assert.equal(otherLine([b("old.sh", 1), b("a.sh", 2, "windows")], guards), "Guards that are gone stopped 3 commands.");
});

test("a recorded speed always comes with why it may be slower than usual", () => {
  assert.equal(speedLine(speed({})), "81 ms");
  assert.match(speedWhy(speed({})), /^The middle of 201 runs \(35 to 277 ms\)\. Claude Code saves a time only when a hook prints something/);
  assert.match(speedWhy(speed({})), /normal runs may be faster/);
  assert.match(speedWhy(speed({ runs: 1, min: 81, max: 81 })), /^One run\. Claude Code saves/);
  assert.match(speedWhy(speed({ timeouts: 2 })), /2 of them hit the time limit/);
});

test("a Stop hook is timed every time, so it doesn't claim otherwise", () => {
  assert.equal(speedWhy(speed({ every_run: true, runs: 2, min: 100, max: 104 })), "The middle of 2 runs (100 to 104 ms). Claude Code times every run of a Stop hook.");
});

test("no record says so, with what the program alone takes", () => {
  const none = speed({ ms: null, runs: 0, min: null, max: null, program: "Python", start_ms: 23 });
  assert.equal(speedLine(none), "Not timed");
  assert.match(speedWhy(none), /^Claude Code saves a time only when a hook prints something/);
  assert.equal(programLine(none), "Starting Python alone takes about 23 ms here, before the hook does anything.");
  assert.equal(programLine(speed({ program: "Python", start_ms: null })), "");
});

test("two plugins that name their hook the same way get no time, and it says why", () => {
  const s = speed({ ms: null, runs: 0, shared: true });
  assert.equal(speedLine(s), "Not timed");
  assert.equal(speedWhy(s), "Another plugin has a hook with the same command, so wellkept can't tell whose times are whose.");
});

test("the link to a chat uses the name Claude Code gave it, which stays the same", () => {
  assert.equal(chatLink({ ...b("a.sh", 1, "wsl:Ubuntu"), session: "s 1" }), "/chat/?home=wsl%3AUbuntu&session=s+1");
});
