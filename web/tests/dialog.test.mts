// Run: npm test. The dialog in front of every write.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("a long change doesn't leave empty space under the buttons", () => {
  // Words only for screen readers are positioned; without a positioned box they stick out of its scrolling and make the dialog longer.
  const src = readFileSync(new URL("../src/components/ChangeDialog.tsx", import.meta.url), "utf8");
  const box = src.match(/<pre className=\{`([^`]*)`/)![1];
  assert.match(src, /sr-only/);
  assert.match(box, /\brelative\b[^`]*overflow-auto/);
});
