import type { Item } from "./api";
import { hookTitle, hookWhen } from "./hookwords.ts";

const s = (v: unknown) => (typeof v === "string" ? v : "");

export const SECTIONS: { kind: string; title: string; one: string; what: string; empty: string }[] = [
  { kind: "mcp", title: "MCP servers", one: "MCP server", what: "Outside tools Claude can use", empty: "No MCP servers are configured here." },
  { kind: "skill", title: "Skills", one: "skill", what: "Know-how Claude loads when a task needs it", empty: "No skills here. Add one in ~/.claude/skills/<name>/SKILL.md." },
  { kind: "plugin", title: "Plugins", one: "plugin", what: "Packages that add skills, tools and more", empty: "No plugins installed. Browse them with /plugin in Claude Code." },
  { kind: "hook", title: "Hooks", one: "hook", what: "Your scripts that run by themselves", empty: "No hooks set. They run your own scripts on Claude Code events." },
  { kind: "guard", title: "Guards", one: "guard", what: "", empty: "No guards yet. Make one to stop a command before it runs." }, // its rows come from /api/guards
  { kind: "permission", title: "Permissions", one: "permission rule", what: "What Claude may do, must ask for, or may never do", empty: "No permission rules yet. Claude Code adds one when you answer \"don't ask again\"." },
  { kind: "agent", title: "Agents", one: "agent", what: "Helpers for one kind of work", empty: "No custom agents. Ask Claude to create one, or write a file in ~/.claude/agents/." },
  { kind: "command", title: "Commands", one: "command", what: "Your own / commands", empty: "No custom slash commands." },
  { kind: "instructions", title: "Instruction files", one: "instruction file", what: "CLAUDE.md and other files with your rules", empty: "No CLAUDE.md or AGENTS.md files found." },
  { kind: "start", title: "What loads", one: "what Claude reads at the start", what: "", empty: "No projects found." },
  { kind: "memory", title: "Memory", one: "memory folder", what: "Folders with notes Claude wrote for itself", empty: "No auto-memory yet. Claude Code saves it as you work." },
  { kind: "settings", title: "Settings files", one: "settings file", what: "Files that hold Claude Code's options", empty: "No settings files found." },
];

export const SCOPES: Record<string, string> = {
  user: "All projects",
  project: "One project, shared",
  local: "One project, only you",
  plugin: "From a plugin",
  "claude.ai": "Synced from claude.ai",
  managed: "Set by your organisation",
  "built-in": "Comes with Claude Code",
  elsewhere: "Not set up here any more",
};
const MCP_FROM: Record<string, string> = { user: "You, in all projects", local: "You, in one project", project: "A project, shared" };

/** Where an item lives. For an MCP server: who it comes from. Memory is on this computer only, so never "shared". */
export const scopeName = (kind: string, scope: string): string => (kind === "memory" ? "One project" : kind === "mcp" && MCP_FROM[scope]) || SCOPES[scope] || scope;

export function shortPath(p: string, keep = 2): string {
  const parts = p.split(/[\\/]/).filter(Boolean);
  return parts.length <= keep ? p : "…/" + parts.slice(-keep).join("/");
}

/** Settings files Claude Code leaves out as a whole because of one error. */
export const offFiles = (items: Item[]): Item[] => items.filter((i) => i.kind === "settings" && i.detail.off);

/** Why a hook, rule or plugin isn't active: its file is turned off. */
export const notActive = (i: Item): string => (["hook", "permission", "plugin", "guard"].includes(i.kind) ? s(i.detail.off) : "");

/** A skill's state where it isn't simply on. "" also for a plugin's skill, which has no switch of its own. */
export function skillState(i: Item): string {
  const state = i.kind === "skill" ? s(i.detail.state) : "";
  return ({ off: "Off", "user-invocable-only": "Only when you type it", "name-only": "Claude sees only its name" } as Record<string, string>)[state] ?? "";
}

