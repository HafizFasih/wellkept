// Run: npm test. Helpers for the Retention page.
process.env.TZ = "Asia/Karachi";
import { test } from "node:test";
import assert from "node:assert/strict";
import { copyState, goesNow, headline, leaves, sizeName } from "../src/lib/retention.ts";

const at = (s: string) => Date.parse(s) / 1000;
const now = at("2026-12-23T10:00:00Z"); // 15:00 local
const home = (o = {}) => ({ home: "wsl", home_label: "WSL", days: 365, source: "user", file: "~/.claude/settings.json", paused: null, last_cleanup: null, chats: 5, soon: 0, due: 0, kept_soon: 0, pinned_soon: 0, ...o });
const short = (o = {}) => ({ home: "wsl", home_label: "WSL", project: "/p", file: "/p/.claude/settings.json", days: 10, paused: null, home_days: 365, deletes: 3, kept: 0, pinned: 0, ...o });

test("when a chat leaves, by local day", () => {
  assert.equal(leaves(null, now), "Paused");
  assert.equal(leaves(now - 1, now), "Next cleanup");
  assert.equal(leaves(at("2026-12-23T18:30:00Z"), now), "Today"); // 23:30 local
  assert.equal(leaves(at("2026-12-23T19:30:00Z"), now), "Tomorrow"); // 00:30 local, the next day
  assert.equal(leaves(at("2026-12-27T10:00:00Z"), now), "In 4 days");
  assert.equal(leaves(at("2027-11-23T10:00:00Z"), now), "In 335 days");
});

test("sizes read simply", () => {
  assert.equal(sizeName(900), "1 KB");
  assert.equal(sizeName(250_000), "250 KB");
  assert.equal(sizeName(6_400_000), "6.4 MB");
  assert.equal(sizeName(247_000_000), "247 MB");
});

test("a project that shortens retention is always the headline", () => {
  const h = headline([home({ soon: 4 })], [short()]);
  assert.deepEqual(h, { tone: "bad", text: "One project's setting can delete 3 of your chats." });
});

test("two projects in one home overlap, two homes add up", () => {
  const list = [short(), short({ days: 5, deletes: 7 }), short({ home: "windows", deletes: 2 })];
  assert.equal(headline([home(), home({ home: "windows" })], list).text, "3 projects' settings can delete 9 of your chats.");
});

test("a shortener with nothing old enough yet still leads", () => {
  assert.equal(headline([home()], [short({ deletes: 0 })]).text, "One project's setting shortens how long every chat is kept.");
});

test("then chats leaving soon, then all paused, then all clear", () => {
  assert.deepEqual(headline([home({ soon: 1 })], []), { tone: "warn", text: "1 chat will be deleted within 7 days." });
  assert.equal(headline([home({ soon: 1 }), home({ soon: 2 })], []).text, "3 chats will be deleted within 7 days.");
  assert.deepEqual(headline([home({ paused: "x" })], []), { tone: "ok", text: "Cleanup is paused. No chat is being deleted." });
  assert.deepEqual(headline([home(), home({ paused: "x" })], []), { tone: "ok", text: "No chat is about to be deleted." });
});

test("no home checked, or chats still being read, is never an all-clear", () => {
  assert.deepEqual(headline([], []), { tone: "warn", text: "No Claude Code folder was found to check." });
  assert.deepEqual(headline([home()], [], 7, true), { tone: "warn", text: "Still reading your chats." });
  assert.equal(headline([home({ soon: 2 })], [], 7, true).text, "2 chats will be deleted within 7 days.");
});

test("chats wellkept keeps aren't counted as chats you lose", () => {
  assert.equal(headline([home({ soon: 2, kept_soon: 1 })], []).text, "2 chats will be deleted within 7 days.");
  assert.deepEqual(headline([home({ kept_soon: 1 })], []), { tone: "ok", text: "No chat is about to be lost." });
});

test("a fresh copy is good news, a stale one a warning", () => {
  assert.equal(copyState({ copied_at: 0, size: 1, changed_since: false }), "fresh");
  assert.equal(copyState({ copied_at: 0, size: 1, changed_since: true }), "stale");
  assert.equal(copyState(null), null);
});

test("a shortener says what would go right now, kept chats included", () => {
  assert.equal(goesNow(short({ deletes: 0 })), "No chat is old enough yet");
  assert.equal(goesNow(short({ deletes: 1 })), "1 chat is old enough to go right now");
  assert.equal(goesNow(short({ deletes: 3, pinned: 2 })), "3 chats are old enough to go right now, 2 of them pinned");
  assert.equal(goesNow(short({ deletes: 0, kept: 1 })), "1 chat is old enough to go right now, but wellkept keeps a copy you can restore");
  assert.equal(goesNow(short({ deletes: 3, kept: 2 })), "3 chats are old enough to go right now, plus 2 that wellkept keeps a copy of");
});

test("a chat Claude Code never deletes isn't called paused", () => {
  assert.equal(leaves(null, now, true), "Never");
  assert.equal(leaves(null, now, false), "Paused");
});
