// Run: npm test. Kept page results: the "Updated N ago" words and when a refresh must wait.
import { test } from "node:test";
import assert from "node:assert/strict";
import { hold, landed, nextLook, stoppedNote, updated, waitingFor } from "../src/lib/kept.ts";

test("how long ago, in plain words", () => {
  assert.equal(updated(-3), "just now"); // WSL's clock can step back
  assert.equal(updated(0), "just now");
  assert.equal(updated(4.9), "just now");
  assert.equal(updated(12.4), "12 s ago");
  assert.equal(updated(59.9), "59 s ago");
  assert.equal(updated(60), "1 min ago");
  assert.equal(updated(3 * 60 + 40), "3 min ago");
  assert.equal(updated(2 * 3600 + 60), "2 h ago");
  assert.equal(updated(50 * 3600), "2 days ago");
  assert.equal(updated(24 * 3600), "1 day ago");
});

test("the first read says what it waits for", () => {
  const first = { inventory: true, memory: false, retention: true };
  assert.equal(waitingFor({ far: "WSL", first }, "inventory"), "Reading your WSL files for the first time…");
  assert.equal(waitingFor({ far: "Windows", first }, "retention"), "Reading your Windows files for the first time…");
  assert.equal(waitingFor({ far: null, first }, "inventory"), "Reading your files for the first time…");
  assert.equal(waitingFor({ far: "WSL", first }, "memory"), "Reading your files again after a change…"); // not the first time
  assert.equal(waitingFor(null, "inventory"), "");
});

test("a refresh waits while you edit or a dialog is open", () => {
  assert.equal(hold.on(), false);
  const editor = hold.start();
  const dialog = hold.start();
  editor();
  editor(); // twice is once
  assert.equal(hold.on(), true);
  dialog();
  assert.equal(hold.on(), false);
});

test("what a refresh does to the page", () => {
  const old = { generated_at: 1, read: { age: 60, refreshing: true, failed: false } };
  const same = { generated_at: 1, read: { age: 61, refreshing: true, failed: false } };
  const news = { generated_at: 2, read: { age: 0, refreshing: false, failed: false } };
  assert.equal(landed(null, news, true), "show"); // nothing on screen to disturb
  assert.equal(landed(old, same, false), "same");
  assert.equal(landed(old, news, false), "show");
  assert.equal(landed(old, news, true), "later");
});

test("a stopped WSL: a quiet note with the time of the data", () => {
  const at = new Date(2026, 11, 24, 13, 5).getTime() / 1000;
  const now = new Date(2026, 11, 24, 18, 0).getTime();
  assert.equal(stoppedNote([{ name: "Ubuntu", at, sure: true }], now), "Ubuntu is stopped · showing data from 13:05");
  assert.equal(stoppedNote([{ name: "Ubuntu", at, sure: true }], now + 86400_000), "Ubuntu is stopped · showing data from 24 Dec, 13:05");
  assert.equal(stoppedNote([{ name: "Ubuntu", at: null, sure: true }], now), "Ubuntu is stopped · its files aren't shown");
  assert.equal(stoppedNote([{ name: "Ubuntu", at, sure: false }], now), "Can't tell if Ubuntu is running · showing data from 13:05");
  assert.equal(stoppedNote([{ name: "Debian", at: null, sure: true }, { name: "Ubuntu", at, sure: true }], now), "Debian is stopped · its files aren't shown. Ubuntu is stopped · showing data from 13:05");
  assert.equal(stoppedNote([], now), "");
  assert.equal(stoppedNote(undefined, now), "");
});

test("a result that waits is asked for once, when the edit or dialog ends", () => {
  const u = { again: true, later: true };
  assert.equal(nextLook(u, false, true), "release"); // was: every 0.7 s for the whole edit
  assert.equal(nextLook(u, true, true), "release");
  assert.equal(nextLook(u, false, false), 0); // let go in between
  assert.equal(nextLook({ again: true, later: false }, false, true), 700); // the refresh is still running
  assert.equal(nextLook({ again: false, later: false }, true, false), 30_000); // a stopped WSL
  assert.equal(nextLook({ again: false, later: false }, false, false), null);
  assert.equal(nextLook(null, true, false), null);

  let told = 0;
  const editor = hold.start();
  const dialog = hold.start();
  hold.released(() => told++);
  const stop = hold.released(() => (told += 100));
  stop();
  editor();
  assert.equal(told, 0); // the dialog still holds
  dialog();
  dialog();
  assert.equal(told, 1);
  hold.start()();
  assert.equal(told, 1); // only once
});
