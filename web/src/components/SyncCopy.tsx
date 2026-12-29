"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, Refused } from "@/lib/api";
import { at, copyLabel, copyWords, nameOf, place, type CopyPreview, type SyncRow } from "@/lib/sync";
import { ChangeDialog, Diff } from "@/components/ChangeDialog";
import type { Done } from "@/components/ItemView";
import { toast } from "@/components/Toast";

// Copy one row of the Sync page to the other side. Preview, confirm, undo.

export type Copy = { row: SyncRow; to: string };
const WHAT = { new: "new", changed: "changes", removed: "is removed" };

export function CopyButtons({ row, copying, onCopy }: { row: SyncRow; copying: Copy | null; onCopy: (c: Copy) => void }) {
  if (!row.copy_to.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {row.copy_to.map((to) => (
        <button key={to} disabled={!!copying} onClick={() => onCopy({ row, to })} className="rounded-lg border border-line-strong bg-surface px-3 py-1.5 font-medium hover:bg-hover disabled:opacity-50">
          {copying?.row.id === row.id && copying.to === to ? "Looking…" : copyLabel(row, to)}
        </button>
      ))}
    </div>
  );
}

/** Stands on the page itself, not in the row: the list would cut it off. */
export function CopyDialog({ copy, onClose, onDone }: { copy: Copy | null; onClose: () => void; onDone: (d: Done) => void }) {
  const [p, setP] = useState<CopyPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const asked = useRef(0); // answers can arrive out of order: only the newest question counts
  const look = useCallback(async () => {
    const n = ++asked.current;
    setP(null);
    setError(null);
    if (!copy) return;
    try {
      const got = await api.syncCopyPreview(copy.row.id, copy.to);
      if (n === asked.current) setP(got);
    } catch (e) {
      if (n !== asked.current) return;
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the copy. Try Read again.");
      onClose();
    }
  }, [copy, onClose]);
  useEffect(() => void look(), [look]);

  const name = copy ? nameOf(copy.row)[0] : ""; // as the list says it
  const confirm = async (acks: string[]) => {
    if (!p) return;
    setBusy(true);
    try {
      const done = await api.syncCopyApply(p.confirm_id, acks);
      onClose();
      onDone({ text: `${name} is ${at(p.to)} now.`, name, undo_id: done.undo_id });
    } catch (e) {
      setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Read again to see it as it is now.");
    } finally {
      setBusy(false);
    }
  };

  if (!copy || !p) return null;
  const only = copy.row.state === "only";
  return (
    <ChangeDialog
      open
      title={only ? `Copy ${name} to ${place(p.to)}?` : `Replace ${name} ${at(p.to)}?`}
      diff={[]}
      warnings={p.warnings}
      confirmLabel={only ? "Copy" : "Replace"}
      busy={busy}
      error={error}
      onConfirm={confirm}
      onRetry={look}
      onClose={onClose}
      after={<Changes p={p} />}
    >
      <Words p={p} />
    </ChangeDialog>
  );
}

function Words({ p }: { p: CopyPreview }) {
  const gone = p.files.filter((f) => f.what === "removed");
  return (
    <div className="space-y-2">
      <p>
        {p.kind === "setting" ? `Only this setting changes in settings.json ${at(p.to)}.` : copyWords(p.files)} New chats {at(p.to)} use it, and you can undo this.
      </p>
      {gone.length > 0 && (
        <div>
          <p>Removed, because the other side doesn&apos;t have {gone.length === 1 ? "it" : "them"}:</p>
          <ul className="font-mono text-[13px]">
            {gone.map((f) => (
              <li key={f.name} className="break-all">{f.name}</li>
            ))}
          </ul>
        </div>
      )}
      {p.left_out.length > 0 && (
        <p>
          Not copied, because {p.left_out.length === 1 ? "it" : "they"} can hold keys: <span className="break-all font-mono text-[13px]">{p.left_out.join(", ")}</span>
        </p>
      )}
      <Flags notes={p.notes} />
    </div>
  );
}

export function Flags({ notes }: { notes: string[] }) {
  return notes.map((n) => (
    <p key={n} className="flex gap-2 text-sm">
      <span aria-hidden className="font-bold text-warn">!</span>
      <span className="min-w-0 break-words">{n}</span>
    </p>
  ));
}

export function Changes({ p }: { p: Pick<CopyPreview, "files"> }) {
  return (
    <details className="text-sm" open={p.files.length === 1 && p.files[0].diff.length < 12}>
      <summary className="cursor-pointer text-muted hover:text-fg">
        Exact changes ({p.files.length} {p.files.length === 1 ? "file" : "files"})
      </summary>
      <div className="mt-3 space-y-3">
        {p.files.map((f) =>
          f.diff.length ? (
            <Diff key={f.name} lines={f.diff} title={f.name} where={WHAT[f.what]} />
          ) : (
            <p key={f.name} className="text-muted">
              <span className="break-all font-mono text-[13px]">{f.name}</span> ({WHAT[f.what]}; no lines to show)
            </p>
          ),
        )}
      </div>
    </details>
  );
}
