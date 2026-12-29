"use client";

import { Logo } from "@/components/Logo";
import { useEffect, useRef, useState } from "react";
import { around, asset, find, guideHref, SITE, type GuidePage, type Section } from "@/lib/guide";
import { useTheme } from "@/lib/useTheme";
import { SearchDialog } from "@/components/SearchDialog";
import { OpenDashboard } from "./Buttons";

const Icon = ({ d }: { d: string }) => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={d} />
  </svg>
);
const FIND = "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4";
const quiet = "grid size-9 place-items-center rounded-lg text-muted hover:bg-hover hover:text-fg";

/** Only on the public docs site: the way to the code, where the dashboard's button is otherwise. */
const Code = ({ className }: { className: string }) => (
  <a href="https://github.com/HafizFasih/wellkept" className={className}>
    GitHub ↗
  </a>
);

export function PageList({ pages, slug }: { pages: GuidePage[]; slug: string }) {
  const nav = useRef<HTMLElement>(null);
  // The list can be longer than the window: show where you are, without moving the page itself.
  useEffect(() => {
    const here = nav.current?.querySelector("[aria-current]"), box = nav.current?.parentElement;
    if (!here || !box) return;
    const a = here.getBoundingClientRect(), b = box.getBoundingClientRect();
    if (a.bottom > b.bottom || a.top < b.top) box.scrollTop += a.top - b.top - b.height / 2;
  }, []);
  const link = (p: GuidePage) => (
    <a key={p.slug} href={guideHref(p.slug)} aria-current={p.slug === slug ? "page" : undefined} className={`block rounded-lg px-3 py-1.5 transition-colors duration-150 ${p.slug === slug ? "bg-accent-soft font-medium text-accent" : "text-muted hover:text-fg"}`}>
      {p.name}
    </a>
  );
  return (
    <nav ref={nav} aria-label="Pages" className="text-sm">
      {[...new Set(pages.map((p) => p.group))].map((group) => (
        <div key={group} className="mb-7">
          <p className="mb-1.5 px-3 font-medium">{group}</p>
          {pages.filter((p) => p.group === group && !p.sub).map(link)}
          {[...new Set(pages.filter((p) => p.group === group && p.sub).map((p) => p.sub))].map((sub) => (
            <details key={sub} open={pages.some((p) => p.slug === slug && p.group === group && p.sub === sub)} className="group/sub">
              <summary className="flex cursor-pointer list-none items-center gap-2 rounded-lg px-3 py-1.5 text-muted transition-colors duration-150 hover:text-fg [&::-webkit-details-marker]:hidden">
                <span className="flex-1">{sub}</span>
                <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="transition-transform duration-150 group-open/sub:rotate-90">
                  <path d="M9 6l6 6-6 6" />
                </svg>
              </summary>
              <div className="ml-3 border-l border-line pl-1">{pages.filter((p) => p.group === group && p.sub === sub).map(link)}</div>
            </details>
          ))}
        </div>
      ))}
    </nav>
  );
}

