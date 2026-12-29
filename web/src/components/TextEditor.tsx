"use client";

import { useEffect, useRef } from "react";

// A plain-text editor with line numbers that stay right when long lines wrap.
// How: a hidden copy of the text, one row per line, sets each row's height; the textarea sits on
// top with the same font and width, so its wrapped lines line up with the numbered rows.

const TAB = "  ";

export function TextEditor({ value, onChange, onSave, label }: { value: string; onChange: (v: string) => void; onSave: () => void; label: string }) {
  const area = useRef<HTMLTextAreaElement>(null);
  const lines = value.split("\n");

  useEffect(() => {
    area.current?.focus({ preventScroll: true });
  }, []);

  const keys = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      onSave();
      return;
    }
    if (e.key !== "Tab" || e.ctrlKey || e.altKey || e.metaKey) return;
    // Tab indents with two spaces (Shift+Tab removes them) instead of leaving the box.
    e.preventDefault();
    const t = e.currentTarget;
    const { selectionStart: a, selectionEnd: b } = t;
    const start = value.lastIndexOf("\n", a - 1) + 1;
    if (e.shiftKey) {
      const cut = value.startsWith(TAB, start) ? TAB.length : value[start] === " " ? 1 : 0;
      if (!cut) return;
      onChange(value.slice(0, start) + value.slice(start + cut));
      requestAnimationFrame(() => t.setSelectionRange(Math.max(start, a - cut), Math.max(start, b - cut)));
    } else {
      onChange(value.slice(0, a) + TAB + value.slice(b));
      requestAnimationFrame(() => t.setSelectionRange(a + TAB.length, a + TAB.length));
    }
  };

  const text = "whitespace-pre-wrap break-words font-mono text-[13.5px] leading-[1.7]";
  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface focus-within:border-line-strong">
      <div className="relative grid grid-cols-[3.25rem_1fr] py-4">
        <div aria-hidden="true" className="contents">
          {lines.map((ln, i) => (
            <div key={i} className="contents">
              <span className="select-none pr-3 text-right font-mono text-[12px] leading-[calc(13.5px*1.7)] text-muted/60">{i + 1}</span>
              <span className={`invisible pr-5 ${text}`}>{ln || " "}</span>
            </div>
          ))}
        </div>
        <textarea
          ref={area}
          aria-label={label}
          value={value}
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={keys}
          className={`absolute inset-y-4 left-[3.25rem] right-0 resize-none overflow-hidden bg-transparent pr-5 caret-accent outline-none ${text}`}
        />
      </div>
    </div>
  );
}
