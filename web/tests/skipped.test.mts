// Run: npm test. The Chats page's line about chats that couldn't be read.
import { test } from "node:test";
import assert from "node:assert/strict";
import { skippedText } from "../src/lib/skipped.ts";

test("no line when every chat was read, or nothing is known yet", () => {
  assert.equal(skippedText(null), "");
  assert.equal(skippedText(undefined), "");
  assert.equal(skippedText({ unreadable: 0 }), "");
});

test("says how many, what that means and where to look", () => {
  assert.equal(
    skippedText({ unreadable: 1 }),
    "1 chat couldn't be read completely, so some of it may be missing or out of date here. ~/.wellkept/log.txt names it.",
  );
  assert.equal(
    skippedText({ unreadable: 3 }),
    "3 chats couldn't be read completely, so some of them may be missing or out of date here. ~/.wellkept/log.txt names them.",
  );
});
