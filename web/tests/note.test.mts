// Run: npm test. "Save as note" on the chat page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fromSelection, MAX_LINE, placeTip } from "../src/lib/note.ts";

test("a short selection is the decision itself", () => {
  assert.deepEqual(fromSelection("  No PayPal: it doesn't work here \n"), { line: "No PayPal: it doesn't work here", text: "" });
});

test("a longer one, or more lines, goes to the details and leaves the line to you", () => {
  assert.deepEqual(fromSelection("one\ntwo"), { line: "", text: "one\ntwo" });
  const long = "x".repeat(200);
  assert.deepEqual(fromSelection(long), { line: "", text: long });
  assert.ok(MAX_LINE >= 160);
});

test("nothing selected: both empty", () => {
  assert.deepEqual(fromSelection(" \n "), { line: "", text: "" });
});

test("the button sits under the end of the selection, and stays in reach while you scroll", () => {
  const box = { left: 100, right: 700, top: 200, bottom: 600 }, size = { w: 120, h: 32 };
  assert.deepEqual(placeTip({ right: 400, bottom: 300 }, box, size), { x: 340, y: 306 });
  assert.deepEqual(placeTip({ right: 700, bottom: 300 }, box, size), { x: 580, y: 306 }); // not past the side
  assert.deepEqual(placeTip({ right: 110, bottom: 300 }, box, size), { x: 100, y: 306 });
  assert.equal(placeTip({ right: 400, bottom: 5000 }, box, size)?.y, 564); // the end is further down
  assert.equal(placeTip({ right: 400, bottom: -900 }, box, size)?.y, 204); // or scrolled away above
  assert.equal(placeTip({ right: 400, bottom: 300 }, { ...box, bottom: 230 }, size), null); // the text itself is off screen
});
