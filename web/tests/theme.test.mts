// Light, dark, or the same as the computer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { SCRIPT } from "../src/lib/theme.ts";

function page(saved: string | null, dark: boolean, blocked = false) {
  const on: Record<string, () => void> = {};
  const root = { dataset: {} as Record<string, string> };
  const media = { matches: dark, addEventListener: (_: string, f: () => void) => (on.system = f) };
  const store = { saved, getItem: () => { if (blocked) throw new Error("blocked"); return store.saved; } };
  new Function("document", "matchMedia", "localStorage", "addEventListener", SCRIPT)({ documentElement: root }, () => media, store, (n: string, f: () => void) => (on[n] = f));
  return { theme: () => root.dataset.theme, media, store, on };
}

test("a choice wins, without one it is the computer's", () => {
  assert.equal(page("dark", false).theme(), "dark");
  assert.equal(page("light", true).theme(), "light");
  assert.equal(page(null, true).theme(), "dark");
  assert.equal(page(null, false).theme(), "light");
  assert.equal(page("purple", true).theme(), "dark");
  assert.equal(page("light", true, true).theme(), "dark"); // the browser blocks its storage
});

test("it follows the computer while the page is open, but only without a choice", () => {
  const free = page(null, false), fixed = page("light", false);
  for (const p of [free, fixed]) (p.media.matches = true), p.on.system();
  assert.deepEqual([free.theme(), fixed.theme()], ["dark", "light"]);
});

test("a choice made in another tab, or taken back, counts here too", () => {
  const p = page(null, false);
  p.store.saved = "dark";
  p.on.storage();
  assert.equal(p.theme(), "dark");
  p.store.saved = null;
  p.on.storage();
  assert.equal(p.theme(), "light");
});
