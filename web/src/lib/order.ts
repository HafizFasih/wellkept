// The sort switch above every list: its choices per list, and the sorting itself (tests/order.test.mts).
import type { Item } from "./api";
import { titleOf } from "./describe.ts";

export type Order = "tokens" | "place" | "latest" | "name" | "messages" | "match" | "usage" | "soon" | "size";
export const ORDERS: Record<Order, string> = {
  tokens: "Most tokens", place: "By place", latest: "Latest", name: "A–Z",
  messages: "Most messages", match: "Best match", usage: "Most usage", soon: "Deleted soonest", size: "Largest",
};

// The lists outside the Inventory. Chats and search results are sorted by the server: the page gets only a part of them.
const LISTS: Record<string, Order[]> = {
  chats: ["latest", "messages", "name"],
  hits: ["match", "latest"],
  notes: ["latest", "name"],
  usage: ["usage", "latest", "name"],
  retention: ["soon", "size", "latest", "name"],
  trash: ["latest", "size", "name"],
};

const TOKENS = ["mcp", "skill", "agent", "instructions", "start"];
const SHARED = ["hook", "permission"]; // many in one settings file, so none has a date of its own

/** What a list or an Inventory section offers, its usual order first. Needs attention keeps its own: the most serious first. */
export function ordersFor(kind: string): Order[] {
  if (kind === "attention") return [];
  if (LISTS[kind]) return LISTS[kind];
  if (SHARED.includes(kind)) return ["place", "name"];
  return [TOKENS.includes(kind) ? "tokens" : "place", "latest", "name"];
}

/** The one in use: what you chose, or the section's usual one where it doesn't have that. */
export function orderOf(kind: string, chosen: string): Order | "" {
  const all = ordersFor(kind);
  return all.find((o) => o === chosen) ?? all[0] ?? "";
}

type By<T> = { name: (x: T) => string; when?: (x: T) => number | null; size?: (x: T) => number };

/** Sorted by date, size or name. Any other order is the one the list came in. `when`: null comes last. */
export function arrange<T>(list: T[], order: Order | "", by: By<T>): T[] {
  const byName = (a: T, b: T) => by.name(a).localeCompare(by.name(b), undefined, { numeric: true });
  const { when, size } = by;
  if (order === "latest" && when) return [...list].sort((a, b) => (when(b) ?? 0) - (when(a) ?? 0) || byName(a, b));
  if (order === "size" && size) return [...list].sort((a, b) => size(b) - size(a) || byName(a, b));
  return order === "name" ? [...list].sort(byName) : list;
}

export const sorted = (list: Item[], order: "latest" | "name", when: (i: Item) => number | null): Item[] => arrange(list, order, { name: titleOf, when });

function dayName(d: Date, now: Date): string {
  if (d.toDateString() === now.toDateString()) return "today";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }) });
}

export const usedLine = (at: string, now = new Date()): string => `last used ${dayName(new Date(at), now)}`;

/** Under the name while "Latest" is chosen. MCP servers have a column for it. */
export function changedLine(kind: string, at: number | null, now = new Date()): string {
  if (kind === "mcp") return "";
  if (at === null) return "Date not known";
  return `${kind === "plugin" ? "Updated" : "Changed"} ${dayName(new Date(at), now)}`;
}
