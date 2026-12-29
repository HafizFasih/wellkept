"use client";

import { useEffect, useRef, useState } from "react";
import { api, Refused, type ChatSession, type ForkPreview, type ForkResult, type Timeline, type Warning } from "@/lib/api";
import { ChangeDialog } from "@/components/ChangeDialog";
import { Outline } from "@/components/Outline";
import { toast } from "@/components/Toast";
import { PAGE, pageItems, turnCount, windowStart } from "@/lib/turns";
import { RowsSkeleton, TextSkeleton } from "@/components/Skeleton";

// Fork: the chat's turns as Claude sees them now, "Fork here" where a turn ended,
// a confirm dialog, then the new chat's resume command. The original chat is never changed.

const oneLine = (s: string | null | undefined) => (s ?? "").split("\n").find((l) => l.trim())?.trim().slice(0, 100) ?? "";
const when = (ts: string | null) => (ts ? new Date(ts).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

type Dialog = { kind: "fork"; cut: string; p: ForkPreview } | { kind: "undo"; id: string; title: string; warnings: Warning[]; confirm_id: string };

export function ForkPanel({ session, onBack }: { session: ChatSession; onBack: () => void }) {
  const [t, setT] = useState<Timeline | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [made, setMade] = useState<ForkResult | null>(null);
  const [removed, setRemoved] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // 18 turns at a time, like the chat page; paging swaps the window.
  const [start, setStart] = useState(0);
  const land = useRef<"top" | "bottom" | null>(null);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (!land.current) return;
    const items = list.current?.querySelectorAll<HTMLElement>("[data-turn]");
    (land.current === "top" ? items?.[0] : items?.[items.length - 1])?.scrollIntoView({ block: "start" });
    land.current = null;
  }, [start]);

  useEffect(() => {
    let live = true;
    api
      .timeline(session.id)
      .then((x) => live && setT(x))
      .catch((e) => live && setErr(e instanceof Refused ? e.detail : "wellkept couldn't read this chat's turns."));
    return () => {
      live = false;
    };
  }, [session.id]);

  const fail = (e: unknown) => setDialogError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Check the chat list; details are in ~/.wellkept/log.txt.");

  // Open the chat at this turn, highlighted like a search hit.
  const view = async (at: string) => {
    try {
      const w = await api.locateLine(session.id, at);
      location.assign(`/chat/?msg=${w.message}`);
    } catch {
      toast("wellkept hasn't read this turn yet: it was written after the chats were last indexed. Press \u201cRead again\u201d on the Chats page, then try again.");
    }
  };

  const ask = async (cut: string) => {
    setDialogError(null);
    try {
      setDialog({ kind: "fork", cut, p: await api.forkPreview(session.id, cut) });
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the fork.");
    }
  };
  const askUndo = async (id: string) => {
    setDialogError(null);
    try {
      const u = await api.forkUndoPreview(id);
      setDialog({ kind: "undo", id, title: u.title, warnings: u.warnings, confirm_id: u.confirm_id });
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the undo.");
    }
  };
  const confirm = async (acks: string[]) => {
    if (!dialog) return;
    setBusy(true);
    const before = dialog.kind === "fork" ? await knownForks() : null;
    try {
      if (dialog.kind === "fork") {
        setMade(await api.forkApply(dialog.p.confirm_id, acks));
        setCopied(false);
      } else {
        const r = await api.forkUndoApply(dialog.confirm_id, acks);
        setRemoved(r.title);
        setMade(null);
      }
      setDialog(null);
    } catch (e) {
      // No clear answer (lost connection, crash): the fork may exist already. Look before
      // offering "Preview again", so a retry can't make a second copy.
      if (dialog.kind === "fork" && !(e instanceof Refused) && before) {
        const now = await api.forks().catch(() => null);
        const fresh = now?.items.find((f) => !before.has(f.id) && f.title === dialog.p.title);
        if (fresh?.resume) {
          setMade({ fork_id: fresh.id, title: fresh.title, resume: fresh.resume });
          setDialog(null);
          return;
        }
      }
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const knownForks = async () => new Set((await api.forks().catch(() => ({ items: [] }))).items.map((f) => f.id));
  const copy = async () => {
    if (!made) return;
    try {
      await navigator.clipboard.writeText(made.resume);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="px-6 py-5">
      {/* Always shown as a "lifted" card, like a turn card under the pointer. */}
      <div className="mb-5 flex items-center justify-between gap-4 rounded-xl border border-line-strong bg-surface p-3.5 shadow-[0_6px_18px_-10px_rgb(0_0_0/0.25)]">
        <p className="text-sm text-fg">Pick where the new chat should end. It gets a copy of everything up to there; this chat stays as it is.</p>
        <button onClick={onBack} className="shrink-0 rounded-lg border border-fg bg-fg px-3 py-1.5 text-sm text-bg transition-opacity duration-200 hover:opacity-90">
          Back to messages
        </button>
      </div>

      {made && (
        <div role="status" className="fade-in mb-5 rounded-xl border border-ok/40 bg-ok/10 p-4">
          <p className="font-medium">Created {made.title}.</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button onClick={copy} className="rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90">
              {copied ? "Copied" : "Copy resume command"}
            </button>
            <code className="min-w-0 flex-1 select-all truncate rounded-md bg-bg px-2.5 py-2 font-mono text-[12.5px] text-muted" title={made.resume}>
              {made.resume}
            </code>
          </div>
          <p className="mt-2 text-xs text-muted">
            Paste it into {session.home_windows ? "PowerShell" : "your WSL terminal"}. It also shows in Claude Code&apos;s /resume list.{" "}
            <button onClick={() => askUndo(made.fork_id)} className="underline underline-offset-4 hover:text-fg">
              Undo
            </button>
          </p>
        </div>
      )}
      {removed && !made && (
        <p role="status" className="mb-5 rounded-xl bg-bg px-4 py-3 text-sm text-muted">
          Moved {removed} to wellkept&apos;s trash.
        </p>
      )}
      {err && <p role="alert" className="mb-4 rounded-lg bg-bad-soft px-3 py-2.5 text-sm text-bad">{err}</p>}

      {!t && !err && <><TextSkeleton lines={2} /><RowsSkeleton cells={1} className="mt-5" /></>}
      {t && t.items.length === 0 && <p className="text-muted">This chat has no turns to fork from.</p>}
      {t && t.items.length > 0 && (() => {
        const total = turnCount(t.items);
        const shown = pageItems(t.items, start);
        const end = Math.min(start + PAGE, total);
        const go = (dir: "earlier" | "later") => {
          land.current = dir === "later" ? "top" : "bottom";
          setStart(windowStart(dir === "later" ? start + PAGE : start - PAGE, total, 0));
        };
        const btn = "rounded-lg border border-line px-3 py-1.5 text-sm text-muted hover:bg-surface hover:text-fg";
        const glide = (n: number) =>
          document.querySelector(`[data-turn="${n}"]`)?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        return (
          <>
            {start > 0 && (
              <div className="mb-4 text-center">
                <button onClick={() => go("earlier")} className={btn}>
                  Previous {Math.min(PAGE, start)} turns ({start} above)
                </button>
              </div>
            )}
            <p className="mb-4 text-center text-xs text-muted tabular-nums">
              Turns {start + 1}–{end} of {total}
            </p>
        <ol ref={list} className="space-y-2">
          {shown.map((i, k) =>
            i.kind === "compaction" ? (
              <li key={`c${k}`} className="flex items-center gap-3 py-2 text-xs text-muted">
                <span className="h-px flex-1 bg-line" />
                Compacted {when(i.ts)}: earlier turns live on as a summary
                <span className="h-px flex-1 bg-line" />
              </li>
            ) : (
              <li key={`t${i.n}`} data-turn={i.n} className="group scroll-mt-[calc(var(--head,4.5rem)+1.5rem)] rounded-xl border border-line bg-bg/40 p-3.5 transition-[background-color,border-color,box-shadow,transform] duration-200 ease-out hover:border-line-strong hover:bg-surface hover:shadow-[0_6px_18px_-10px_rgb(0_0_0/0.25)] motion-safe:hover:-translate-y-px">
                <div className="flex items-start gap-3">
                  <span className="mt-0.5 w-7 shrink-0 font-mono text-xs text-muted">{i.n}</span>
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="line-clamp-2 break-words font-medium">{i.prompt ?? <span className="font-normal text-muted">Kept from before the compaction</span>}</p>
                    {i.reply && <p className="mt-1 line-clamp-2 break-words text-muted">{i.reply}</p>}
                    <p className="mt-1 text-xs text-muted">{when(i.ts)}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                  {i.at && (
                    <button onClick={() => view(i.at!)} className="rounded-lg border border-line px-3 py-1.5 text-sm text-muted transition-colors duration-200 hover:border-line-strong hover:text-fg">
                      View in chat
                    </button>
                  )}
                  {i.cut ? (
                    <button onClick={() => ask(i.cut!)} className="shrink-0 rounded-lg border border-line px-3 py-1.5 text-sm transition-colors duration-200 group-hover:border-fg group-hover:bg-fg group-hover:text-bg hover:opacity-90">
                      Fork here
                    </button>
                  ) : (
                    <span className="shrink-0 text-xs text-muted" title="This turn stopped while a tool call was waiting, so a fork here wouldn't resume cleanly.">
                      Can&apos;t fork here
                    </span>
                  )}
                  </div>
                </div>
              </li>
            ),
          )}
        </ol>
            {end < total && (
              <div className="mt-6 text-center">
                <button onClick={() => go("later")} className={btn}>
                  Next {Math.min(PAGE, total - end)} turns ({total - end} below)
                </button>
              </div>
            )}
            <Outline
              turns={shown.filter((i) => i.kind !== "compaction").map((i) => ({ index: i.n!, title: oneLine(i.prompt) || "Kept from before the compaction" }))}
              onJump={glide}
            />
          </>
        );
      })()}

      <ChangeDialog
        open={!!dialog}
        title={dialog?.kind === "undo" ? `Remove ${dialog.title}?` : `Fork at turn ${dialog?.kind === "fork" ? dialog.p.turn : ""}?`}
        diff={[]}
        warnings={dialog?.kind === "fork" ? dialog.p.warnings : (dialog?.warnings ?? [])}
        confirmLabel={dialog?.kind === "undo" ? "Move fork to trash" : "Create fork"}
        danger={dialog?.kind === "undo"}
        busy={busy}
        error={dialogError}
        onConfirm={confirm}
        onRetry={() => (dialog?.kind === "fork" ? ask(dialog.cut) : dialog ? askUndo(dialog.id) : undefined)}
        onClose={() => (setDialog(null), setDialogError(null))}
      >
        {dialog?.kind === "fork" ? (
          <>
            <p>
              wellkept writes a new chat, <span className="font-medium">{dialog.p.title}</span>, with this chat&apos;s first {dialog.p.messages} lines, ending after:
            </p>
            <blockquote className="mt-3 border-l-2 border-line pl-3 text-sm text-muted">
              {dialog.p.prompt && <p className="line-clamp-2">{dialog.p.prompt}</p>}
              {dialog.p.reply && <p className="mt-1 line-clamp-3">{dialog.p.reply}</p>}
            </blockquote>
            <p className="mt-3 text-sm text-muted">This chat isn&apos;t changed. You can undo the fork, which moves the new chat to wellkept&apos;s trash.</p>
          </>
        ) : dialog?.kind === "undo" ? (
          <p>The fork&apos;s chat file moves to wellkept&apos;s trash and leaves Claude Code&apos;s /resume list. The chat it came from isn&apos;t touched.</p>
        ) : null}
      </ChangeDialog>
    </div>
  );
}

export function RemoveForkLink({ sessionId }: { sessionId: string }) {
  const [mine, setMine] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    api.forks().then((f) => setMine(f.items.some((x) => x.id === sessionId))).catch(() => setMine(false));
  }, [sessionId]);
  if (!mine) return null;
  return open ? <UndoFork id={sessionId} onDone={() => (setMine(false), setOpen(false))} onCancel={() => setOpen(false)} /> : (
    <button onClick={() => setOpen(true)} className="text-xs text-muted underline underline-offset-4 hover:text-fg">
      wellkept made this fork. Remove it
    </button>
  );
}

function UndoFork({ id, onDone, onCancel }: { id: string; onDone: () => void; onCancel: () => void }) {
  const [p, setP] = useState<{ confirm_id: string; title: string; warnings: Warning[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = () => {
    setError(null);
    api.forkUndoPreview(id).then(setP).catch((e) => setError(e instanceof Refused ? e.detail : "Couldn't prepare the undo."));
  };
  useEffect(load, [id]);
  return (
    <ChangeDialog
      open
      title={`Remove ${p?.title ?? "this fork"}?`}
      diff={[]}
      warnings={p?.warnings ?? []}
      confirmLabel="Move fork to trash"
      danger
      busy={busy || !p}
      error={error}
      onRetry={load}
      onClose={onCancel}
      onConfirm={async (acks) => {
        if (!p) return;
        setBusy(true);
        try {
          await api.forkUndoApply(p.confirm_id, acks);
          onDone();
        } catch (e) {
          setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished.");
        } finally {
          setBusy(false);
        }
      }}
    >
      <p>The fork&apos;s chat file moves to wellkept&apos;s trash and leaves Claude Code&apos;s /resume list. The chat it came from isn&apos;t touched.</p>
    </ChangeDialog>
  );
}
