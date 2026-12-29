// Versions page: pure helpers, tested in tests/watch.test.mts.
import { sideName } from "./side.ts";

export const FIELDS = ["version", "requested_model", "model", "effort", "cache", "advisor"] as const;
export type Field = (typeof FIELDS)[number];
type Values = Record<Field, string | null>;

export type WatchHour = Values & { home: string; home_label: string; hour: string; n: number };
/** What new chats start with. `model`, the one that answered, belongs to a reply and isn't here. */
export type WatchStart = Omit<Values, "model"> & { home: string; home_label: string };
export type WatchChange = {
  home: string;
  home_label: string;
  field: Field;
  label: string;
  kind: "new" | "back" | "mismatch";
  from: string | null;
  to: string;
  at: string;
  version: string | null;
  update: string | null; // first seen right after the update to this version
  chat: { id: number; title: string };
  mixed_until: string | null;
  count?: number;
  until?: string;
};
export type WatchUpdate = { home: string; home_label: string; from: string; to: string; at: string };
// `fresh`: per field, the values this home didn't use the day before (missing values never count).
export type Day = { day: string; home: string; home_label: string; n: number; values: Record<Field, string[]>; fresh: Record<Field, Set<string>> };

/** claude-opus-5-5 -> "Opus 5.5". Anything else is shown as written. */
export function modelName(id: string | null): string {
  if (!id) return "Not recorded";
  // The minor version is 1-2 digits: claude-sonnet-4-20250514 is "Sonnet 4", not "Sonnet 4.20250514".
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(\[1m\])?$/.exec(id);
  if (!m) return id;
  return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}${m[4] ? " (1M context)" : ""}`;
}

export function cacheName(v: string | null): string {
  if (!v) return "Not recorded";
  return v === "1h" ? "1 hour" : v === "5m" ? "5 minutes" : v;
}

const localDay = (hour: string) => dayOf(new Date(`${hour}:00:00Z`));

/** The user's own day. */
export function dayOf(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Hour rows (UTC) -> one row per local day and home, newest first. Each field lists the values used
 * that day, most replies first. */
export function days(hours: WatchHour[]): Day[] {
  const map = new Map<string, { day: string; home: string; home_label: string; n: number; counts: Record<Field, Map<string, number>> }>();
  for (const h of hours) {
    const day = localDay(h.hour);
    const key = `${day} ${h.home}`;
    let d = map.get(key);
    if (!d) {
      d = { day, home: h.home, home_label: h.home_label, n: 0, counts: Object.fromEntries(FIELDS.map((f) => [f, new Map()])) as Record<Field, Map<string, number>> };
      map.set(key, d);
    }
    d.n += h.n;
    for (const f of FIELDS) {
      const v = h[f];
      if (v) d.counts[f].set(v, (d.counts[f].get(v) ?? 0) + h.n);
    }
  }
  const rows: Day[] = [...map.values()].map((d) => ({
    day: d.day,
    home: d.home,
    home_label: d.home_label,
    n: d.n,
    values: Object.fromEntries(FIELDS.map((f) => [f, [...d.counts[f]].sort((a, b) => b[1] - a[1]).map(([v]) => v)])) as Record<Field, string[]>,
    fresh: Object.fromEntries(FIELDS.map((f) => [f, new Set<string>()])) as Record<Field, Set<string>>,
  }));
  rows.sort((a, b) => (a.day === b.day ? (a.home === "wsl" ? -1 : 1) : a.day < b.day ? 1 : -1));
  const before = new Map<string, Day>(); // walk oldest first
  for (const r of [...rows].reverse()) {
    const prev = before.get(r.home);
    if (prev)
      for (const f of FIELDS) {
        if (!prev.values[f].length) continue; // nothing recorded the day before: nothing to compare with
        for (const v of r.values[f]) if (!prev.values[f].includes(v)) r.fresh[f].add(v);
      }
    before.set(r.home, r);
  }
  return rows;
}

// --- what changed ------------------------------------------------------------------------------

/** One line of "What changed": the same change on both sides within two weeks is one. */
export type WatchEvent = {
  kind: "setting" | "update" | "mismatch";
  field: Field;
  from: string | null; // null: the sides had different ones before
  to: string;
  at: string; // where it was seen first
  last: string; // and where last
  homes: string[];
  list: WatchChange[]; // empty for an update
};

const DAY = 86_400_000;
const TOGETHER = 14 * DAY;
const ms = (ts: string) => new Date(ts).getTime();

export function events(changes: WatchChange[], updates: WatchUpdate[]): WatchEvent[] {
  const out: WatchEvent[] = [];
  const add = (kind: WatchEvent["kind"], field: Field, x: WatchChange | WatchUpdate, list: WatchChange[]) => {
    const same = out.find((e) => e.kind === kind && e.field === field && e.to === x.to && (kind === "update" || e.from === x.from) && !e.homes.includes(x.home) && ms(x.at) - ms(e.at) < TOGETHER);
    if (!same) return void out.push({ kind, field, from: x.from, to: x.to, at: x.at, last: x.at, homes: [x.home], list });
    if (same.from !== x.from) same.from = null;
    same.last = x.at;
    same.homes.push(x.home);
    same.list.push(...list);
  };
  const oldest = <T extends { at: string }>(l: T[]) => [...l].sort((a, b) => ms(a.at) - ms(b.at));
  for (const c of oldest(changes)) add(c.kind === "mismatch" ? "mismatch" : "setting", c.field, c, [c]);
  for (const u of oldest(updates)) add("update", "version", u, []);
  return out.sort((a, b) => ms(b.at) - ms(a.at));
}

const NEW = 7 * DAY; // how long another model answering stays on top of the page
export const fresh = (all: WatchEvent[], now: number) => all.filter((e) => e.kind === "mismatch" && now - Math.max(...e.list.map((c) => ms(c.until ?? c.at))) < NEW);

const midnight = (t: number) => new Date(t).setHours(0, 0, 0, 0);

/** The page's one sentence. An update is normal, so it doesn't count. */
export function headline(all: WatchEvent[], now: number): { tone: "ok" | "warn"; text: string } {
  if (fresh(all, now).length) return { tone: "warn", text: "Another model answered you." };
  const settings = all.filter((e) => e.kind === "setting");
  if (!settings.length) return { tone: "ok", text: "No setting has changed." };
  const ago = (e: WatchEvent) => Math.round((midnight(now) - midnight(ms(e.last))) / DAY);
  const least = Math.min(...settings.map(ago));
  if (least > 1) {
    const n = Math.floor((now - Math.max(...settings.map((e) => ms(e.last)))) / DAY);
    return { tone: "ok", text: n > 1 ? `No setting changed in the last ${n} days.` : "No setting changed since the day before yesterday." };
  }
  const recent = settings.filter((e) => ago(e) === least);
  const day = least < 1 ? "today" : "yesterday";
  return { tone: "ok", text: recent.length === 1 ? `${SETTINGS[recent[0].field].label} changed ${day}.` : `${recent.length} settings changed ${day}.` };
}

export function dateOf(ts: string, now = Date.now(), locale?: string): string {
  const d = new Date(ts);
  return d.toLocaleDateString(locale, { month: "short", day: "numeric", year: d.getFullYear() === new Date(now).getFullYear() ? undefined : "numeric" });
}

export function startLine(starts: WatchStart[]): string {
  const one = (s: WatchStart) => `${modelName(s.requested_model)}${s.effort ? ` at ${s.effort} effort` : ""}`;
  const said = starts.filter((s) => s.requested_model);
  if (!said.length) return "";
  if (said.every((s) => one(s) === one(said[0]))) return `New chats start with ${one(said[0])}.`;
  return `New chats start ${said.map((s) => `with ${one(s)} on ${sideName(s.home, starts.map((x) => x.home))}`).join(", and ")}.`;
}

/** Only what is known: when it was seen, not who did it. */
export function why(e: WatchEvent): string {
  if (e.kind === "mismatch") {
    const n = e.list.reduce((k, c) => k + (c.count ?? 0), 0);
    return `You asked for ${modelName(e.from)}, but ${modelName(e.to)} answered ${n.toLocaleString("en-US")} ${n === 1 ? "reply" : "replies"}.`;
  }
  const by = e.list.filter((c) => c.update);
  if (by.length && by.length === e.list.length && by.every((c) => c.update === by[0].update)) return `First seen right after the update to ${by[0].update}.`;
  return by.length ? `First seen right after an update: ${by.map((c) => `${c.update} on ${sideName(c.home, e.homes)}`).join(", ")}.` : e.kind === "update" ? "" : "There was no update just before, so it was most likely you or a settings file.";
}

export function show(field: Field, v: string | null): string {
  if (field === "requested_model" || field === "model" || field === "advisor") return modelName(v);
  return field === "cache" ? cacheName(v) : v ?? "Not recorded";
}

/** The page's rows, in order, and what the panel beside them says. From Claude Code's docs, read on 2026-12-28. */
export const SETTINGS: Record<Field, { label: string; what: string; how: string; copy: string }> = {
  requested_model: {
    label: "Model",
    what: "The Claude model that answers you. A bigger model is better at hard work, and uses more of your limit.",
    how: "Type this in a chat and pick one. Enter makes it the model for new chats too. The S key picks it for this chat only.",
    copy: "/model",
  },
  effort: {
    label: "Effort",
    what: "How much Claude thinks before it answers. More effort takes longer and uses more of your limit.",
    how: "Type this in a chat, with low, medium, high or xhigh. New chats start with it too. The level max is for this chat only.",
    copy: "/effort medium",
  },
  advisor: {
    label: "Advisor",
    what: "A second model that Claude can ask for advice at important moments. Claude Code's docs say that it ends on January 5, 2027 for subscriptions and Console accounts.",
    how: "Type this in a chat to turn it off, or put a model's name in place of off.",
    copy: "/advisor off",
  },
  cache: {
    label: "Prompt cache",
    what: "How long Claude remembers what it has already read in your chat. If you pause for longer, it reads the whole chat again, which uses more of your limit.",
    how: "On a subscription it is 1 hour, and 5 minutes once you are past your plan's limit. To choose it yourself, put this line in your settings.json.",
    copy: '"promptCacheTtl": "1h"',
  },
  version: {
    label: "Claude Code",
    what: "The version of the program. It normally updates by itself, and a chat that is open keeps the old version until you start it again.",
    how: "To update it yourself, run this in your terminal.",
    copy: "claude update",
  },
  model: { label: "Another model", what: "The model that answered, when it isn't the one you asked for.", how: "", copy: "" },
};
