// A hook in plain words: its script's name, and when it runs.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { hookTitle, hookWhen } from "../src/lib/hookwords.ts";
import { matches, summary, titleOf } from "../src/lib/describe.ts";
import type { Item } from "../src/lib/api.ts";

const when = (event: string, matcher = "*", only?: string) => hookWhen({ event, matcher, only });

test("when it runs", () => {
  assert.equal(when("PreToolUse", "Bash|Edit|Write|MultiEdit|NotebookEdit"), "Before a command or a file edit");
  assert.equal(when("PostToolUse", "Edit|Write|MultiEdit"), "After a file edit");
  assert.equal(when("PreToolUse"), "Before anything Claude does with a tool");
  assert.equal(when("PostToolUse", "Bash, Read, WebFetch"), "After a command, a file read or a web lookup");
  assert.equal(when("PostToolUseFailure", "Bash"), "After a command that failed");
  assert.equal(when("PermissionRequest", "ExitPlanMode"), "When Claude asks you to approve its plan");
  assert.equal(when("PermissionRequest", "Bash"), "When Claude asks your permission for a command");
  assert.equal(when("PermissionRequest"), "When Claude asks your permission");
  assert.equal(when("SessionStart", "startup|resume|compact"), "When a chat starts, is continued or was compacted");
  assert.equal(when("SessionStart"), "When a chat starts or is continued");
  assert.equal(when("Stop"), "When Claude finishes an answer");
  assert.equal(when("SubagentStop", "reviewer"), "When an agent finishes (reviewer)");
  assert.equal(when("PreToolUse", "mcp__github__create_issue|mcp__memory__.*"), "Before a tool of github or a tool of memory");
});

test("what it doesn't know stays as it is written, never guessed", () => {
  assert.equal(when("SomethingNew"), "On SomethingNew");
  assert.equal(when("SomethingNew", "x"), "On SomethingNew (x)");
  assert.equal(when("PreToolUse", "^(Ba|z)sh$"), "Before tools that match ^(Ba|z)sh$");
  assert.equal(when("PreToolUse", "NewTool"), "Before NewTool");
  assert.equal(when("PreToolUse", "Bash", "Bash(git push *)"), "Before a command, only for Bash(git push *)");
});

test("its name", () => {
  assert.equal(hookTitle({ script: "guard.py", type: "command" }), "guard.py");
  assert.equal(hookTitle({ guard: "wellkept-secret-files-5e7137.sh", script: "wellkept-secret-files-5e7137.sh" }), "Guard: secret files");
  assert.equal(hookTitle({ type: "command" }), "Command without a script");
  assert.equal(hookTitle({ type: "http" }), "Call to a web address");
  assert.equal(hookTitle({ type: "prompt" }), "Question to a Claude model");
});

const hook = { id: "h", kind: "hook", name: "PreToolUse · Bash", source: "~/.claude/settings.json", project: null, badges: [], detail: { event: "PreToolUse", matcher: "Bash", command: "python3 x/guard.py --strict", script: "guard.py", about: "Stops pushes." } } as unknown as Item;

test("everywhere the same, and search still finds the technical names", () => {
  assert.deepEqual([titleOf(hook), summary(hook)], ["guard.py", "Before a command"]);
  assert.equal(titleOf({ ...hook, kind: "skill", name: "docs" }), "docs");
  for (const q of ["PreToolUse", "bash", "--strict", "guard.py", "before a command", "stops pushes"]) assert.ok(matches(hook, q), q);
  assert.ok(!matches(hook, "PostToolUse"));
  for (const f of ["app/inventory/Inventory.tsx", "components/ItemView.tsx", "lib/overview.ts", "lib/search.ts"]) assert.match(readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8"), /\btitleOf\b/, f);
});

test("the hook of a guard that is turned off never runs", () => assert.equal(when("PreToolUse", "wellkept-off"), "Never: this guard is turned off"));
