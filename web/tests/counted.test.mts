import test from "node:test";
import assert from "node:assert/strict";
import { counted, SECTIONS, things } from "../src/lib/describe.ts";

const items = ["skill", "skill", "mcp", "start", "start", "permission", "memory"].map((kind) => ({ kind })) as never[];

test("the list behind the headline adds up to its number", () => {
  const got = counted(items);
  assert.equal(got.reduce((n, x) => n + x.n, 0), things(items));
  assert.deepEqual(got.map((x) => [x.kind, x.n]), [["mcp", 1], ["skill", 2], ["permission", 1], ["memory", 1]]); // the dock's order, without empty ones
});

test("every section that is counted says in plain words what it is", () => {
  for (const s of SECTIONS) if (s.kind !== "start" && s.kind !== "guard") assert.ok(s.what.length > 10, s.kind);
});
