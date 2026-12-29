// Run: npm test. The short name of the side something is on.
import { test } from "node:test";
import assert from "node:assert/strict";
import { sideName } from "../src/lib/side.ts";

test("a side has the name the other pages use", () => {
  assert.deepEqual(["wsl", "windows", "local", "claude-ai", "wsl:Ubuntu"].map((id) => sideName(id)), ["WSL", "Windows", "This machine", "claude.ai", "WSL"]);
});

test("two Linux systems on one Windows are told apart", () => {
  const all = ["windows", "wsl:Ubuntu", "wsl:Debian"];
  assert.deepEqual(all.map((id) => sideName(id, all)), ["Windows", "Ubuntu", "Debian"]);
  assert.equal(sideName("wsl:Ubuntu", ["windows", "wsl:Ubuntu"]), "WSL");
});
