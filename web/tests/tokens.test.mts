import assert from "node:assert/strict";
import { test } from "node:test";
import { amount, spent, typed } from "../src/lib/tokens.ts";

const t = { read: 503_591, wrote: 1_618, times: 2, helpers_read: 0, helpers_wrote: 0 };

test("amounts are short", () => {
  assert.deepEqual([0, 5, 950, 999, 1000, 1618, 9_960, 10_400, 503_591, 999_600, 3_531_430].map(amount), ["0", "5", "950", "999", "1k", "1.6k", "10k", "10k", "504k", "1M", "3.5M"]);
});

test("your message is an estimate from its length", () => {
  assert.equal(typed("yes, commit it"), "≈ 4 tokens");
  assert.equal(typed("a"), "≈ 1 token");
  assert.equal(typed("x".repeat(8000)), "≈ 2k tokens");
  assert.equal(typed("  "), "");
  assert.equal(typed("x".repeat(20_000)), "more than 5k tokens"); // wellkept keeps only the start of a longer one
});

test("a turn says what Claude wrote and read, and how often it read the chat", () => {
  assert.equal(spent(t).line, "Claude wrote 1.6k tokens · read 504k (the chat, 2 times)");
  assert.equal(spent({ ...t, times: 1 }).line, "Claude wrote 1.6k tokens · read 504k (the whole chat)");
  assert.equal(spent({ ...t, wrote: 1, times: 1 }).line, "Claude wrote 1 token · read 504k (the whole chat)");
  assert.equal(spent({ ...t, helpers_read: 40_000, helpers_wrote: 2_000 }).line, "Claude wrote 1.6k tokens · read 504k (the chat, 2 times) · helpers wrote 2k, read 40k");
});

test("the exact numbers and what they mean are one hover away", () => {
  assert.equal(spent(t).more, "Wrote 1,618 tokens, with its thinking and steps. Read 503,591 tokens: the chat again before each answer or step. Reading again costs far less than writing.");
});
