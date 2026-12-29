import type { ReadInfo, StoppedDistro } from "./kept";
import type { Item } from "./api";

export type GuardKind = "env" | "command";
export type GuardRow = {
  id: string;
  home: string;
  home_label: string;
  scope: "user" | "project";
  project: string | null;
  kind: GuardKind | "unknown"; // unknown: its script is missing or unreadable
  stop: string[];
  say: string;
  name: string;
  state: "ok" | "paused" | "broken" | "unknown" | "off"; // paused: you turned it off; off: its settings file is turned off by an error
  problem: string | null;
  stale: boolean; // it works, but an older wellkept wrote its script
  cost_ms: number; // the usual, measured once by us
  ran_ms: number | null; // here, when the page checked it just now
  script: string; // its file name
  changed: number | null; // that file, in seconds
  tools: string[];
  file: string | null; // the settings file that holds its entry
};
export type Idea = { home: string; home_label: string; project: string | null; kind: GuardKind; stop: string[]; say: string; text: string; where: string };
export type Leak = { home: string; home_label: string; project: string; file: string; state: "not-ignored" | "in-git" };
export type Place = { home: string; home_label: string; projects: string[] };
export type Guards = { generated_at: number; read: ReadInfo; stopped: StoppedDistro[]; guards: GuardRow[]; ideas: Idea[]; leaks: Leak[]; unchecked: string[]; places: Place[] };

export type NewGuard = { home: string; project: string | null; kind: GuardKind; stop: string[]; say: string };
export type GuardFile = { name: string; where: string; diff: string[]; new: boolean; text: string | null };
export type GuardPreview = {
  confirm_id: string;
  files: GuardFile[];
  title: string;
  say: string;
  home_label: string;
  project: string | null;
  cost_ms: number;
  tools: string[];
  allowed: string[];
  gaps: { show: string; note: string }[];
  warnings: { code: string; text: string }[];
};
export type GuardRemoval = Pick<GuardPreview, "confirm_id" | "files" | "title" | "home_label">;

export const SAY_ENV = "Don't print or commit .env files. Use .env.example for the names. To load one: set -a; . ./.env; set +a";

const list = (xs: string[], word: string) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} ${word} ${xs.at(-1)}`);

/** Only guards that were seen to work count as on. */
export function headline(all: GuardRow[]): string {
  const n = (state: GuardRow["state"]) => all.filter((g) => g.state === state).length;
  const parts = [
    { n: n("ok"), one: "is on", many: "are on" },
    { n: n("paused"), one: "is off", many: "are off" },
    { n: n("broken"), one: "isn't working", many: "aren't working" },
    { n: n("off"), one: "isn't active", many: "aren't active" },
    { n: n("unknown"), one: "couldn't be checked", many: "couldn't be checked" },
  ].filter((p) => p.n);
  if (!parts.length) return "No guards yet.";
  return `${parts.map((p, i) => `${p.n} ${i ? "" : p.n === 1 ? "guard " : "guards "}${p.n === 1 ? p.one : p.many}`).join(", ")}.`;
}

export function stateLine(g: GuardRow): { bad: boolean; text: string } | null {
  if (g.state === "ok" || g.state === "paused") return null;
  if (g.state === "off") return { bad: true, text: `${g.problem}.` };
  if (g.state === "unknown") return { bad: false, text: `Not checked: ${g.problem}.` };
  const elsewhere = /^(hooks are|Git )/.test(g.problem ?? ""); // the guard itself is fine
  return { bad: true, text: `Not working: ${g.problem}.${elsewhere ? "" : " Remove it and make it again."}` };
}

/** What its button does. null: no button, because there is no entry to change or it is broken. */
export const switchTo = (g: GuardRow): "on" | "off" | null => (!g.file ? null : g.state === "paused" ? "on" : g.state === "ok" || g.state === "unknown" ? "off" : null);

/** As an item of the Inventory, so it gets the same table, switch, search and page as the rest. */
export function asItem(g: GuardRow): Item {
  const line = stateLine(g);
  const notes = [g.state === "unknown" && line!.text, g.stale && "Made by an older wellkept. Update gives it the script this one makes; it stops the same things."];
  return {
    id: g.id, home: g.home, kind: "guard", project: g.project, name: g.name, source: g.file ?? "",
    scope: !g.file ? "elsewhere" : !g.project ? "user" : g.file.endsWith("settings.local.json") ? "local" : "project",
    detail: { state: g.state, off: g.state === "off" ? g.problem : null, say: g.say, script: g.script, stale: g.stale, ms: g.ran_ms, notes: notes.filter(Boolean) },
    badges: g.state === "broken" ? [{ level: "error", text: line!.text }] : [],
    changed: g.changed, can_reveal: false, can_read: false, can_edit: false, can_delete: false, edit_note: null, actions: [],
  };
}

export const costLine = (ms: number, tools: string[]) => `about ${ms} ms on every ${list(tools, "and")} command`;

export const splitStop = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

export function whatItDoes(g: Pick<GuardRow, "kind" | "stop">): string {
  if (g.kind === "env") return "Claude can't print or commit .env files. Loading one still works.";
  return g.kind === "command" ? `Claude can't run ${list(g.stop, "or")}.` : "";
}

/** `fix`: the line for .gitignore. */
export function leakLine(l: Leak): { bad: boolean; text: string; fix: string | null } {
  return l.state === "not-ignored" ? { bad: true, text: "git doesn't ignore it, so git add . would take it.", fix: l.file } : { bad: false, text: "is already in git.", fix: null };
}
