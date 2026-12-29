// The Trash page: which group and kind a row is in, and its words. Tested in tests/trash.test.mts.
import type { TrashEntry } from "./api";
import type { PickerOption } from "../components/Picker";
import { sideName } from "./side.ts";

export type Group = "deleted" | "changed" | "finished";
export const GROUPS: { id: Group; label: string }[] = [
  { id: "deleted", label: "Deleted" },
  { id: "changed", label: "Changed" },
  { id: "finished", label: "Finished" },
];

const TAKES_BACK = ["edit", "new-note", "repo", "project"];
/** An undo that takes a change back, rather than bringing something back. */
export const isUndo = (undo: TrashEntry["undo"]) => undo !== null && TAKES_BACK.includes(undo);
export const groupOf = (t: TrashEntry): Group => (t.undo === null ? "finished" : isUndo(t.undo) ? "changed" : "deleted");

export const KINDS: Record<string, { one: string; many: string }> = {
  chat: { one: "Chat", many: "Chats" },
  note: { one: "Note", many: "Notes" },
  instructions: { one: "Instructions", many: "Instruction files" },
  mcp: { one: "MCP server", many: "MCP servers" },
  skill: { one: "Skill", many: "Skills" },
  plugin: { one: "Plugin", many: "Plugins" },
  agent: { one: "Agent", many: "Agents" },
  command: { one: "Command", many: "Commands" },
  hook: { one: "Hook", many: "Hooks" },
  guard: { one: "Guard", many: "Guards" },
  permission: { one: "Permission", many: "Permissions" },
  setting: { one: "Setting", many: "Settings" },
  project: { one: "Project", many: "Moved projects" },
  copy: { one: "Sync", many: "Copied by Sync" },
  other: { one: "Other", many: "Other" },
};
const SAME: Record<string, string> = { archive: "chat", "restored-chat": "chat", fork: "chat", "new-note": "note", "moved-notes": "note", "moved-project": "project" };
const FILES: [RegExp, string][] = [
  [/\/settings(\.local)?\.json$/, "setting"],
  [/\/memory\/[^/]+\.md$/, "note"],
  [/\/skills\//, "skill"],
  [/\/agents\//, "agent"],
  [/\/commands\//, "command"],
  [/\.md$/, "instructions"],
];

/** What it is about: a server switched off in settings.json is an MCP server, not a file. */
export function kindOf(t: TrashEntry): string {
  if (t.kind === "edit") return (t.about && t.about.what in KINDS ? t.about.what : null) ?? FILES.find(([file]) => file.test((t.where ?? "").replaceAll("\\", "/")))?.[1] ?? "other";
  const kind = SAME[t.kind] ?? t.kind;
  return kind in KINDS ? kind : "other";
}

const GUARD: [string, string][] = [["Guard: ", "added"], ["Updated guard: ", "updated"], ["Guard turned on: ", "turned on"], ["Guard turned off: ", "turned off"], ["Removed guard: ", "removed"]];
const DID: Record<string, string> = {
  "new-note": "saved as a note",
  "moved-notes": "notes moved into the repo",
  "moved-project": "reconnected",
  archive: "the copy wellkept kept",
  fork: "a fork, undone",
  "restored-chat": "restored, then undone",
};

/** [its name, what happened to it]. What was only deleted needs no second part: the group says so. */
export function said(t: TrashEntry): [string, string] {
  if (t.kind === "edit") return t.about ? [t.about.name, t.about.did] : [t.title, `edited${t.more ? `, with ${t.more} ${t.more === 1 ? "copy" : "copies"}` : ""}`];
  if (t.kind === "copy") return [t.title, `copied from the other side${t.more ? `, ${t.more + 1} files` : ""}`];
  if (t.kind === "guard") {
    const [start, did] = GUARD.find(([g]) => t.title.startsWith(g)) ?? ["", "changed"];
    return [t.title.slice(start.length), did];
  }
  return [t.title, DID[t.kind] ?? ""];
}

export function headline(list: TrashEntry[]): string {
  if (!list.length) return "The trash is empty.";
  const n = list.filter((t) => groupOf(t) === "deleted").length;
  return n ? `${n} ${n === 1 ? "thing" : "things"} to restore.` : "Nothing to restore.";
}

/** The kinds in this list, the most first. */
export function kindsIn(list: TrashEntry[]): PickerOption[] {
  const n = new Map<string, number>();
  for (const t of list) n.set(kindOf(t), (n.get(kindOf(t)) ?? 0) + 1);
  return [...n].map(([value, count]) => ({ value, label: KINDS[value].many, count, noun: "things" })).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

export function find(list: TrashEntry[], q: string): TrashEntry[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return list.filter((t) => {
    const text = [...said(t), t.title, t.where ?? "", KINDS[kindOf(t)].one, t.home ? sideName(t.home) : "", t.home_label ?? ""].join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

export function dayOfRow(at: number, now = new Date(), locale?: string): string {
  const d = new Date(at * 1000);
  const start = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const ago = Math.round((start(now) - start(d)) / 86_400_000);
  return ago === 0 ? "Today" : ago === 1 ? "Yesterday" : d.toLocaleDateString(locale, { weekday: "short", month: "short", day: "numeric", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

const SWITCHED = ["turned on", "turned off", "blocked", "allowed again"]; // what the Inventory can switch back

/** Why a row has no button. */
export function whyNot(t: TrashEntry): string {
  if (t.undone) return "Already undone";
  if (t.blocked) return t.about && SWITCHED.includes(t.about.did) ? "Its file changed later. Switch it in the Inventory" : "Its file changed later or is gone, so it can't be undone";
  if (t.kind === "fork") return "Fork the original chat again instead";
  if (t.kind === "restored-chat") return "If wellkept still keeps this chat, restore it on the Retention page";
  return "wellkept can't undo this one";
}
