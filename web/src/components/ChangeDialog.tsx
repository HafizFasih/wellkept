"use client";

import { useEffect, useRef, useState } from "react";
import { hold } from "@/lib/kept";
import type { Warning } from "@/lib/api";
import { gapText, nextStop } from "@/lib/diff";

// One dialog for every write: what will happen, the exact diff, warnings that each need a tick,
// then the confirm button. Nothing changes on disk until the confirm button is pressed.

/** `tall`: on a page of its own, where it needs no scroll box. */
export function Diff({ lines, title, where, tall = false }: { lines: string[]; title?: string; where?: string; tall?: boolean }) {
  if (!lines.length) return null;
  const pre = (
    <pre className={`relative ${tall ? "" : "max-h-64"} overflow-auto bg-bg py-2 font-mono text-[12.5px] leading-relaxed ${title ? "" : "rounded-lg border border-line"}`}>
      {lines.map((ln, i) => {
        const gap = gapText(ln);
        if (gap !== null)
          return (
            <div key={i} className="whitespace-pre-wrap px-3 text-muted">
              {gap}
            </div>
          );
        const tone = ln.startsWith("-") ? "bg-bad-soft text-bad" : ln.startsWith("+") ? "bg-ok/15 text-ok" : "text-muted";
        return (
          <div key={i} className={`whitespace-pre-wrap break-all px-3 ${tone}`}>
            <span aria-hidden className="mr-2 select-none">{ln[0] === " " ? " " : ln[0]}</span>
            <span className="sr-only">{ln[0] === "-" ? "Removed: " : ln[0] === "+" ? "Added: " : ""}</span>
            {ln.slice(1)}
          </div>
        );
      })}
    </pre>
  );
  if (!title) return pre;
  return (
    <div className="overflow-hidden rounded-lg border border-line">
      <p className="flex items-center gap-2 border-b border-line bg-surface px-3 py-1.5 text-xs">
        <span className="font-mono">{title}</span>
        {where && <span className="ml-auto text-muted">{where}</span>}
      </p>
      {pre}
    </div>
  );
}

type Props = {
  open: boolean;
  title: string;
  children: React.ReactNode; // what will happen, in words
  diff: string[];
  warnings: Warning[];
  confirmLabel: string;
  danger?: boolean;
  busy: boolean;
  waiting?: boolean; // not ready to confirm yet (something to fill in, or a preview on its way)
  error: string | null;
  onConfirm: (acknowledged: string[]) => void;
  onRetry?: () => void;
  retryLabel?: string;
  onClose: () => void;
  diffTitle?: string; // file name above the diff
  diffWhere?: string;
  after?: React.ReactNode; // shown under the diff (e.g. other files the change can include)
};

export function ChangeDialog({ open, title, children, diff, warnings, confirmLabel, danger, busy, waiting, error, onConfirm, onRetry, retryLabel = "Preview again", onClose, after, diffTitle, diffWhere }: Props) {
  const [acks, setAcks] = useState<string[]>([]);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => (open ? hold.start() : undefined), [open]); // a background refresh waits
  const asked = JSON.stringify([open, warnings, diff]); // a tick is for what is shown; the page may draw it again at any time
  useEffect(() => setAcks([]), [asked]);
  useEffect(() => {
    if (!open || box.current?.contains(document.activeElement)) return; // only when it isn't in here yet
    box.current?.querySelector<HTMLElement>("input, button[data-confirm]")?.focus({ preventScroll: true }); // a long dialog starts at its title
  }, [open, busy, waiting]);
  useEffect(() => {
    if (!open) return;
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !busy) onClose(); // an open list inside the dialog closes first
      if (e.key !== "Tab") return;
      const all = [...box.current!.querySelectorAll<HTMLElement>("a[href], button, input, textarea, select, summary")].filter((x) => !x.matches(":disabled") && x.checkVisibility());
      const to = nextStop(all.length, all.indexOf(document.activeElement as HTMLElement), e.shiftKey);
      if (to !== null) (e.preventDefault(), all[to]?.focus()); // what is typed behind the dialog would be lost
    };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, [open, busy, onClose]);

  if (!open) return null;
  const ready = warnings.every((w) => acks.includes(w.code)) && !busy && !waiting && !error;

  return (
    <div className="fixed inset-0 z-[60] grid place-items-center bg-scrim p-4">
      <div ref={box} role="alertdialog" aria-modal="true" aria-labelledby="change-title" className="pane fade-in max-h-[90vh] w-full max-w-lg text-fg overflow-y-auto rounded-xl border border-line bg-surface p-6 shadow-xl">
        <h2 id="change-title" className="font-display text-xl font-bold tracking-tight">
          {title}
        </h2>
        <div className="mt-2 text-[15px] leading-relaxed">{children}</div>
        <div className="mt-4">
          <Diff lines={diff} title={diffTitle} where={diffWhere} />
        </div>
        {after}

        {warnings.length > 0 && (
          <ul className="mt-4 space-y-2">
            {warnings.map((w) => (
              <li key={w.code}>
                <label className={`flex cursor-pointer gap-3 rounded-lg border px-3 py-2.5 text-sm ${w.strong ? "border-bad/50 bg-bad-soft" : "border-warn/40 bg-warn/10"}`}>
                  <input
                    type="checkbox"
                    className="mt-0.5 accent-[var(--accent)]"
                    checked={acks.includes(w.code)}
                    onChange={(e) => setAcks((a) => (e.target.checked ? [...a, w.code] : a.filter((c) => c !== w.code)))}
                  />
                  <span className="min-w-0 break-words">
                    {w.text} <span className="font-medium">Continue anyway.</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}

        {error && (
          <p role="alert" className="mt-4 rounded-lg bg-bad-soft px-3 py-2.5 text-sm text-bad">
            {error}
          </p>
        )}

        <div className="mt-6 flex justify-end gap-2">
          <button onClick={onClose} disabled={busy} className="rounded-lg px-3.5 py-2 text-sm text-muted hover:bg-hover hover:text-fg">
            Cancel
          </button>
          {error && onRetry ? (
            <button onClick={onRetry} className="rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90">
              {retryLabel}
            </button>
          ) : (
            <button
              data-confirm
              onClick={() => onConfirm(acks)}
              disabled={!ready}
              className={`rounded-lg px-3.5 py-2 text-sm font-medium transition-opacity duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${danger ? "bg-bad text-white" : "bg-fg text-bg"}`}
            >
              {busy ? "Working…" : confirmLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
