// Run: npm test. The words about a new version of wellkept.
import { test } from "node:test";
import assert from "node:assert/strict";
import { updateLine, whatsNew } from "../src/lib/updates.ts";

const now = 1_000_000_000_000, at = now / 1000 - 7200;
const base = { on: true, newer: null, checked: at, failed: false };

test("the line under the switch says what is known", () => {
  assert.equal(updateLine({ ...base, on: false, checked: null }, "0.1.1", now), "");
  assert.equal(updateLine(base, "0.1.1", now), "You have the newest version. Checked 2 h ago.");
  assert.equal(updateLine({ ...base, newer: "0.1.2" }, "0.1.1", now), "wellkept 0.1.2 is out. You have 0.1.1.");
  assert.equal(updateLine({ ...base, failed: true }, "0.1.1", now), "Couldn't reach pypi.org. wellkept tries again within the hour. Last checked 2 h ago.");
  assert.equal(updateLine({ ...base, failed: true, checked: null }, "0.1.1", now), "Couldn't reach pypi.org. wellkept tries again within the hour.");
  // A version that is out stays out, also without internet.
  assert.equal(updateLine({ ...base, newer: "0.1.2", failed: true }, "0.1.1", now), "wellkept 0.1.2 is out. You have 0.1.1.");
});

test("What's new leads to that version's own page", () => {
  assert.equal(whatsNew("0.1.2"), "https://github.com/HafizFasih/wellkept/releases/tag/v0.1.2");
});
