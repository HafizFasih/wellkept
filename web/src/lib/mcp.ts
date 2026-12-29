// MCP servers as the chats saw them: pure helpers, tested in tests/mcp.test.mts.
import type { Item } from "./api";
import { about } from "./describe.ts";

export type Tool = { name: string; calls: number; last: string | null; blocked: string | null; can: "block" | "unblock" | null };
export type ToolInput = { name: string; type: string; required: boolean; description: string; choices: string[] };
export type ToolInfo = {
  full: string; // as Claude calls it
  description: string | null; // null: no chat got more than its name
  inputs: ToolInput[];
  seen: string | null; // when a chat last got the description
  tokens: number | null; // while it is loaded, estimated
  chats: { chat: number; title: string | null; last: string; calls: number; message: number | null }[]; // newest first
  more: number; // chats left out
};
export type Turn = "off" | "on" | "block" | "unblock";
export type Server = {
  key: string; // its name inside tool names
  home: string;
  name: string;
  from: "claude.ai" | "plugin" | "yours" | "built-in" | "elsewhere";
  items: string[]; // its Inventory rows
  item: Item | null; // a row of its own, when no file here sets it up
  tokens: { names: number; instructions: number; loaded: number; total: number } | null; // per chat, estimated
  tools: Tool[];
  listed: number; // how many tools the newest chat got: what the cost is about
  unclear: boolean; // the settings also block servers by address or command, maybe this one
  calls: number;
  missed?: number; // chats of its home that couldn't be read: a use may be in one of them
  last: string | null;
  status: "connected" | "login" | "failed" | null; // in the newest chat that says so
  code: string | null;
  seen: string | null;
  current: boolean;
  off: string | null; // why it's off
  ignored: string | null; // turned off, but the settings file itself is off
  can: "off" | "on" | null;
  why: string | null; // why there is no switch
};
export type Total = { home: string; tokens: number | null; unused: string[]; unused_tokens: number; skipped?: number };
export type McpLog = { running: boolean; reading: string[]; servers: Server[]; totals: Total[] };

/** The rows of the files, and those of servers only the chats know, such as claude.ai connectors. */
export const withSeen = (items: Item[], mcp: McpLog | null): Item[] => [...items, ...(mcp?.servers ?? []).flatMap((s) => (s.item ? [s.item] : []))];

export const STAYS = "Turns it off in Claude Code only; it stays in your claude.ai chats.";
/** Your own connectors on claude.ai. "Remove" takes one off the account; "Disconnect" there only signs it out. */
export const CONNECTORS = { text: "claude.ai → Customize → Connectors", href: "https://claude.ai/customize/connectors/yours" };
export const SAVES_LITTLE = "Blocks it, saves almost nothing";

const day = (ts: string) => new Date(ts).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/** The answer at the top. Empty when no chat had a server. */
export function headline(t: Total | undefined, home: string): string {
  if (!t?.tokens) return "";
  const all = `On ${home}, MCP servers add ${about(t.tokens)} tokens to every chat.`;
  if (t.skipped) return `${all} ${t.skipped} ${t.skipped === 1 ? "chat" : "chats"} couldn't be read completely, so wellkept can't say which ones you never used.`;
  const n = t.unused.length;
  const part = t.unused_tokens === t.tokens ? "all of them" : `${about(t.unused_tokens)} of them`;
  return !n ? all : n === 1 ? `${all} You never used ${t.unused[0]} there; it costs ${part}.` : `${all} ${n} you never used there cost ${part}.`;
}

export const costLine = (s: Server): string => (s.tokens && !s.off ? about(s.tokens.total) : "");

export const lastLine = (s: Server): string => (s.last ? day(s.last) : s.status || s.off ? (s.missed ? "No use found" : "Never") : "Not in a chat yet");

export function statusLine(s: Server): string {
  if (s.off) return "Off";
  if (s.status === "failed") return s.code ? `Failed (${s.code})` : "Failed";
  return s.status === "login" ? "Needs login" : s.status ? "Connected" : s.calls ? "Not recorded" : "";
}

export const statusTone = (s: Server): string => (s.off || !s.status || s.status === "connected" ? "text-muted" : s.status === "failed" ? "text-bad" : "text-warn");

