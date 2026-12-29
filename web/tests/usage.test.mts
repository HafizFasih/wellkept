import assert from "node:assert/strict";
import { test } from "node:test";
import { alsoLine, found, column, shareOf, unpriced, chatLine, checked, dollars, inChat, pct, range, stands, steps, story, why, type Reason, type ReasonKind, type UsageChat, type UsageProject } from "../src/lib/usage.ts";

const now = new Date(2026, 11, 24, 15, 30);
const local = (y: number, m: number, d: number) => new Date(y, m - 1, d).toISOString();

test("today starts at local midnight and has no end", () => {
  assert.deepEqual(range({ period: "today" }, now), { since: local(2026, 12, 24), until: undefined, first: "2026-12-24", last: "2026-12-24" });
});

test("7 days is today and the six days before", () => {
  assert.deepEqual(range({ period: "7d" }, now), { since: local(2026, 12, 18), until: undefined, first: "2026-12-18", last: "2026-12-24" });
});

test("a custom period includes its last day, and each end may be open", () => {
  assert.deepEqual(range({ period: "custom", from: "2026-11-30", to: "2026-12-01" }, now), { since: local(2026, 11, 30), until: local(2026, 12, 2), first: "2026-11-30", last: "2026-12-01" });
  assert.deepEqual(range({ period: "custom", from: "", to: "nonsense" }, now), { since: undefined, until: undefined, first: "", last: "" });
});

test("shares read as whole percents, never as a false 0 or 100", () => {
  assert.deepEqual([0.346, 0.005, 0.0049, 0, 0.999, 1, null].map(pct), ["35%", "1%", "<1%", "0%", ">99%", "100%", "Unknown"]);
});

test("no amount for days that hold a model ccusage has no price for", () => {
  const d = { found: true, failed: [], days: { wsl: { "2026-12-20": 0, "2026-12-24": 2 } }, unpriced: { wsl: ["2026-12-20"] } };
  assert.equal(unpriced(d, "all", "2026-12-18", "2026-12-24"), true);
  assert.equal(dollars(d, "all", "2026-12-18", "2026-12-24"), null); // would be far too low
  assert.equal(unpriced(d, "wsl", "2026-12-21", ""), false);
  assert.equal(dollars(d, "wsl", "2026-12-21", ""), 2);
  assert.equal(unpriced(d, "windows", "", ""), false);
});

test("dollars add up the days of the period, for the homes shown", () => {
  const d = { found: true, failed: [], days: { wsl: { "2026-12-17": 9, "2026-12-18": 1.5, "2026-12-24": 2 }, windows: { "2026-12-20": 0.25 } }, unpriced: {} };
  assert.equal(dollars(d, "all", "2026-12-18", "2026-12-24"), 3.75);
  assert.equal(dollars(d, "windows", "2026-12-18", "2026-12-24"), 0.25);
  assert.equal(dollars(d, "all", "", ""), 12.75);
  assert.equal(dollars({ ...d, failed: ["windows"] }, "all", "", ""), null); // half a sum would look like the whole
  assert.equal(dollars({ ...d, failed: ["windows"] }, "wsl", "", ""), 12.5);
  assert.equal(dollars({ found: false, failed: [], days: {}, unpriced: {} }, "all", "", ""), null);
});

// --- the sentences ---

const KINDS: ReasonKind[] = ["long", "rebuild", "subagents", "auto", "instructions", "switch", "effort"];
const all = (kind: ReasonKind, share: number, chats = 1, count = 1, over_hour = 0) => ({ kind, share, chats, count, over_hour, strong: null });
const chat = (reasons: Reason[], share: number | null = 0.35): UsageChat => ({ id: 1, session: "s", title: "t", share, replies: 9, subagents: 0, subagent_share: 0, reasons, turns: [] });
const long: Reason = { kind: "long", share: 0.39, count: 736 };
const rebuild: Reason = { kind: "rebuild", share: 0.22, count: 4, over_hour: 4 };
const subagents: Reason = { kind: "subagents", share: 0.05, count: 5, strong: "Opus" };
const auto: Reason = { kind: "auto", share: 0.12, count: 12 };
const instructions: Reason = { kind: "instructions", share: 0.06, count: 25_000 };
const change: Reason = { kind: "switch", share: 0.06, count: 1 };
const effort: Reason = { kind: "effort", share: 0.3, count: 40 };

