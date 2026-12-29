import assert from "node:assert/strict";
import { test } from "node:test";
import { copyNotesWords, movedLine, reconnectWords, undoMoved } from "../src/lib/moved.ts";

const row = (old: string, notes: number, chats = 0) => ({ old, new: "/n", notes, chats });

test("the line counts a project once, also when two folders fit", () => {
  assert.equal(movedLine([row("/a", 5), row("/b", 5)]), "2 projects look moved. Claude no longer finds their 10 notes.");
  assert.equal(movedLine([row("/a", 1, 2), row("/a", 1, 2)]), "1 project looks moved. Claude no longer finds its 1 note and 2 chats.");
  assert.equal(movedLine([row("/a", 0)]), "1 project looks moved. A setting still names its old folder.");
});

test("the dialog says what comes along, and when notes are joined", () => {
  const p = { notes: [{ as: "a.md" }], chats: 0, joined: false, settings: [] };
  assert.equal(reconnectWords(p), "Claude finds 1 note in the new place again. Your project's own files aren't touched. You can undo this.");
  assert.match(reconnectWords({ ...p, joined: true }), /both sets are joined/);
  assert.match(reconnectWords({ ...p, notes: [], settings: ["+x"] }), /^The setting that names the old folder is put right\./);
});

test("undo says what goes back", () => {
  assert.match(undoMoved({ exact: true, notes: 2, chats: 1, added: 0, changed: 0 }), /^2 notes and 1 chat go back to the old place, exactly as before\./);
  assert.match(undoMoved({ exact: false, notes: 1, chats: 0, added: 1, changed: 0 }), /^1 note goes back to the old place, notes as they are now \(1 new\)\./);
});

test("a copy says that the originals stay", () => {
  const files = [{ name: "a.md" }, { name: "MEMORY.md" }];
  assert.equal(copyNotesWords({ files, joined: false, from: "Windows" }), "1 new note, and its line in MEMORY.md. The originals on Windows stay. You can undo this.");
  assert.match(copyNotesWords({ files: [...files, { name: "b.md" }], joined: true, from: "WSL" }), /^2 new notes, and their lines in MEMORY.md\. The notes that are there stay as they are\./);
  assert.match(copyNotesWords({ files: [{ name: "MEMORY.md" }], joined: true, from: "WSL" }), /^Only MEMORY.md changes/);
});
