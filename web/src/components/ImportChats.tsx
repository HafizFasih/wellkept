"use client";

import { useCallback, useMemo, useState } from "react";
import { api, Refused, type Imported } from "@/lib/api";
import { importedLine, MANIFEST, pick } from "@/lib/importing";
import { ChangeDialog } from "@/components/ChangeDialog";
import { toast } from "@/components/Toast";

const NONE: never[] = [];

// "Import claude.ai export" on the Chats page: pick the zips, confirm, done. Also the way to take it all out again.
export function ImportChats({ imported, onDone }: { imported: number; onDone: () => void }) {
  const [step, setStep] = useState<"pick" | "remove" | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const picked = useMemo(() => pick(files), [files]);

  const close = useCallback(() => {
    setStep(null);
    setFiles([]);
    setError(null);
  }, []);

  const confirm = async () => {
    setError(null);
    const done: Imported[] = [];
    try {
      if (step === "remove") {
        setBusy("Removing…");
        const { removed } = await api.removeImported();
        toast(`${removed} imported ${removed === 1 ? "chat" : "chats"} removed from wellkept.`, "info");
      } else {
        for (const f of picked.take) {
          setBusy(`Reading ${f.name}…`);
          done.push(await api.importChats(f));
        }
        toast(importedLine(done), "info");
      }
      close();
    } catch (e) {
      const why = e instanceof Refused ? e.detail : "That didn't work. Try again.";
      setError(done.length ? `${importedLine(done)} The next file failed: ${why}` : why);
    } finally {
      setBusy(null);
      onDone();
    }
  };

  return (
    <>
      <button onClick={() => setStep("pick")} className="rounded-lg border border-line px-3.5 py-2 text-sm hover:border-line-strong hover:bg-surface">
        Import claude.ai export
      </button>
      <ChangeDialog
        open={step !== null}
        title={step === "remove" ? `Remove ${imported} imported ${imported === 1 ? "chat" : "chats"}?` : "Import your claude.ai chats"}
        diff={NONE}
        warnings={NONE}
        confirmLabel={step === "remove" ? "Remove" : "Import"}
        danger={step === "remove"}
        busy={!!busy}
        waiting={step === "pick" && !picked.take.length}
        error={error}
        onConfirm={confirm}
        onRetry={() => setError(null)}
        retryLabel="Try again"
        onClose={close}
      >
        {step === "remove" ? (
          <p>They leave wellkept&apos;s search. Your export and claude.ai stay as they are, so you can import them again.</p>
        ) : (
          <div className="space-y-3">
            <ol className="list-decimal space-y-1 pl-5">
              <li>On claude.ai, open Settings, Privacy, and choose Export data.</li>
              <li>{MANIFEST}</li>
            </ol>
            <input
              type="file"
              multiple
              accept=".zip,.json"
              aria-label="Zips of your claude.ai export"
              disabled={!!busy}
              onChange={(e) => {
                setFiles([...(e.target.files ?? [])]);
                setError(null);
              }}
              className="block w-full rounded-lg border border-line bg-bg p-2 text-sm file:mr-3 file:rounded-md file:border-0 file:bg-fg file:px-3 file:py-1.5 file:text-sm file:text-bg"
            />
            {picked.take.length > 0 && <p className="break-words text-sm">Will be read: {picked.take.map((f) => f.name).join(", ")}</p>}
            {picked.note ? (
              <p role="alert" className="text-sm text-warn">{picked.note}</p>
            ) : (
              picked.left.length > 0 && <p className="break-words text-sm text-muted">Not opened: {picked.left.join(", ")}</p>
            )}
            {busy && <p role="status" className="text-sm text-muted">{busy}</p>}
            <p className="text-sm text-muted">Only conversations are read. wellkept keeps its own copy on this computer, with keys hidden, and sends nothing anywhere.</p>
            {imported > 0 && !busy && (
              <button onClick={() => { setStep("remove"); setError(null); }} className="text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">
                Remove the {imported} imported {imported === 1 ? "chat" : "chats"}
              </button>
            )}
          </div>
        )}
      </ChangeDialog>
    </>
  );
}
