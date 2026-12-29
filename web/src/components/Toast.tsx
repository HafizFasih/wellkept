"use client";

import { useEffect, useState } from "react";

// Short messages about an action (a click that failed, a copy that worked). Fixed to the corner
// so they're seen wherever the page is scrolled; each closes itself after a few seconds.

type Toast = { id: number; text: string; kind: "error" | "info" };
let next = 0;
const listeners = new Set<(t: Toast) => void>();

export function toast(text: string, kind: Toast["kind"] = "error") {
  const t = { id: ++next, text, kind };
  listeners.forEach((l) => l(t));
}

export function Toaster() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(() => {
    const add = (t: Toast) => {
      setItems((xs) => [...xs.slice(-2), t]); // at most 3 at once
      setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== t.id)), 6000);
    };
    listeners.add(add);
    return () => void listeners.delete(add);
  }, []);
  return (
    <div aria-live="polite" className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-[min(24rem,calc(100vw-2.5rem))] flex-col gap-2">
      {items.map((t) => (
        <div
          key={t.id}
          role={t.kind === "error" ? "alert" : "status"}
          className={`toast-in pointer-events-auto flex items-start gap-3 rounded-xl border px-4 py-3 text-sm shadow-[0_10px_30px_-12px_rgb(0_0_0/0.35)] ${
            t.kind === "error" ? "border-bad/30 bg-bad-soft text-bad" : "border-line-strong bg-surface text-fg"
          }`}
        >
          <p className="flex-1">{t.text}</p>
          <button aria-label="Close" onClick={() => setItems((xs) => xs.filter((x) => x.id !== t.id))} className="-mr-1 rounded px-1 leading-5 opacity-70 hover:opacity-100">
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
