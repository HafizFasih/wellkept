import { test } from "node:test";
import assert from "node:assert/strict";
import { PAGE, pageItems, stepLines, toolSummary, turnCount, windowStart } from "../src/lib/turns.ts";

const m = (id: number, role: string, kind: string, text: string) => ({ id, role, kind, ts: null, branch: null, text, target: false });

test("a tool call reads as its name and what it was for", () => {
  assert.deepEqual(toolSummary('Bash {"command": "ls -la", "description": "List files"}'), { name: "Bash", what: "List files" });
  assert.deepEqual(toolSummary('Read {"file_path": "/home/j/a.md"}'), { name: "Read", what: "/home/j/a.md" });
  assert.deepEqual(toolSummary('Grep {"pattern": "TODO", "path": "src"}'), { name: "Grep", what: "TODO" });
  // Input cut by the index (not valid JSON any more): still found.
  assert.deepEqual(toolSummary('Bash {"command": "python3 - <<EOF\\nprint(1)\\n", "descr'), { name: "Bash", what: "python3 - <<EOF" });
  assert.deepEqual(toolSummary("TodoWrite {}"), { name: "TodoWrite", what: "" });
  assert.equal(toolSummary('Bash {"command": "' + "x".repeat(300) + '"}').what.length <= 121, true);
});

test("steps become lines: notes, and each tool call paired with its output in order", () => {
  const lines = stepLines([
    m(1, "assistant", "text", "Let me look.\nMore detail."),
    m(2, "assistant", "tool", 'Bash {"command": "ls"}'),
    m(3, "assistant", "tool", 'Read {"file_path": "/a"}'),
    m(4, "user", "tool", "a.txt"),
    m(5, "user", "tool", "contents of a"),
    m(6, "user", "tool", "an output with no call"),
  ]);
  assert.deepEqual(
    lines.map((l) => [l.kind, l.items.map((x) => x.id)]),
    [["note", [1]], ["tool", [2, 4]], ["tool", [3, 5]], ["output", [6]]],
  );
  assert.equal(lines[0].title, "Let me look.");
  assert.equal(lines[1].title, "ls");
  assert.equal(lines[1].name, "Bash");
});

test("the page always shows a full window of 18 turns", () => {
  assert.equal(PAGE, 18);
  // Opening near a turn: two turns of lead-in, never past either end.
  assert.equal(windowStart(0, 109), 0);
  assert.equal(windowStart(1, 109), 0);
  assert.equal(windowStart(61, 109), 59);
  assert.equal(windowStart(108, 109), 91); // the last window is full: turns 91..108
  assert.equal(windowStart(3, 4), 0); // a short chat: everything
  // Paging moves a whole window and stays full at the ends.
  assert.equal(windowStart(18 + 18, 109, 0), 36); // "next" from 18
  assert.equal(windowStart(90 + 18, 109, 0), 91);
  assert.equal(windowStart(5 - 18, 109, 0), 0); // "previous" from 5
});

test("a page of fork turns keeps each compaction divider with the turn after it", () => {
  const turn = (n: number) => ({ kind: "turn", n });
  const items = [turn(1), { kind: "compaction" }, turn(2), turn(3), { kind: "compaction" }, turn(4), turn(5)];
  assert.deepEqual(pageItems(items, 0, 2), [turn(1), { kind: "compaction" }, turn(2)]);
  assert.deepEqual(pageItems(items, 2, 2), [turn(3), { kind: "compaction" }, turn(4)]);
  assert.deepEqual(pageItems(items, 4, 2), [turn(5)]);
  assert.equal(turnCount(items), 5);
  assert.deepEqual(pageItems([], 0, 2), []);
});

test("a call with real line breaks in its input still says what it was for", () => {
  assert.deepEqual(toolSummary('Write {"note": "first line\nsecond\tline"}'), { name: "Write", what: "first line" });
});
