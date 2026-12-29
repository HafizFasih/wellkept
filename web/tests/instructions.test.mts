// Run: npm test. "What loads" in the Inventory.
import { test } from "node:test";
import assert from "node:assert/strict";
import { about, subfolderLine, summary, things, withLine } from "../src/lib/describe.ts";
import type { Item } from "../src/lib/api.ts";

const start = (files: number, tokens: number) => ({ kind: "start", detail: { files: Array(files).fill({}), tokens } }) as unknown as Item;

test("a row says how many files load, and the number has its own column", () => {
  assert.equal(summary(start(2, 618)), "2 files");
  assert.equal(summary(start(1, 18_923)), "1 file");
  assert.equal(summary(start(0, 0)), "No instruction files load");
});

test("small sizes aren't rounded to nothing", () => {
  assert.equal(about(2), "≈ 2");
  assert.equal(about(152), "≈ 150");
  assert.equal(about(1625), "≈ 1,600");
});

test("the subfolder line: a terminal asks first, only claude -p is silent", () => {
  const line = subfolderLine({ files: 3, tokens: 16_179 });
  assert.match(line, /3 imports \(≈ 16,200 tokens\)/);
  assert.match(line, /terminal asks first, with "No" preselected/);
  assert.match(line, /only claude -p drops them silently/);
  assert.match(subfolderLine({ files: 1, tokens: 90 }), /1 import .* drops it silently/);
  assert.equal(subfolderLine({ files: 0, tokens: 0 }), "");
});

test("the added line gets its own paragraph and keeps the rest of the file", () => {
  assert.equal(withLine("rules", "@AGENTS.md"), "rules\n\n@AGENTS.md\n");
  assert.equal(withLine("rules\n", "@AGENTS.md"), "rules\n\n@AGENTS.md\n");
  assert.equal(withLine("rules\n\n", "@AGENTS.md"), "rules\n\n@AGENTS.md\n");
  assert.equal(withLine("", "@AGENTS.md"), "@AGENTS.md\n");
});

test("what loads is a view of the files, not more things", () => {
  assert.equal(things([start(1, 1), { kind: "skill" } as unknown as Item]), 1);
});
