import assert from "node:assert/strict";
import { test } from "node:test";
import type { Item } from "../src/lib/api.ts";
import { fromMark, inventoryHits, opensSearch, sectionFor } from "../src/lib/search.ts";

const item = (id: string, kind: string, name: string, more: Partial<Item> = {}) =>
  ({ id, home: "wsl", kind, name, source: "/x", scope: "user", project: null, badges: [], detail: {}, ...more }) as unknown as Item;

test("inventory: names that match come before other matches, across all sections", () => {
  const items = [item("1", "hook", "Stop", { source: "/x/release.sh" }), item("2", "skill", "release"), item("3", "agent", "reviewer")];
  assert.deepEqual(inventoryHits(items, "rel").map((i) => i.id), ["2", "1"]);
  assert.deepEqual(inventoryHits(items, "  "), []);
});

test("show in the table: the open section if it has a match, else the best match's section", () => {
  const hits = [item("2", "skill", "release"), item("1", "hook", "Stop")];
  assert.equal(sectionFor(hits, "hook"), "hook");
  assert.equal(sectionFor(hits, "mcp"), "skill");
});

test("a chat snippet starts close to the marked word, so one line shows it", () => {
  const long = `${"word ".repeat(30)}\x02zebra\x03 after`;
  const cut = fromMark(long);
  assert.ok(cut.startsWith("… ") && cut.indexOf("\x02") <= 32 && cut.endsWith("\x02zebra\x03 after"), JSON.stringify(cut));
  assert.equal(fromMark("a \x02zebra\x03"), "a \x02zebra\x03");
  assert.equal(fromMark("line\none"), "line one");
});

test("the keys that open the search: / outside a text field, Ctrl+K anywhere, never over a dialog", () => {
  const key = (k: string, more = {}) => ({ key: k, ctrlKey: false, metaKey: false, altKey: false, ...more });
  assert.equal(opensSearch(key("/"), false, false), true);
  assert.equal(opensSearch(key("/"), true, false), false);
  assert.equal(opensSearch(key("k", { ctrlKey: true }), true, false), true);
  assert.equal(opensSearch(key("k"), false, false), false);
  assert.equal(opensSearch(key("k", { ctrlKey: true }), false, true), false);
  assert.equal(opensSearch(key("/", { ctrlKey: true }), false, false), false);
});
