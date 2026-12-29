import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { sources } from "../src/lib/chatSource.ts";

const said = (...a: Parameters<typeof sources>) => sources(...a).map((s) => `${s.id}|${s.label} ${s.count}`);

test("all chats, or only those of Claude Code or claude.ai", () => {
  assert.deepEqual(said(69, 146, true), ["|All 215", "code|Claude Code 69", "claude-ai|claude.ai 146"]);
});

test("claude.ai chats are on neither side, so WSL or Windows alone has none", () => {
  assert.deepEqual(said(60, 146, false), ["|All 60", "code|Claude Code 60", "claude-ai|claude.ai 0"]);
});

test("nothing imported: there is nothing to switch", () => {
  assert.deepEqual(said(69, 0, true), []);
});

test("the Chats page has the switch in place of the filter, and it stays when one side is chosen", () => {
  const src = readFileSync(new URL("../src/app/chats/page.tsx", import.meta.url), "utf8");
  assert.match(src, /role="radiogroup" aria-label="Source"/);
  assert.doesNotMatch(src, /anyLabel="All sources"|imported > 0 && inAll/);
  assert.match(src, /belong to neither WSL nor Windows/);
  assert.ok(src.indexOf("<ImportChats") < src.indexOf("{/* Filters */}")); // importing is no filter: it stands beside the heading
  assert.match(src, /filtered = !!\(view\.project/); // the switch isn't a filter to clear
});
