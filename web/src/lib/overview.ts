// The Overview page in plain functions (tests/overview.test.mts). It adds nothing of its own: every number
// is the one the page it leads to shows.
import type { Inventory, Item, Memory, Usage } from "./api";
import type { Guards } from "./guards";
import type { McpLog } from "./mcp";
import type { Retention } from "./retention";
import type { UsageProject } from "./usage";
import { isRed, offFiles, offLine, titleOf } from "./describe.ts";
import { goneLine } from "./gone.ts";
import { headline } from "./retention.ts";
import { splitPlaces } from "./where.ts";

/** What the pages know so far. null: not read yet, or it couldn't be. */
export type Known = { items: Item[]; homes: Inventory["homes"]; guards: Guards | null; retention: Retention | null; memory: Memory | null };
/** One line. No tone: good to know, nothing to do. No href: it opens the list of old folders. */
export type Need = { key: string; tone: "bad" | "warn" | ""; title: string; text: string; href: string };

const KINDS = 3; // different problems with a line of their own

const link = (to: string, query: Record<string, string>, home: string) => {
  const s = new URLSearchParams({ ...query, ...(home === "all" ? {} : { home }) }).toString();
  return to + (s && `?${s}`);
};
const many = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;
const named = (list: string[]) =>
  list.length < 2 ? list.join("") : list.length < 4 ? `${list.slice(0, -1).join(", ")} and ${list.at(-1)}` : `${list[0]}, ${list[1]} and ${list.length - 2} more`;

export function needs(k: Known, home: string): Need[] {
  const here = (x: { home: string }) => home === "all" || x.home === home;
  const out: Need[] = [];
  const items = k.items.filter(here);
  const inventory = (q: Record<string, string>) => link("/inventory/", q, home);

  const off = offFiles(items);
  if (off.length) out.push({ key: "off", tone: "bad", title: offLine(off), text: "", href: inventory(off.length === 1 ? { item: off[0].id } : { section: "attention" }) });

  const same = new Map<string, Item[]>();
  for (const i of items) if (i.badges.length && !off.includes(i)) same.set(i.badges[0].text, [...(same.get(i.badges[0].text) ?? []), i]);
  const problems = [...same].sort((a, b) => Number(b[1].some(isRed)) - Number(a[1].some(isRed)));
  for (const [text, list] of problems.slice(0, KINDS))
    out.push({ key: text, tone: list.some(isRed) ? "bad" : "warn", title: named(list.map(titleOf)), text, href: inventory(list.length === 1 ? { item: list[0].id } : { section: "attention" }) });
  const left = problems.slice(KINDS).flatMap(([, list]) => list);
  if (left.length) out.push({ key: "more", tone: left.some(isRed) ? "bad" : "warn", title: `${many(left.length, "more thing needs", "more things need")} attention`, text: "", href: inventory({ section: "attention" }) });

  const broken = (k.guards?.guards ?? []).filter((g) => here(g) && g.state === "broken").length;
  if (broken) out.push({ key: "guards", tone: "bad", title: many(broken, "guard isn't working", "guards aren't working"), text: "", href: inventory({ section: "guard" }) });
  const open = (k.guards?.leaks ?? []).filter((l) => here(l) && l.state === "not-ignored").length;
  if (open) out.push({ key: "env", tone: "bad", title: many(open, ".env file git doesn't ignore", ".env files git doesn't ignore"), text: "", href: inventory({ section: "guard" }) });

  if (k.retention) {
    const homes = k.retention.homes.filter(here), short = k.retention.shorteners.filter(here);
    const said = homes.length ? headline(homes, short, k.retention.soon_days) : null;
    if (said && said.tone !== "ok") out.push({ key: "chats", tone: said.tone, title: said.text, text: "", href: "/retention/" });
  }

  if (k.memory) {
    const folders = new Set(k.memory.folders.filter(here).map((f) => f.id));
    const wrong = k.memory.issues.filter((i) => folders.has(i.folder) && i.level !== "info");
    if (wrong.length) out.push({ key: "notes", tone: wrong.some((i) => i.level === "error") ? "bad" : "warn", title: many(wrong.length, "problem in your notes", "problems in your notes"), text: "", href: link("/memory/", { list: "problems" }, home) });
    const moved = k.memory.moved.filter(here).length;
    if (moved) out.push({ key: "moved", tone: "", title: many(moved, "project was moved", "projects were moved"), text: "Memory can bring along what Claude Code kept under the old place.", href: link("/memory/", {}, home) });
  }

  const gone = k.homes.filter((h) => home === "all" || h.id === home).reduce((n, h) => n + h.gone.length, 0);
  if (gone) out.push({ key: "gone", tone: "", title: goneLine(gone), text: "Nothing is broken.", href: "" });
  return out;
}

/** The sentence above the lines: what couldn't be checked, or that none of them asks for something. */
export function verdict(list: Need[], waiting: number, failed: string[]): string {
  if (failed.length) return `wellkept couldn't check your ${named(failed)}.`;
  if (list.some((n) => n.tone)) return "";
  return waiting ? "Still looking…" : "Nothing needs you.";
}

/** Tokens the user's own setup adds to a new chat on one side. undefined: still being read. null: it can't be known. */
export type Costs = Record<"mcp" | "skill" | "start" | "total", number | null | undefined>;
export function costs(items: Item[], mcp: McpLog | null, home: string): Costs {
  const mine = items.filter((i) => i.home === home);
  const sum = (list: Item[]) => list.reduce((t, i) => t + (typeof i.detail.tokens === "number" ? i.detail.tokens : 0), 0);
  const skill = sum(splitPlaces(mine.filter((i) => i.kind === "skill"), items).global);
  const start = sum(mine.filter((i) => i.kind === "start" && !i.project));
  const servers = !mcp || mcp.reading.includes(home) ? undefined : (mcp.totals.find((t) => t.home === home)?.tokens ?? null);
  return { mcp: servers, skill, start, total: typeof servers === "number" ? servers + skill + start : servers };
}

/** What Claude Code recorded, beside our estimate of the user's part of it. */
export function startedLine({ home, low, high, chats }: Usage["starts"][number]): string {
  const said = (n: number) => (n < 1000 ? n : Math.round(n / 1000) * 1000).toLocaleString("en-US");
  const [a, b] = [said(low), said(high)];
  return `On ${home === "windows" ? "Windows" : "WSL"}, your ${chats === 1 ? "one chat" : "chats"} of the last 7 days really started at ${a === b ? a : `${a} to ${b}`} tokens.`;
}

export function usedMost(projects: UsageProject[], n = 3): { top: UsageProject[]; rest: number; others: number } {
  const sorted = projects.filter((p) => p.share).sort((a, b) => b.share! - a.share!);
  const others = sorted.slice(n);
  return { top: sorted.slice(0, n), rest: others.reduce((t, p) => t + p.share!, 0), others: others.length };
}

/** Until 2026-12-28 the Inventory was at "/": where such a link goes now. null: it means the Overview. */
export function oldLink(search: string): string | null {
  const q = new URLSearchParams(search);
  return ["section", "item", "project", "scope", "status", "rules"].some((x) => q.has(x)) ? `/inventory/${search}` : null;
}
