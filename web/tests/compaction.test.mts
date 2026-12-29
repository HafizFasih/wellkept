// Run: npm test. The compaction lines on the chat page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { compactedTimes, compactionText, compactionsAt, freedText, nextCompaction, originalTokens, readable, summaryTokens } from "../src/lib/compaction.ts";

const c = (o = {}) => ({ n: 1, ts: "2026-12-24T09:18:00.000Z", turn: 3, during: false, hidden: 74, summary: 16426, before: 378190, after: 148549, ...o });

test("what a compaction line says", () => {
  assert.equal(compactionText(c(), "09:18"), "Compacted 09:18 · 74 messages became a summary");
  assert.equal(compactionText(c({ hidden: 1 }), "09:18"), "Compacted 09:18 · 1 message became a summary");
  assert.equal(compactionText(c({ during: true }), "09:18"), "Compacted 09:18, during this turn · 74 messages became a summary");
  assert.equal(compactionText(c({ hidden: 0 }), "09:18"), "Compacted 09:18 · the messages before it aren't in this chat's file");
  assert.equal(compactionText(c(), ""), "Compacted · 74 messages became a summary");
});

test("the tokens: freed is counted, the other two are estimates", () => {
  assert.equal(freedText(c()), "Freed 230k tokens (378k → 149k)");
  assert.equal(summaryTokens(c()), "≈ 4.1k");
  assert.equal(originalTokens(c()), "≈ 234k"); // what was freed, plus the summary that took their place
});

test("a number that isn't known isn't shown", () => {
  for (const o of [{ after: null }, { before: null }, { after: 400000 }]) {
    assert.equal(freedText(c(o)), "");
    assert.equal(originalTokens(c(o)), "");
  }
  assert.equal(summaryTokens(c({ summary: 0 })), "");
});

test("each line sits under its turn; one from before the first turn sits on top", () => {
  const all = [c({ n: 1, turn: -1 }), c({ n: 2 }), c({ n: 3 })];
  assert.deepEqual(compactionsAt(all, 3).map((x) => x.n), [2, 3]);
  assert.deepEqual(compactionsAt(all, -1).map((x) => x.n), [1]);
  assert.deepEqual(compactionsAt(all, 4), []);
});

test("the arrows go on from the line on screen, else from the turn you are reading", () => {
  const all = [c({ n: 1, turn: 2 }), c({ n: 2, turn: 8 }), c({ n: 3, turn: 8 }), c({ n: 4, turn: 20 })];
  assert.equal(nextCompaction(all, 1, { on: 2, turn: 8 }), 3);
  assert.equal(nextCompaction(all, -1, { on: 2, turn: 8 }), 1);
  assert.equal(nextCompaction(all, 1, { on: null, turn: 5 }), 2);
  assert.equal(nextCompaction(all, -1, { on: null, turn: 10 }), 3);
  assert.equal(nextCompaction(all, 1, { on: null, turn: 0 }), 1);
  // nothing further that way: the nearest one there is
  assert.equal(nextCompaction(all, 1, { on: 4, turn: 20 }), 4);
  assert.equal(nextCompaction(all, 1, { on: null, turn: 30 }), 4);
  assert.equal(nextCompaction(all, -1, { on: null, turn: 0 }), 1);
});

test("the formatted summary leaves out Claude Code's own note to Claude", () => {
  assert.equal(readable("Start\n<system-reminder>\n<x>Bash</x>\n</system-reminder>\nSummary:"), "Start\n\nSummary:");
});

test("how often, under the title", () => {
  assert.equal(compactedTimes(0), "");
  assert.equal(compactedTimes(1), "Compacted once");
  assert.equal(compactedTimes(2), "Compacted 2 times");
});
