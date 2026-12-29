// The Sync page in words: three groups by what you can do with a thing. Pure helpers, tested in tests/sync.test.mts.
import type { ReadInfo, StoppedDistro } from "./kept";

export type SyncFlag = { to: string; level: "bad" | "note"; effect: string; text: string };
export type SyncRow = {
  id: string;
  kind: string;
  name: string;
  state: "same" | "different" | "only" | "unsure";
  only: string | null; // the home that has it, when only one does
  can: "copy" | "look" | "never";
  why: string | null; // why it can't be copied
  flags: SyncFlag[]; // what wouldn't work on the other side
  make: string | null; // a guard of wellkept: the home to make it in instead
  command: string | null; // an MCP server: what to run on the other side
  sides: { home: string; where: string }[];
  copy_to: string[]; // the homes it can be copied to
  changed: string | null; // since they were last the same: one home's id, or "both". null: not known
  since: number | null;
};
export type Sync = {
  generated_at: number;
  read: ReadInfo;
  homes: { id: string; label: string }[];
  left_out: string[];
  stopped: StoppedDistro[];
  problems: { home: string; text: string }[];
  rows: SyncRow[];
};
export type CopyFile = { name: string; what: "new" | "changed" | "removed"; diff: string[] };
export type CopyPreview = {
  confirm_id: string;
  name: string;
  kind: string;
  to: string;
  home_label: string;
  files: CopyFile[];
  left_out: string[]; // can hold keys
  notes: string[];
  warnings: { code: string; text: string; strong?: boolean }[];
};
export type Compared = { names?: { home: string; only: string[] }[] | null; files: { name: string; only: string | null; hidden: boolean; diff: string[] }[] };
/** What there is to read of a row: files, or the entry in the settings on each side. */
export type SyncFile = { name: string; homes: string[]; same: boolean; keys: boolean };
export type SyncDetail = { files: SyncFile[]; values: { home: string; text: string }[] };

export type Group = "copy" | "hand" | "same";
export const GROUPS: { id: Group; label: string; short: string }[] = [
  { id: "copy", label: "Can be copied", short: "To copy" },
  { id: "hand", label: "Set up by hand", short: "By hand" },
  { id: "same", label: "Same", short: "Same" },
];

export const KINDS: Record<string, { one: string; what: string }> = {
  instructions: { one: "Instructions", what: "Rules that Claude reads at the start of every chat." },
  skill: { one: "Skill", what: "Instructions that Claude opens when a task needs them." },
  agent: { one: "Agent", what: "A helper with its own instructions that Claude can give a task to." },
  command: { one: "Command", what: "A prompt you start by typing its name after a slash." },
  style: { one: "Output style", what: "How Claude writes its answers." },
  setting: { one: "Setting", what: "One setting from your settings.json." },
  hook: { one: "Hook", what: "A command that Claude Code runs by itself at a certain moment." },
  mcp: { one: "MCP server", what: "Tools from another program that Claude can use." },
  plugin: { one: "Plugin", what: "A package that can bring skills, agents, hooks and MCP servers." },
  memory: { one: "Note", what: "Something Claude wrote down about one project, to remember it in later chats." },
};
const GUARD = "Guard: ";
const isGuard = (r: SyncRow) => r.kind === "hook" && r.name.startsWith(GUARD);
export const kindName = (r: SyncRow) => (isGuard(r) ? "Guard" : (KINDS[r.kind]?.one ?? r.kind));
export const whatIs = (r: SyncRow) => (isGuard(r) ? "A rule of yours that stops Claude before it runs a certain command." : (KINDS[r.kind]?.what ?? ""));

