// Where a project's notes are kept, in words (keep them in the repo).

type Place = {
  known_project: boolean;
  in_git: boolean;
  source: string;
  moved: { missing: boolean; left: number; uncommitted: number | null; in_repo: string | null; undo: string | null } | null;
};
type Undo = { joined: boolean; exact: boolean; added?: number; changed?: number; gone?: string[]; in_git?: boolean };

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

export function placeOf(f: Place, notes: number): { text: string; action: "move" | "undo" | null } {
  const n = count(notes, "note");
  const m = f.moved;
  if (!m) return { text: `${n} · only on this computer`, action: f.known_project && f.in_git && notes > 0 ? "move" : null };
  const action = m.undo ? "undo" : null;
  if (m.missing) return { text: `${n} · the folder isn't there`, action };
  if (!m.in_repo) return { text: `${n} · in ${f.source}, because of a setting`, action };
  const git = m.uncommitted === null ? "" : m.uncommitted ? ` · ${count(m.uncommitted, "file")} not committed yet` : " · committed";
  return { text: `${n} · in the repo${git}`, action };
}

export const exactChanges = (files: number, forGit: boolean) => `Exact changes (${count(files, "file")}, 1 setting${forGit ? ", 1 line for git" : ""})`;

export function undoWords(p: Undo): string {
  if (p.joined) return "These notes go back to the old folder, where Claude doesn't look now.";
  const since = [p.added && `${p.added} new`, p.changed && `${p.changed} changed`].filter(Boolean).join(", ");
  const how = p.exact ? ", exactly as they were," : ` as they are now${since ? ` (${since})` : ""},`;
  const gone = p.gone?.length ? ` Deleted since the move, so not coming back: ${p.gone.join(", ")}.` : "";
  const git = p.in_git ? " Git will show the notes as deleted from the repo; wellkept doesn't commit that." : "";
  return `The notes go back to Claude Code's own folder${how} and the setting is removed.${gone}${git}`;
}
