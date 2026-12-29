// Run: npm test. Helpers for the Versions page.
process.env.TZ = "Asia/Karachi"; // UTC+5, no DST: the day a reply belongs to is the user's local day
import { test } from "node:test";
import assert from "node:assert/strict";
import { cacheName, dateOf, days, events, headline, modelName, SETTINGS, startLine, why, type WatchChange, type WatchUpdate } from "../src/lib/watch.ts";

const h = (home: string, hour: string, n: number, v: Partial<Record<string, string | null>> = {}) => ({
  home,
  home_label: home === "windows" ? "Windows" : "Ubuntu on WSL",
  hour,
  n,
  version: "2.1.353",
  requested_model: "claude-opus-5-5",
  model: "claude-opus-5-5",
  effort: "medium",
  cache: "1h",
  advisor: "claude-opus-5-5",
  ...v,
});

test("model ids read as plain names", () => {
  assert.equal(modelName("claude-opus-5-5"), "Opus 5.5");
  assert.equal(modelName("claude-sonnet-5-6[1m]"), "Sonnet 5.6 (1M context)");
  assert.equal(modelName("claude-haiku-5-5-20261101"), "Haiku 5.5");
  assert.equal(modelName("claude-sonnet-4-20250514"), "Sonnet 4"); // review finding: the date isn't a minor version
  assert.equal(modelName("claude-opus-4-1-20250805"), "Opus 4.1");
  assert.equal(modelName("claude-opus-5[1m]"), "Opus 5 (1M context)");
  assert.equal(modelName("opus"), "opus");
  assert.equal(modelName(null), "Not recorded");
});

test("cache times read as words", () => {
  assert.equal(cacheName("1h"), "1 hour");
  assert.equal(cacheName("5m"), "5 minutes");
  assert.equal(cacheName("30s"), "30s");
  assert.equal(cacheName(null), "Not recorded");
});

test("hours group into the user's local day, newest first, per home", () => {
  const rows = days([h("wsl", "2026-12-21T20", 3), h("wsl", "2026-12-21T18", 2), h("windows", "2026-12-21T10", 1)]);
  // 20:00 UTC is 01:00 on the 22nd in UTC+5; 18:00 UTC is 23:00 on the 21st.
  assert.deepEqual(
    rows.map((r) => [r.day, r.home, r.n]),
    [["2026-12-22", "wsl", 3], ["2026-12-21", "wsl", 2], ["2026-12-21", "windows", 1]],
  );
});

test("a day lists every value used, most replies first", () => {
  const [d] = days([h("wsl", "2026-12-22T09", 2), h("wsl", "2026-12-22T10", 7, { version: "2.1.355", advisor: "claude-opus-5-6" })]);
  assert.deepEqual(d.values.version, ["2.1.355", "2.1.353"]);
  assert.deepEqual(d.values.advisor, ["claude-opus-5-6", "claude-opus-5-5"]);
  assert.equal(d.n, 9);
});

test("only values new since that home's day before are marked; missing values never count", () => {
  const rows = days([
    h("wsl", "2026-12-20T09", 1, { version: "2.1.345", advisor: null }),
    h("windows", "2026-12-21T09", 1, { effort: "high" }), // another home doesn't count
    h("wsl", "2026-12-21T09", 1, { version: "2.1.347" }),
    h("wsl", "2026-12-21T10", 1, { version: "2.1.345" }),
    h("wsl", "2026-12-22T09", 1, { version: "2.1.345" }),
    h("wsl", "2026-12-22T10", 1, { version: "2.1.355", advisor: "claude-opus-5-6" }),
  ]);
  const by = Object.fromEntries(rows.map((r) => [`${r.home} ${r.day}`, Object.fromEntries(Object.entries(r.fresh).filter(([, v]) => v.size).map(([k, v]) => [k, [...v].sort()]))]));
  assert.deepEqual(by["wsl 2026-12-22"], { version: ["2.1.355"], advisor: ["claude-opus-5-6"] }); // 2.1.345 was used the day before
  assert.deepEqual(by["wsl 2026-12-21"], { version: ["2.1.347"] }); // advisor went from not recorded to a value: not a change
  assert.deepEqual(by["wsl 2026-12-20"], {}); // the first day has nothing to compare with
  assert.deepEqual(by["windows 2026-12-21"], {});
});

