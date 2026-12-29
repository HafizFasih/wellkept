import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { goBack } from "../src/lib/back.ts";

const g = globalThis as Record<string, unknown>;
const real = Object.getOwnPropertyDescriptor(globalThis, "navigation");
afterEach(() => {
  delete g.history;
  delete g.navigation;
  if (real) Object.defineProperty(globalThis, "navigation", real);
});
const browser = (length: number, canGoBack?: boolean) => {
  const did: string[] = [];
  Object.defineProperty(globalThis, "history", { value: { length, back: () => did.push("back") }, configurable: true });
  Object.defineProperty(globalThis, "navigation", { value: canGoBack === undefined ? undefined : { canGoBack }, configurable: true });
  goBack(() => did.push("list"));
  return did;
};

test("Back returns to the page before, and to the list only when wellkept has none", () => {
  assert.deepEqual(browser(5, true), ["back"]);
  assert.deepEqual(browser(1, false), ["list"]); // a link opened in a new tab
  assert.deepEqual(browser(5, false), ["list"]); // the page before is another site
});

test("a browser that can't say so goes one step back when there is one", () => {
  assert.deepEqual(browser(2), ["back"]);
  assert.deepEqual(browser(1), ["list"]);
});