/** For the Status column of Skills, Agents, Plugins, Guards and Permissions. `on`: false when it's off, null when it's neither. */
export function status(i: Item): { text: string; on: boolean | null; bad?: true } {
  const d = i.detail, On = { text: "On", on: true }, Off = { text: "Off", on: false };
  if (i.kind === "guard") return d.state === "ok" ? On : d.state === "paused" ? { text: "Off", on: false } : d.state === "unknown" ? { text: "Not checked", on: null } : { text: d.state === "off" ? "Not active" : "Not working", on: null, bad: true };
  if (i.kind === "permission") return d.paused ? Off : notActive(i) ? { text: "Not active", on: null, bad: true } : i.badges.length ? { text: "Does nothing", on: null, bad: true } : On;
  if (i.kind === "plugin") {
    if (d.enabled === false || notActive(i)) return Off;
    if (d.enabled === true) return On;
    return { text: ((d.installs as { project: string | null }[] | undefined) ?? []).some((x) => x.project) ? "In some projects" : "Not set", on: null };
  }
  if (i.kind === "agent") {
    if (d.plugin && d.plugin_on === false) return { text: "Off with its plugin", on: false };
    if (d.skipped) return { text: "Skipped", on: null, ...(i.badges.length ? { bad: true as const } : {}) };
    if (d.state === "off") return Off;
    return d.plugin && d.plugin_on !== true ? { text: "With its plugin", on: null } : On;
  }
  if (d.plugin) return d.plugin_on === false ? { text: "Off with its plugin", on: false } : { text: "With its plugin", on: null };
  if (d.state === "off") return Off;
  const text = skillState(i) || (d.typed ? "Only when you type it" : "");
  return text ? { text, on: null } : On;
}

const LOAD: Record<string, string> = { no: "Not loaded", later: "Only for some files", twin: "Counted once" };

/** Under "What loads": a file here isn't read, or can be dropped. Rules for certain files don't count. */
export const leftOut = (i: Item): boolean => (["dropped", "ignored"] as const).some((k) => ((i.detail[k] as unknown[] | undefined) ?? []).length > 0);

/** What a skill, agent, instruction file or a project's files add to every new chat. Empty when it's off, like an MCP server that is off. */
export function chatCost(i: Item): string {
  const n = i.detail.tokens;
  if (i.kind === "instructions" ? LOAD[s(i.detail.load)] : status(i).on === false) return LOAD[s(i.detail.load)] ?? "";
  return typeof n !== "number" ? "Not known" : n ? about(n) : "0";
}

/** The same on a phone, where no column says what the number is. */
export function costPhone(i: Item): string {
  const text = chatCost(i);
  return text === "Not known" ? "Tokens not known" : /\d$/.test(text) ? `${text} tokens per chat` : text;
}

const cost = (i: Item) => (typeof i.detail.tokens === "number" ? i.detail.tokens : 0);
export const costliestFirst = (list: Item[]): Item[] => [...list].sort((a, b) => cost(b) - cost(a) || a.name.localeCompare(b.name));

/** The sum for one side. */
export function addsLine(list: Item[], what: string, side: string): string {
  const n = list.reduce((t, i) => t + cost(i), 0);
  return n ? `Your ${what} add ${about(n)} tokens to every new chat on ${side}.` : "";
}

/** Where turning a skill off or on counts: how the dialog's sentence starts. */
export const skillWhere = (i: Item): string =>
  i.project ? `In the project ${i.project.split(/[\\/]/).filter(Boolean).pop()}, and only for you,` : `In all your projects on ${i.home === "windows" ? "Windows" : "WSL"},`;

/** For the top of the page. null: how many can't be known, because the file isn't readable JSON. */
export function offLine(files: Item[]): string {
  if (!files.length) return "";
  const n = files.length;
  const sum = (k: "hooks" | "rules") => files.reduce<number | null>((t, f) => { const v = (f.detail.off as Record<string, number | null>)[k]; return t === null || v === null ? null : t + v; }, 0);
  const [hooks, rules] = [sum("hooks"), sum("rules")];
  const count = (k: number, one: string) => `${k} ${one}${k === 1 ? "" : "s"}`;
  const what = hooks === null || rules === null
    ? "hooks, guards and permission rules"
    : [hooks && `${count(hooks, "hook")} (guards included)`, rules && count(rules, "permission rule")].filter(Boolean).join(" and ");
  const head = n === 1 ? `${files[0].source} is turned off by an error` : `${n} settings files are turned off by an error`;
  return what ? `${head}: ${n === 1 ? "its" : "their"} ${what} ${hooks !== null && rules !== null && hooks + rules === 1 ? "isn't" : "aren't"} active.` : `${head}.`;
}