// --- what changed ------------------------------------------------------------------------------

const change = (home: string, field: string, from: string, to: string, at: string, more = {}) => ({
  home, home_label: home, field, label: field, kind: "new", from, to, at, version: "2.1.357", update: "2.1.357", chat: { id: 1, title: "T" }, mixed_until: null, ...more,
}) as never as WatchChange;
const update = (home: string, from: string, to: string, at: string) => ({ home, home_label: home, from, to, at }) as WatchUpdate;
const NOW = new Date("2026-12-28T15:00:00Z").getTime();

test("one line per change, with both sides together", () => {
  const all = events(
    [
      change("wsl", "advisor", "claude-opus-5-5", "claude-opus-5-6", "2026-12-22T14:00:00Z"),
      change("windows", "advisor", "claude-opus-5-5", "claude-opus-5-6", "2026-12-24T16:00:00Z"),
      change("wsl", "effort", "medium", "high", "2026-12-01T10:00:00Z", { update: null }),
      change("windows", "effort", "medium", "high", "2026-12-20T10:00:00Z", { update: null }), // weeks later: another decision
    ],
    [update("wsl", "2.1.355", "2.1.357", "2026-12-23T09:00:00Z"), update("windows", "2.1.354", "2.1.357", "2026-12-24T16:00:00Z")],
  );
  assert.deepEqual(all.map((e) => [e.kind, e.field, e.at.slice(0, 10), e.homes]), [
    ["update", "version", "2026-12-23", ["wsl", "windows"]],
    ["setting", "advisor", "2026-12-22", ["wsl", "windows"]],
    ["setting", "effort", "2026-12-20", ["windows"]],
    ["setting", "effort", "2026-12-01", ["wsl"]],
  ]);
  assert.equal(all[0].from, null); // the sides came from different versions
  assert.equal(all[1].list.length, 2);
});

test("a change there and back again is two lines", () => {
  const all = events([change("wsl", "effort", "medium", "high", "2026-12-20T10:00:00Z"), change("wsl", "effort", "high", "medium", "2026-12-22T10:00:00Z"), change("wsl", "effort", "medium", "high", "2026-12-24T10:00:00Z")], []);
  assert.equal(all.length, 3);
});

test("the heading answers: did something change?", () => {
  const model = (at: string) => events([change("wsl", "requested_model", "claude-opus-5-5", "claude-opus-5-6", at)], []);
  assert.equal(headline(model("2026-12-28T08:00:00Z"), NOW).text, "Model changed today.");
  assert.equal(headline(model("2026-12-27T08:00:00Z"), NOW).text, "Model changed yesterday.");
  assert.equal(headline(model("2026-12-24T16:32:00Z"), NOW).text, "No setting changed in the last 3 days.");
  assert.equal(headline([], NOW).text, "No setting has changed.");
  const both = events([change("wsl", "requested_model", "a", "b", "2026-12-28T08:00:00Z"), change("wsl", "effort", "low", "high", "2026-12-28T09:00:00Z")], []);
  assert.equal(headline(both, NOW).text, "2 settings changed today.");
  assert.equal(headline(events([], [update("wsl", "1", "2", "2026-12-28T08:00:00Z")]), NOW).text, "No setting has changed."); // an update is normal
  const other = events([change("wsl", "model", "claude-opus-5-6", "claude-sonnet-5-6", "2026-12-26T08:00:00Z", { kind: "mismatch", count: 2, until: "2026-12-26T09:00:00Z" })], []);
  assert.deepEqual(headline(other, NOW), { tone: "warn", text: "Another model answered you." });
  assert.equal(headline(other, NOW + 30 * 86_400_000).tone, "ok"); // weeks ago: history
});

