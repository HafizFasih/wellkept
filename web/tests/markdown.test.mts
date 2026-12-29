// Run: npm test (Node's own test runner; Node 24 runs TypeScript directly).
import { test } from "node:test";
import assert from "node:assert/strict";
import { looksLikeMarkdown, prepare, safeHref, splitWrappers, stripLineNumbers } from "../src/lib/markdown.ts";

const table = [
  "┌──────┬───────┐",
  "│ Item │ Verdict │",
  "├──────┼───────┤",
  "│ 13   │ Change │",
  "└──────┴───────┘",
].join("\n");

test("box-drawing tables become one preformatted block", () => {
  const out = prepare(`Before.\n\n${table}\n\nAfter.`);
  assert.equal(out, "Before.\n\n````text\n" + table + "\n````\n\nAfter.");
});

test("a box table right after text still gets its own block", () => {
  assert.equal(prepare(`Intro:\n${table}`), "Intro:\n\n````text\n" + table + "\n````\n");
});

test("box characters inside an existing code block are left alone", () => {
  const src = "```\n" + table + "\n```";
  assert.equal(prepare(src), src);
});

test("a single arrow or line character inside prose is not a table", () => {
  const src = "Item 1 → change it.\nA ─ dash in a sentence.";
  assert.equal(prepare(src), src);
});

test("[[links]] become note links, but not inside code", () => {
  assert.equal(prepare("See [[user profile]] and `[[raw]]`.", { wikiLinks: true }), "See [user profile](#wk-note:user%20profile) and `[[raw]]`.");
  assert.equal(prepare("```\n[[raw]]\n```", { wikiLinks: true }), "```\n[[raw]]\n```");
  assert.equal(prepare("plain [[x]]"), "plain [[x]]"); // chats: no wiki links
});

test("only web and mail links are allowed", () => {
  assert.equal(safeHref("https://example.com/a"), "https://example.com/a");
  assert.equal(safeHref("mailto:a@example.com"), "mailto:a@example.com");
  assert.equal(safeHref("#wk-note:x"), "#wk-note:x");
  for (const bad of ["javascript:alert(1)", "JAVASCRIPT:alert(1)", "data:text/html,x", "file:///etc/passwd", "/api/shutdown", "vbscript:x", ""]) {
    assert.equal(safeHref(bad), null, bad);
  }
});

test("tool output is shown as Markdown only when it clearly is Markdown", () => {
  const preview = "<persisted-output>\nPreview (first 2KB):\n## 1. My own problems\n\n| # | Problem |\n|---|---|\n| P1 | **No dashboard.** |";
  assert.equal(looksLikeMarkdown(preview), true);
  assert.equal(looksLikeMarkdown("Summary\n\n- one\n- two\n- three"), true);
  assert.equal(looksLikeMarkdown("Result: **done** in 3 s"), true);
  // Not Markdown: logs, code, JSON, Read-tool listings, a lone shell comment, **kwargs.
  assert.equal(looksLikeMarkdown("239 passed in 45.71s"), false);
  assert.equal(looksLikeMarkdown('{"ok": true, "items": [1, 2]}'), false);
  assert.equal(looksLikeMarkdown("     1\t# Title\n     2\t\n     3\tSome text"), false);
  assert.equal(looksLikeMarkdown("#!/bin/bash\n# build the dashboard\nnpm run build"), false);
  assert.equal(looksLikeMarkdown("def f(*args, **kwargs):\n    return g(**a, **b)"), false);
  assert.equal(looksLikeMarkdown("- only one dash line"), false);
});

test("Read-tool listings lose their line numbers before rendering", () => {
  const listing = "     1\t## 1. Problems\n     2\t\n     3\t| # | Problem |\n     4\t|---|---|\n     5\t| P1 | **No dashboard.** |";
  assert.equal(stripLineNumbers(listing), "## 1. Problems\n\n| # | Problem |\n|---|---|\n| P1 | **No dashboard.** |");
  assert.equal(stripLineNumbers("12→const a = 1;\n13→const b = 2;"), "const a = 1;\nconst b = 2;");
  // Not a listing: plain text with a few numbers, or a numbered list.
  assert.equal(stripLineNumbers("239 passed in 45.71s"), null);
  assert.equal(stripLineNumbers("1. first\n2. second"), null);
  assert.equal(stripLineNumbers("     1\tonly\nsome other line\nand another"), null);
});

