// Retention page: pure helpers, tested in tests/retention.test.mts.
import type { ReadInfo, StoppedDistro } from "./kept";

export type RetentionHome = {
  home: string;
  home_label: string;
  days: number;
  source: "user" | "managed" | "default";
  file: string;
  paused: string | null;
  fix: { state: "command" | "add"; days: number; file: string; command: string } | null; // machine-wide; null: already set, or no safe advice
  last_cleanup: number | null;
  chats: number;
  soon: number; // includes `due`
  due: number;
  desktop: number; // chats from the Desktop app or Cowork
  kept_soon: number; // leaving soon, but wellkept has a full copy: not in `soon`
  pinned_soon: number;
};
type ProjectRule = { home: string; home_label: string; project: string; file: string; days: number | null; paused: string | null };
export type Shortener = ProjectRule & { days: number; home_days: number; deletes: number; kept: number; pinned: number }; // kept: would go too, but wellkept has a full copy
export type RetentionChat = {
  id: string;
  home: string;
  home_label: string;
  chat: number | null; // index id, once the chat has been read
  app: "desktop" | "cowork" | null;
  title: string;
  cwd: string | null; // null: the chat doesn't say, and no known folder matches
  folder: string; // its folder name under projects/
  modified: number;
  size: number;
  expires: number | null; // null: that home's cleanup is paused, or the chat stays
  stays: boolean; // Claude Code never deletes it: a Desktop chat without a limit
  pinned: boolean;
  kept: { copied_at: number; size: number; changed_since: boolean } | null; // wellkept holds its own copy
};
// A kept chat Claude Code deleted ("gone"), or one wellkept just put back ("restored").
export type KeptChat = {
  id: string;
  home: string;
  home_label: string;
  title: string;
  cwd: string | null;
  copied_at: number;
  size: number;
  state: "gone" | "restored";
  restored_at: number | null;
  resume: string | null;
  older: number; // earlier versions the copy no longer continues
  older_folder: string | null; // inside ~/.wellkept
};
export type Retention = {
  generated_at: number;
  read: ReadInfo;
  stopped: StoppedDistro[];
  soon_days: number;
  homes: RetentionHome[];
  shorteners: Shortener[];
  paused_projects: ProjectRule[];
  chats: RetentionChat[];
  kept: KeptChat[];
  unread: number; // chats the index hasn't read yet: their projects may not be checked
  index: { running: boolean; done: number; total: number };
  refreshing: boolean; // copies are being brought up to date right now
  lost_pins: { id: string; home: string; home_label: string; title: string }[];
};

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What a project that shortens retention would delete if Claude Code started there now. */
export function goesNow(s: Shortener): string {
  const go = (n: number) => `${plural(n, "chat")} ${n === 1 ? "is" : "are"} old enough to go right now`;
  if (!s.deletes) return s.kept ? `${go(s.kept)}, but wellkept keeps ${s.kept === 1 ? "a copy" : "copies"} you can restore` : "No chat is old enough yet";
  return go(s.deletes) + (s.pinned ? `, ${s.pinned} of them pinned` : "") + (s.kept ? `, plus ${s.kept} that wellkept keeps a copy of` : "");
}

/** Is wellkept's copy of a chat complete? */
export const copyState = (kept: RetentionChat["kept"]): "fresh" | "stale" | null => (kept ? (kept.changed_since ? "stale" : "fresh") : null);

/** When a chat can be deleted, counted in the user's local days. */
export function leaves(expires: number | null, now: number, stays = false): string {
  if (expires === null) return stays ? "Never" : "Paused";
  if (expires <= now) return "Next cleanup";
  const day = (s: number) => new Date(s * 1000).setHours(0, 0, 0, 0);
  const d = Math.round((day(expires) - day(now)) / 86_400_000);
  return d === 0 ? "Today" : d === 1 ? "Tomorrow" : `In ${d} days`;
}

export function sizeName(bytes: number): string {
  if (bytes < 1e6) return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
  return `${bytes < 1e7 ? (bytes / 1e6).toFixed(1) : Math.round(bytes / 1e6)} MB`;
}

/** The page's one sentence. A project that shortens retention for every chat always comes first. */
export function headline(homes: RetentionHome[], shorteners: Shortener[], soonDays = 7, reading = false): { tone: "bad" | "warn" | "ok"; text: string } {
  if (shorteners.length) {
    // Two projects in one home would delete the same chats: count the worst one per home.
    const worst = new Map<string, number>();
    for (const s of shorteners) worst.set(s.home, Math.max(worst.get(s.home) ?? 0, s.deletes));
    const n = [...worst.values()].reduce((a, b) => a + b, 0);
    const one = shorteners.length === 1;
    const who = one ? "One project's setting" : `${shorteners.length} projects' settings`;
    return { tone: "bad", text: n ? `${who} can delete ${n} of your chats.` : `${who} ${one ? "shortens" : "shorten"} how long every chat is kept.` };
  }
  const soon = homes.reduce((n, h) => n + h.soon, 0);
  if (soon) return { tone: "warn", text: `${plural(soon, "chat")} will be deleted within ${soonDays} days.` };
  if (reading) return { tone: "warn", text: "Still reading your chats." };
  if (!homes.length) return { tone: "warn", text: "No Claude Code folder was found to check." };
  if (homes.every((h) => h.paused)) return { tone: "ok", text: "Cleanup is paused. No chat is being deleted." };
  // Claude Code will still delete those, so "deleted" would be wrong here.
  if (homes.some((h) => h.kept_soon)) return { tone: "ok", text: "No chat is about to be lost." };
  return { tone: "ok", text: "No chat is about to be deleted." };
}
