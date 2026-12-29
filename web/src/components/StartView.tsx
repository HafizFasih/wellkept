"use client";

import { useEffect, useState } from "react";
import { api, Refused, type Below, type GlobalPreview, type Item, type StartDetail } from "@/lib/api";
import { asOpened } from "./EditSession";
import { ChangeDialog } from "./ChangeDialog";
import { FRONT, type Done } from "./ItemView";
import { Markdown } from "./Markdown";
import { toast } from "./Toast";
import { about, subfolderLine, withLine } from "@/lib/describe";
import { TextSkeleton } from "@/components/Skeleton";

// Why there is no "Add" button.
const NO_FIX: Record<string, string> = {
  above: " That file is above this folder. Start Claude in that folder instead, or add the import there.",
  link: " That file is a link or can't be read here, so wellkept doesn't change it: add the import to the real file yourself.",
};

const last = (p: string) => p.split(/[\\/]/).pop() ?? p;

// What Claude Code reads when it is started in this project: problems with their fix first, then the
// files in order, then the ones that only load when Claude opens a file near them.
export function StartView({ item, pages, onOpen, onDone }: { item: Item; pages: Item[]; onOpen: (id: string) => void; onDone: (d: Done, leave: boolean) => void }) {
  const d = item.detail as unknown as StartDetail;
  const [below, setBelow] = useState<Below | null>(null);
  useEffect(() => {
    let gone = false;
    setBelow(null);
    if (item.project) api.itemBelow(item.id).then((b) => !gone && setBelow(b), () => {}); // an extra list: the page works without it
    return () => {
      gone = true;
    };
  }, [item]);

  // A path inside the project is shown from the project's folder on.
  const root = item.project ? item.source.replace(/[\\/]+$/, "") : null;
  const short = (p: string) => (root && (p.startsWith(root + "/") || p.startsWith(root + "\\")) ? p.slice(root.length + 1) : p);

  // Click a file to read it here; its own page (where it can be edited) only if it has one.
  const reader: Reader = {
    item,
    page: (path) => pages.find((i) => i.kind === "instructions" && i.home === item.home && i.source === path)?.id,
    onOpen,
  };

  // Add the import: the normal save of that instruction file (diff, backup, confirm, undo).
  const [add, setAdd] = useState<{ fix: { item: string; line: string }; file: string; p: GlobalPreview } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = async (fix: { item: string; line: string }, file: string) => {
    setError(null);
    try {
      const now = await api.itemText(fix.item);
      setAdd({ fix, file, p: await api.itemEditPreview(fix.item, withLine(asOpened(now.text), fix.line), now.sha) });
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the change.");
    }
  };
  const confirm = async () => {
    if (!add) return;
    setBusy(true);
    try {
      const r = await api.globalApply(add.p.confirm_id);
      setAdd(null);
      onDone({ text: `Added ${add.fix.line} to ${short(add.file)}. New chats load it.`, name: last(add.file), undo_id: r.undo_id }, false);
    } catch (e) {
      setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Read again to see it as it is now.");
    } finally {
      setBusy(false);
    }
  };

  const later = [...d.later.map((f) => ({ ...f, loads: true, rule: true })), ...(below?.files ?? [])];
  const line = subfolderLine(d.subfolder);
  return (
    <>
    {/* Outside <main>: its fade-in would hold the dialog's backdrop inside the column. */}
      <ChangeDialog
        open={!!add}
        title={add ? `Add ${add.fix.line}?` : ""}
        diff={add?.p.diff ?? []}
        diffTitle={add ? short(add.file) : ""}
        diffWhere={add?.p.home_label}
        warnings={(add?.p.warnings ?? []).map((text, i) => ({ code: `w${i}`, text }))}
        confirmLabel="Add"
        busy={busy}
        error={error}
        onConfirm={confirm}
        onRetry={() => add && ask(add.fix, add.file)}
        onClose={() => (setAdd(null), setError(null))}
      >
        {add && <p>wellkept backs up {short(add.file)}, then adds this line at its end. New chats load the imported file too. If the file is in git, your team gets the line with your next commit. You can undo this.</p>}
      </ChangeDialog>
    <main className="fade-in mx-auto max-w-3xl px-6 pb-24 pt-10">
      {d.ignored.map((f) => (
        <section key={f.path} className="mb-6 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-bad/30 bg-bad-soft px-4 py-3.5 text-sm">
          <div className="min-w-[14rem] flex-1">
            <h2 className="font-medium text-bad">
              {short(f.path)} isn&apos;t loaded
            </h2>
            <p className="mt-1 text-muted">
              {f.because
                ? `Claude Code skips it because ${short(f.because)} is there and doesn't import it.${NO_FIX[f.why ?? ""] ?? ""}`
                : "Your Claude Code settings leave AGENTS.md files out."}
            </p>
          </div>
          {f.fix && f.because && (
            <button onClick={() => ask(f.fix!, f.because!)} className="shrink-0 rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90">
              Add {f.fix.line}
            </button>
          )}
          <Files reader={reader} rows={[{ path: short(f.path), full: f.path, tokens: f.tokens }]} className="w-full" />
        </section>
      ))}
      {d.dropped.length > 0 && (
        <section className="mb-6 rounded-xl border border-bad/30 bg-bad-soft px-4 py-3.5 text-sm">
          <h2 className="font-medium text-bad">
            {d.dropped.length} import{d.dropped.length > 1 ? "s" : ""} can be left out here
          </h2>
          <p className="mt-1 text-muted">
            You start Claude in a subfolder, and {d.dropped.length > 1 ? "these files are" : "this file is"} outside it. A terminal asks first, with &quot;No&quot; preselected; only claude -p drops {d.dropped.length > 1 ? "them" : "it"} silently. Starting Claude in the project&apos;s main folder avoids this.
          </p>
          <Files reader={reader} rows={d.dropped.map((f) => ({ path: f.path, full: f.path, tokens: f.tokens }))} className="mt-3" />
        </section>
      )}

      <h2 className="mb-2 text-sm font-medium text-muted">Claude reads, in this order</h2>
      {d.files.length ? (
        <Files reader={reader} numbered rows={d.files.map((f) => ({ path: short(f.path), full: f.path, tokens: f.tokens, depth: f.depth, note: f.by ? `imported by ${last(f.by)}` : "" }))} />
      ) : (
        <p className="rounded-xl border border-line bg-surface px-4 py-3 text-sm text-muted">Nothing: there is no global CLAUDE.md in this home.</p>
      )}
      <p className="mt-3 text-sm text-muted">
        {d.files.length > 0 && `Together ${about(d.tokens)} tokens, estimated from their length. They are sent once and read again with every message.`}
        {item.project ? "" : " This is all a project gets when it has no CLAUDE.md, AGENTS.md or rules of its own."}
      </p>
      {line && !d.dropped.length && <p className="mt-3 text-sm text-muted">{line}</p>}

      {later.length > 0 && (
        <>
          <h2 className="mb-2 mt-10 text-sm font-medium text-muted">Only when Claude opens a file there</h2>
          <Files reader={reader} rows={later.map((f) => ({ path: short(f.path), full: f.path, tokens: f.tokens, note: f.rule ? "rule for certain files" : f.loads ? "" : "not loaded: the CLAUDE.md there or above doesn't import it" }))} />
        </>
      )}
      {below && !below.whole && <p className="mt-3 text-sm text-muted">This project is big, so wellkept didn&apos;t look through all its subfolders.</p>}
    </main>
    </>
  );
}

