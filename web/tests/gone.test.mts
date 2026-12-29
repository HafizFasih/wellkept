import test from "node:test";
import assert from "node:assert/strict";
import { goneLine, leftOf, sortGone } from "../src/lib/gone.ts";

const g = (project: string, more = {}) => ({ home: "wsl", project, chats: 0, notes: 0, servers: 0, ...more });

test("old projects with something left come first, the bare names stay apart", () => {
  const got = sortGone([g("/z"), g("/b", { chats: 1 }), g("/a"), g("/c", { notes: 2, servers: 1 })]);
  assert.deepEqual(got.left.map((x) => x.project), ["/b", "/c"]);
  assert.deepEqual(got.bare.map((x) => x.project), ["/a", "/z"]);
});

test("what is left, in words", () => {
  assert.equal(leftOf(g("/a", { notes: 2, chats: 1, servers: 1 })), "2 notes, 1 chat, 1 MCP server");
  assert.equal(leftOf(g("/a", { servers: 2 })), "2 MCP servers");
  assert.equal(leftOf(g("/a")), "");
});

test("the line says how many", () => {
  assert.equal(goneLine(53), "53 old project folders are gone.");
  assert.equal(goneLine(1), "1 old project folder is gone.");
});
