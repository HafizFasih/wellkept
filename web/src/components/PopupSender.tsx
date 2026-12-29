"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, Refused } from "@/lib/api";
import type { Sender } from "@/lib/live";
import { ChangeDialog } from "@/components/ChangeDialog";

// The name on the popups, on the Settings page: one line with its switch. It writes to the
// Windows registry, so it asks first and shows the exact values; the same line undoes it.

export function PopupSender() {
  const [sender, setSender] = useState<Sender | null>(null); // null: not known, so no line
  const [on, setOn] = useState<boolean | null>(null); // what the open dialog would switch to
  const [preview, setPreview] = useState<{ confirm_id: string; diff: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let over = false;
    api.sender().then((r) => !over && setSender(r.sender), () => {});
    return () => void (over = true);
  }, []);

  const asked = useRef(0); // the newest question: an older one's late answer is dropped

  const why = (e: unknown) => setError(e instanceof Refused ? e.detail : "wellkept didn't answer. Try again.");
  const ask = (to: boolean) => {
    setOn(to);
    setPreview(null);
    setError(null);
    const n = ++asked.current;
    api.senderPreview(to).then(
      (p) => n === asked.current && setPreview(p),
      (e) => n === asked.current && why(e),
    );
  };
  const close = () => {
    asked.current++;
    setOn(null);
  };
  const confirm = async () => {
    setBusy(true);
    try {
      setSender((await api.senderApply(preview!.confirm_id)).sender);
      close();
    } catch (e) {
      why(e);
      api.sender().then((r) => setSender(r.sender), () => {}); // it may have worked all the same
    }
    setBusy(false);
  };

  if (!sender) return null;
  const ours = sender === "wellkept";
  const dialog = (
    <ChangeDialog
      open
      title={on ? "Show popups as wellkept?" : "Show popups as Windows PowerShell again?"}
      diff={preview?.diff ?? []}
      diffTitle="Windows registry"
      diffWhere="only your Windows user"
      warnings={[]}
      confirmLabel={on ? "Show as wellkept" : "Undo"}
      busy={busy}
      waiting={!preview}
      error={error}
      onConfirm={confirm}
      onRetry={() => ask(on!)}
      onClose={close}
    >
      {on ? (
        <p>Windows then shows wellkept&apos;s name and logo on them. For that, one key is added to your own part of the Windows registry. No administrator rights are needed, and Undo on this page removes it.</p>
      ) : (
        <p>The key is removed again, with what Windows noted about this sender, such as popups you turned off for it. Popups keep coming, under the old name.</p>
      )}
    </ChangeDialog>
  );
  return (
    <div className="flex shrink-0 items-center gap-2 px-4 py-3 text-muted">
      <span className="min-w-0 grow">
        Popups from <span className="font-medium text-fg">{ours ? "wellkept" : "Windows PowerShell"}</span>
      </span>
      <button onClick={() => ask(!ours)} className="shrink-0 text-xs underline decoration-line-strong underline-offset-4 transition-colors duration-150 hover:text-fg">
        {ours ? "Undo" : "Show as wellkept"}
      </button>
      {on !== null && createPortal(dialog, document.body)}
    </div>
  );
}
