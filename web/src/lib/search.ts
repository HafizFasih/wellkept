import type { Item } from "./api.ts";
import { matches, titleOf } from "./describe.ts";

/** What the search box finds in the Inventory, in every section. A match in the name comes first. */
export function inventoryHits(items: Item[], q: string): Item[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const named = (i: Item) => (words.every((w) => titleOf(i).toLowerCase().includes(w)) ? 0 : 1);
  return items.filter((i) => matches(i, q)).sort((a, b) => named(a) - named(b));
}

/** The table shows one section: the open one if it has a match, else the one of the best match. */
export const sectionFor = (hits: Item[], open: string): string => (hits.some((i) => i.kind === open) ? open : hits[0].kind);

/** A chat snippet (\x02 and \x03 around each match) in one line, starting close to its first match. */
export function fromMark(snippet: string): string {
  const text = snippet.replace(/\s+/g, " ");
  const at = text.indexOf("\x02");
  if (at <= 30) return text;
  const space = text.indexOf(" ", at - 30);
  return "… " + text.slice(space < at ? space + 1 : at);
}

/** "/" (not while typing in a field) or Ctrl/Cmd+K, but never while another window is open. */
export function opensSearch(e: { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean }, typing: boolean, dialog: boolean): boolean {
  if (dialog) return false;
  const mod = e.ctrlKey || e.metaKey;
  return (e.key === "/" && !typing && !mod && !e.altKey) || (e.key.toLowerCase() === "k" && mod);
}

export const allOf = (n: number) => (n === 1 ? "Show it on the page" : `Show all ${n} on the page`);
