// Run: npm test. What the dialog in front of every write shows, line by line.
import { test } from "node:test";
import assert from "node:assert/strict";
import { gapText, nextStop } from "../src/lib/diff.ts";

test("a jump in the file is only dots; a sentence for the user is shown", () => {
  assert.equal(gapText("@@ -1,4 +1,2 @@"), "…");
  assert.equal(gapText("@@ -0,0 +1 @@"), "…");
  assert.equal(gapText("@@ Only line endings change. @@"), "Only line endings change.");
  assert.equal(gapText(" @@ from the file itself"), null); // a line of the file starts with its sign
  assert.equal(gapText("+@@ -1 @@"), null);
});

test("Tab goes round inside the dialog", () => {
  assert.equal(nextStop(3, 2, false), 0); // from the last to the first
  assert.equal(nextStop(3, 0, true), 2);
  assert.equal(nextStop(3, 1, false), null); // the browser does it
  assert.equal(nextStop(3, -1, false), 0); // the focus was outside
  assert.equal(nextStop(3, -1, true), 2);
  assert.equal(nextStop(0, -1, false), -1); // all disabled while it saves: stay
});