test("what new chats start with, in one sentence", () => {
  const s = (home: string, model: string, effort: string | null) => ({ home, home_label: home, version: "2.1.358", requested_model: model, effort, cache: "1h", advisor: null });
  assert.equal(startLine([s("wsl", "claude-opus-5-6", "medium"), s("windows", "claude-opus-5-6", "medium")]), "New chats start with Opus 5.6 at medium effort.");
  assert.equal(startLine([s("wsl", "claude-opus-5-6", "high"), s("windows", "claude-opus-5-5", null)]), "New chats start with Opus 5.6 at high effort on WSL, and with Opus 5.5 on Windows.");
});

test("sentences name the machine, not WSL, where there is none, and tell two Linux systems apart", () => {
  const s = (home: string, model: string) => ({ home, home_label: home, version: "1", requested_model: model, effort: null, cache: null, advisor: null });
  assert.equal(startLine([s("wsl:Ubuntu", "claude-opus-5-6"), s("wsl:Debian", "claude-opus-5-5")]), "New chats start with Opus 5.6 on Ubuntu, and with Opus 5.5 on Debian.");
  const two = events([change("wsl:Ubuntu", "advisor", "x", "y", "2026-12-22T14:00:00Z", { update: "2.1.355" }), change("wsl:Debian", "advisor", "x", "y", "2026-12-24T14:00:00Z", { update: "2.1.357" })], [])[0];
  assert.equal(why(two), "First seen right after an update: 2.1.355 on Ubuntu, 2.1.357 on Debian.");
});

test("why a change happened: only what is known", () => {
  const [a] = events([change("wsl", "advisor", "x", "y", "2026-12-22T14:00:00Z")], []);
  assert.equal(why(a), "First seen right after the update to 2.1.357.");
  const [b] = events([change("wsl", "effort", "low", "high", "2026-12-22T14:00:00Z", { update: null })], []);
  assert.equal(why(b), "There was no update just before, so it was most likely you or a settings file.");
  const [c] = events([change("wsl", "model", "claude-opus-5-6", "claude-sonnet-5-6", "2026-12-26T08:00:00Z", { kind: "mismatch", count: 2, until: "2026-12-26T09:00:00Z" })], []);
  assert.equal(why(c), "You asked for Opus 5.6, but Sonnet 5.6 answered 2 replies.");
});

test("when the two sides got it with different updates, both are named", () => {
  const two = (w: string | null) => events([change("wsl", "advisor", "x", "y", "2026-12-22T14:00:00Z", { update: "2.1.355" }), change("windows", "advisor", "x", "y", "2026-12-24T14:00:00Z", { update: w })], [])[0];
  assert.equal(why(two("2.1.355")), "First seen right after the update to 2.1.355.");
  assert.equal(why(two("2.1.357")), "First seen right after an update: 2.1.355 on WSL, 2.1.357 on Windows.");
  assert.equal(why(two(null)), "First seen right after an update: 2.1.355 on WSL.");
});

test("a date names its year only when it isn't this one", () => {
  assert.equal(dateOf("2026-12-22T14:00:00Z", NOW, "en-US"), "Dec 22");
  assert.equal(dateOf("2025-12-22T14:00:00Z", NOW, "en-US"), "Dec 22, 2025");
});

test("every setting has its words, and a way to change it", () => {
  for (const f of ["requested_model", "effort", "advisor", "cache", "version"] as const) {
    assert.ok(SETTINGS[f].label && SETTINGS[f].what.length > 40 && SETTINGS[f].how, f);
  }
  assert.equal(SETTINGS.effort.copy, "/effort medium");
  assert.match(SETTINGS.advisor.what, /January 5, 2027/);
});
