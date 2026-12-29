"use client";

import { createContext, useContext, useEffect, useId, useState, type ReactNode } from "react";

// Each Tab tells its Tabs that it is there; the first one is open until another is picked.
const Picked = createContext<{ open: string; add: (title: string) => void; id: string }>({ open: "", add: () => {}, id: "" });

export function Tabs({ children }: { children: ReactNode }) {
  const [titles, setTitles] = useState<string[]>([]);
  const [picked, setPicked] = useState("");
  const [add] = useState(() => (title: string) => setTitles((all) => (all.includes(title) ? all : [...all, title])));
  const id = useId();
  const open = picked || titles[0] || "";
  const move = (by: number) => {
    const to = titles[(titles.indexOf(open) + by + titles.length) % titles.length];
    setPicked(to);
    document.getElementById(`${id}${to}`)?.focus();
  };
  return (
    <div className="docs-tabs">
      <div role="tablist" className="flex min-h-10 gap-6 border-b border-line" onKeyDown={(e) => (e.key === "ArrowRight" ? move(1) : e.key === "ArrowLeft" && move(-1))}>
        {titles.map((t) => (
          <button key={t} id={`${id}${t}`} role="tab" aria-selected={t === open} aria-controls={`${id}${t}-text`} tabIndex={t === open ? 0 : -1} onClick={() => setPicked(t)} className={`-mb-px border-b-2 py-2 text-sm font-medium transition-colors duration-150 ${t === open ? "border-accent text-accent" : "border-transparent text-muted hover:text-fg"}`}>
            {t}
          </button>
        ))}
      </div>
      <Picked.Provider value={{ open, add, id }}>{children}</Picked.Provider>
    </div>
  );
}

export function Tab({ title, children }: { title: string; children: ReactNode }) {
  const { open, add, id } = useContext(Picked);
  useEffect(() => add(title), [add, title]);
  return (
    <div role="tabpanel" id={`${id}${title}-text`} aria-labelledby={`${id}${title}`} hidden={open !== title} className="pt-3">
      {children}
    </div>
  );
}
