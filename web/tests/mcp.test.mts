import test from "node:test";
import assert from "node:assert/strict";
import { costLine, headline, inputType, lastLine, phoneLine, removeWords, statusCounts, sortByCost, statusGroup, STATUS_ORDER, statusLine, turnWords, type Server, withSeen } from "../src/lib/mcp.ts";

const now = new Date("2026-12-25T12:00:00Z");
const S = (o: Partial<Server>): Server => ({
  key: "k", home: "wsl", name: "claude.ai ElevenLabs", from: "claude.ai", items: ["i"], item: null, tokens: { names: 8100, instructions: 1240, loaded: 0, total: 9340 }, tools: [], calls: 0,
  last: null, status: "connected", code: null, seen: "2026-12-25T10:00:00.000Z", current: true, off: null, ignored: null, can: "off", why: null, listed: 281, unclear: false, ...o,
});

test("the headline names what the unused servers cost, per home", () => {
  assert.equal(headline({ home: "wsl", tokens: 31140, unused: ["a", "b"], unused_tokens: 18100 }, "WSL"), "On WSL, MCP servers add ≈ 31,100 tokens to every chat. 2 you never used there cost ≈ 18,100 of them.");
  assert.equal(headline({ home: "wsl", tokens: 9340, unused: ["claude.ai ElevenLabs"], unused_tokens: 9340 }, "WSL"), "On WSL, MCP servers add ≈ 9,300 tokens to every chat. You never used claude.ai ElevenLabs there; it costs all of them.");
  assert.equal(headline({ home: "wsl", tokens: 500, unused: [], unused_tokens: 0 }, "WSL"), "On WSL, MCP servers add ≈ 500 tokens to every chat.");
  assert.equal(headline({ home: "wsl", tokens: 0, unused: [], unused_tokens: 0 }, "WSL"), "");
  assert.equal(headline({ home: "wsl", tokens: null, unused: [], unused_tokens: 0 }, "WSL"), ""); // its settings can't be read now
});

test("a row's words", () => {
  assert.equal(costLine(S({})), "≈ 9,300");
  assert.equal(costLine(S({ tokens: null })), "");
  assert.equal(costLine(S({ off: "x" })), "");
  assert.equal(lastLine(S({}), now), "Never");
  assert.equal(lastLine(S({ calls: 3, last: "2026-12-03T10:00:00.000Z" }), now), "3 Dec");
  assert.equal(lastLine(S({ status: null }), now), "Not in a chat yet");
  assert.equal(phoneLine(S({})), "≈ 9,300 tokens · Never used");
  assert.equal(phoneLine(S({ calls: 3, last: "2026-12-03T10:00:00.000Z" })), "≈ 9,300 tokens · Last used 3 Dec");
  assert.equal(phoneLine(S({ tokens: null, status: null })), "Not in a chat yet");
  assert.equal(statusLine(S({})), "Connected");
  assert.equal(statusLine(S({ status: "login" })), "Needs login");
  assert.equal(statusLine(S({ status: "failed", code: "404" })), "Failed (404)");
  assert.equal(statusLine(S({ status: "failed" })), "Failed");
  assert.equal(statusLine(S({ off: "Off" })), "Off");
  assert.equal(statusLine(S({ status: null })), "");
  assert.equal(statusLine(S({ status: null, calls: 2 })), "Not recorded"); // known only from its calls
});

test("a claude.ai connector says where it stays, in the words that were asked for", () => {
  const w = turnWords(S({}), "off", null, "WSL");
  assert.match(w.what, /Turns it off in Claude Code only; it stays in your claude\.ai chats\. Never use it anywhere\? Remove it at claude\.ai → Customize → Connectors\./);
  assert.match(w.what, /blocked by enterprise policy/); // what Claude Code itself then says
  assert.match(w.what, /every project on WSL/);
  assert.match(w.what, /open ones lose them within seconds/);
  assert.doesNotMatch(turnWords(S({ from: "yours", name: "veo" }), "off", null, "WSL").what, /claude\.ai/);
});

test("blocking one tool says that it saves almost nothing", () => {
  assert.match(turnWords(S({}), "block", "make", "WSL").what, /^Blocks it, saves almost nothing/);
});

