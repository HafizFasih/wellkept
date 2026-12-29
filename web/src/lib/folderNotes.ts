// The notes of one memory folder, for its page in the Inventory (tests/folder-notes.test.mts).
import type { Item, Memory, Note } from "./api";

/** The same folder has another id on the Memory page: the side and the path tell it. */
export function notesOf(mem: Pick<Memory, "folders" | "notes">, item: Pick<Item, "home" | "source">): Note[] {
  const folder = mem.folders.find((f) => f.home === item.home && f.source === item.source);
  return mem.notes.filter((n) => n.folder === folder?.id).sort((a, b) => a.name.localeCompare(b.name));
}

export const openAtFirst = (notes: Note[]): string[] => (notes.length === 1 ? [notes[0].id] : []);

/** The note a [[link]] names, if it is in this list. */
export const linkTo = (note: Note, target: string, list: Note[]): string | null => {
  const id = note.links.find((l) => l.target === target)?.note;
  return id && list.some((n) => n.id === id) ? id : null;
};