// Only settings whose meaning is clear from Claude Code's docs. Any other keeps its own name.
const SETTINGS: Record<string, string> = {
  cleanupPeriodDays: "Days that chats are kept",
  desktopSessionCleanupPeriodDays: "Days that Desktop chats are kept",
  deniedMcpServers: "MCP servers turned off",
  disabledMcpjsonServers: "Project MCP servers turned off",
  enabledPlugins: "Plugins turned on",
  extraKnownMarketplaces: "Where plugins come from",
  modelSettings: "Settings for single models",
  model: "Model for new chats",
  effortLevel: "Effort",
  advisorModel: "Advisor model",
  autoMode: "Rules for auto mode",
  theme: "Colours",
  language: "Language of the answers",
  outputStyle: "Output style",
  statusLine: "Status line",
  skillOverrides: "Skills turned on or off",
  env: "Environment variables",
  "permissions.allow": "Allowed without asking",
  "permissions.ask": "Always asks first",
  "permissions.deny": "Never allowed",
  "permissions.defaultMode": "Permission mode of new chats",
};

/** [the name to read, more about it in grey]. */
export function nameOf(r: SyncRow): [string, string] {
  if (r.kind === "setting") return Object.hasOwn(SETTINGS, r.name) ? [SETTINGS[r.name], r.name] : [r.name, ""];
  const cut = r.kind === "memory" ? r.name.indexOf("/") : -1;
  if (cut > 0) return [r.name.slice(cut + 1), `in ${r.name.slice(0, cut)}`];
  return [isGuard(r) ? r.name.slice(GUARD.length) : r.name, ""];
}

export const place = (home: string) => (home === "windows" ? "Windows" : "WSL");
export const at = (home: string) => (home === "windows" ? "on Windows" : "in WSL");
const things = (n: number) => `${n} ${n === 1 ? "thing" : "things"}`;

/** What makes a row red: it is on that side already and doesn't work there. Not what only wouldn't work if you copied it. */
function broken(r: SyncRow): SyncFlag | undefined {
  if (r.state === "different" && r.kind !== "hook") return undefined; // the one there is another one
  return r.flags.find((f) => stops(f) && (r.state !== "only" || r.only === f.to));
}
const stops = (f: SyncFlag) => f.level === "bad" && ["silent", "blocks", "server"].includes(f.effect);
export const isBad = (r: SyncRow) => !!broken(r);

export function groupOf(r: SyncRow): Group {
  if (isBad(r)) return "hand";
  return r.state === "same" ? "same" : r.copy_to.length ? "copy" : "hand";
}

export function headingOf(r: SyncRow): string {
  if (isBad(r)) return "Doesn't work";
  if (r.state === "only") return `Only ${at(r.only!)}`;
  return r.state === "different" ? "Different" : r.state === "same" ? "The same on both sides" : "Can't be compared";
}
const HEADINGS = ["Doesn't work", "Only in WSL", "Only on Windows", "Different", "Can't be compared", "The same on both sides"];

/** A group's rows under their headings; in each, what you can finish from here comes first. Else the server's order. */
export function inGroup(rows: SyncRow[], group: Group): SyncRow[] {
  const by = (r: SyncRow) => HEADINGS.indexOf(headingOf(r)) * 3 + (r.make ? 0 : r.command ? 1 : 2);
  return rows.filter((r) => groupOf(r) === group).sort((a, b) => by(a) - by(b));
}

const copyable = (rows: SyncRow[]) => {
  const list = rows.filter((r) => groupOf(r) === "copy");
  const to = (p: string) => list.filter((r) => r.state === "only" && place(r.only!) !== p).length;
  return { windows: to("Windows"), wsl: to("WSL"), different: list.filter((r) => r.state === "different").length };
};

export function headline(rows: SyncRow[]): string {
  const n = copyable(rows);
  if (n.windows) return `${things(n.windows)} can be copied to Windows.`;
  if (n.wsl) return `${things(n.wsl)} can be copied to WSL.`;
  if (n.different) return `${things(n.different)} ${n.different === 1 ? "is" : "are"} different.`;
  if (rows.some((r) => groupOf(r) === "hand")) return "Nothing to copy.";
  return rows.length ? "Both sides are the same." : "Nothing to compare yet.";
}

/** What the headline leaves out. "" when it says it all. */
export function sub(rows: SyncRow[]): string {
  const n = copyable(rows);
  const hand = rows.filter((r) => groupOf(r) === "hand").length;
  if (!n.windows && !n.wsl && !n.different) return hand ? `${things(hand)} ${hand === 1 ? "has" : "have"} to be set up by hand.` : "";
  const more = [n.windows > 0 && n.wsl > 0 && `${n.wsl} can be copied to WSL`, n.windows + n.wsl > 0 && n.different > 0 && `${n.different} ${n.different === 1 ? "is" : "are"} different`].filter(Boolean);
  return more.length ? more.join(", and ") + "." : "";
}

