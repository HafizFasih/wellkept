// Open chats bell: pure helpers, tested in tests/live.test.mts.

export type LiveChat = {
  key: string;
  home: string;
  home_label: string;
  chat: number | null; // id in the chat index; null = not read there yet
  title: string | null;
  cwd: string | null;
  folder: string | null;
  state: "waiting" | "dialog" | "working" | "done" | "idle" | "unknown";
  need: "approval" | "answer" | null;
  why: string | null; // why the status is unknown
  seconds: number | null; // since the status last changed
  version: string | null;
  untested: boolean;
  soon: number | null; // percent of the way to its next compaction, from 85
};

export type Sound = "knock" | "doorbell" | "chime" | "bell" | "drop" | "low" | "windows" | "yours" | "off";
export const SOUNDS: [Sound, string][] = [["knock", "Knock"], ["doorbell", "Doorbell"], ["chime", "Chime"], ["bell", "Bell"], ["drop", "Drop"], ["low", "Low tone"], ["windows", "Windows default"], ["yours", "Your own sound"], ["off", "Off"]];

export type PopupKind = "approval" | "answer" | "still" | "finished" | "error" | "compact" | "pinned" | "guard";
export type PopupSetting = { on: boolean; sound: Sound; yours: boolean; after: number | null }; // yours: it has a file of its own; after: minutes

/** The popups on the Settings page. `about` with a time: the words before and after it. */
export const POPUPS: { title: string; popups: { kind: PopupKind; label: string; about: string | [string, string]; after?: number[] }[] }[] = [
  {
    title: "When Claude needs you",
    popups: [
      { kind: "approval", label: "Needs your approval", about: "Claude wants to do something it may not do without you." },
      { kind: "answer", label: "Asks you a question", about: "Claude waits for your answer." },
      { kind: "still", label: "Still waiting", about: ["One reminder after", "if you haven't answered."], after: [5, 10, 15, 30] },
    ],
  },
  {
    title: "When Claude stops",
    popups: [
      { kind: "finished", label: "Finished", about: ["If it worked for at least", "since you last wrote or answered."], after: [0, 1, 2, 5, 10, 30] },
      { kind: "error", label: "Stopped by an error", about: "Or by a usage limit. It says what Claude Code says." },
    ],
  },
  {
    title: "Before it's too late",
    popups: [
      { kind: "compact", label: "Will be compacted soon", about: "The chat is nearly full. Claude Code will replace its older messages with a summary." },
      { kind: "pinned", label: "A pinned chat will be deleted soon", about: "Within 7 days, and wellkept has no copy of it." },
      { kind: "guard", label: "A guard stopped working", about: "What it should block would go through." },
    ],
  },
];
export const afterLabel = (n: number): string => `${n} ${n === 1 ? "minute" : "minutes"}`;

/** Why a chosen file can't be a popup sound ("" = send it). The server checks the file itself. */
export function wavProblem(f: { name: string; size: number }): string {
  if (!/\.wav$/i.test(f.name)) return "Only .wav files work here.";
  return f.size > 5_000_000 ? "That file is over 5 MB. Choose a shorter one." : "";
}

export function ago(s: number | null): string {
  if (s === null) return "";
  if (s < 60) return "just now";
  const min = Math.floor(s / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return min % 60 ? `${h} h ${min % 60} min` : `${h} h`;
  const d = Math.floor(h / 24);
  return `${d} day${d === 1 ? "" : "s"}`;
}

export function says(c: LiveChat): string {
  if (c.state === "waiting") return c.need === "answer" ? "Needs your answer" : "Needs your approval";
  if (c.state === "dialog") return "A dialog is open";
  if (c.state === "working") return "Working";
  if (c.state === "done") return "Done";
  if (c.state === "idle") return "Idle";
  return "Status unknown";
}

/** Not counted as needing you: the chat goes on by itself. */
export const soonText = (c: LiveChat) => (c.soon === null ? "" : `Will be compacted soon (${c.soon}%)`);

/** What to paste into that chat before it is compacted. Claude does the saving; wellkept writes nothing. */
export const SOON_COPIES = [
  {
    name: "Save decisions",
    hint: "Paste it into that chat: Claude saves them while it still has the whole conversation",
    text:
      "Before this chat is compacted, save its key decisions, each with its reason. If this project has a decisions file, add them there. Otherwise save them as memory notes. " +
      "Only what will still matter in later chats, and update an existing entry instead of adding a second one.",
  },
  { name: "/compact keep:", hint: "Paste it into that chat, then type what the summary must keep", text: "/compact keep: " },
];

export const needsYou = (chats: LiveChat[]) => chats.filter((c) => c.state === "waiting").length;

/** The words beside the bell: only while a chat waits for you, else "". */
export function bellText(chats: LiveChat[]): string {
  const n = needsYou(chats);
  return n ? `${n} ${n === 1 ? "needs" : "need"} you` : "";
}

export const bellLabel = (chats: LiveChat[]) => ["Open chats", bellText(chats)].filter(Boolean).join(", ");

/** The browser tab's title: the page's own, with "(N) " in front while N chats wait for you. */
let page = "wellkept";
let waiting = 0;
const show = () => {
  document.title = waiting ? `(${waiting}) ${page}` : page;
};
export const tab = {
  page(title: string) {
    page = title;
    show();
  },
  waiting(n: number) {
    waiting = n;
    show();
  },
};

export function untestedNote(chats: LiveChat[]): string {
  const v = [...new Set(chats.filter((c) => c.untested && c.version).map((c) => c.version!))];
  v.sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
  return v.length ? `wellkept isn't tested with Claude Code ${v.join(", ")} yet` : "";
}

/** What to show after `misses` failed refreshes in a row: one keeps the list; more, or when it was the last try, and it may be wrong. */
export const afterMiss = (list: LiveChat[] | null, misses: number, last = false) => (misses < 2 && !last ? list : null);

// Who Windows says a popup comes from.
export type Sender = "wellkept" | "powershell";
