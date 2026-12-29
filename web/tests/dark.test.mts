// The dark theme's text colours against everything they stand on (WCAG AA: 4.5), and where glass is allowed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

const SRC = new URL("../src/", import.meta.url);
const css = readFileSync(new URL("app/globals.css", SRC), "utf8");
const dark = css.split('[data-theme="dark"] {')[1].split("\n}")[0];
type Rgb = number[];
const parse = (v: string): { c: Rgb; a: number } => {
  if (v.startsWith("#")) return { c: [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16)), a: 1 };
  const [r, g, b, a] = v.match(/[\d.]+/g)!.map(Number);
  return { c: [r, g, b], a };
};
const token = (name: string) => parse(dark.match(new RegExp(`--${name}: ([^;]+);`))![1]);
const over = (top: { c: Rgb; a: number }, under: Rgb, more = 1): Rgb => top.c.map((x, i) => x * top.a * more + under[i] * (1 - top.a * more));
const light = (c: Rgb) => c.map((x) => x / 255).map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)).reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a: Rgb, b: Rgb) => (Math.max(light(a), light(b)) + 0.05) / (Math.min(light(a), light(b)) + 0.05);
const glass = (cls: string) => parse(css.match(new RegExp(`${cls} \\{[^}]*?background: (rgb\\([^)]*/[^)]*\\))`))![1]);

test("dark: every text colour passes AA on every background", () => {
  const [bg, surface, hover, fg] = ["bg", "surface", "hover", "fg"].map(token);
  const plain: Rgb[] = [bg.c, surface.c, over(hover, bg.c), over(hover, surface.c), over({ c: [255, 255, 255], a: 0.06 }, surface.c)];
  // Glass over the brightest thing a dark page has: a button in the text colour, not blurred at all.
  const glassy = [over(glass("\\.bar::before"), fg.c), over(glass("\\.pane"), fg.c)];
  for (const name of ["fg", "muted", "accent", "ok", "warn", "work", "bad"])
    for (const on of [...plain, ...glassy]) assert.ok(contrast(token(name).c, on) >= 4.5, `${name} on ${on.map(Math.round)}: ${contrast(token(name).c, on).toFixed(2)}`);
  for (const [text, box] of [["accent", "accent-soft"], ["fg", "accent-soft"], ["bad", "bad-soft"], ["fg", "bad-soft"], ["muted", "bad-soft"], ["bg", "fg"], ["bg", "accent"], ["bg", "bad"]])
    assert.ok(contrast(token(text).c, token(box).c) >= 4.5, `${text} on ${box}: ${contrast(token(text).c, token(box).c).toFixed(2)}`);
});

test("dark: selected text stands out from the page, and stays readable", () => {
  const [box, text] = ["select", "on-select"].map((n) => token(n).c);
  assert.ok(contrast(text, box) >= 4.5, `text: ${contrast(text, box).toFixed(2)}`);
  for (const on of ["bg", "surface"]) assert.ok(contrast(box, token(on).c) >= 3, `highlight on ${on}: ${contrast(box, token(on).c).toFixed(2)}`);
  assert.match(css, /::selection \{\s*background: var\(--select\);\s*color: var\(--on-select\);/);
});

test("glass only when the browser says transparency and motion are wanted", () => {
  const [before, inside] = css.split("@media (prefers-reduced-transparency: no-preference) and (prefers-reduced-motion: no-preference)");
  assert.doesNotMatch(before, /backdrop-filter: blur/);
  assert.match(inside, /@supports \(backdrop-filter/);
  assert.match(before, /\.bar \{ background: var\(--bg\)/);
});

test("glass is on bars, menus and dialogs, and nowhere else", () => {
  const found = readdirSync(SRC, { recursive: true }).map(String).filter((f) => f.endsWith(".tsx")).flatMap((f) => {
    const text = readFileSync(new URL(f.replaceAll("\\", "/"), SRC), "utf8");
    return [...text.matchAll(/className=(?:"|\{`)(?:[^"`]* )?(bar|pane|veil)[ "`]/g)].map((m) => `${f.replaceAll("\\", "/").split("/").at(-1)} ${m[1]}`);
  });
  assert.deepEqual(found.sort(), ["AboutYou.tsx bar", "ChangeDialog.tsx pane", "Drawer.tsx veil", "Header.tsx bar", "Header.tsx pane", "Inventory.tsx pane", "ItemView.tsx bar", "LiveBell.tsx pane", "NoteView.tsx bar", "Picker.tsx pane", "Rail.tsx bar", "SearchDialog.tsx pane", "SearchDialog.tsx veil", "SyncItem.tsx bar", "TopBar.tsx bar", "WeekPicker.tsx pane", "page.tsx bar"]);
});
