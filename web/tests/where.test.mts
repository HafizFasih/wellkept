import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { emptyHalf, hasSwitch, placesOf, sideOf, splitPlaces } from "../src/lib/where.ts";

test("which servers apply everywhere, and which only in some projects", () => {
  const mcp = (scope: string, more = {}) => ({ kind: "mcp", home: "wsl", scope, project: null, name: "x", detail: {}, ...more });
  const plugin = (name: string, installs: object[], enabled: boolean | null = null, home = "wsl") => ({ kind: "plugin", home, scope: "user", project: null, name, detail: { installs, enabled } });
  const some = [{ scope: "local", project: "/a" }, { scope: "project", project: "/b" }];
  for (const scope of ["user", "claude.ai", "built-in", "managed"]) assert.equal(placesOf(mcp(scope), []), null);
  assert.deepEqual(placesOf(mcp("local", { project: "/a" }), []), ["/a"]);
  assert.deepEqual(placesOf(mcp("project", { project: "/a" }), []), ["/a"]);
  assert.deepEqual(placesOf(mcp("elsewhere"), []), []); // nothing says where, so not "everywhere"
  const n8n = mcp("plugin", { detail: { plugin: "n8n@n8n" } });
  assert.deepEqual(placesOf(n8n, [plugin("n8n@n8n", some)]), ["/a", "/b"]); // only installed for two projects
  assert.equal(placesOf(n8n, [plugin("n8n@n8n", some, true)]), null); // turned on in the user's own settings
  assert.equal(placesOf(n8n, [plugin("n8n@n8n", [...some, { scope: "user", project: null }])]), null);
  assert.equal(placesOf(n8n, [plugin("n8n@n8n", some, null, "windows")]), null); // the other side's plugin says nothing
  assert.deepEqual(placesOf(mcp("plugin", { name: "plugin:n8n:srv", detail: { seen_only: true } }), [plugin("n8n@n8n", some)]), ["/a", "/b"]);
  const all = [mcp("user"), mcp("local", { project: "/a" }), n8n, plugin("n8n@n8n", some)];
  const got = splitPlaces(all.filter((i) => i.kind === "mcp"), all);
  assert.deepEqual([got.global.length, got.projects.length], [1, 2]);
});

const at = (kind: string, scope: string, project: string | null = null, detail = {}) => ({ kind, home: "wsl", scope, project, name: "x", detail });

test("the same for skills, hooks and rules, and a plugin itself", () => {
  const n8n = { ...at("plugin", "plugin", null, { installs: [{ scope: "local", project: "/a" }], enabled: null }), name: "n8n@n8n" };
  assert.deepEqual(placesOf(n8n, [n8n]), ["/a"]);
  assert.deepEqual(placesOf(at("skill", "plugin", null, { plugin: "n8n@n8n" }), [n8n]), ["/a"]);
  assert.equal(placesOf(at("skill", "claude.ai"), []), null);
  assert.deepEqual(placesOf(at("hook", "project", "/a"), []), ["/a"]);
  const got = splitPlaces(["user", "managed", "local", "project"].map((s) => at("permission", s, s.startsWith("l") || s.startsWith("p") ? "/a" : null)), []);
  assert.deepEqual([got.global.map((i) => i.scope), got.projects.map((i) => i.scope)], [["user", "managed"], ["local", "project"]]);
});

test("every section with something in it has the switch, also when all of it is on one side", () => {
  for (const kind of ["skill", "plugin", "hook", "guard", "agent", "command", "settings", "instructions"]) {
    assert.equal(hasSwitch(kind, 1), true, kind);
    assert.equal(hasSwitch(kind, 0), false, kind); // an empty section only says how to add one
  }
  for (const kind of ["mcp", "permission"]) assert.equal(hasSwitch(kind, 0), true); // always there
  assert.equal(hasSwitch("memory", 3), false); // a note always belongs to a project
  assert.equal(hasSwitch("start", 3), false); // What loads: a row for each place already
  assert.equal(hasSwitch("attention", 3), false); // of every kind
});

test("choosing WSL or Windows changes the numbers, not whether the switch is there", () => {
  const page = readFileSync(new URL("../src/app/inventory/Inventory.tsx", import.meta.url), "utf8");
  assert.match(page, /const split = hasSwitch\(view\.section, ofKind\.length\);/);
  assert.match(page, /const ofKind = useMemo\(\(\) => items\.filter\(\(i\) => i\.kind === view\.section\), \[items, view\.section\]\);/);
  assert.equal(emptyHalf("plugin", "projects"), "No plugin here is limited to some projects.");
  assert.equal(emptyHalf("agent", "global"), "No agent here applies in every project.");
});

test("until you choose, a section opens on the side that has something", () => {
  const page = readFileSync(new URL("../src/app/inventory/Inventory.tsx", import.meta.url), "utf8");
  assert.match(page, /const side = view\.rules \|\| sideOf\(ofKind\.filter\(\(i\) => view\.home === "all" \|\| i\.home === view\.home\), all\);/);
  assert.match(page, /if \(v\.rules\) q\.set\("rules", v\.rules\);/); // a choice stays in the address, also "Everywhere"
});

test("a search opens the side that has a hit", () => {
  const user = at("skill", "user"), one = at("skill", "project", "/a");
  assert.equal(sideOf([one], [one]), "projects");
  assert.equal(sideOf([one, user], []), "global");
  assert.equal(sideOf([], []), "global");
});
