// What the dialog in front of every write shows and how Tab moves in it (tests/diff.test.mts).

/** A line that isn't from the file: dots for a jump in it, or a sentence of ours ("@@ words @@"). null: a line of the file. */
export function gapText(line: string): string | null {
  if (!line.startsWith("@@")) return null;
  return /^@@ -\d/.test(line) ? "…" : line.replace(/^@@\s*|\s*@@$/g, "");
}

/** Tab in a dialog with n things to reach, the focus on number `at` (-1: elsewhere). null: the browser may do it; -1: stay. */
export function nextStop(n: number, at: number, back: boolean): number | null {
  if (!n) return -1;
  if (at < 0 || at === (back ? 0 : n - 1)) return back ? n - 1 : 0;
  return null;
}
