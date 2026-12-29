import assert from "node:assert/strict";
import { test } from "node:test";
import { chatFacts } from "../src/lib/chatFacts.ts";

test("a chat's length in words: tools aren't messages", () => {
  assert.equal(chatFacts(11, 80, 674), "11 turns, 80 messages, 674 tools used");
  assert.equal(chatFacts(1, 1, 1), "1 turn, 1 message, 1 tool used");
  assert.equal(chatFacts(1200, 2237, 0), "1,200 turns, 2,237 messages");
});
