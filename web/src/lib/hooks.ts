// What hooks did and how long they take: pure helpers, tested in tests/hooks.test.mts.
import type { Item } from "./api";
import { notActive } from "./describe.ts";

export type Block = { home: string; script: string | null; n: number; last: string; session: string; all: { at: string; session: string; title: string }[] }; // script: the guard of ours; null: another hook
export type Speed = {
  ms: number | null; // the middle of the recorded runs
  runs: number;
  min: number | null;
  max: number | null;
  timeouts: number;
  slow: string | null; // a badge: it hit its limit, or usually takes half a second or more
  shared: boolean; // two plugins name their hook the same way
  every_run: boolean; // a Stop hook: Claude Code times it each time
  program: string | null; // what starts it, when nothing is recorded
  start_ms: number | null; // that program alone
};
export type HookLog = { running: boolean; blocks: Block[]; speeds: Record<string, Speed> };
type Guard = { home: string; script: string };

export const ONLY_WHEN = "Claude Code saves a time only when a hook prints something, fails or hits its time limit"; // measured

export const COUNTED = "Counted in the chats that are still on this computer.";

const times = (n: number) => (n === 1 ? "once" : `${n} times`);
export const commands = (n: number) => `${n} command${n === 1 ? "" : "s"}`;

export const stopped = (blocks: Block[], g: Guard) => blocks.find((b) => b.home === g.home && b.script === g.script);

/** By the chat's own id: wellkept's number for it changes when the chat is read again. */
export const chatLink = (b: { home: string; session: string }) => `/chat/?${new URLSearchParams({ home: b.home, session: b.session })}`;

/** For the table: how many, and the newest. */
export function stoppedShort(b: Block | undefined, now = new Date()): string {
  if (!b) return "Nothing yet";
  const at = new Date(b.last);
  return `${b.n}, last ${at.toDateString() === now.toDateString() ? "today" : at.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

export function stopTime(at: string, now = new Date()): string {
  const d = new Date(at);
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }) });
}

/** Everything that isn't on a guard's own row. */
export function otherLine(blocks: Block[], guards: Guard[]): string {
  const sum = (list: Block[]) => list.reduce((n, b) => n + b.n, 0);
  const others = sum(blocks.filter((b) => !b.script));
  const gone = sum(blocks.filter((b) => b.script && !guards.some((g) => g.home === b.home && g.script === b.script)));
  return [
    others && `Hooks that aren't guards stopped Claude ${times(others)}. Claude Code doesn't always record which one.`,
    gone && `Guards that are gone stopped ${commands(gone)}.`,
  ].filter(Boolean).join(" ");
}

export const speedLine = (s: Speed): string => (s.ms === null ? "Not timed" : `${s.ms} ms`);

/** Always shown with a speed: recorded runs aren't the usual ones, except for Stop hooks. */
export function speedWhy(s: Speed): string {
  if (s.shared) return "Another plugin has a hook with the same command, so wellkept can't tell whose times are whose.";
  if (s.ms === null) return s.every_run ? "No chat has run it yet." : `${ONLY_WHEN}. No chat has a time for this one.`;
  const from = s.runs === 1 ? "One run." : `The middle of ${s.runs} runs (${s.min} to ${s.max} ms).`;
  const late = s.timeouts ? ` ${s.runs === 1 ? "It" : `${s.timeouts} of them`} hit the time limit.` : "";
  return `${from}${late} ${s.every_run ? "Claude Code times every run of a Stop hook." : `${ONLY_WHEN}, so normal runs may be faster.`}`;
}

export const programLine = (s: Speed): string => (s.program && s.start_ms !== null ? `Starting ${s.program} alone takes about ${s.start_ms} ms here, before the hook does anything.` : "");

/** The items, a slow hook with its badge: recorded times come from the chats, a moment later than the rest. */
export const withSlow = (items: Item[], speeds: HookLog["speeds"] | undefined): Item[] =>
  items.map((i) => {
    const slow = i.kind === "hook" && !notActive(i) && speeds?.[i.id]?.slow;
    return slow ? { ...i, badges: [...i.badges, { level: "warn" as const, text: slow }] } : i;
  });