export function Header({ pages, slug, version }: { pages: GuidePage[]; slug: string; version: string }) {
  const page = pages.find((p) => p.slug === slug)!;
  const tabs = [...new Set(pages.map((p) => p.tab))];
  const first = (tab: string) => guideHref(pages.find((p) => p.tab === tab)!.slug);
  const { dark, toggle } = useTheme();
  const [searching, setSearching] = useState(false);
  const [menu, setMenu] = useState(false);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.ctrlKey || e.metaKey)) (e.preventDefault(), setSearching(true));
      if (e.key === "Escape") (setSearching(false), setMenu(false), setMore(false));
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);

  return (
    <header className="sticky top-0 z-30 bar border-b border-line bg-surface">
      <div className="mx-auto flex h-14 max-w-[88rem] items-center gap-4 px-5 min-[1000px]:px-10">
        <a href={guideHref("start")} className="flex items-center gap-2.5">
          <Logo height={22} />
          <span className="font-logo text-[17px] font-bold tracking-[-0.01em]">wellkept</span>
        </a>
        <span className="font-mono text-xs text-muted max-[480px]:hidden">v{version}</span>
        <button onClick={() => setSearching(true)} className="mx-auto flex w-full max-w-sm items-center gap-2 rounded-lg border border-line bg-bg px-3 py-1.5 text-left text-sm text-muted hover:border-line-strong max-[999px]:hidden">
          <Icon d={FIND} />
          <span className="flex-1">Search the guide</span>
          <kbd className="rounded border border-line px-1.5 font-mono text-[11px]">Ctrl K</kbd>
        </button>
        <div className="flex items-center gap-1 max-[999px]:ml-auto">
          <button onClick={() => setSearching(true)} aria-label="Search the guide" className={`${quiet} min-[1000px]:hidden`}>
            <Icon d={FIND} />
          </button>
          <button onClick={toggle} aria-label={dark ? "Light colours" : "Dark colours"} title={dark ? "Light colours" : "Dark colours"} className={quiet}>
            <Icon d={dark ? "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 3v1M12 20v1M3 12h1M20 12h1M5.6 5.600l.7.7M17.7 17.700l.7.7M5.6 18.400l.7-.7M17.7 6.300l.7-.7" : "M20 14.500A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.500z"} />
          </button>
          {SITE ? <Code className="ml-1 rounded-lg px-3 py-1.5 text-sm text-muted hover:bg-hover hover:text-fg max-[640px]:hidden" /> : <OpenDashboard className="ml-1 rounded-lg bg-fg px-3 py-1.5 text-sm font-medium text-bg hover:opacity-90 max-[640px]:hidden">Open dashboard</OpenDashboard>}
          <div className="relative min-[641px]:hidden">
            <button onClick={() => setMore(!more)} aria-expanded={more} aria-label="More" className={quiet}>
              <Icon d="M12 5v.01M12 12v.01M12 19v.01" />
            </button>
            {more && (
              <div className="pane absolute right-0 top-11 rounded-xl border border-line-strong bg-surface p-1.5 shadow-lg">
                {SITE ? <Code className="block whitespace-nowrap rounded-lg px-3 py-2 text-sm hover:bg-hover" /> : <OpenDashboard className="block whitespace-nowrap rounded-lg px-3 py-2 text-sm hover:bg-hover">Open dashboard</OpenDashboard>}
              </div>
            )}
          </div>
        </div>
      </div>
      <nav aria-label="Parts of the guide" className="mx-auto flex h-12 max-w-[88rem] gap-7 px-10 text-sm max-[999px]:hidden">
        {tabs.map((t) => (
          <a key={t} href={first(t)} aria-current={t === page.tab ? "true" : undefined} className={`flex items-center border-b-2 font-medium transition-colors duration-150 ${t === page.tab ? "border-accent" : "border-transparent text-muted hover:text-fg"}`}>
            {t}
          </a>
        ))}
      </nav>
      <button onClick={() => setMenu(!menu)} aria-expanded={menu} className="flex h-11 w-full items-center gap-3 border-t border-line px-5 text-left text-sm min-[1000px]:hidden">
        <Icon d={menu ? "M6 6l12 12M18 6 6 18" : "M4 7h16M4 12h16M4 17h16"} />
        <span className="truncate">
          <span className="text-muted">{page.group} › </span>
          {page.name}
        </span>
      </button>
      {menu && (
        <div className="max-h-[calc(100vh-6.5rem)] overflow-y-auto border-t border-line px-2 pt-4 min-[1000px]:hidden">
          <div className="mb-5 flex gap-2 px-3">
            {tabs.map((t) => (
              <a key={t} href={first(t)} className={`rounded-lg border px-3 py-1 text-sm ${t === page.tab ? "border-accent text-accent" : "border-line text-muted"}`}>
                {t}
              </a>
            ))}
          </div>
          <PageList pages={pages.filter((p) => p.tab === page.tab)} slug={slug} />
        </div>
      )}
      {searching && <Search onClose={() => setSearching(false)} />}
    </header>
  );
}

function Search({ onClose }: { onClose: () => void }) {
  const [all, setAll] = useState<Section[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    fetch(asset("/docs/search.json")).then((r) => (r.ok ? r.json() : Promise.reject())).then(setAll, () => setFailed(true));
  }, []);
  return (
    <SearchDialog
      label="Search the guide"
      onClose={onClose}
      find={(q) => ({
        busy: !all && !failed,
        message: failed ? SITE ? "The search couldn't be loaded. Try again in a moment." : "The search couldn't be loaded. Is wellkept still running?" : `Nothing in the guide matches “${q}”.`,
        hits: find(all ?? [], q).map((h) => ({ key: h.href, title: h.page, more: h.heading, text: around(h.text, q), href: h.href })),
      })}
    />
  );
}
