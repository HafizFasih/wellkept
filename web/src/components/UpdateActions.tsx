"use client";

import { toast } from "@/components/Toast";
import { UPDATE, whatsNew } from "@/lib/updates";

/** What's new, and the command: wellkept can't replace itself while it runs. */
export function UpdateActions({ version }: { version: string }) {
  const copy = () => navigator.clipboard.writeText(UPDATE).then(() => toast("Copied. Paste it in your terminal.", "info"), () => toast(`Couldn't copy. The command is: ${UPDATE}`));
  return (
    <span className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <a href={whatsNew(version)} target="_blank" rel="noopener noreferrer" className="text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">What&apos;s new</a>
      <button onClick={copy} title={UPDATE} className="shrink-0 rounded-lg border border-line px-3 py-1 text-muted hover:border-line-strong hover:text-fg">Copy update command</button>
    </span>
  );
}
