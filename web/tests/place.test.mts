// Run: npm test. Where a project's notes are kept, in words.
import { test } from "node:test";
import assert from "node:assert/strict";
import { exactChanges, placeOf, undoWords } from "../src/lib/place.ts";

const folder = (moved: object | null, more = {}) => ({ known_project: true, in_git: true, source: "~/x", moved: moved && { missing: false, left: 0, uncommitted: 0, in_repo: ".claude/memory", undo: "u", ...moved }, ...more });

test("notes in the usual place can move only when the project is a git repo", () => {
  assert.deepEqual(placeOf(folder(null), 8), { text: "8 notes · only on this computer", action: "move" });
  assert.deepEqual(placeOf(folder(null), 1), { text: "1 note · only on this computer", action: "move" });
  assert.deepEqual(placeOf(folder(null, { in_git: false }), 8), { text: "8 notes · only on this computer", action: null });
  assert.equal(placeOf(folder(null, { known_project: false }), 8).action, null);
  assert.equal(placeOf(folder(null), 0).action, null);
});

test("notes in the repo say whether git has them", () => {
  assert.deepEqual(placeOf(folder({ uncommitted: 9 }), 8), { text: "8 notes · in the repo · 9 files not committed yet", action: "undo" });
  assert.equal(placeOf(folder({ uncommitted: 1 }), 8).text, "8 notes · in the repo · 1 file not committed yet");
  assert.equal(placeOf(folder({}), 8).text, "8 notes · in the repo · committed");
  assert.equal(placeOf(folder({ uncommitted: null }), 8).text, "8 notes · in the repo");
  assert.equal(placeOf(folder({ undo: null }), 8).action, null);
  assert.equal(placeOf(folder({ missing: true }), 0).text, "0 notes · the folder isn't there");
});

test("a setting that points outside the project", () => {
  assert.deepEqual(placeOf(folder({ in_repo: null, undo: null }), 3), { text: "3 notes · in ~/x, because of a setting", action: null });
});

test("how much changes", () => {
  assert.equal(exactChanges(9, false), "Exact changes (9 files, 1 setting)");
  assert.equal(exactChanges(1, true), "Exact changes (1 file, 1 setting, 1 line for git)");
});

test("what an undo does", () => {
  const p = { joined: false, exact: true, added: 0, changed: 0, gone: [], in_git: false };
  assert.equal(undoWords(p), "The notes go back to Claude Code's own folder, exactly as they were, and the setting is removed.");
  assert.equal(
    undoWords({ ...p, exact: false, added: 1, changed: 2, gone: ["a.md"], in_git: true }),
    "The notes go back to Claude Code's own folder as they are now (1 new, 2 changed), and the setting is removed. Deleted since the move, so not coming back: a.md. Git will show the notes as deleted from the repo; wellkept doesn't commit that.",
  );
  assert.equal(undoWords({ ...p, joined: true }), "These notes go back to the old folder, where Claude doesn't look now.");
});