/** "1 hook doesn't work on Windows." Only what is there already. */
export function badLine(rows: SyncRow[]): string {
  return ["Windows", "WSL"]
    .map((p) => {
      const hit = rows.filter((r) => isBad(r) && place(broken(r)!.to) === p);
      const kinds = new Set(hit.map((r) => r.kind));
      const one = kinds.size > 1 ? "thing" : kinds.has("hook") ? "hook" : "MCP server";
      return hit.length ? `${hit.length} ${one}${hit.length === 1 ? " doesn't" : "s don't"} work on ${p}.` : "";
    })
    .filter(Boolean)
    .join(" ");
}

/** The one button of a row. "open": its own page. */
export function nextStep(r: SyncRow): { label: string; to: "copy" | "open" | "guard" } | null {
  if (isBad(r)) return { label: "Why?", to: "open" };
  if (r.state === "same") return null;
  if (r.state === "different") return { label: "Compare", to: "open" };
  if (r.copy_to.length) return { label: copyLabel(r, r.copy_to[0]), to: "copy" };
  if (r.make) return { label: `Make it on ${place(r.make)}`, to: "guard" };
  return { label: r.command ? "Show command" : "Why?", to: "open" };
}

/** The short grey line under a name. The whole reason is in the details. */
export function because(r: SyncRow): string {
  const now = broken(r);
  if (now) return `Doesn't work on ${place(now.to)}`;
  if (groupOf(r) !== "hand") return r.changed ? `Changed ${r.changed === "both" ? "on both sides" : at(r.changed)}` : "";
  if (r.make) return "A guard is made new on each side";
  const later = r.state === "only" && r.flags.find(stops);
  if (later) return `As it is, it wouldn't work on ${place(later.to)}`;
  if (r.kind === "hook") return "Hooks are never copied";
  if (r.kind === "mcp") return "You add it with Claude Code's own command";
  return (r.why ?? "").replace(/\.$/, "");
}

export const guardsHref = (home: string) => `/inventory/?section=guard&home=${home}`;

/** The ways to look at a file: its differences first, else the one text there is. */
export function viewsOf(f: SyncFile): string[] {
  return f.homes.length > 1 && !f.same && !f.keys ? ["diff", ...f.homes] : f.homes.slice(0, 1);
}

export function fileMark(r: SyncRow, f: SyncFile): string {
  if (r.state === "only" || f.same) return "";
  return f.homes.length > 1 ? "Different" : `Only ${at(f.homes[0])}`;
}

export function byFolder(files: SyncFile[]): { folder: string; files: SyncFile[] }[] {
  const groups = new Map<string, SyncFile[]>([["", []]]);
  for (const f of files) {
    const folder = f.name.slice(0, Math.max(0, f.name.lastIndexOf("/")));
    groups.set(folder, [...(groups.get(folder) ?? []), f]);
  }
  return [...groups].map(([folder, list]) => ({ folder, files: list })).filter((g) => g.files.length);
}

/** The button that copies a row to `to`. */
export function copyLabel(r: SyncRow, to: string): string {
  if (r.state === "only") return `Copy to ${place(to)}`;
  return to === "windows" ? "Use WSL's on Windows" : "Use Windows' in WSL";
}

export function copyWords(files: CopyFile[]): string {
  const n = (what: string) => files.filter((f) => f.what === what).length;
  const [fresh, changed, gone] = [n("new"), n("changed"), n("removed")];
  return (
    [
      fresh && `${fresh} new ${fresh === 1 ? "file" : "files"}`,
      changed && `${changed} ${changed === 1 ? "file changes" : "files change"}`,
      gone && `${gone} ${gone === 1 ? "file is" : "files are"} removed`,
    ]
      .filter(Boolean)
      .join(", ") + "."
  );
}
