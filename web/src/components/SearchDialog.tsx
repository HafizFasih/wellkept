"use client";

import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { hold } from "@/lib/kept";

// The search box over the page, the same one in the Guide and on the dashboard: type, ↑ ↓, Enter opens.
// The page says what is found; this only shows it.
export type Hit = { key: string; title: ReactNode; more?: ReactNode; tag?: ReactNode; text?: ReactNode; href?: string; onPick?: () => void };
export type Found = {
  hits: Hit[];
  busy?: boolean; // an answer is still on its way: what is shown belongs to the words before
  message?: string; // in place of "Nothing matches"
  all?: { label: string; onPick: () => void }; // the last row: filter the page itself
};
const MOST = 20;

export function SearchDialog({ label, start = "", find, onType, onClose }: { label: string; start?: string; find: (q: string) => Found; onType?: (q: string) => void; onClose: () => void }) {
  const [q, setQ] = useState(start);
  const [at, setAt] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => { if (start) onType?.(start); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => hold.start(), []); // a background refresh waits: it would move the rows under your finger
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    input.current?.focus();
    input.current?.select();
    return () => before?.focus?.({ preventScroll: true });
  }, []);
  useEffect(() => {
    // In braces: newer Chrome returns a promise here, and React would call it as the clean-up.
    list.current?.querySelector(`[data-i="${at}"]`)?.scrollIntoView({ block: "nearest" });
  }, [at]);

  const found: Found = q.trim() ? find(q) : { hits: [] };
  const rows: Hit[] = found.hits.slice(0, MOST);
  if (found.all && rows.length) rows.push({ key: "all", title: found.all.label, onPick: found.all.onPick });
  const here = Math.min(at, rows.length - 1);

  const type = (text: string) => {
    setQ(text);
    setAt(0);
    onType?.(text);
  };
  const open = (h: Hit) => {
    onClose();
    if (h.onPick) h.onPick();
    else if (h.href) location.assign(h.href);
  };
  const click = (h: Hit) => (e: MouseEvent) => {
    if (h.href && (e.metaKey || e.ctrlKey || e.shiftKey || e.button)) return; // a new tab or window
    e.preventDefault();
    open(h);
  };
  const key = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Escape") (e.preventDefault(), e.stopPropagation(), onClose());
    if (e.key === "Tab") e.preventDefault(); // the arrows reach every row; the page behind stays behind
    if (e.key === "ArrowDown") (e.preventDefault(), setAt(Math.min(rows.length - 1, here + 1)));
    if (e.key === "ArrowUp") (e.preventDefault(), setAt(Math.max(0, here - 1)));
    if (e.key === "Enter" && rows[here] && !found.busy) (e.preventDefault(), open(rows[here]));
  };

  return (
    <div className="veil fixed inset-0 z-50 bg-scrim p-4 pt-[12vh]" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={label} className="pane fade-in mx-auto max-w-xl overflow-hidden rounded-xl border border-line bg-surface shadow-xl">
        <input
          ref={input}
          role="combobox"
          aria-expanded={rows.length > 0}
          aria-controls="search-rows"
          aria-activedescendant={rows[here] && `search-row-${here}`}
          autoComplete="off"
          value={q}
          onChange={(e) => type(e.target.value)}
          onKeyDown={key}
          placeholder={label}
          aria-label={label}
          className="w-full bg-transparent px-5 py-4 outline-none placeholder:text-muted"
        />
        {q.trim() && (
          <ul ref={list} id="search-rows" role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto border-t border-line p-2">
            {rows.map((h, i) => {
              const Row = h.href ? "a" : "button";
              return (
                <li key={h.key} data-i={i} role="presentation" className={h.key === "all" ? "mt-2 border-t border-line pt-2" : ""}>
                  <Row
                    id={`search-row-${i}`}
                    role="option"
                    aria-selected={i === here}
                    tabIndex={-1}
                    href={h.href}
                    onClick={click(h)}
                    onMouseMove={() => i !== here && setAt(i)}
                    className={`block w-full rounded-lg px-3 py-2 text-left ${i === here ? "bg-hover" : ""}`}
                  >
                    <span className="flex items-center gap-2 text-sm">
                      <span className={`min-w-0 truncate ${h.key === "all" ? "text-muted" : "font-medium"}`}>
                        {h.title}
                        {h.more && <span className="text-muted"> › {h.more}</span>}
                      </span>
                      {h.tag && <span className="ml-auto flex shrink-0 items-center gap-2 text-xs text-muted">{h.tag}</span>}
                    </span>
                    {h.text && <span className="block truncate text-sm text-muted">{h.text}</span>}
                  </Row>
                </li>
              );
            })}
            {!rows.length && (
              <li role="presentation" className="px-3 py-3 text-sm text-muted">
                {found.busy ? "Searching…" : (found.message ?? <>Nothing matches &ldquo;{q.trim()}&rdquo;. Try fewer words.</>)}
              </li>
            )}
          </ul>
        )}
      </div>
    </div>
  );
}
