"use client";

import { useEffect, useState } from "react";
import type { HomeInfo } from "@/lib/api";
import { SearchDialog, type Found } from "@/components/SearchDialog";
import { LiveBell } from "@/components/LiveBell";
import { guideFor } from "@/lib/guide";
import { stoppedNote, updated as ago, type StoppedDistro } from "@/lib/kept";
import { opensSearch } from "@/lib/search";
import { GUIDE, toGuide } from "@/lib/tabs";
import type { Updated } from "@/lib/useKept";
import { useTheme } from "@/lib/useTheme";

const HOMES = "wk-homes"; // the last answer, so the bar has its switch at once and the page doesn't move when the data comes

type Props = {
  section: string;
  sub?: string;
  homes?: Pick<HomeInfo, "id" | "label">[];
  home?: string;
  onHome?: (id: string) => void; // left out: the page always shows both homes, so no switch
  q?: string; // the words the page itself is filtered by
  onQ?: (q: string) => void;
  find?: (q: string) => Found; // what the search box shows; left out: the page has nothing to search
  onType?: (q: string) => void; // for a search that asks the server
  placeholder?: string;
  onReload: () => void;
  updated?: Updated | null; // pages that show the server's last result first
  stopped?: StoppedDistro[]; // WSL distros that can't be read now
};

// "Updated 12 s ago", "Checking…" or "12 s ago · couldn't refresh": never much longer than the first, so the
// bar stays in one row. Not announced to screen readers: it changes all the time.
function UpdatedAgo({ at, checking, failed }: Updated) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 5000);
    return () => clearInterval(t);
  }, []);
  return (
    <span className="whitespace-nowrap px-1 text-right text-xs tabular-nums text-muted sm:min-w-29">
      <span className={checking ? "sm:hidden" : ""}>
        {!failed && <span className="hidden sm:inline">Updated </span>}
        {ago((Date.now() - at) / 1000)}
        {failed && <span className="hidden sm:inline"> · couldn&apos;t refresh</span>}
      </span>
      {checking && <span className="hidden sm:inline">Checking…</span>}
    </span>
  );
}

// Shared top bar: breadcrumb, WSL/Windows switcher, search (/ or Ctrl+K), reload, theme, open chats.
export function TopBar({ section, sub, homes = [], home, onHome, q, onQ, find, onType, placeholder, onReload, updated, stopped }: Props) {
  const [searching, setSearching] = useState(false);
  const canSearch = !!(placeholder && find);
  const { dark, toggle } = useTheme();

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = !!(e.target as HTMLElement).closest?.("input, textarea, select, [contenteditable]");
      if (!canSearch || !opensSearch(e, typing, !!document.querySelector("[aria-modal=true]"))) return;
      e.preventDefault();
      setSearching(true);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [canSearch]);

  const [last, setLast] = useState<Pick<HomeInfo, "id" | "label">[]>([]);
  useEffect(() => {
    if (homes.length) localStorage.setItem(HOMES, JSON.stringify(homes.map(({ id, label }) => ({ id, label }))));
  }, [homes]);
  useEffect(() => {
    try {
      const had: unknown = JSON.parse(localStorage.getItem(HOMES) ?? "[]");
      if (Array.isArray(had)) setLast(had.filter((h) => typeof h?.id === "string" && typeof h?.label === "string"));
    } catch {} // only a convenience
  }, []);

  const options = [
    { id: "all", label: "Both" },
    ...[...(homes.length ? homes : last)].sort((a, b) => Number(a.id === "windows") - Number(b.id === "windows")).map((h) => ({ id: h.id, label: h.id === "windows" ? "Windows" : h.id.startsWith("wsl") ? "WSL" : h.label })),
  ];

  const note = stoppedNote(stopped, Date.now());

  return (
    <>
    <header className="sticky top-0 z-30 bar flex min-h-14 items-center gap-3 border-b border-line bg-surface px-5 py-2">
      <p className="hidden min-w-0 truncate text-sm md:block">
        <span className="font-medium">{section}</span>
        {sub && <span className="text-muted"> / {sub}</span>}
      </p>
      <div className="ml-auto flex flex-wrap items-center justify-end gap-x-2 gap-y-1 lg:flex-1 lg:flex-nowrap">
        {onHome && <div role="radiogroup" aria-label="Which home" className="flex rounded-lg border border-line bg-bg p-0.5 text-sm">
          {options.map((o) => (
            <button
              key={o.id}
              role="radio"
              aria-checked={home === o.id}
              onClick={() => onHome(o.id)}
              className={`rounded-md px-3 py-1 transition-colors duration-150 ${home === o.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}
            >
              {o.label}
            </button>
          ))}
        </div>}
        {placeholder && find && (
        <>
          <div className="relative hidden w-56 sm:block lg:w-auto lg:min-w-24 lg:max-w-56 lg:contain-inline-size lg:flex-1">
            <button
              onClick={() => setSearching(true)}
              title={placeholder}
              className={`block w-full truncate rounded-lg border border-line bg-bg py-1.5 pl-3 pr-9 text-left text-sm hover:border-line-strong ${q ? "" : "text-muted"}`}
            >
              {q || placeholder}
            </button>
            {q ? (
              <button onClick={() => onQ?.("")} aria-label="Clear search" title="Clear search" className="absolute right-1 top-1/2 grid size-7 -translate-y-1/2 place-items-center rounded-md text-muted hover:bg-hover hover:text-fg">
                ✕
              </button>
            ) : (
              <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-line px-1.5 font-mono text-[11px] text-muted">/</kbd>
            )}
          </div>
          <button onClick={() => setSearching(true)} aria-label={placeholder} className="grid size-9 place-items-center rounded-lg text-muted hover:bg-hover hover:text-fg sm:hidden">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
              <path d="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4" />
            </svg>
          </button>
          {q && (
            <button onClick={() => onQ?.("")} aria-label={`Clear search: ${q}`} className="flex max-w-32 items-center gap-1.5 rounded-lg border border-line px-2 py-1 text-sm sm:hidden">
              <span className="truncate">{q}</span> <span className="text-muted">✕</span>
            </button>
          )}
        </>
        )}
        {updated && <UpdatedAgo {...updated} />}
        <button onClick={onReload} className="whitespace-nowrap rounded-lg px-3 py-1.5 text-sm text-muted hover:bg-hover hover:text-fg">
          Read again
        </button>
        <button
          onClick={toggle}
          aria-label={dark ? "Light colours" : "Dark colours"}
          title={dark ? "Light colours" : "Dark colours"}
          className="grid size-9 place-items-center rounded-lg text-muted hover:bg-hover hover:text-fg"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <path d={dark ? "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 3v1M12 20v1M3 12h1M20 12h1M5.6 5.600l.7.7M17.7 17.700l.7.7M5.6 18.400l.7-.7M17.7 6.300l.7-.7" : "M20 14.500A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.500z"} />
          </svg>
        </button>
        <a href={guideFor(section, sub)} target={GUIDE} onClick={toGuide} aria-label="Guide to this page" title="Guide to this page" className="rounded-lg px-2.5 py-1.5 text-sm text-muted hover:bg-hover hover:text-fg">
          ?
        </a>
        <LiveBell />
      </div>
    </header>
    {searching && find && placeholder && <SearchDialog label={placeholder} start={q} find={find} onType={onType} onClose={() => setSearching(false)} />}
    {note && <p role="status" className="border-b border-line bg-surface px-5 py-1.5 text-right text-xs text-muted">{note}</p>}
    </>
  );
}
