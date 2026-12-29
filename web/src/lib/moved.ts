// Projects whose folder was moved, in words.

type Row = { old: string; new: string; chats: number; notes: number };

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

export const what = (notes: number, chats: number) => [notes && count(notes, "note"), chats && count(chats, "chat")].filter(Boolean).join(", ");

// One project can fit two folders; it is still one project, with its notes counted once.
export function movedLine(rows: Row[]): string {
  const once = [...new Map(rows.map((r) => [r.old, r])).values()];
  const sum = (k: "notes" | "chats") => once.reduce((n, r) => n + r[k], 0);
  const lost = what(sum("notes"), sum("chats"));
  const many = once.length > 1;
  return `${count(once.length, "project")} ${many ? "look" : "looks"} moved. ${lost ? `Claude no longer finds ${many ? "their" : "its"} ${lost.replace(", ", " and ")}.` : `A setting still names ${many ? "their old folders" : "its old folder"}.`}`;
}

export function reconnectWords(p: { notes: { as: string | null }[]; chats: number; joined: boolean; settings: string[] }): string {
  const lost = what(p.notes.length, p.chats).replace(", ", " and ");
  const first = lost ? `Claude finds ${lost} in the new place again. ${p.joined ? "The new place has notes already, so both sets are joined. " : ""}` : "";
  return `${first}${p.settings.length ? "The setting that names the old folder is put right. " : ""}Your project's own files aren't touched. You can undo this.`;
}

// Copied to the other side; `files` holds MEMORY.md too.
export function copyNotesWords(p: { files: { name: string }[]; joined: boolean; from: string }): string {
  const n = p.files.filter((f) => f.name !== "MEMORY.md").length;
  const first = n ? `${count(n, "new note")}, and ${n === 1 ? "its line" : "their lines"} in MEMORY.md.` : "Only MEMORY.md changes: the new place has these notes already.";
  return `${first}${p.joined ? " The notes that are there stay as they are." : ""} The originals on ${p.from} stay. You can undo this.`;
}

export function undoMoved(p: { exact: boolean; notes: number; chats: number; added: number; changed: number }): string {
  const lost = what(p.notes, p.chats).replace(", ", " and ");
  const since = [p.added && `${p.added} new`, p.changed && `${p.changed} changed`].filter(Boolean).join(", ");
  return `${lost || "The setting"} ${p.notes + p.chats === 1 || !lost ? "goes" : "go"} back to the old place${p.exact ? ", exactly as before" : since ? `, notes as they are now (${since})` : ""}. Claude won't find ${lost ? "them" : "it"} in the new folder then. Chats started since stay where they are.`;
}
