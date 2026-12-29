"use client";

import { useState } from "react";
import type { MovedPreview, MovedProject, MovedUndoPreview, NotesCopyPreview } from "@/lib/api";
import { copyNotesWords, movedLine, reconnectWords, undoMoved, what } from "@/lib/moved";
import { Diff } from "@/components/ChangeDialog";
import { HomeTag } from "@/components/HomeTag";
import { tilde } from "@/components/NoteView";
import { Flags } from "@/components/SyncCopy";
import { place } from "@/lib/sync";

// One quiet line on the Memory page that opens the list. One project at a time, each with its own confirm.
export function MovedProjects({ list, onReconnect, onCopy }: { list: MovedProject[]; onReconnect: (id: string) => void; onCopy: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  if (!list.length) return null;
  return (
    <section aria-label="Moved projects" className="mt-8 text-sm">
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span>
          <span aria-hidden className="mr-2 font-bold text-warn">!</span>
          {movedLine(list)}
        </span>
        <button onClick={() => setOpen(!open)} aria-expanded={open} className="text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">
          {open ? "Hide" : "Show"}
        </button>
      </p>
      {open && (
        <ul className="fade-in mt-3 overflow-hidden rounded-xl border border-line bg-surface">
          {list.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line px-4 py-3 first:border-t-0">
              <span className="flex items-center gap-1">
                <HomeTag id={m.home} label={place(m.home)} />
                {m.to && (
                  <>
                    <span aria-label="to" className="text-muted">→</span>
                    <HomeTag id={m.to} label={place(m.to)} />
                  </>
                )}
              </span>
              <span className="min-w-0 flex-1 basis-56">
                <span className="font-medium">{m.new.split(/[\\/]/).filter(Boolean).at(-1)}</span>
                <span className="ml-2 text-muted">{what(m.notes, m.chats) || "1 setting"}</span>
                <span className="mt-0.5 block break-words text-xs text-muted">
                  {tilde(m.old)} → {tilde(m.new)}
                </span>
              </span>
              <button onClick={() => (m.to ? onCopy : onReconnect)(m.id)} aria-label={m.to ? `Copy the notes to ${m.new}` : `Reconnect ${m.new}`} className="rounded-lg border border-line px-3 py-1.5 hover:bg-hover">
                {m.to ? "Copy notes" : "Reconnect"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function FromTo({ from, to }: { from: string; to: string }) {
  return (
    <p className="break-words font-mono text-[13px]">
      {tilde(from)}
      <br />→ {tilde(to)}
    </p>
  );
}

export function ReconnectWords({ p }: { p: MovedPreview }) {
  const renamed = p.notes.filter((n) => n.as !== n.file);
  return (
    <div className="space-y-2">
      <FromTo from={p.old} to={p.new} />
      <p>{reconnectWords(p)}</p>
      {renamed.length > 0 && (
        <ul className="font-mono text-[13px]">
          {renamed.map((n) => (
            <li key={n.file} className="break-all">
              {n.file}
              <span className="font-sans text-muted">{n.as ? `, saved as ${n.as} because that name is taken` : ", the new place has this exact note already"}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CopyNotesWords({ p }: { p: NotesCopyPreview }) {
  return (
    <div className="space-y-2">
      <FromTo from={p.old} to={p.new} />
      <p>{copyNotesWords({ ...p, from: place(p.home) })}</p>
      {p.renamed.map((n) => (
        <p key={n.file} className="break-all font-mono text-[13px]">
          {n.file}
          <span className="font-sans text-muted">, saved as {n.as} because that name is taken</span>
        </p>
      ))}
      {p.left_out.length > 0 && (
        <p>
          Not copied, because the name says {p.left_out.length === 1 ? "it" : "they"} can hold keys: <span className="break-all font-mono text-[13px]">{p.left_out.join(", ")}</span>
        </p>
      )}
      {p.bad_names.length > 0 && (
        <p>
          Not copied, because Windows can&apos;t have {p.bad_names.length === 1 ? "a file with this name" : "files with these names"}: <span className="break-all font-mono text-[13px]">{p.bad_names.join(", ")}</span>
        </p>
      )}
      <Flags notes={p.notes} />
    </div>
  );
}

// Under the diff of MEMORY.md: the setting, and what only you can do.
export function ReconnectMore({ p }: { p: MovedPreview }) {
  return (
    <div className="mt-4 space-y-3 text-sm">
      <Diff lines={p.settings} title="settings.local.json" where="only on this computer" />
      <div>
        <p className="font-medium">After this</p>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-muted">
          {p.steps.map((s) => (
            <li key={s} className="break-words">{s}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function UndoMovedWords({ p }: { p: MovedUndoPreview }) {
  return (
    <div className="space-y-2">
      <FromTo from={p.new} to={p.old} />
      <p>{undoMoved(p)}</p>
    </div>
  );
}
