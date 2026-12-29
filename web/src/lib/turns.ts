// Level 2 of the chat tree: the steps of one turn as short lines. Plain functions so `npm test` runs them.
import type { ChatMessage } from "./api";

const KEYS = ["description", "command", "file_path", "pattern", "url", "query", "prompt", "path", "skill", "subject"];
const MAX = 120;

const clip = (s: string) => {
  const line = s.split("\n")[0].trim();
  return line.length > MAX ? line.slice(0, MAX - 1) + "…" : line;
};

// "Bash {...json input...}" (the index's form of a tool call) → its name and what it was for.
export function toolSummary(text: string): { name: string; what: string } {
  const sp = text.indexOf(" ");
  const name = sp < 0 ? text : text.slice(0, sp);
  const rest = sp < 0 ? "" : text.slice(sp + 1);
  try {
    const input = JSON.parse(rest.replace(/\n/g, "\\n").replace(/\t/g, "\\t")); // stored with real line breaks, so search finds each word
    if (input && typeof input === "object") {
      for (const k of KEYS) if (typeof input[k] === "string" && input[k].trim()) return { name, what: clip(input[k]) };
      const first = Object.values(input).find((v) => typeof v === "string" && v.trim());
      return { name, what: typeof first === "string" ? clip(first) : "" };
    }
  } catch {
    // Cut by the index: look for a known key by hand.
    for (const k of KEYS) {
      const m = rest.match(new RegExp(`"${k}":\\s*"((?:[^"\\\\]|\\\\.)*)`));
      if (m) {
        let v = m[1];
        try {
          v = JSON.parse(`"${v.replace(/\\$/, "")}"`);
        } catch {
          /* keep the escaped text */
        }
        return { name, what: clip(v) };
      }
    }
  }
  return { name, what: "" };
}

export type StepLine = {
  kind: "note" | "tool" | "output";
  name: string; // tool name, or "Claude"
  title: string; // one line
  items: ChatMessage[]; // what opening the line shows: the note, or the call and its output
};

// Claude's notes stay single lines; each tool call is paired with the next output not yet
// paired (calls made together get their outputs back in the same order).
export function stepLines(steps: ChatMessage[]): StepLine[] {
  const lines: StepLine[] = [];
  const open: StepLine[] = [];
  for (const s of steps) {
    if (s.kind === "tool" && s.role === "assistant") {
      const { name, what } = toolSummary(s.text);
      const line: StepLine = { kind: "tool", name, title: what, items: [s] };
      lines.push(line);
      open.push(line);
    } else if (s.kind === "tool") {
      const call = open.shift();
      if (call) call.items.push(s);
      else lines.push({ kind: "output", name: "Tool output", title: clip(s.text), items: [s] });
    } else {
      lines.push({ kind: "note", name: s.role === "assistant" ? "Claude" : "You", title: clip(s.text), items: [s] });
    }
  }
  return lines;
}

// The chat page shows a fixed window of PAGE turns. Where a window starts so that `turn` is in it
// with `lead` turns above (paging passes the new start with lead 0); always full, never past an end.
export const PAGE = 18;
export function windowStart(turn: number, total: number, lead = 2): number {
  return Math.max(0, Math.min(turn - lead, total - PAGE));
}

// The fork list pages like the chat page. Its items are turns with "compaction" dividers between
// them; a divider belongs to the page of the turn right after it.
type Item = { kind: string };
export const turnCount = (items: Item[]) => items.filter((i) => i.kind !== "compaction").length;
export function pageItems<T extends Item>(items: T[], start: number, size = PAGE): T[] {
  const out: T[] = [];
  let seen = 0; // turns passed so far
  let held: T[] = []; // dividers waiting for their turn
  for (const i of items) {
    if (i.kind === "compaction") {
      held.push(i);
      continue;
    }
    if (seen >= start && seen < start + size) out.push(...held, i);
    held = [];
    seen++;
  }
  return out;
}
