import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { texts } from "../scripts/licenses.mjs";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

test("every library that can ship in the dashboard comes with its licence text", () => {
  const all = texts();
  const names = all.map((t) => t.name);
  // Seen in a build with source maps, plus the styles.
  for (const n of ["next", "react", "react-dom", "scheduler", "process", "@swc/helpers", "@ungap/structured-clone", "react-markdown", "micromark-core-commonmark", "tailwindcss", "core-js"]) assert.ok(names.includes(n), n);
  for (const t of all) assert.match(t.text, /copyright/i, t.name);
});

test("every font on the page is named in the font licence", () => {
  const fonts = /import \{ (.+) \} from "next\/font\/google"/.exec(read("src/app/layout.tsx"))![1].split(", ");
  const text = texts().find((t) => t.name === "Fonts")!.text;
  for (const f of fonts) assert.ok(text.includes(f.replaceAll("_", " ")), f);
  assert.match(text, /SIL OPEN FONT LICENSE Version 1\.1/);
});
