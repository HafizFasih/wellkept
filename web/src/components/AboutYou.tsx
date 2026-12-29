"use client";

import { api, type GlobalFile } from "@/lib/api";
import { DirtyMark, EditButtons, EditorPane, useEditSession } from "./EditSession";
import { LiveBell } from "@/components/LiveBell";
import { HomeTag } from "./HomeTag";
import { Markdown } from "./Markdown";

// What Claude Code knows about the user in every project: each home's global CLAUDE.md.
// On the Memory page it is a short banner; "Read global instructions" opens it as a full page.

function Icon({ d, size = 16 }: { d: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
const Sep = () => <span aria-hidden="true" className="h-3 w-px shrink-0 bg-line-strong" />;

export function GlobalBanner({ globals, aboutYou, onRead, onAboutYou }: { globals: GlobalFile[]; aboutYou: number; onRead: (home: string) => void; onAboutYou: () => void }) {
  const main = globals.find((g) => g.exists) ?? globals[0];
  if (!main) return null;
  return (
    <section
      aria-label="What Claude knows about you"
      className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-line-strong bg-surface p-4 shadow-[0_6px_18px_-10px_rgb(0_0_0/0.25)]"
    >
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-medium">What Claude knows about you in every project</p>
        <ul className="mt-1.5 space-y-1 text-muted">
          {globals.map((g) => (
            <li key={g.home} className="flex flex-wrap items-center gap-2">
              <HomeTag id={g.home} label={g.home_label} />
              {g.exists ? (
                <span>
                  {g.lines} {g.lines === 1 ? "line" : "lines"} of global instructions{g.imports.length ? `, plus ${g.imports.length} imported ${g.imports.length === 1 ? "file" : "files"}` : ""}.
                </span>
              ) : (
                <span>
                  <span className="font-medium text-fg">Nothing.</span> A new project there starts with no idea who you are.
                </span>
              )}
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {aboutYou > 0 && (
          <button onClick={onAboutYou} className="rounded-lg border border-line px-3 py-1.5 text-sm text-muted transition-colors duration-200 hover:border-line-strong hover:text-fg">
            {aboutYou} {aboutYou === 1 ? "note" : "notes"} about you
          </button>
        )}
        <button onClick={() => onRead(main.home)} className="rounded-lg border border-fg bg-fg px-3 py-1.5 text-sm text-bg transition-opacity duration-200 hover:opacity-90">
          Read global instructions
        </button>
      </div>
    </section>
  );
}

// The global CLAUDE.md of one home as a full page, like a note.
// Read mode shows the file as Markdown; Edit turns the page into an editor (EditSession).
export function GlobalPage({ g, others, onBack, onHome, onSaved }: { g: GlobalFile; others: GlobalFile[]; onBack: () => void; onHome: (home: string) => void; onSaved: () => Promise<void> }) {
  const s = useEditSession({
    original: g.text ?? "",
    preview: (text) => api.globalPreview(g.home, text, g.sha),
    onSaved,
    saveTitle: (p) => (p.created ? `Create global instructions on ${g.home_label}?` : "Save global instructions?"),
    saveText: (p) => (
      <p>
        {p.created ? `This creates ${g.file}` : `wellkept backs up ${g.file}, then saves this change`}. Every new chat on {g.home_label} reads it; chats already open keep the old version. You can undo this.
      </p>
    ),
    undoText: (p) =>
      p.removes ? `${g.file} didn't exist before, so it moves to wellkept's trash and ${g.home_label} has no global instructions again.` : `${g.file} goes back to how it was before the save.`,
    savedText: `Saved. New chats on ${g.home_label} use it; the old version is backed up.`,
  });
  const { editing, leave, start: startEdit } = s;

  const secondary = "shrink-0 rounded-lg border border-line px-3.5 py-2 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg";
  const primary = "flex shrink-0 items-center gap-2 rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90";

  return (
    <>
      <header className="sticky top-0 z-30 bar border-b border-line bg-surface">
        <div className="flex min-h-16 items-center gap-4 px-5 py-3">
          <button
            onClick={() => leave(onBack)}
            aria-label="Back"
            title="Back"
            className="grid size-9 shrink-0 place-items-center rounded-lg border border-line text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg"
          >
            <Icon d="M15 18l-6-6 6-6" />
          </button>
          <div className="min-w-0 flex-1">
            <h1 className="truncate font-display text-[17px] font-bold leading-tight tracking-[-0.01em]">
              {editing ? (g.exists ? "Editing global instructions" : "New global instructions") : "Global instructions"}
            </h1>
            <p className="mt-1 flex min-w-0 items-center gap-2.5 text-[12.5px] text-muted">
              <span className="shrink-0 whitespace-nowrap">
                <HomeTag id={g.home} label={g.home_label} />
              </span>
              <span className="truncate font-mono">{g.file}</span>
              {editing ? (
                <>
                  <Sep />
                  <DirtyMark s={s} />
                </>
              ) : (
                <>
                  {g.exists && (
                    <>
                      <Sep />
                      <span className="shrink-0 tabular-nums">{g.lines} {g.lines === 1 ? "line" : "lines"}</span>
                    </>
                  )}
                  <Sep />
                  <span className="min-w-0 truncate">Loads in every project on {g.home_label}</span>
                </>
              )}
            </p>
          </div>
          {editing ? (
            <EditButtons s={s} />
          ) : (
            <>
              {others.map((o) => (
                <button key={o.home} onClick={() => onHome(o.home)} className={secondary}>
                  See {o.home_label}
                </button>
              ))}
              <button onClick={startEdit} className={primary}>
                <Icon d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" size={15} />
                {g.exists ? "Edit" : "Write them"}
              </button>
            </>
          )}
          <LiveBell />
        </div>
      </header>

      {editing ? (
        <EditorPane s={s} label={`Global instructions on ${g.home_label}`} hint={`Markdown. Tab indents, Ctrl+S saves. Claude Code reads this at the start of every new chat on ${g.home_label}.`} />
      ) : (
      <main className="fade-in mx-auto max-w-3xl px-6 pb-24 pt-10">
        {g.exists ? (
          <>
            <article className="text-[15px] leading-relaxed">
              {g.shown?.trim() ? <Markdown text={g.shown} /> : <p className="text-muted">The file is empty.</p>}
            </article>
            {g.imports.length > 0 && (
              <section aria-label="Imported files" className="mt-12">
                <h2 className="mb-2 text-sm font-medium text-muted">Imported with @, so these load everywhere too</h2>
                <div className="space-y-3">
                  {g.imports.map((i) => (
                    <div key={i.ref} className="overflow-hidden rounded-xl border border-line bg-surface">
                      <p className="flex items-center gap-2 border-b border-line px-4 py-2.5 font-mono text-xs text-muted">
                        @{i.ref}
                        {!i.found ? (
                          <span className="ml-auto font-sans text-bad">file missing, so nothing loads</span>
                        ) : (
                          i.text === null && <span className="ml-auto font-sans">loads too; not shown here</span>
                        )}
                      </p>
                      {i.text && (
                        <div className="px-4 py-3 text-sm">
                          <Markdown text={i.text} />
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            )}
          </>
        ) : (
          <div className="rounded-xl border border-line bg-surface p-8">
            <p className="font-medium">Nothing.</p>
            <p className="mt-1 text-muted">
              A new project on {g.home_label} starts with no idea who you are. Claude Code loads {g.file} in every project there, and this home has none.
            </p>
            <button onClick={startEdit} className={`${primary} mt-5`}>
              <Icon d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" size={15} />
              Write them
            </button>
          </div>
        )}
      </main>
      )}

      {s.ui}
    </>
  );
}
