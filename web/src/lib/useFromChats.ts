"use client";

import { useEffect, useState } from "react";

/** What the chats say (about hooks, about MCP servers). An extra: the page works without it.
 * Gives [what they say, whether asking failed]: null and not failed means it is still on its way.
 * `read_at`: when the page's own data was read. Asked again only when that changes: these answers are slow,
 * and asking at every look of the page piled them up. */
export function useFromChats<T extends { running: boolean }>(read: () => Promise<T>, read_at: number | undefined): [T | null, boolean] {
  const [log, setLog] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!read_at) return;
    let timer: ReturnType<typeof setTimeout>, gone = false;
    const ask = () =>
      read().then(
        (r) => {
          if (gone) return;
          setLog(r);
          setFailed(false);
          if (r.running) timer = setTimeout(ask, 2000); // chats are being read
        },
        () => void (gone || setFailed(true)),
      );
    void ask();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [read, read_at]);
  return [log, failed];
}