/** Biggest cost first; the rest keep the order they came in. */
export const sortByCost = <T extends { name: string }>(list: T[], of: (x: T) => Server | undefined): T[] => {
  const cost = (x: T) => { const s = of(x); return s && !s.off ? (s.tokens?.total ?? 0) : 0; };
  return [...list].sort((a, b) => cost(b) - cost(a) || a.name.localeCompare(b.name));
};

/** What the button, the confirm screen and the Undo bar say. */
export function turnWords(s: Server, action: Turn, tool: string | null, home: string) {
  const where = `in every project on ${home}`;
  if (action === "off")
    return {
      label: "Turn off", ask: `Turn off ${s.name}?`, confirm: "Turn off", done: `Turned off ${s.name} on ${home}.`,
      what: `${s.from === "claude.ai" ? `${STAYS} Never use it anywhere? Remove it at ${CONNECTORS.text}. ` : ""}New chats ${where} no longer get its tools or instructions, and open ones lose them within seconds. Claude Code may then say it is "blocked by enterprise policy": that is this setting.`,
    };
  if (action === "on") return { label: "Turn on", ask: `Turn ${s.name} back on?`, confirm: "Turn on", done: `Turned ${s.name} back on.`, what: `New chats ${where} get it again.` };
  if (action === "block")
    return {
      label: "Block", ask: `Block ${tool}?`, confirm: "Block", done: `Blocked ${tool}.`,
      what: `${SAVES_LITTLE}: Claude no longer sees or calls this tool ${where}, but only its name leaves the chat. To save tokens, turn the whole server off.`,
    };
  return { label: "Unblock", ask: `Unblock ${tool}?`, confirm: "Unblock", done: `Unblocked ${tool}.`, what: `Claude can use this tool again ${where}.` };
}

/** One line under the name, where the columns don't fit. */
export const phoneLine = (s: Server): string =>
  [costLine(s) && `${costLine(s)} tokens`, s.last ? `Last used ${lastLine(s)}` : lastLine(s) === "Never" ? "Never used" : lastLine(s)].filter(Boolean).join(" · ");

const TYPES: Record<string, string> = { string: "text", integer: "number", number: "number", boolean: "yes or no", array: "list", object: "group" };

/** What an input takes: its choices if it has a fixed list, else its type. Empty when the server doesn't say. */
export function inputType(i: ToolInput): string {
  if (!i.choices.length) return TYPES[i.type] ?? i.type;
  const shown = i.choices.length > 6 ? [...i.choices.slice(0, 5), `${i.choices.length - 5} more`] : i.choices;
  return shown.length === 1 ? shown[0] : `${shown.slice(0, -1).join(", ")} or ${shown.at(-1)}`;
}

/** The status filter: what the column says, without the error code. */
export const STATUS_ORDER = ["Failed", "Needs login", "Connected", "Off", "Not recorded"];
export const statusGroup = (s: Server | undefined): string => (!s ? "Not recorded" : !s.off && s.status === "failed" ? "Failed" : statusLine(s) || "Not recorded");

/** How to get rid of a server for good. Empty for one of your own: the page has Claude Code's command to copy. */
export function removeWords(i: Pick<Item, "scope" | "detail">): string {
  if (i.detail.remove_cmd) return "";
  switch (i.scope) {
    case "claude.ai": return `At ${CONNECTORS.text}, open it and choose Remove in its three-dot menu. It then goes from your claude.ai chats too.`;
    case "plugin": return `It comes with ${i.detail.plugin ? `the plugin ${i.detail.plugin}` : "a plugin"}. Turn that off under Plugins, or uninstall it with /plugin in Claude Code.`;
    case "project": return "Take it out of the project's .mcp.json. That file is shared, so your teammates lose it too.";
    case "built-in": return "Can't be removed: it's part of Claude Code.";
    case "elsewhere": return "Nothing to remove here: no settings on this computer set it up any more. You see it because older chats had it.";
    default: return "";
  }
}

/** "13 connected · 3 failed · 9 off": applying somewhere doesn't mean it works. */
export function statusCounts(servers: (Server | undefined)[]): string {
  return ["Connected", "Failed", "Needs login", "Off", "Not recorded"].flatMap((g) => {
    const n = servers.filter((s) => statusGroup(s) === g).length;
    return n ? [`${n} ${n > 1 && g === "Needs login" ? "need login" : g.toLowerCase()}`] : [];
  }).join(" · ");
}
