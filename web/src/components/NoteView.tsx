"use client";

import { useState } from "react";
import { api, Refused, type GlobalPreview, type Memory, type Note } from "@/lib/api";
import { Diff } from "./ChangeDialog";
import { toast } from "./Toast";
import { DirtyMark, EditButtons, EditorPane, useEditSession } from "./EditSession";
import { LiveBell } from "@/components/LiveBell";
import { HomeTag } from "./HomeTag";
import { Markdown } from "./Markdown";

// A memory note as a full page, like a chat: a sticky header (back, name, where it lives, Delete)
// and the body as Markdown at reading width, with the note's links and index status below.

export const tilde = (p: string) => p.replace(/^\/home\/[^/]+/, "~").replace(/^[A-Za-z]:\\Users\\[^\\]+/, "~");

function Icon({ d, size = 16 }: { d: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
const Sep = () => <span aria-hidden="true" className="h-3 w-px shrink-0 bg-line-strong" />;

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-3 border-t border-line px-4 py-2.5 text-sm first:border-t-0">
      <dt className="text-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

const day = (s: string | null | undefined) => (!s ? "" : isNaN(Date.parse(s)) ? s : new Date(s).toLocaleDateString(undefined, { dateStyle: "medium" }));

export function NoteView({ note, mem, onBack, onNote, onDelete, onSaved }: { note: Note; mem: Memory; onBack: () => void; onNote: (id: string) => void; onDelete: (id: string) => void; onSaved: () => Promise<void> }) {
  const folder = mem.folders.find((f) => f.id === note.folder);
  const [alsoCopies, setAlsoCopies] = useState(false);
  const [synced, setSynced] = useState(0);
  const s = useEditSession({
    original: note.text,
    preview: (text) => {
      setAlsoCopies(false); // off by default, every time
      return api.noteEditPreview(note.id, text, note.sha);
    },
    onSaved,
    confirmIdFor: (p) => {
      const n = alsoCopies && p.confirm_all ? (p.copies ?? []).filter((c) => c.diff.length).length : 0;
      setSynced(n);
      return n ? p.confirm_all! : p.confirm_id;
    },
    saveTitle: () => `Save ${note.name}?`,
    diffTitle: note.file,
    diffWhere: `${folder?.project.split(/[\\/]/).filter(Boolean).pop() ?? ""}${folder ? `, ${folder.home_label}` : ""}`,
    saveAfter: (p) => (p.copies?.length ? <Copies p={p} on={alsoCopies} setOn={setAlsoCopies} /> : null),
    saveText: (p) => (
      <>
        <p>wellkept backs up {note.file}, then saves this change. Claude reads the new text the next time it opens this note. You can undo this.</p>

        {p.index_stale && (
          <p className="mt-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2.5 text-sm">
            You changed the description. A new chat doesn&apos;t see it: it sees this note&apos;s line in MEMORY.md, which still has the old summary.
          </p>
        )}
      </>
    ),
    undoText: (p) =>
      p.copies?.length
        ? `${note.file} and its ${p.copies.length === 1 ? "copy go" : `${p.copies.length} copies go`} back to how they were before the save.`
        : `${note.file} goes back to how it was before the save.`,
    savedText: synced ? `Saved ${note.name} and ${synced === 1 ? "its copy" : `its ${synced} copies`}. The old versions are backed up.` : `Saved ${note.name}. The old version is backed up.`,
  });
  const issues = mem.issues.filter((i) => i.note === note.id && i.code !== "same-text" && i.code !== "unwritten-link");
  const same = mem.notes.filter((n) => note.same_text_as.includes(n.id));
  const linkedFrom = mem.notes.filter((n) => n.links.some((l) => l.note === note.id));
  // [[links]] are clickable when the linked note exists.
  const target = (t: string) => note.links.find((l) => l.target === t.trim())?.note ?? null;
  const link = "underline decoration-line-strong underline-offset-4 hover:decoration-fg";

  return (
    <>
      <header className="sticky top-0 z-30 bar border-b border-line bg-surface">
        <div className="flex min-h-16 flex-wrap items-center gap-x-4 gap-y-3 px-5 py-3">
          <button
            onClick={() => s.leave(onBack)}
            aria-label="Back"
            title="Back"
            className="grid size-9 shrink-0 place-items-center rounded-lg border border-line text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg"
          >
            <Icon d="M15 18l-6-6 6-6" />
          </button>
          <div className="min-w-[12rem] flex-1">
            <h1 className="truncate font-display text-[17px] font-bold leading-tight tracking-[-0.01em]" title={note.name}>
              {note.name}
            </h1>
            <p className="mt-1 flex min-w-0 items-center gap-2.5 overflow-hidden text-[12.5px] text-muted">
              <span className="shrink-0 whitespace-nowrap">
                <HomeTag id={note.home} label={folder?.home_label} />
              </span>
              {folder && (
                <span className="min-w-[6rem] truncate font-mono" title={folder.project}>
                  {tilde(folder.project)}
                </span>
              )}
              {note.type && (
                <>
                  <Sep />
                  <span className="shrink-0">{note.type}</span>
                </>
              )}
              <Sep />
              <span className="min-w-0 truncate font-mono" title={note.source}>{note.file}</span>
              {s.editing ? (
                <>
                  <Sep />
                  <DirtyMark s={s} />
                </>
              ) : (
                note.modified && (
                  <>
                    <Sep />
                    <span className="shrink-0">Changed {day(note.modified)}</span>
                  </>
                )
              )}
            </p>
          </div>
          {s.editing ? (
            <EditButtons s={s} />
          ) : (
          <>
          <button
            onClick={s.start}
            className="flex shrink-0 items-center gap-2 rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90"
          >
            <Icon d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" size={15} />
            Edit note
          </button>
          <button
            onClick={() =>
              api.reveal(note.id).then(
                () => toast("Opening the note's folder…", "info"),
                (e) => toast(e instanceof Refused ? e.detail : "Couldn't open the folder."),
              )
            }
            title="Open the folder that holds this note, with the file selected"
            className="flex shrink-0 items-center gap-2 rounded-lg border border-line px-3.5 py-2 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg"
          >
            <Icon d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" size={15} />
            Show in folder
          </button>
          <button
            onClick={() => onDelete(note.id)}
            className="flex shrink-0 items-center gap-2 rounded-lg border border-bad/40 px-3.5 py-2 text-sm text-bad transition-colors duration-150 hover:bg-bad-soft"
          >
            <Icon d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14" size={15} />
            Delete note
          </button>
          </>
          )}
          <LiveBell />
        </div>
      </header>

      {s.ui}
      {/* Keyed by note, so following a link fades the new note in instead of swapping silently. */}
      {s.editing ? (
        <EditorPane s={s} label={`Note ${note.name}`} hint="Markdown. The block at the top (name, description, type) is the note's details. Tab indents, Ctrl+S saves." />
      ) : (

      <main key={note.id} className="fade-in mx-auto max-w-3xl px-6 pb-24 pt-10">
        {/* The note's own one-line summary (its "description"), set apart from the body. */}
        {note.description && (
          <section aria-label="Summary" className="rounded-xl border border-line bg-surface px-5 py-4">
            <h2 className="text-xs font-medium text-muted">Summary</h2>
            <p className="mt-1.5 text-[16px] leading-relaxed">{note.description}</p>
          </section>
        )}

        {issues.length > 0 && (
          <ul className="mt-5 space-y-1.5">
            {issues.map((i) => (
              <li key={i.code} className={`flex gap-2 rounded-lg px-3 py-2 text-sm ${i.level === "error" ? "bg-bad-soft text-bad" : "bg-surface text-fg"}`}>
                <span aria-hidden className={`font-bold ${i.level === "warn" ? "text-warn" : ""}`}>{i.level === "info" ? "i" : "!"}</span>
                {i.text}
              </li>
            ))}
          </ul>
        )}

        <article className="mt-8 text-[15px] leading-relaxed">
          <Markdown text={note.body} noteExists={(t) => !!target(t)} onNote={(t) => target(t) && onNote(target(t)!)} />
        </article>

        <section aria-label="About this note" className="mt-12">
          <h2 className="mb-2 text-sm font-medium text-muted">About this note</h2>
          <dl className="overflow-hidden rounded-xl border border-line bg-surface">
            <Row label="In MEMORY.md">{note.in_index ? "Yes, Claude Code sees it" : "No, so Claude Code won't find it"}</Row>
            {linkedFrom.length > 0 && (
              <Row label="Linked from">
                {linkedFrom.map((n) => (
                  <button key={n.id} onClick={() => onNote(n.id)} className={`mr-3 ${link}`}>
                    {n.name}
                  </button>
                ))}
              </Row>
            )}
            {same.length > 0 && (
              <Row label="Exact copies">
                {/* Same body text (spacing ignored) anywhere: every project, both homes. */}
                <p className="text-muted">
                  {same.length + 1} in all: this note and {same.length === 1 ? "1 other" : `${same.length} others`}
                </p>
                <ul className="mt-1.5 space-y-1">
                  {same.map((n) => {
                    const f = mem.folders.find((x) => x.id === n.folder);
                    return (
                      <li key={n.id} className="flex items-center gap-2">
                        {n.home !== note.home && <HomeTag id={n.home} label={f?.home_label} />}
                        <button onClick={() => onNote(n.id)} className={`text-left ${link}`}>
                          {f?.project.split(/[\\/]/).filter(Boolean).pop()} <span className="text-muted">as {n.name}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </Row>
            )}
            <Row label="File">
              <span className="break-all font-mono text-[13px]">{note.source}</span>
            </Row>
          </dl>
          <p className="mt-3 text-sm text-muted">Delete moves the note to wellkept&apos;s trash and removes its MEMORY.md line. You can undo it.</p>
        </section>
      </main>
      )}
    </>
  );
}

// The note's exact copies in the save dialog. By default they keep the old text; the tick writes
// the new body into each (their own name/description stay), shown file by file.
function Copies({ p, on, setOn }: { p: GlobalPreview; on: boolean; setOn: (v: boolean) => void }) {
  const copies = p.copies ?? [];
  const syncable = copies.filter((c) => c.diff.length);
  const where = (c: (typeof copies)[number]) => `${c.project}${c.home_label ? `, ${c.home_label}` : ""}`;
  const n = (k: number) => (k === 1 ? "1 copy" : `${k} copies`);
  // "shop (WSL), api (WSL) and shop (Windows)"
  const list = (cs: typeof copies) => {
    const xs = cs.map((c) => `${c.project}${c.home_label ? ` (${c.home_label})` : ""}`);
    return xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0];
  };
  return (
    <section aria-label="Copies of this note" className="mt-5 border-t border-line pt-4 text-sm">
      {p.confirm_all ? (
        <label className="flex cursor-pointer items-start gap-3">
          <input type="checkbox" className="mt-1 accent-[var(--accent)]" checked={on} onChange={(e) => setOn(e.target.checked)} />
          <span>
            <span className="font-medium">Also update {n(syncable.length)}</span>
            <span className="mt-0.5 block text-muted">
              Same text in {list(syncable)}. {on ? "Each keeps its own name and description." : "Left unticked, they keep the old text."}
            </span>
          </span>
        </label>
      ) : (
        <p className="text-muted">
          {n(copies.length)} elsewhere, in {list(copies)}, {copies.length === 1 ? "has" : "have"} nothing to update: only the details at the top changed.
        </p>
      )}
      {copies.filter((c) => c.skip).map((c) => (
        <p key={c.id} className="mt-2 text-bad">
          {where(c)} can&apos;t be updated: {c.skip}
        </p>
      ))}
      {on && (
        <div className="mt-3 space-y-3">
          {syncable.map((c) => (
            <Diff key={c.id} lines={c.diff} title={c.file ?? c.name} where={where(c)} />
          ))}
        </div>
      )}
    </section>
  );
}
