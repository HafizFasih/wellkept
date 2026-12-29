"use client";

import { useState } from "react";
import { api, Refused, type ChatDeletePreview, type ChatSession } from "@/lib/api";
import { goes, keepUndo } from "@/lib/chatDelete";
import { ChangeDialog } from "@/components/ChangeDialog";
import { toast } from "@/components/Toast";

const NONE: never[] = [];

// "Delete" on a chat's page: what moves to the trash, confirm, then back to Chats with Undo.
export function DeleteChat({ chat }: { chat: ChatSession }) {
  const [p, setP] = useState<ChatDeletePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async () => {
    setError(null);
    try {
      setP(await api.chatDeletePreview(chat.id));
    } catch (e) {
      setP(null);
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the delete.");
    }
  };
  const confirm = async (acks: string[]) => {
    if (!p) return;
    setBusy(true);
    try {
      const r = await api.chatDeleteApply(p.confirm_id, acks);
      keepUndo(sessionStorage, r.trash_id, r.title);
      location.replace("/chats/");
    } catch (e) {
      setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Look in the Trash.");
      setBusy(false);
    }
  };

  return (
    <>
      <button onClick={ask} className="flex h-9 items-center rounded-lg border border-line px-3.5 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg">
        Delete
      </button>
      <ChangeDialog
        open={!!p}
        title="Delete this chat?"
        diff={NONE}
        warnings={p?.warnings ?? NONE}
        confirmLabel="Delete"
        danger
        busy={busy}
        error={error}
        onConfirm={confirm}
        onRetry={ask}
        onClose={() => (setP(null), setError(null))}
      >
        {p && (
          <div className="space-y-3">
            <p className="break-words font-medium">{p.title}</p>
            {p.imported ? (
              <p>wellkept&apos;s copy of this chat moves to its trash. The chat on claude.ai stays, and the next import leaves this one out.</p>
            ) : (
              <>
                <p>Moves to wellkept&apos;s trash: {goes(p).replace(/^The/, "the")}.</p>
                <p>It leaves Claude Code&apos;s <code className="font-mono text-sm">/resume</code> list and the Usage page. Claude&apos;s notes about the project stay.</p>
              </>
            )}
            <p className="text-sm text-muted">You can undo this at any time from the Trash page.</p>
          </div>
        )}
      </ChangeDialog>
    </>
  );
}
