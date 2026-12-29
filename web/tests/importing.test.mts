import assert from "node:assert/strict";
import { test } from "node:test";
import { importedLine, MANIFEST, pick } from "../src/lib/importing.ts";

// A file that fails the test when anything but its name is looked at.
const file = (name: string) =>
  new Proxy({ name }, { get: (t, k) => (k === "name" ? t.name : assert.fail(`${name}: ${String(k)} was read`)) }) as { name: string };

test("only conversations zips are taken; light_metadata isn't even looked into", () => {
  const p = pick(["light_metadata-000.zip", "conversations-000.zip", "conversations-001 (1).zip", "memories-000.zip"].map(file));
  assert.deepEqual(p.take.map((f) => f.name), ["conversations-000.zip", "conversations-001 (1).zip"]);
  assert.deepEqual(p.left, ["light_metadata-000.zip", "memories-000.zip"]);
  assert.equal(p.note, null);
});

test("only the manifest: what to do", () => {
  assert.ok(pick([file("manifest.json")]).note?.endsWith(MANIFEST));
  assert.equal(MANIFEST, "Download each link from the manifest in your browser, then pick the zips here.");
  assert.match(pick([file("light_metadata-000.zip")]).note!, /None of these/);
  assert.equal(pick([]).note, null);
});

test("what happened, over several zips", () => {
  assert.equal(importedLine([{ new: 146, updated: 0, same: 0, empty: 2, deleted: 0 }]), "146 chats imported. 2 had no messages.");
  assert.equal(importedLine([{ new: 1, updated: 0, same: 0, empty: 0, deleted: 0 }, { new: 0, updated: 2, same: 1, empty: 0, deleted: 0 }]), "1 chat imported, 2 chats updated. 1 chat was here already.");
  assert.equal(importedLine([{ new: 0, updated: 0, same: 146, empty: 0, deleted: 0 }]), "Nothing new. 146 chats were here already.");
  assert.equal(importedLine([{ new: 3, updated: 0, same: 0, empty: 0, deleted: 2 }]), "3 chats imported. 2 chats you deleted stay in the trash.");
  assert.equal(importedLine([{ new: 0, updated: 0, same: 0, empty: 0, deleted: 1 }]), "Nothing new. 1 chat you deleted stays in the trash.");
});
