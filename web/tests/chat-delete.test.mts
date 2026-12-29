import assert from "node:assert/strict";
import { sideName } from "../src/lib/side.ts";
import { KINDS } from "../src/lib/trash.ts";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { backText, deletedText, goes, keepUndo, takeUndo } from "../src/lib/chatDelete.ts";

const p = { confirm_id: "c", title: "T", home_label: "WSL", imported: false, helpers: 5, results: 12, bytes: 4_200_000, warnings: [] };

test("what goes to the trash, in words", () => {
  assert.equal(goes(p), "The chat, 5 helper chats and 12 tool results (4.2 MB)");
  assert.equal(goes({ ...p, helpers: 1, results: 0 }), "The chat and 1 helper chat (4.2 MB)");
  assert.equal(goes({ ...p, helpers: 0, results: 1 }), "The chat and 1 tool result (4.2 MB)");
  assert.equal(goes({ ...p, helpers: 0, results: 0 }), "The chat (4.2 MB)");
  assert.equal(deletedText("Fix the login"), "Deleted “Fix the login”. It's in wellkept's trash.");
  assert.ok(deletedText("x".repeat(200)).length < 100);
});

test("Undo says where it goes", () => {
  assert.match(backText("Ubuntu on WSL"), /where it was in Ubuntu on WSL/);
  assert.equal(backText("claude.ai"), "The chat comes back to wellkept.");
});

test("Undo is handed to the Chats page once", () => {
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) };
  assert.equal(takeUndo(store), null);
  keepUndo(store, "t1", "Fix the login");
  assert.deepEqual(takeUndo(store), { text: deletedText("Fix the login"), name: "Fix the login", chat_trash_id: "t1" });
  assert.equal(takeUndo(store), null);
  store.setItem("wellkept-deleted-chat", "{broken");
  assert.equal(takeUndo(store), null);
});

test("every chat has Delete, an imported one too, and the Trash page can restore it", () => {
  const page = readFileSync(new URL("../src/app/chat/page.tsx", import.meta.url), "utf8");
  assert.match(page, /\{s && \([\s\S]{0,400}!s\.read_only[\s\S]*<DeleteChat/);
  const trash = readFileSync(new URL("../src/app/trash/page.tsx", import.meta.url), "utf8");
  assert.match(trash, /entry\.undo === "chat"/);
  assert.equal(KINDS.chat.one, "Chat");
  assert.equal(sideName("claude-ai"), "claude.ai"); // not "This machine"
});