/** Amber only when nothing red is on the item. */
export const isRed = (i: Item): boolean => !!notActive(i) || i.badges.some((b) => b.level === "error");

/** What a one-click fix does, in the button's few words. */
export function fixLabel(f: Fix): string {
  const name = f.key.split(".").pop();
  return f.fix === "unquote" ? `Take the quotes off ${name}` : f.fix === "rename" ? `Rename ${name} to ${f.to}` : `Remove ${name}`;
}
export type Fix = { key: string; text: string; fix: "unquote" | "rename" | "remove"; to: string | null };

/** What a rule in each list does, in the order Claude Code looks at them. */
export const MEANS: Record<string, string> = { deny: "Never runs", ask: "Always asks you first", allow: "Runs without asking" };

const LISTS = Object.keys(MEANS);
export const byList = (a: Item, b: Item) => LISTS.indexOf(String(a.detail.list ?? "")) - LISTS.indexOf(String(b.detail.list ?? ""));

export type RuleAction = "permission-off" | "permission-on" | "permission-remove";
const LOST: Record<string, string> = {
  deny: "This rule protects you. Without it, Claude can do this.",
  ask: "This rule protects you. Without it, Claude may do this without asking you first.",
};
const GONE: Record<string, string> = {
  deny: "Claude Code no longer blocks this.",
  ask: "Claude Code no longer has to ask you first.",
  allow: "Claude Code no longer lets this through by itself: it asks you, or in auto mode it decides.",
};
const BACK: Record<string, string> = { deny: "Claude Code blocks this again.", ask: "Claude Code asks you first again.", allow: "Claude Code lets this run without asking again." };

/** What happens when a rule is removed or switched. `tick`: said beside a box to tick, because it takes protection away. */
export function ruleWords(i: Item, action: RuleAction): { ask: string; confirm: string; what: string; done: string; danger: boolean; tick?: string } {
  const d = i.detail, list = s(d.list), also = s(d.also);
  const remove = action === "permission-remove", name = `${list} rule ${i.name}`;
  const words = (verb: string, done: string, what: string[], tick?: string) => ({ ask: `${verb} the ${name}?`, confirm: verb, done: `${done} the ${name}.`, what: what.filter(Boolean).join(" "), danger: remove, tick });
  if (action === "permission-on") return words("Turn on", "Turned on", [BACK[list], "Open chats follow within a few seconds."]);
  const idle = d.paused ? "It's off, so nothing changes for Claude." : i.badges.length || notActive(i) ? "This rule does nothing now, so nothing changes for Claude." : "";
  const shared = i.scope === "project" ? "This file is shared: the rule is gone for everyone who uses this repo once you commit it." : "";
  const what = idle ? [idle, shared] : also ? [`Another rule still does the same: ${also}.`, shared] : [GONE[list], "Open chats follow within a few seconds.", shared];
  return words(remove ? "Remove" : "Turn off", remove ? "Removed" : "Turned off", [...what, remove ? "" : "The rule stays in the same file, in a list Claude Code doesn't use, and you can turn it on again at any time."], idle || also ? undefined : LOST[list]);
}

/** Homes without a permission rule that counts in every project (yours or your organisation's). */
export const withoutGlobal = <H extends { id: string }>(items: Item[], homes: H[]): H[] => homes.filter((h) => !items.some((i) => i.home === h.id && !i.detail.paused && (i.scope === "user" || i.scope === "managed")));

export const bypassLine = (n: number) => (n ? `${n} ${n === 1 ? "chat" : "chats"} ran without permission checks this week` : "");

/** An estimate (from the length), so never more exact than it is. */
export const about = (n: number) => `≈ ${(n < 100 ? n : n < 1000 ? Math.round(n / 10) * 10 : Math.round(n / 100) * 100).toLocaleString("en-US")}`;

