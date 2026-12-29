// Run: npm test. The short name of the side something is on.
import { test } from "node:test";
import assert from "node:assert/strict";
import { nothingIn, sideName, sideOptions } from "../src/lib/side.ts";

test("a side has the name the other pages use", () => {
  assert.deepEqual(["wsl", "windows", "local", "claude-ai", "wsl:Ubuntu"].map((id) => sideName(id)), ["WSL", "Windows", "This machine", "claude.ai", "WSL"]);
});

test("two Linux systems on one Windows are told apart", () => {
  const all = ["windows", "wsl:Ubuntu", "wsl:Debian"];
  assert.deepEqual(all.map((id) => sideName(id, all)), ["Windows", "Ubuntu", "Debian"]);
  assert.equal(sideName("wsl:Ubuntu", ["windows", "wsl:Ubuntu"]), "WSL");
});

test("the switch offers every side, and isn't there when there is nothing to choose", () => {
  const wsl = { id: "wsl", label: "Ubuntu on WSL" }, windows = { id: "windows", label: "Windows" };
  assert.deepEqual(sideOptions([windows, wsl], "all").map((o) => o.label), ["Both", "WSL", "Windows"]);
  assert.deepEqual(sideOptions([windows], "all"), []);
  assert.deepEqual(sideOptions([windows], "windows"), []);
  assert.deepEqual(sideOptions([], "all"), []);
  // An old link to a side that isn't there: without the switch there would be no way out.
  assert.deepEqual(sideOptions([windows], "wsl").map((o) => o.id), ["all", "windows"]);
});

test("two Linux systems have their own names in the switch", () => {
  const all = ["windows", "wsl:Ubuntu", "wsl:Debian"].map((id) => ({ id, label: id }));
  assert.deepEqual(sideOptions(all, "all").map((o) => o.label), ["All", "Ubuntu", "Debian", "Windows"]);
});

test("an empty side says so, but not when it can't be known", () => {
  assert.equal(nothingIn("wsl", ["windows"], "chats"), "No chats in WSL yet.");
  assert.equal(nothingIn("windows", ["wsl"], "notes"), "No notes on Windows yet.");
  assert.equal(nothingIn("wsl", ["wsl"], "chats"), "");
  assert.equal(nothingIn("all", [], "chats"), "");
  assert.equal(nothingIn("", [], "chats"), "");
  assert.equal(nothingIn("wsl:Ubuntu", [], "chats", [{ name: "Ubuntu" }]), "");
});
