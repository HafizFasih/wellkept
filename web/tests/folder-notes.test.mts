// The notes of one memory folder, on its page in the Inventory.
import test from "node:test";
import assert from "node:assert/strict";
import { notesOf, openAtFirst, linkTo } from "../src/lib/folderNotes.ts";

const folder = (id: string, home: string, source: string) => ({ id, home, source });
const note = (id: string, folder: string, name = id, links: object[] = []) => ({ id, folder, name, links });
const mem = {
  folders: [folder("f1", "wsl", "~/.claude/projects/-a/memory"), folder("f2", "windows", "~/.claude/projects/-a/memory")],
  notes: [note("n2", "f1", "Zebra"), note("n1", "f1", "Apple", [{ target: "zebra", note: "n2" }, { target: "far", note: "n3" }, { target: "new", note: null }]), note("n3", "f2")],
} as never;

test("the notes of this folder only, by name; WSL and Windows can have the same path", () => {
  assert.deepEqual(notesOf(mem, { home: "wsl", source: "~/.claude/projects/-a/memory" }).map((n) => n.id), ["n1", "n2"]);
  assert.deepEqual(notesOf(mem, { home: "windows", source: "~/.claude/projects/-a/memory" }).map((n) => n.id), ["n3"]);
  assert.deepEqual(notesOf(mem, { home: "wsl", source: "~/elsewhere" }), []);
});

test("a single note is open already; of several, you choose", () => {
  assert.deepEqual(openAtFirst([note("a", "f1")] as never), ["a"]);
  assert.deepEqual(openAtFirst([note("a", "f1"), note("b", "f1")] as never), []);
});

test("a [[link]] opens the note it names, when that note is here", () => {
  const list = notesOf(mem, { home: "wsl", source: "~/.claude/projects/-a/memory" });
  assert.equal(linkTo(list[0], "zebra", list), "n2");
  assert.equal(linkTo(list[0], "far", list), null); // in another folder
  assert.equal(linkTo(list[0], "new", list), null); // not written yet
});