test("the biggest cost comes first, then names", () => {
  const list = [S({ name: "b", tokens: null }), S({ name: "a", tokens: null }), S({ name: "c" })];
  assert.deepEqual(sortByCost(list, (s) => s).map((s) => s.name), ["c", "a", "b"]);
});

test("never used isn't said while a chat couldn't be read", () => {
  assert.equal(
    headline({ home: "wsl", tokens: 9300, unused: [], unused_tokens: 0, skipped: 1 }, "WSL"),
    "On WSL, MCP servers add ≈ 9,300 tokens to every chat. 1 chat couldn't be read completely, so wellkept can't say which ones you never used.",
  );
  assert.match(headline({ home: "wsl", tokens: 9300, unused: [], unused_tokens: 0, skipped: 2 }, "WSL"), /2 chats couldn't be read/);
  assert.equal(lastLine(S({ missed: 1 })), "No use found");
  assert.equal(phoneLine(S({ missed: 1 })), "≈ 9,300 tokens · No use found");
});

test("an input's type in plain words", () => {
  const I = (type: string, choices: string[] = []) => inputType({ name: "x", type, choices, required: false, description: "" });
  assert.deepEqual(["string", "integer", "number", "boolean", "array", "object", "", "weird"].map((t) => I(t)), ["text", "number", "number", "yes or no", "list", "group", "", "weird"]);
  assert.equal(I("string", ["new", "old"]), "new or old");
  assert.equal(I("", ["a", "b", "c"]), "a, b or c");
  assert.equal(I("string", ["a", "b", "c", "d", "e", "f", "g"]), "a, b, c, d, e or 2 more");
});

test("the status filter puts every server in one group, whatever its error code", () => {
  const all = [S({}), S({ status: "login" }), S({ status: "failed", code: "404" }), S({ status: "failed" }), S({ off: "x", status: "failed" }), S({ status: null, calls: 2 }), S({ status: null }), undefined];
  assert.deepEqual(all.map(statusGroup), ["Connected", "Needs login", "Failed", "Failed", "Off", "Not recorded", "Not recorded", "Not recorded"]);
  assert.ok(all.every((s) => STATUS_ORDER.includes(statusGroup(s))));
});

test("every server says how to remove it, unless it has a command to copy", () => {
  const at = (scope: string, detail = {}) => removeWords({ scope, detail });
  assert.equal(at("user", { remove_cmd: "claude mcp remove x" }), "");
  assert.equal(at("claude.ai"), "At claude.ai → Customize → Connectors, open it and choose Remove in its three-dot menu. It then goes from your claude.ai chats too.");
  assert.equal(at("plugin", { plugin: "docs@market" }), "It comes with the plugin docs@market. Turn that off under Plugins, or uninstall it with /plugin in Claude Code.");
  assert.match(at("plugin"), /^It comes with a plugin\./);
  assert.match(at("project"), /\.mcp\.json.*teammates/);
  assert.equal(at("built-in"), "Can't be removed: it's part of Claude Code.");
  assert.match(at("elsewhere"), /^Nothing to remove here/);
  assert.equal(at("new-kind"), "");
});

test("the switch's line counts the states, worst last, without empty ones", () => {
  assert.equal(statusCounts([S({ status: "connected" }), S({ status: "connected" }), S({ status: "failed" }), S({ off: "x" }), undefined]), "2 connected · 1 failed · 1 off · 1 not recorded");
  assert.equal(statusCounts([S({ status: "login" })]), "1 needs login");
  assert.equal(statusCounts([S({ status: "login" }), S({ status: "login" })]), "2 need login");
  assert.equal(statusCounts([]), "");
});

test("a server only the chats know, such as a claude.ai connector, counts as on the MCP servers page", () => {
  const file = { id: "a", kind: "mcp", home: "wsl" }, seen = { id: "b", kind: "mcp", home: "wsl" };
  const mcp = { running: false, reading: [], totals: [], servers: [{ item: null, items: ["a"] }, { item: seen, items: ["b"] }] } as never;
  assert.deepEqual(withSeen([file] as never, mcp).map((i) => i.id), ["a", "b"]);
  assert.deepEqual(withSeen([file] as never, null).map((i) => i.id), ["a"]); // the chats haven't answered yet
});