test("paths in prose are shown as code; URLs, code and links are left alone", () => {
  assert.equal(prepare("Saved to: /home/jane/.claude/x/y.txt."), "Saved to: `/home/jane/.claude/x/y.txt`.");
  assert.equal(prepare("Edit docs/design.md and ~/.wellkept/run.json, then C:\\Users\\Jane\\a.txt"), "Edit `docs/design.md` and `~/.wellkept/run.json`, then `C:\\Users\\Jane\\a.txt`");
  assert.equal(prepare("(see src/wellkept/cli.py)"), "(see `src/wellkept/cli.py`)");
  for (const same of ["See https://example.com/a/b.html now", "Run `cat /etc/hosts` first", "[spec](docs/spec.md)", "and/or 12/22/2026", "@types/node is fine", "**bold** text", "about ~85% full, ~5 s timeout"]) {
    assert.equal(prepare(same), same);
  }
  assert.equal(prepare("```\ncat /etc/hosts\n```"), "```\ncat /etc/hosts\n```");
});

test("Claude Code's wrapper tags become typed parts", () => {
  const persisted = "<persisted-output>\nOutput too large (33.5KB). Full output saved to: /home/jane/.claude/p/t.txt\n\nPreview (first 2KB):\n## Title\n</persisted-output>";
  assert.deepEqual(splitWrappers(persisted), [{ kind: "persisted", size: "33.5KB", path: "/home/jane/.claude/p/t.txt", body: "## Title" }]);
  assert.deepEqual(splitWrappers("Look:\n<pasted_content id=\"d643\">\nhello\n</pasted_content>\nthanks"), [
    { kind: "text", body: "Look:" },
    { kind: "pasted", body: "hello" },
    { kind: "text", body: "thanks" },
  ]);
  assert.deepEqual(
    splitWrappers("<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>t</tool-use-id>\n<output-file>/tmp/x.output</output-file>\n<status>completed</status>\n<summary>Background command \"CI\" completed (exit code 0)</summary>\n</task-notification>"),
    [{ kind: "task", status: "completed", body: "Background command \"CI\" completed (exit code 0)" }],
  );
  assert.deepEqual(splitWrappers("<command-name>/reload-plugins</command-name>\n            <command-message>reload-plugins</command-message>\n            <command-args>now</command-args>"), [
    { kind: "command", body: "/reload-plugins now" },
  ]);
  assert.deepEqual(splitWrappers("<tool_use_error>File has not been read yet.</tool_use_error>"), [{ kind: "error", body: "File has not been read yet." }]);
  // Unknown or unclosed tags stay text.
  assert.deepEqual(splitWrappers("<div class=\"x\">hi</div>"), [{ kind: "text", body: "<div class=\"x\">hi</div>" }]);
  assert.deepEqual(splitWrappers("<pasted_content id=\"1\">\nno end"), [{ kind: "text", body: "<pasted_content id=\"1\">\nno end" }]);
});

test("wrapper edge cases seen in real chats", () => {
  // The closing tag can repeat the id.
  assert.deepEqual(splitWrappers('<pasted_content id="d643">\nhi\n</pasted_content id="d643">'), [{ kind: "pasted", body: "hi" }]);
  // The index keeps 2,000 characters of tool output, so the closing tag may be cut off.
  assert.deepEqual(splitWrappers("<persisted-output>\nOutput too large (3KB). Full output saved to: /home/j/t.txt\n\nPreview (first 2KB):\nabc"), [
    { kind: "persisted", size: "3KB", path: "/home/j/t.txt", body: "abc" },
  ]);
});
