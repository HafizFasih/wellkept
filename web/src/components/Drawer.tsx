"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { hold } from "@/lib/kept";

/** The frame of everything that opens from the right: Esc, a click beside it or the cross closes it, Tab stays
 * inside, and the focus goes back to where it was. `about`: what it shows; when that changes it starts at the top. */
export function Drawer({ title, sub, about, footer, onArrow, onClose, children }: { title: ReactNode; sub?: ReactNode; about?: string; footer?: ReactNode; onArrow?: (by: 1 | -1) => void; onClose: () => void; children: ReactNode }) {
  const [shown, setShown] = useState(false); // slides in
  const box = useRef<HTMLDivElement>(null);
  const scroll = useRef<HTMLDivElement>(null);

  useEffect(() => hold.start(), []); // a background refresh waits
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const frame = requestAnimationFrame(() => setShown(true));
    return () => {
      cancelAnimationFrame(frame);
      before?.focus?.({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    scroll.current?.focus({ preventScroll: true }); // the button that has it may go with the old content, and the keys with it
    scroll.current?.scrollTo(0, 0);
  }, [about]);

  const key = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") (e.preventDefault(), onClose());
    if (onArrow && e.key === "ArrowDown") (e.preventDefault(), onArrow(1));
    if (onArrow && e.key === "ArrowUp") (e.preventDefault(), onArrow(-1));
    if (e.key !== "Tab") return;
    const all = [...box.current!.querySelectorAll<HTMLElement>("a[href], button")]; // Tab stays inside
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (at < 0 || at === (e.shiftKey ? 0 : all.length - 1)) (e.preventDefault(), (e.shiftKey ? all.at(-1) : all[0])?.focus());
  };

  return createPortal(
    <div className="veil fixed inset-0 z-50 bg-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-title"
        tabIndex={-1}
        onKeyDown={key}
        className={`drawer absolute inset-y-0 right-0 flex w-[30rem] max-w-full flex-col border-l border-line bg-surface text-fg shadow-xl outline-none max-[640px]:w-full max-[640px]:border-l-0 ${shown ? "" : "translate-x-full opacity-0"}`}
      >
        <header className="flex items-start gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0 flex-1">
            <h2 id="drawer-title">{title}</h2>
            {sub}
          </div>
          <button onClick={onClose} aria-label="Close" title="Close" className="grid size-9 shrink-0 place-items-center rounded-lg text-muted hover:bg-hover hover:text-fg">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
              <path d="M5 5l14 14M19 5L5 19" />
            </svg>
          </button>
        </header>
        <div ref={scroll} tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto overscroll-contain text-[15px] leading-relaxed outline-none" aria-live="polite">
          {children}
        </div>
        {footer && <footer className="border-t border-line px-5 py-3">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}