test("the title says what used the most, in words for the period", () => {
  const title = (r: ReturnType<typeof all>, p: "7d" | "today" | "custom" = "7d") => story([r], p);
  assert.equal(title(all("long", 0.3, 8, 1699)), "Re-reading long chats used 30% of your week.");
  assert.equal(title(all("long", 0.2), "today"), "Re-reading long chats used 20% of today's usage.");
  assert.equal(title(all("rebuild", 0.09, 7, 17, 17), "custom"), "Coming back after long breaks used 9% of these days' usage.");
  assert.equal(title(all("rebuild", 0.09)), "Coming back after a break used 9% of your week.");
  assert.equal(title(all("subagents", 0.07, 3, 42)), "Helpers Claude started used 7% of your week.");
  assert.equal(title(all("auto", 0.06, 7, 51)), "Work that started by itself used 6% of your week.");
  assert.equal(title(all("instructions", 0.06)), "Reading your instruction files used 6% of your week.");
  assert.equal(title(all("switch", 0.06)), "Changing the model or speed in a chat used 6% of your week.");
  assert.equal(title(all("effort", 0.3)), "Answers at high effort used 30% of your week.");
});

test("when nothing stands out, it says so", () => {
  assert.equal(story([], "7d"), "Nothing unusual this week.");
  assert.equal(story([], "today"), "Nothing unusual today.");
  assert.equal(story([], "custom"), "Nothing unusual on these days.");
  assert.equal(story([all("long", 0.049)], "7d"), "Nothing unusual this week."); // true of one small chat, not of your week
  assert.equal(story([all("long", 0.05)], "7d"), "Re-reading long chats used 5% of your week.");
});

test("usage without a known price is never called fine", () => {
  assert.equal(story([], "7d", null), "wellkept can't judge this usage yet.");
  assert.equal(alsoLine([], null), "");
});

test("in a small project, what stands out is measured against that project, but said as a share of the period", () => {
  assert.equal(story([all("long", 0.01)], "7d", 0.03), "Re-reading long chats used 1% of your week.");
  assert.equal(story([all("long", 0.001)], "7d", 0.03), "Nothing unusual this week.");
  assert.equal(story([], "7d", 0), "Nothing unusual this week.");
});

test("the other causes are one short line, and only if they stand out", () => {
  const list = [all("long", 0.3, 8, 1699), all("rebuild", 0.1, 7, 17, 17), all("subagents", 0.07, 3, 42), all("auto", 0.06, 7, 51), all("instructions", 0.02)];
  assert.deepEqual(stands(list).map((r) => r.kind), ["long", "rebuild", "subagents", "auto"]);
  assert.equal(alsoLine(list), "Also: long breaks 10% · helpers 7% · work that started by itself 6%");
  assert.equal(alsoLine(list.slice(0, 1)), "");
});

test("every cause is named on a chat: as a problem, or as checked", () => {
  assert.equal(checked(chat([long, subagents])), "breaks, work that started by itself, instruction files, model changes, high effort");
  assert.equal(checked(chat([long, rebuild, subagents, auto, instructions, change, effort])), "");
});

test("long chats: a new chat first, /compact second, each with its own command to copy", () => {
  assert.deepEqual(steps(long), [
    { text: "Start a new chat for each new task (type /clear).", copy: "/clear" },
    { text: "If you need to continue the same task, type /compact first.", copy: "/compact" },
  ]);
  assert.deepEqual(steps(rebuild).map((s) => s.copy), ["/compact", "/clear"]);
});

test("every cause has a solution, and a command to copy is always in its sentence", () => {
  for (const r of [long, rebuild, subagents, auto, instructions, change, effort]) {
    assert.ok(steps(r).length > 0, r.kind);
    for (const s of steps(r)) if (s.copy) assert.ok(s.text.includes(s.copy), s.text);
  }
});

test("a cheaper model is suggested only when the helpers mostly ran on a strong one", () => {
  assert.equal(steps(subagents)[0].text, "Most of this ran on Opus. For simple jobs, ask for Haiku helpers.");
  assert.ok(steps({ ...subagents, strong: null }).every((s) => !/Haiku|Opus/.test(s.text)));
});

