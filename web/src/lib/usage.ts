// Helpers for the Usage page. No imports, so the tests run without a build.

export type ReasonKind = "long" | "rebuild" | "subagents" | "auto" | "instructions" | "switch" | "effort";
export type Reason = { kind: ReasonKind; share: number; count: number; over_hour?: number; strong?: string | null };
export type Total = Reason & { chats: number };
export type UsageTurn = { index: number; title: string; share: number };
export type UsageChat = { id: number; session: string; title: string; share: number | null; last: string; replies: number; subagents: number; subagent_share: number; reasons: Reason[]; turns: UsageTurn[] };
export type UsageProject = { home: string; cwd: string; name: string; share: number | null; last: string; chats: UsageChat[]; reasons: Total[]; unknown: Unknown[] };
export type Unknown = { model: string; replies: number };
export type Dollars = { found: boolean; days: Record<string, Record<string, number>>; failed: string[]; unpriced: Record<string, string[]>; read?: { refreshing: boolean } };

export type Choice = { period: "today" | "7d" | "custom"; from?: string; to?: string };
export type Range = { since?: string; until?: string; first: string; last: string };

const pad = (n: number) => String(n).padStart(2, "0");
const dayOf = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function midnight(day: string | undefined, plus = 0): Date | undefined {
  const m = day?.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? new Date(+m[1], +m[2] - 1, +m[3] + plus) : undefined; // Date handles month ends and DST
}

// The period as exact instants (local midnight) for the server, and as local days for ccusage.
export function range(c: Choice, now: Date): Range {
  if (c.period === "custom") {
    const from = midnight(c.from);
    const to = midnight(c.to, 1);
    return { since: from?.toISOString(), until: to?.toISOString(), first: from ? c.from! : "", last: to ? c.to! : "" };
  }
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (c.period === "7d" ? 6 : 0));
  return { since: start.toISOString(), until: undefined, first: dayOf(start), last: dayOf(now) };
}

export function pct(share: number | null): string {
  if (share === null) return "Unknown";
  if (share === 0) return "0%";
  const n = Math.round(share * 100);
  return n < 1 ? "<1%" : n === 100 && share < 1 ? ">99%" : `${n}%`;
}

const within = (day: string, first: string, last: string) => (!first || day >= first) && (!last || day <= last);

// ccusage counts a model it has no price for as 0, so a sum with such a day would be far too low.
export const unpriced = (d: Dollars, home: string, first: string, last: string): boolean =>
  Object.entries(d.unpriced).some(([h, days]) => (home === "all" || h === home) && days.some((day) => within(day, first, last)));

// Dollars for the period, or null when ccusage couldn't answer for every home and day shown.
export function dollars(d: Dollars, home: string, first: string, last: string): number | null {
  if (!d.found || d.failed.some((h) => home === "all" || h === home) || unpriced(d, home, first, last)) return null;
  let sum = 0;
  for (const [h, days] of Object.entries(d.days))
    if (home === "all" || h === home) for (const [day, usd] of Object.entries(days)) if (within(day, first, last)) sum += usd;
  return sum;
}

// --- The page in plain words. A percentage is a share of the whole period; a list inside a project or a
// chat has a second one, the share of that project or chat, always in its own labelled column,
// and no sentence needs a technical word to be understood.

export type Period = Choice["period"];
export type Step = { text: string; copy?: string; href?: string };

const STANDS_OUT = 0.05; // of what is shown: less is true, but not worth your attention
const OF: Record<Period, string> = { today: "of today's usage", "7d": "of your week", custom: "of these days' usage" };
const WHEN: Record<Period, string> = { today: "today", "7d": "this week", custom: "on these days" };
export const of = (p: Period) => OF[p];
export const when = (p: Period) => WHEN[p];

const COLUMN: Record<Period, string> = { today: "Today", "7d": "Week", custom: "Period" };
export const column = (p: Period) => COLUMN[p]; // the head above the shares of the whole period

// A chat as a share of its project, or a message as a share of its chat.
export const shareOf = (share: number | null, whole: number | null) => (share === null || !whole ? null : Math.min(1, share / whole));

type Counted = { count: number; over_hour?: number };
const breaks = (r: Counted) => `${r.count === 1 ? "a " : ""}${r.over_hour ? "long " : ""}${r.count === 1 ? "break" : "breaks"}`;
const helpers = (n: number) => `${n} ${n === 1 ? "helper" : "helpers"}`;
const capital = (s: string) => s[0].toUpperCase() + s.slice(1);

