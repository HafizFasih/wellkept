"use client";

import { useEffect, useState } from "react";
import { api, Refused, type GlobalPreview } from "@/lib/api";
import { hold } from "@/lib/kept";
import { ChangeDialog } from "./ChangeDialog";
import { Markdown } from "./Markdown";
import { TextEditor } from "./TextEditor";
import { toast } from "./Toast";

// Editing one file (a home's global CLAUDE.md or a memory note), shared by both pages:
// draft + "unsaved changes" guard, Save -> diff dialog -> write (backup first) -> Undo bar.
// Nothing is written until the dialog's button; the server refuses if the file changed meanwhile.

export const asOpened = (t: string | null) => (t ?? "").replace(/\r\n/g, "\n").replace(/^\ufeff/, "");

type Pending = { kind: "save" | "undo"; p: GlobalPreview };

type Options = {
  original: string; // the file's text as loaded
  preview: (text: string) => Promise<GlobalPreview>;
  onSaved: () => Promise<void>;
  saveTitle: (p: GlobalPreview) => string;
  saveText: (p: GlobalPreview) => React.ReactNode; // what will happen, in words
  undoText: (p: GlobalPreview) => string;
  savedText: string;
  diffTitle?: string;
  diffWhere?: string;
  saveAfter?: (p: GlobalPreview) => React.ReactNode; // under the diff in the save dialog
  confirmIdFor?: (p: GlobalPreview) => string; // which preview id the dialog's button applies
};

const ticks = (p?: GlobalPreview) => (p?.warnings ?? []).map((text, i) => ({ code: `w${i}`, text }));

export function useEditSession(o: Options) {
  const [draft, setDraft] = useState<string | null>(null); // null = reading
  const [tab, setTab] = useState<"write" | "preview">("write");
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [undoId, setUndoId] = useState<string | null>(null);
  const editing = draft !== null;
  const dirty = editing && draft !== asOpened(o.original);

  useEffect(() => (editing ? hold.start() : undefined), [editing]); // a background refresh waits

  // Leaving the page (close, reload, typed URL) with unsaved text asks first.
  useEffect(() => {
    if (!dirty) return;
    const stop = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", stop);
    return () => removeEventListener("beforeunload", stop);
  }, [dirty]);

  const leave = (go: () => void) => {
    if (!dirty || confirm("Leave without saving? Your changes will be lost.")) go();
  };
  const start = () => {
    setUndoId(null);
    setTab("write");
    setDraft(asOpened(o.original));
  };
  const cancel = () => leave(() => setDraft(null));

  const askSave = async () => {
    if (draft === null || busy) return;
    if (!dirty) return toast("Nothing changed yet.", "info");
    setDialogError(null);
    try {
      setPending({ kind: "save", p: await o.preview(draft) });
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the save.");
    }
  };
  const askUndo = async () => {
    if (!undoId) return;
    setDialogError(null);
    try {
      setPending({ kind: "undo", p: await api.globalUndoPreview(undoId) });
    } catch (e) {
      setUndoId(null);
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the undo.");
    }
  };
  const confirmChange = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      if (pending.kind === "save") {
        const r = await api.globalApply(o.confirmIdFor ? o.confirmIdFor(pending.p) : pending.p.confirm_id);
        setDraft(null);
        setUndoId(r.undo_id);
      } else {
        await api.globalUndoApply(pending.p.confirm_id);
        setUndoId(null);
        toast("Undone. Everything is back as it was before the save.", "info");
      }
      setPending(null);
      await o.onSaved();
    } catch (e) {
      setDialogError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Reload the page to see the file as it is now; details are in ~/.wellkept/log.txt.");
      if (!(e instanceof Refused)) await o.onSaved();
    } finally {
      setBusy(false);
    }
  };

  const ui = (
    <>
      {undoId && (
        <div role="status" className="fade-in fixed bottom-5 left-1/2 z-[55] flex -translate-x-1/2 items-center gap-3 rounded-xl bg-fg px-4 py-3 text-sm text-bg shadow-lg">
          <span>{o.savedText}</span>
          <button onClick={askUndo} className="font-medium underline underline-offset-4">
            Undo
          </button>
          <button onClick={() => setUndoId(null)} aria-label="Dismiss" className="opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}
      <ChangeDialog
        open={!!pending}
        title={!pending ? "" : pending.kind === "undo" ? "Undo the save?" : o.saveTitle(pending.p)}
        diff={pending?.p.diff ?? []}
        diffTitle={o.diffTitle}
        diffWhere={o.diffWhere}
        warnings={pending?.kind === "save" ? ticks(pending.p) : []}
        confirmLabel={pending?.kind === "undo" ? (pending.p.removes ? "Remove the file" : "Put back") : pending?.p.created ? "Create" : "Save"}
        busy={busy}
        error={dialogError}
        onConfirm={confirmChange}
        onRetry={pending?.kind === "undo" ? askUndo : askSave}
        onClose={() => (setPending(null), setDialogError(null))}
        after={pending?.kind === "save" && o.saveAfter ? o.saveAfter(pending.p) : null}
      >
        {pending && (pending.kind === "undo" ? <p>{o.undoText(pending.p)}</p> : o.saveText(pending.p))}
      </ChangeDialog>
    </>
  );

  return { draft, setDraft, editing, dirty, tab, setTab, start, cancel, leave, askSave, ui };
}

export type EditSession = ReturnType<typeof useEditSession>;

// The editing view: Write / Preview tabs, a hint, then the editor or the rendered Markdown.
export function EditorPane({ s, hint, label }: { s: EditSession; hint: string; label: string }) {
  if (s.draft === null) return null;
  return (
    <main className="fade-in mx-auto max-w-4xl px-6 pb-24 pt-8">
      <div className="mb-3 flex items-center justify-between gap-4">
        <div role="tablist" aria-label="Editor view" className="flex rounded-lg border border-line bg-surface p-0.5 text-sm">
          {(["write", "preview"] as const).map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={s.tab === t}
              onClick={() => s.setTab(t)}
              className={`rounded-md px-3 py-1 transition-colors duration-150 ${s.tab === t ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}
            >
              {t === "write" ? "Write" : "Preview"}
            </button>
          ))}
        </div>
        <p className="text-[12.5px] text-muted">{hint}</p>
      </div>
      {s.tab === "write" ? (
        <TextEditor value={s.draft} onChange={s.setDraft} onSave={s.askSave} label={label} />
      ) : (
        <article className="min-h-64 rounded-xl border border-line bg-surface px-8 py-6 text-[15px] leading-relaxed">
          {s.draft.trim() ? <Markdown text={s.draft} /> : <p className="text-muted">Nothing written yet.</p>}
        </article>
      )}
    </main>
  );
}

// Header buttons while editing.
export function EditButtons({ s }: { s: EditSession }) {
  return (
    <>
      <button onClick={s.cancel} className="shrink-0 rounded-lg border border-line px-3.5 py-2 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg">
        Cancel
      </button>
      <button
        onClick={s.askSave}
        title="Save (Ctrl+S). You see the exact change before anything is written."
        className="flex shrink-0 items-center gap-2 rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90"
      >
        <svg width={15} height={15} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 12l5 5L20 7" />
        </svg>
        Save
      </button>
    </>
  );
}

export function DirtyMark({ s }: { s: EditSession }) {
  return <span className={`shrink-0 ${s.dirty ? "text-accent" : ""}`}>{s.dirty ? "Unsaved changes" : "No changes yet"}</span>;
}