test("every chat explains itself in one sentence", () => {
  const line = (...r: Reason[]) => chatLine(chat(r));
  assert.equal(line(long), "Very long: Claude re-read its history 736 times.");
  assert.equal(line(rebuild), "You came back after long breaks 4 times.");
  assert.equal(line({ ...rebuild, count: 1, over_hour: 0 }), "You came back after a break.");
  assert.equal(line(subagents), "Claude started 5 helpers.");
  assert.equal(line({ ...subagents, count: 1 }), "Claude started 1 helper.");
  assert.equal(line(auto), "Some work started by itself.");
  assert.equal(line(instructions), "Your instruction files are big for this chat.");
  assert.equal(line(change), "The model or speed changed.");
  assert.equal(line(effort), "Claude worked at high effort.");
  assert.equal(line(rebuild, long), "Very long, and you came back after long breaks.");
  assert.equal(line(subagents, rebuild, long), "Very long, you came back after long breaks, and Claude started 5 helpers.");
  assert.equal(line(), "Nothing unusual.");
  assert.equal(chatLine(chat([], null)), "Its share is unknown, because the price of its model isn't known.");
});

test("with many causes, the sentence names the three biggest", () => {
  assert.equal(chatLine(chat([long, effort, rebuild, auto, instructions])), "Very long, you came back after long breaks, and Claude worked at high effort.");
});

test("one kind of percentage: inside a chat too, it is a share of the whole period", () => {
  const c = chat([long, rebuild, subagents, auto, instructions, change, effort]); // the chat is 35% of the week
  assert.deepEqual(c.reasons.map((r) => inChat(c, r, "7d")), [
    "Re-reading its long history used 14% of your week.", // 39% of 35%
    "Coming back after long breaks used 8% of your week.",
    "Its 5 helpers used 2% of your week.",
    "Work that started by itself used 4% of your week.",
    "Reading your instruction files used 2% of your week.",
    "Changing the model or speed used 2% of your week.",
    "Answers at high effort used 11% of your week.",
  ]);
});

test("inside a project, chats are also shares of that project, and those add up to 100%", () => {
  const shares = [0.34, 0.08, 0.14];
  const got = shares.map((s) => shareOf(s, 0.56));
  assert.deepEqual(got.map(pct), ["61%", "14%", "25%"]);
  assert.ok(Math.abs(got.reduce((a, b) => a! + b!, 0)! - 1) < 1e-9);
  assert.equal(shareOf(0.56, 0.56 - 1e-17), 1); // never a hair over
  assert.equal(shareOf(null, 0.56), null); // no price known for this chat
  assert.equal(shareOf(null, null), null);
  assert.deepEqual((["today", "7d", "custom"] as const).map(column), ["Today", "Week", "Period"]);
});

test("each problem says why, and high effort says what can't be known", () => {
  for (const r of [long, rebuild, subagents, auto, instructions, change, effort]) assert.match(why(r), /\.$/);
  assert.match(why(instructions), /about 19,000 words/); // 25,000 tokens
  assert.match(why(effort), /can't know whether this work was easy/);
});

test("no sentence needs the technical words", () => {
  const rs = [long, rebuild, subagents, auto, instructions, change, effort];
  const said = [...KINDS.map((k) => story([all(k, 0.2, 2, 5, 5)], "7d")), alsoLine(KINDS.map((k) => all(k, 0.1))), checked(chat([])), ...rs.flatMap((r) => [chatLine(chat([r])), inChat(chat([r]), r, "7d"), why(r), ...steps(r).map((s) => s.text)])].join(" ");
  assert.doesNotMatch(said, /token|cache|subagent|rebuil|API|weighted|context/i);
});

// --- search ---

const row = (title: string, share: number) => ({ ...chat([], share), title });
const LIST: UsageProject[] = [
  { home: "wsl", cwd: "/p/wellkept", name: "wellkept", share: 0.6, reasons: [], unknown: [], chats: [row("R1 full Windows run", 0.4), row("Fix login", 0.2)] },
  { home: "windows", cwd: "D:\\shop", name: "shop", share: 0.4, reasons: [], unknown: [], chats: [row("Windows sync ideas", 0.4)] },
];
const titles = (q: string) => found(LIST, q).chats.map((f) => f.chat.title);

test("search looks in chat titles, any case, every word, biggest first", () => {
  assert.deepEqual(titles("windows"), ["R1 full Windows run", "Windows sync ideas"]);
  assert.deepEqual(titles("  RUN windows "), ["R1 full Windows run"]);
  assert.deepEqual(titles("nothing"), []);
  assert.equal(found(LIST, "sync").chats[0].project.name, "shop");
});

test("search finds projects by name, and only when something is typed", () => {
  assert.deepEqual(found(LIST, "WELL").projects.map((p) => p.name), ["wellkept"]);
  assert.deepEqual(found(LIST, "").projects, []);
});