// Each cause in its own words. The order is the order in a sentence with several of them.
type Words = {
  short: (r?: Counted) => string; // in a list
  used: (r: Counted) => string; // "... used 30% of your week."
  usedHere?: (r: Counted) => string; // the same, inside one chat
  chat: (r: Counted) => string; // in a sentence with other causes
  alone?: (r: Counted) => string; // when it is the only one
  why: (r: Counted) => string;
  steps: (r: { strong?: string | null }) => Step[];
};
const WORDS: Record<ReasonKind, Words> = {
  long: {
    short: () => "long chats",
    used: () => "re-reading long chats",
    usedHere: () => "re-reading its long history",
    chat: () => "very long",
    alone: (r) => `very long: Claude re-read its history ${r.count.toLocaleString("en-US")} times`,
    why: () => "Claude reads the whole chat again before every answer.",
    steps: () => [
      { text: "Start a new chat for each new task (type /clear).", copy: "/clear" },
      { text: "If you need to continue the same task, type /compact first.", copy: "/compact" },
    ],
  },
  rebuild: {
    short: (r) => (r?.over_hour ? "long breaks" : "breaks"),
    used: (r) => `coming back after ${breaks(r)}`,
    chat: (r) => `you came back after ${breaks(r)}`,
    alone: (r) => `you came back after ${breaks(r)}${r.count === 1 ? "" : ` ${r.count} times`}`,
    why: () => "Claude keeps a chat ready for a short time only. After a break it has to load the whole chat again.",
    steps: () => [
      { text: "Before a long break, type /compact, so there is less to load when you come back.", copy: "/compact" },
      { text: "If you come back to a new task, start a new chat (type /clear).", copy: "/clear" },
    ],
  },
  subagents: {
    short: () => "helpers",
    used: () => "helpers Claude started",
    usedHere: (r) => `its ${helpers(r.count)}`,
    chat: (r) => `Claude started ${helpers(r.count)}`,
    why: () => "Claude can start helpers for parts of a job. Each one first reads its own instructions and files.",
    steps: (r) => [
      ...(r.strong ? [{ text: `Most of this ran on ${r.strong}. For simple jobs, ask for Haiku helpers.` }] : []),
      { text: "For small jobs, tell Claude to do the work itself, without helpers." },
      { text: "See the helpers you have set up", href: "/inventory/?section=agent" },
    ],
  },
  auto: {
    short: () => "work that started by itself",
    used: () => "work that started by itself",
    chat: () => "some work started by itself",
    why: () => "When a background job, a helper or a schedule reports back, Claude starts again without you and reads the whole chat. Often that is work you asked for.",
    steps: () => [
      { text: "Stop background jobs you no longer need (type /tasks).", copy: "/tasks" },
      { text: "If you started a /loop and no longer need it, ask Claude to stop it." },
    ],
  },
  instructions: {
    short: () => "instruction files",
    used: () => "reading your instruction files",
    chat: () => "your instruction files are big for this chat",
    why: (r) => `Claude reads CLAUDE.md, the files it pulls in and its memory list before every answer: about ${(Math.round((r.count * 0.75) / 1000) * 1000 || "a few hundred").toLocaleString("en-US")} words.`,
    steps: () => [
      { text: "Keep only the rules every chat needs. Let Claude open other files when it needs them." },
      { text: "See your instruction files", href: "/inventory/?section=instructions" },
    ],
  },
  switch: {
    short: () => "model changes",
    used: () => "changing the model or speed in a chat",
    usedHere: () => "changing the model or speed",
    chat: () => "the model or speed changed",
    why: () => "Another model or speed has to load the whole chat again.",
    steps: () => [{ text: "Choose the model and speed at the start of a chat, before it gets long." }],
  },
  effort: {
    short: () => "high effort",
    used: () => "answers at high effort",
    chat: () => "Claude worked at high effort",
    why: () => "At high effort Claude thinks longer before it answers. wellkept can't know whether this work was easy.",
    steps: () => [{ text: "For easy work, choose a lower effort (type /effort).", copy: "/effort" }],
  },
};
const KINDS = Object.keys(WORDS) as ReasonKind[];

// `whole`: the share of what is shown, so a small project is judged by its own size.
export const stands = (all: Total[], whole = 1) => all.filter((r) => r.share > 0 && r.share >= STANDS_OUT * whole);

// The big title: what used the most, or that nothing did. `whole` is null when no price is known for any of it.
export function story(all: Total[], p: Period, whole: number | null = 1): string {
  if (whole === null) return "wellkept can't judge this usage yet.";
  const top = stands(all, whole)[0];
  return top ? `${capital(WORDS[top.kind].used(top))} used ${pct(top.share)} ${OF[p]}.` : `Nothing unusual ${WHEN[p]}.`;
}

export function alsoLine(all: Total[], whole: number | null = 1): string {
  if (whole === null) return "";
  const rest = stands(all, whole).slice(1);
  return rest.length ? `Also: ${rest.map((r) => `${WORDS[r.kind].short(r)} ${pct(r.share)}`).join(" · ")}` : "";
}

export const why = (r: Reason) => WORDS[r.kind].why(r);
export const steps = (r: Reason) => WORDS[r.kind].steps(r);

// The causes that aren't a problem in this chat, so every cause is always named.
export const checked = (c: UsageChat) => KINDS.filter((k) => !c.reasons.some((r) => r.kind === k)).map((k) => WORDS[k].short()).join(", ");

// One sentence under each chat, with its three biggest causes.
export function chatLine(c: UsageChat): string {
  if (c.share === null) return "Its share is unknown, because the price of its model isn't known.";
  const top = [...c.reasons].sort((a, b) => b.share - a.share).slice(0, 3).sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind));
  if (!top.length) return "Nothing unusual.";
  if (top.length === 1) return `${capital((WORDS[top[0].kind].alone ?? WORDS[top[0].kind].chat)(top[0]))}.`;
  const parts = top.map((r) => WORDS[r.kind].chat(r));
  return `${capital(parts.slice(0, -1).join(", "))}, and ${parts.at(-1)}.`;
}

// A problem inside a chat, as a share of the whole period.
export function inChat(c: UsageChat, r: Reason, p: Period): string {
  const w = WORDS[r.kind];
  return `${capital((w.usedHere ?? w.used)(r))} used ${pct((c.share ?? 0) * r.share)} ${OF[p]}.`;
}

// --- search: it only narrows the lists, never the shares ---

export type Found = { projects: UsageProject[]; chats: { chat: UsageChat; project: UsageProject }[] };

// Chats by title and projects by name; each word must be there.
export function found(list: UsageProject[], q: string): Found {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const has = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  return {
    projects: words.length ? list.filter((p) => has(p.name)) : [],
    chats: list
      .flatMap((project) => project.chats.filter((c) => has(c.title)).map((chat) => ({ chat, project })))
      .sort((a, b) => (b.chat.share ?? 0) - (a.chat.share ?? 0)),
  };
}
