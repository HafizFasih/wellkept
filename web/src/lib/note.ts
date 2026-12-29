// "Save as note" on the chat page. No imports, so the tests run without a build.

export const MAX_LINE = 300; // letters; the server refuses more (MAX_LINE in note_save.py)

/** What you selected: a short piece is the decision itself, a longer one its details. */
export function fromSelection(selected: string): { line: string; text: string } {
  const text = selected.trim();
  return text.length <= 160 && !text.includes("\n") ? { line: text, text: "" } : { line: "", text };
}

/** Where the button goes: under the end of the selection, but always inside the part of the text you can see. */
export function placeTip(
  end: { right: number; bottom: number },
  box: { left: number; right: number; top: number; bottom: number },
  size: { w: number; h: number },
): { x: number; y: number } | null {
  if (box.bottom - box.top < size.h + 8) return null;
  const between = (n: number, low: number, high: number) => Math.max(low, Math.min(n, high));
  return { x: between(end.right - size.w / 2, box.left, box.right - size.w), y: between(end.bottom + 6, box.top + 4, box.bottom - size.h - 4) };
}
