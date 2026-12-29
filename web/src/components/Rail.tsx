"use client";

import { Logo } from "@/components/Logo";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { DASHBOARD, GUIDE, toGuide } from "@/lib/tabs";

// Side navigation (Supabase-like). Closed: a slim icon rail, names show as tooltips.
// Open: a wider panel with labels. The toggle at the bottom switches; the choice is remembered.
// On a detail page (a chat, a note, global instructions) it starts closed to give the page room;
// opening it there lasts for that page only and doesn't change the remembered choice.

const NAV: { id: string; label: string; href: string; d: string; tab?: string }[] = [
  { id: "overview", label: "Overview", href: "/", d: "M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z" },
  { id: "inventory", label: "Inventory", href: "/inventory/", d: "M4 5h16M4 12h16M4 19h10" },
  { id: "memory", label: "Memory", href: "/memory/", d: "M12 3a6 6 0 0 0-6 6c0 2.5 1.5 3.5 2 5v2h8v-2c.5-1.5 2-2.5 2-5a6 6 0 0 0-6-6zM9 20h6" },
  { id: "chats", label: "Chats", href: "/chats/", d: "M4 5h16v11H9l-5 4z" },
  { id: "usage", label: "Usage", href: "/usage/", d: "M5 20v-8M12 20V4M19 20v-5" },
  { id: "retention", label: "Retention", href: "/retention/", d: "M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9s8 4 8 9" },
  { id: "versions", label: "Versions", href: "/versions/", d: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2" },
  { id: "sync", label: "Sync", href: "/sync/", d: "M4 9h15l-4-4M20 15H5l4 4" }, // only with a WSL and a Windows home
  { id: "trash", label: "Trash", href: "/trash/", d: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5" },
  { id: "settings", label: "Settings", href: "/settings/", d: "M4 7h9M17 7h3M15 5v4M4 12h3M11 12h9M9 10v4M4 17h9M17 17h3M15 15v4" },
  { id: "guide", label: "Guide", href: "/docs/", tab: GUIDE, d: "M12 6v14M12 6c-2-1.5-5-2-9-2v14c4 0 7 .5 9 2 2-1.5 5-2 9-2V4c-4 0-7 .5-9 2z" }, // a site of its own, in its own tab
];

const KEY = "wk-rail-open";
const PAIR = "wk-pair"; // the last answer, so the menu doesn't jump on every page

function Svg({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0">
      <path d={d} />
    </svg>
  );
}

export function Rail({ active, detail = false }: { active: string; detail?: boolean }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(!detail && localStorage.getItem(KEY) === "1");
  }, [detail]);
  useEffect(() => {
    window.name = DASHBOARD; // the Guide's "Open …" buttons find this tab by its name
  }, []);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => void list.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" }), []); // in a low window
  const [pair, setPair] = useState(active === "sync");
  useEffect(() => {
    if (localStorage.getItem(PAIR) === "1") setPair(true);
    api.syncPair().then(
      (r) => {
        localStorage.setItem(PAIR, r.pair ? "1" : "0");
        setPair(r.pair || active === "sync");
      },
      () => {},
    );
  }, [active]);
  const toggle = () => {
    if (!detail) localStorage.setItem(KEY, open ? "0" : "1");
    setOpen(!open);
  };

  return (
    <nav
      aria-label="Sections"
      className={`bar sticky top-0 flex h-screen shrink-0 flex-col gap-1 overflow-hidden border-r border-line bg-surface px-2 py-3 transition-[width] duration-200 ease-out motion-reduce:transition-none ${open ? "w-52" : "w-14"}`}
    >
      {/* Open: in line with the icons below. Closed: it needs the whole width. */}
      <div className={`mb-4 flex h-9 shrink-0 items-center gap-2.5 transition-[padding] duration-200 ease-out motion-reduce:transition-none ${open ? "pl-3" : ""}`}>
        <Logo height={17} short={!open} />
        <span className={`whitespace-nowrap font-logo text-[17px] font-bold tracking-[-0.01em] transition-opacity duration-150 ${open ? "opacity-100" : "opacity-0"}`}>wellkept</span>
      </div>
      {/* Scrolls in a low window. Its scrollbar has a place in the edge, so the icons never move. */}
      <div ref={list} className="-mx-2 -my-1 flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto overflow-x-hidden py-1 pl-2 [scrollbar-gutter:stable] [&::-webkit-scrollbar]:w-2">
      {NAV.filter((n) => pair || n.id !== "sync").map((n) => {
        const on = n.id === active;
        return (
          <span key={n.id}>
            <a
              href={n.href}
              target={n.tab}
              onClick={n.tab ? toGuide : undefined}
              aria-current={on ? "page" : undefined}
              title={open ? undefined : n.label}
              className={`flex h-10 shrink-0 items-center gap-3 rounded-lg px-2.5 transition-colors duration-150 ${on ? "bg-accent-soft text-accent" : "text-muted hover:bg-hover hover:text-fg"}`}
            >
              <Svg d={n.d} />
              <span className={`whitespace-nowrap text-sm ${open ? "" : "sr-only"}`}>{n.label}</span>
            </a>
          </span>
        );
      })}
      </div>
      <button
        onClick={toggle}
        aria-expanded={open}
        title={open ? "Close sidebar" : "Open sidebar"}
        className="mt-1 flex h-10 shrink-0 items-center gap-3 rounded-lg px-2.5 text-muted transition-colors duration-150 hover:bg-hover hover:text-fg"
      >
        <Svg d={open ? "M4 4h16v16H4zM9 4v16M16 9l-3 3 3 3" : "M4 4h16v16H4zM9 4v16M13 9l3 3-3 3"} />
        <span className={`whitespace-nowrap text-sm ${open ? "" : "sr-only"}`}>{open ? "Close sidebar" : "Open sidebar"}</span>
      </button>
    </nav>
  );
}