type FileRow = { path: string; full: string; tokens: number; depth?: number; note?: string };
type Reader = { item: Item; page: (path: string) => string | undefined; onOpen: (id: string) => void };

function Files({ rows, reader, numbered = false, className = "" }: { rows: FileRow[]; reader: Reader; numbered?: boolean; className?: string }) {
  const [open, setOpen] = useState<string[]>([]);
  return (
    <ol className={`overflow-hidden rounded-xl border border-line bg-surface text-sm [&>li:first-child]:border-t-0 ${className}`}>
      {rows.map((f, n) => {
        const on = open.includes(f.full);
        return (
          <li key={f.full} className="border-t border-line">
            <button
              onClick={() => setOpen(on ? open.filter((x) => x !== f.full) : [...open, f.full])}
              aria-expanded={on}
              className="flex w-full items-baseline gap-3 px-4 py-2.5 text-left transition-colors duration-150 hover:bg-hover/60 focus-visible:bg-hover/60"
            >
              {numbered && <span className="w-5 shrink-0 text-right font-mono text-xs text-muted tabular-nums">{n + 1}</span>}
              <span className="min-w-0 flex-1" style={{ paddingLeft: `${(f.depth ?? 0) * 1.1}rem` }}>
                <span title={f.full} className="block break-words font-mono text-[13px]">{f.path}</span>
                {f.note && <span className="text-xs text-muted">{f.note}</span>}
              </span>
              <span className="shrink-0 text-muted tabular-nums">{about(f.tokens)}</span>
              <svg width={14} height={14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 self-center text-muted transition-transform duration-150 ${on ? "rotate-90" : ""}`}>
                <path d="M9 6l6 6-6 6" />
              </svg>
            </button>
            {on && <Preview path={f.full} reader={reader} />}
          </li>
        );
      })}
    </ol>
  );
}

function Preview({ path, reader: { item, page, onOpen } }: { path: string; reader: Reader }) {
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    api.listedText(item.id, path).then(
      (r) => !gone && (setText(r.shown), setFailed(null)),
      (e) => !gone && setFailed(e instanceof Refused && e.code === "stopped" ? e.detail : "This file can't be shown: it changed, is too big (over 256 KB), or isn't a Markdown file."),
    );
    return () => {
      gone = true;
    };
  }, [item, path]); // the item is new after every read, so the text stays as fresh as the list
  const id = page(path);
  const body = (text ?? "").replace(FRONT, "").trim();
  return (
    <div className="fade-in px-4 pb-3.5">
      <div tabIndex={0} role="region" aria-label={`Contents of ${path}`} className="max-h-96 overflow-auto rounded-lg border border-line bg-bg/50 px-5 py-4">
        {failed ? <p className="text-muted">{failed}</p> : text === null ? <TextSkeleton lines={6} /> : body ? <Markdown text={body} /> : <p className="text-muted">The file has no text beyond its header.</p>}
      </div>
      {id && (
        <button onClick={() => onOpen(id)} className="mt-2.5 text-muted underline decoration-line-strong underline-offset-4 hover:text-fg hover:decoration-fg">
          Open file page →
        </button>
      )}
    </div>
  );
}
