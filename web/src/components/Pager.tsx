"use client";

import { useEffect, useState } from "react";

// 20 rows at a time, unless the page asks for fewer. The list is already loaded, so paging only slices it. `key` names what is
// listed (filters, words): a new key starts again at the first page. The list itself can't be the
// key: a background refresh replaces it while you read page 3.
const ROWS = 20;
export function usePage<T>(all: T[], key: string, size = ROWS) {
  const [page, setPage] = useState(0);
  useEffect(() => setPage(0), [key]);
  const pages = Math.max(1, Math.ceil(all.length / size));
  const p = Math.min(page, pages - 1);
  return { rows: all.slice(p * size, p * size + size), p, pages, setPage, total: all.length, size };
}

export function Pager({ p, pages, total, size, setPage, target }: { p: number; pages: number; total: number; size: number; setPage: (n: number) => void; target: string }) {
  if (pages <= 1) return null;
  const go = (n: number) => {
    setPage(n);
    document.querySelector(target)?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  const btn = "rounded-lg border border-line px-3 py-1.5 text-sm text-muted hover:bg-surface hover:text-fg disabled:opacity-40";
  return (
    <nav aria-label="Pages" className="mt-4 flex items-center justify-between gap-3">
      <button onClick={() => go(p - 1)} disabled={p === 0} className={btn}>Previous</button>
      <span className="text-sm text-muted tabular-nums">
        {p * size + 1}–{Math.min(total, p * size + size)} of {total}
      </span>
      <button onClick={() => go(p + 1)} disabled={p === pages - 1} className={btn}>Next</button>
    </nav>
  );
}

