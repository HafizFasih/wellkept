// Kept page results: the server shows a page's last result at once and refreshes it behind.
// Pure helpers, tested in tests/kept.test.mts; the hook is in useKept.ts.

export type ReadInfo = { age: number; refreshing: boolean; failed: boolean };
export type KeptPage = "inventory" | "guards" | "memory" | "retention" | "sync";
export type Reading = { far: string | null; first: Record<KeptPage, boolean> };
/** A WSL distro whose files can't be read now. `at`: when the data shown was read (seconds), null: there is none. */
export type StoppedDistro = { name: string; at: number | null; sure: boolean };
type Result = { generated_at: number; read: ReadInfo };

export function updated(s: number): string {
  if (s < 5) return "just now";
  if (s < 60) return `${Math.floor(s)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}

/** "Ubuntu is stopped · showing data from 13:23". wellkept never starts it just to look. */
export function stoppedNote(list: StoppedDistro[] | undefined, now: number): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return (list ?? [])
    .map(({ name, at, sure }) => {
      const what = sure ? `${name} is stopped` : `Can't tell if ${name} is running`;
      if (at === null) return `${what} · its files aren't shown`;
      const d = new Date(at * 1000);
      const day = d.toDateString() === new Date(now).toDateString() ? "" : `${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })}, `;
      return `${what} · showing data from ${day}${two(d.getHours())}:${two(d.getMinutes())}`;
    })
    .join(". ");
}

/** Under the grey placeholders, while a page has nothing to show yet. */
export function waitingFor(r: Reading | null, page: KeptPage): string {
  if (!r) return "";
  if (!r.first[page]) return "Reading your files again after a change…";
  return `Reading your ${r.far ? `${r.far} ` : ""}files for the first time…`;
}

/** Held while a text is being edited or a dialog is open: a background refresh must not change the page then. */
const holds = new Set<symbol>();
const waiters = new Set<() => void>();
export const hold = {
  start() {
    const me = Symbol();
    holds.add(me);
    return () => {
      if (!holds.delete(me) || holds.size) return;
      const told = [...waiters];
      waiters.clear();
      told.forEach((f) => f());
    };
  },
  /** Calls `f` once, when nothing holds any more. Returns a stop function. */
  released(f: () => void) {
    waiters.add(f);
    return () => void waiters.delete(f);
  },
  on: () => holds.size > 0,
};

/** What to do with a result that came in from the background. */
export function landed(shown: Result | null, got: Result, held: boolean): "show" | "same" | "later" {
  if (!shown) return "show";
  if (shown.generated_at === got.generated_at) return "same";
  return held ? "later" : "show";
}

/** When to ask the server again: in N ms, once the hold is let go, or not at all (null).
    `later`: a newer result is already waiting for that, so asking before it would be for nothing. */
export function nextLook(u: { again: boolean; later: boolean } | null, asleep: boolean, held: boolean): number | "release" | null {
  if (!u) return null;
  if (u.later) return held ? "release" : 0;
  return u.again ? 700 : asleep ? 30_000 : null;
}