/** What happens to a project's imports when Claude is started further down. "" when it has none. */
export const subfolderLine = ({ files, tokens }: { files: number; tokens: number }): string =>
  files
    ? `Start Claude in this folder, not in a subfolder. There, up to ${files} import${files > 1 ? "s" : ""} (${about(tokens)} tokens) can be left out: a terminal asks first, with "No" preselected; only claude -p drops ${files > 1 ? "them" : "it"} silently.`
    : "";

/** A file's text with one more line, in a paragraph of its own at the end. */
export const withLine = (text: string, line: string): string => (text.trim() ? `${text.replace(/\s+$/, "")}\n\n` : "") + `${line}\n`;

/** How many things there are: "What loads" shows files that are already counted. */
export const things = (items: Item[]): number => items.filter((i) => i.kind !== "start").length;

/** What that number is made of: one row per section that has something, in the dock's order. */
export const counted = (items: Item[]) =>
  SECTIONS.filter((x) => x.kind !== "start").map((x) => ({ ...x, n: items.filter((i) => i.kind === x.kind).length })).filter((x) => x.n);

/** What an item is called on every page. */
export const titleOf = (i: Item): string => (i.kind === "hook" ? hookTitle(i.detail) : i.name);

/** What a note is about, by the `type` in its header. */
export const NOTE_TYPE: Record<string, string> = { user: "About you", feedback: "Feedback", project: "Project", reference: "Reference" };

/** Under the Memory table, in the Memory page's words. */
export function emptyMemory(homes: { empty_memory: number }[]): string {
  const n = homes.reduce((t, h) => t + h.empty_memory, 0);
  return n ? `${n} empty memory folder${n === 1 ? "" : "s"} not shown.` : "";
}

/** One plain line under the item's name. */
export function summary(i: Item): string {
  const d = i.detail;
  switch (i.kind) {
    case "mcp":
      if (d.seen_only) return "";
      return d.transport === "stdio" ? `Runs ${s(d.command)}` : `Connects to ${s(d.url)}`;
    case "skill":
    case "agent":
      return s(d.description);
    case "plugin": {
      const adds = (d.adds as Record<string, string[]> | undefined) ?? {};
      const parts = Object.entries(adds)
        .filter(([, v]) => v.length)
        .map(([k, v]) => `${v.length} ${k === "mcp" ? "MCP server" + (v.length > 1 ? "s" : "") : v.length > 1 ? k : k.slice(0, -1)}`);
      return parts.length ? `Adds ${parts.join(", ")}` : d.version ? "Adds nothing we can see" : "";
    }
    case "hook":
      return hookWhen(d);
    case "guard":
      return d.stale ? "Made by an older wellkept. Its page has Update." : "";
    case "permission":
      return d.paused || i.badges.length || notActive(i) || s(d.note).startsWith("Almost never") ? "" : (MEANS[s(d.list)] ?? "");
    case "instructions": {
      const n = (d.imports as string[] | undefined)?.length ?? 0;
      return `${d.lines} lines${n ? `, imports ${n} file${n > 1 ? "s" : ""}` : ""}`;
    }
    case "start": {
      const n = (d.files as unknown[]).length;
      return n ? `${n} file${n > 1 ? "s" : ""}` : "No instruction files load";
    }
    case "memory":
      return d.files ? `${d.files} note${d.files === 1 ? "" : "s"}${d.has_index ? "" : ", no MEMORY.md index"}` : "No notes, only a MEMORY.md";
    case "settings": {
      const keys = (d.keys as string[] | undefined) ?? [];
      return keys.length ? keys.join(", ") : "";
    }
    default:
      return "";
  }
}

export function matches(i: Item, q: string): boolean {
  if (!q) return true;
  const hay = [titleOf(i), i.name, s(i.detail.command), s(i.detail.about), s(i.detail.say), s(i.detail.script), i.source, i.project ?? "", summary(i), s(i.detail.list), s(i.detail.note), notActive(i), skillState(i)].join(" ").toLowerCase();
  return q
    .toLowerCase()
    .split(/\s+/)
    .every((w) => hay.includes(w));
}
