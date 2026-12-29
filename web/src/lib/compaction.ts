// Compactions on the chat page: plain helpers, tested in tests/compaction.test.mts.

import { amount } from "./tokens.ts";

export type Compaction = { n: number; ts: string | null; turn: number; during: boolean; hidden: number; summary: number; before: number | null; after: number | null };
// summary: its length in letters, 0 when there is none. before/after: the chat's tokens, as Claude Code counted them.

/** The line where Claude Code replaced earlier messages with a summary. */
export function compactionText(c: Compaction, when: string): string {
  const at = `Compacted${when && ` ${when}`}${c.during ? ", during this turn" : ""}`;
  return c.hidden ? `${at} · ${c.hidden.toLocaleString("en-US")} ${c.hidden === 1 ? "message" : "messages"} became a summary` : `${at} · the messages before it aren't in this chat's file`;
}

/** Those shown under this turn (-1: above the first one). */
export const compactionsAt = (all: Compaction[], turn: number) => all.filter((c) => c.turn === turn);

export const compactedTimes = (n: number) => (n > 1 ? `Compacted ${n} times` : n ? "Compacted once" : "");

/** Where an arrow goes: on from the line on screen, else from the turn at the top of the screen (its lines are below it). */
export function nextCompaction(all: Compaction[], step: 1 | -1, from: { on: number | null; turn: number }): number {
  const ahead = all.filter((c) => (from.on !== null ? (c.n - from.on) * step > 0 : step > 0 ? c.turn >= from.turn : c.turn < from.turn));
  return ((step > 0 ? ahead[0] : ahead.at(-1)) ?? (step > 0 ? all.at(-1)! : all[0])).n;
}

/** The summary without the note Claude Code adds for Claude. "Raw" still shows it. */
export const readable = (summary: string) => summary.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, "");

const freed = (c: Compaction) => (c.before !== null && c.after !== null ? Math.max(0, c.before - c.after) : 0);

export const freedText = (c: Compaction) => (freed(c) ? `Freed ${amount(freed(c))} tokens (${amount(c.before!)} → ${amount(c.after!)})` : "");

/** A guess from its length: about 4 letters to a token. */
export const summaryTokens = (c: Compaction) => (c.summary ? `≈ ${amount(Math.ceil(c.summary / 4))}` : "");

/** What was freed, plus the summary that took their place. Adding up their text gives far too little: not all of it is kept here. */
export const originalTokens = (c: Compaction) => (freed(c) ? `≈ ${amount(freed(c) + Math.ceil(c.summary / 4))}` : "");
