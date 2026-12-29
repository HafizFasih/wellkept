// The grey shapes while something loads: drawn in one place, after a moment, and never without an end.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

const SRC = new URL("../src/", import.meta.url);
const files = readdirSync(SRC, { recursive: true }).map(String).map((f) => f.replaceAll("\\", "/")).filter((f) => f.endsWith(".tsx"));
const read = (f: string) => readFileSync(new URL(f, SRC), "utf8");
const css = read("app/globals.css");

test("only one file draws them", () => {
  assert.deepEqual(files.filter((f) => /className=[^>]*\bskeleton\b/.test(read(f))), ["components/Skeleton.tsx"]);
});

test("no text stands where a shape should", () => {
  for (const f of files) assert.doesNotMatch(read(f), />(Loading|Reading the file|Reading|Adding up your last 7 days)…<|"Reading…"/, f);
});

test("a fast page never flashes grey, and nothing pulses when less motion is wanted", () => {
  assert.match(css, /\.late \{\s*animation: late 1ms 150ms both;/);
  assert.match(css, /\.skeleton \{[^}]*animation: shimmer 1\.2s linear infinite, late 1ms 150ms both;/);
  const still = css.split("@media (prefers-reduced-motion: reduce)")[1].split("\n}\n")[0];
  assert.match(still, /\.skeleton \{\s*animation: late 1ms 150ms both;/); // appearing a moment later isn't motion
});

test("every page with its own data has them", () => {
  for (const p of ["page", "inventory/Inventory", "memory/page", "chats/page", "chat/page", "usage/page", "retention/page", "versions/page", "sync/page", "trash/page", "settings/page"])
    assert.match(read(`app/${p}.tsx`), /from "@\/components\/Skeleton"/, p);
});

test("a screen reader hears it once per part, not once per bar", () => {
  const s = read("components/Skeleton.tsx");
  assert.equal(s.match(/role="status"/g)?.length, 1);
  assert.match(s, /aria-hidden/);
});
