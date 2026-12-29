// Run: npm test. The week picker of the Versions page: days are "2026-12-21", a week is its Monday.
process.env.TZ = "America/New_York"; // has summer time: a week there can be 167 or 169 hours long
import { test } from "node:test";
import assert from "node:assert/strict";
import { mondayOf, monthOf, monthWeeks, plus, step, weekFrom, weekName, weeksWith } from "../src/lib/week.ts";

test("a week runs from Monday to Sunday", () => {
  for (const d of ["2026-12-21", "2026-12-24", "2026-12-27"]) assert.equal(mondayOf(d), "2026-12-21");
  assert.equal(mondayOf("2027-01-01"), "2026-12-28");
  assert.equal(plus("2026-12-28", 6), "2027-01-03");
  assert.equal(plus("2026-10-26", 7), "2026-11-02"); // the clocks change in between
  assert.equal(plus("2026-03-09", -7), "2026-03-02");
});

test("a month shows every week that touches it", () => {
  const w = monthWeeks("2026-12");
  assert.deepEqual(w.map((x) => x[0]), ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28"]);
  assert.ok(w.every((x) => x.length === 7));
  assert.equal(w.at(-1)!.at(-1), "2027-01-03");
  assert.equal(monthWeeks("2027-02").length, 4); // February 2027 starts on a Monday
  assert.equal(monthOf("2026-12", 1), "2027-01");
  assert.equal(monthOf("2027-01", -1), "2026-12");
});

test("a week's name says no more than needed", () => {
  assert.equal(weekName("2026-12-21", "2026-12-28", "en-US"), "Dec 21 – 27");
  assert.equal(weekName("2026-11-30", "2026-12-28", "en-US"), "Nov 30 – Dec 6");
  assert.equal(weekName("2025-12-29", "2026-12-28", "en-US"), "Dec 29, 2025 – Jan 4, 2026");
  assert.equal(weekName("2025-12-01", "2026-12-28", "en-US"), "Dec 1 – 7, 2025");
  assert.equal(weekName("2026-12-28", "2026-12-30", "en-US"), "Dec 28 – Jan 3"); // this week
  assert.equal(weekName("2026-12-21", "2026-12-28", "en-GB"), "21 – 27 Dec");
});

test("only weeks with chats can be picked, and always this one", () => {
  const w = weeksWith(["2026-12-24", "2026-12-21", "2026-12-04"], "2026-12-28");
  assert.deepEqual(w, ["2026-11-30", "2026-12-21", "2026-12-28"]);
  assert.equal(step(w, "2026-12-21", -1), "2026-11-30"); // over the empty weeks
  assert.equal(step(w, "2026-12-21", 1), "2026-12-28");
  assert.equal(step(w, "2026-12-28", 1), null);
  assert.equal(step(w, "2026-11-30", -1), null);
  assert.equal(step(w, "2026-12-14", -1), "2026-11-30"); // this side has no chats in the week shown
});

test("the week in the address: any day of it, and nonsense is this week", () => {
  const today = "2026-12-28";
  assert.equal(weekFrom("2026-12-24", today), "2026-12-21");
  for (const bad of [null, "", "last", "2026-13-40", "2026-02-31", "2027-06-01", "2026-12-24T10:00"]) assert.equal(weekFrom(bad, today), "2026-12-28", String(bad));
});
