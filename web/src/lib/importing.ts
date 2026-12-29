// The claude.ai export, in words, and which of the picked files may be opened.
import type { Imported } from "./api";

export const MANIFEST = "Download each link from the manifest in your browser, then pick the zips here.";

// Same rule as the server's (features/claude_ai.py). Only names are looked at here: the export also holds your
// logins and payments (light_metadata), and those bytes never leave the file.
const NAME = /^conversations(?:[-_]\d+)?(?: ?\(\d+\))?\.zip$/i;

export function pick<T extends { name: string }>(files: T[]): { take: T[]; left: string[]; note: string | null } {
  const take = files.filter((f) => NAME.test(f.name));
  const left = files.filter((f) => !NAME.test(f.name)).map((f) => f.name);
  const manifest = left.some((n) => n.toLowerCase() === "manifest.json");
  const note = take.length || !files.length ? null : manifest ? `This is only the export's list of links. ${MANIFEST}` : "None of these is a conversations zip. Pick the ones named conversations-….zip.";
  return { take, left, note };
}

const chats = (n: number) => `${n.toLocaleString("en")} ${n === 1 ? "chat" : "chats"}`;

export function importedLine(all: Imported[]): string {
  const sum = (k: keyof Imported) => all.reduce((n, r) => n + r[k], 0);
  const parts = [sum("new") && `${chats(sum("new"))} imported`, sum("updated") && `${chats(sum("updated"))} updated`].filter(Boolean);
  const more = [sum("same") && `${chats(sum("same"))} ${sum("same") === 1 ? "was" : "were"} here already`, sum("empty") && `${sum("empty")} had no messages`, sum("deleted") && `${chats(sum("deleted"))} you deleted ${sum("deleted") === 1 ? "stays" : "stay"} in the trash`].filter(Boolean);
  return `${parts.length ? parts.join(", ") : "Nothing new"}.${more.length ? ` ${more.join(", ")}.` : ""}`;
}
