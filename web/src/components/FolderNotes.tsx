"use client";

import { useEffect, useState } from "react";
import { TextSkeleton } from "@/components/Skeleton";
import { api, type Item } from "@/lib/api";
import { NOTE_TYPE } from "@/lib/describe";
import { linkTo, notesOf, openAtFirst } from "@/lib/folderNotes";
import { useKept } from "@/lib/useKept";
import { Markdown } from "./Markdown";

// A memory folder's notes on its Inventory page: one row each, opened in place to read. Changing one
// stays on its own page (Memory), where MEMORY.md is changed with it.
export function FolderNotes({ item }: { item: Item }) {
  const { data, error, load } = useKept("memory", api.memory);
  const [chosen, setOpen] = useState<string[] | null>(null);
  useEffect(() => void load(), [load]);
  const notes = data ? notesOf(data, item) : null;
  if (notes && !notes.length) return null;
  const open = chosen ?? openAtFirst(notes ?? []);
  const show = (id: string) => {
    setOpen(open.includes(id) ? open : [...open, id]);
    requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView({ block: "center" }));
  };
  return (
    <section className="mt-8">
      <h2 className="mb-2 text-sm font-medium text-muted">
        Notes {notes && <span className="ml-1 font-mono text-xs font-normal tabular-nums">{notes.length}</span>}
      </h2>
      {!notes ? (
        <div className="rounded-xl border border-line bg-surface px-6 py-5">
          {error ? <p className="text-sm text-muted">The notes can&apos;t be shown now. Read again to refresh.</p> : <TextSkeleton lines={4} />}
        </div>
      ) : (
        <ul className="overflow-hidden rounded-xl border border-line bg-surface text-sm [&>li:first-child]:border-t-0">
          {notes.map((n) => {
            const on = open.includes(n.id);
            return (
              <li key={n.id} id={n.id} className="border-t border-line">
                <button
                  onClick={() => setOpen(on ? open.filter((x) => x !== n.id) : [...open, n.id])}
                  aria-expanded={on}
                  className="flex w-full items-baseline gap-3 px-4 py-3 text-left transition-colors duration-150 hover:bg-hover/60 focus-visible:bg-hover/60"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block break-words font-medium">{n.name}</span>
                    {n.description && <span className={`mt-0.5 block text-muted ${on ? "" : "truncate"}`}>{n.description}</span>}
                  </span>
                  {n.type && <span className="shrink-0 text-xs text-muted">{NOTE_TYPE[n.type] ?? n.type}</span>}
                  <svg width={14} height={14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 self-center text-muted transition-transform duration-150 ${on ? "rotate-90" : ""}`}>
                    <path d="M9 6l6 6-6 6" />
                  </svg>
                </button>
                {on && (
                  <div className="fade-in px-4 pb-3.5 pt-1">
                    <div tabIndex={0} role="region" aria-label={`Text of ${n.name}`} className="max-h-[32rem] overflow-auto rounded-lg border border-line bg-bg/50 px-5 py-4">
                      {n.body.trim() ? (
                        <Markdown text={n.body} noteExists={(t) => !!linkTo(n, t, notes)} onNote={(t) => show(linkTo(n, t, notes)!)} />
                      ) : (
                        <p className="text-muted">The note has no text beyond its header.</p>
                      )}
                    </div>
                    <a href={`/memory/?note=${encodeURIComponent(n.id)}`} className="mt-2.5 inline-block text-muted underline decoration-line-strong underline-offset-4 hover:text-fg hover:decoration-fg">
                      Edit or delete →
                    </a>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
