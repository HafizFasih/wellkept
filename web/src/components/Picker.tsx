"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";

// A filter dropdown we draw ourselves (the browser's own list can't be styled): rows with a name,
// a grey detail line and a count, optional group headings, and a box to type and narrow the list.

export type PickerOption = { value: string; label: string; detail?: string; count?: number; noun?: string; group?: string; mono?: boolean };

type Props = {
  label: string;
  value: string;
  options: PickerOption[];
  anyLabel: string; // the "no filter" row, e.g. "All projects"
  noun: string; // for the filter box and empty state, e.g. "projects"
  onChange: (v: string) => void;
};

const Chevron = () => (
  <svg aria-hidden viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0 text-muted">
    <path d="m6 9 6 6 6-6" />
  </svg>
);
const Check = () => (
  <svg aria-hidden viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
    <path d="M20 6 9 17l-5-5" />
  </svg>
);

export function Picker({ label, value, options, anyLabel, noun, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = options.filter((o) => words.every((w) => `${o.label} ${o.detail ?? ""}`.toLowerCase().includes(w)));
    return [{ value: "", label: anyLabel } as PickerOption, ...hits];
  }, [options, q, anyLabel]);
  const current = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  useEffect(() => setActive(0), [q]);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const show = () => {
    setQ("");
    setActive(Math.max(0, shown.findIndex((o) => o.value === value)));
    setOpen(true);
  };
  const pick = (v: string) => {
    onChange(v);
    setOpen(false);
    button.current?.focus();
  };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") (e.preventDefault(), setActive((i) => Math.min(shown.length - 1, i + 1)));
    else if (e.key === "ArrowUp") (e.preventDefault(), setActive((i) => Math.max(0, i - 1)));
    else if (e.key === "Enter") (e.preventDefault(), shown[active] && pick(shown[active].value));
    else if (e.key === "Escape") (e.preventDefault(), setOpen(false), button.current?.focus());
  };

  return (
    <div ref={box} className="relative flex flex-col gap-1">
      <span className="text-muted">{label}</span>
      <button
        ref={button}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={(e) => (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") && !open && (e.preventDefault(), show())}
        className={`flex w-[17rem] items-center gap-2 rounded-lg border bg-surface px-3 py-2 text-left transition-colors duration-150 hover:border-line-strong ${open ? "border-accent" : "border-line"}`}
      >
        <span className={`min-w-0 flex-1 truncate ${current?.mono ? "font-mono text-[13px]" : ""}`}>{current?.label ?? anyLabel}</span>
        <Chevron />
      </button>

      {open && (
        <div className="pane toast-in absolute left-0 top-full z-40 mt-1.5 w-[24rem] max-[760px]:w-full overflow-hidden rounded-xl border border-line-strong bg-surface shadow-[0_16px_40px_-16px_rgb(0_0_0/0.35)]">
          <div className="border-b border-line p-2">
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={keys}
              placeholder={`Filter ${options.length} ${noun}`}
              aria-controls={id}
              className="w-full rounded-md bg-bg px-2.5 py-1.5 text-sm outline-none placeholder:text-muted focus:ring-1 focus:ring-line-strong"
            />
          </div>
          <ul ref={list} id={id} role="listbox" aria-label={label} className="max-h-[22rem] overflow-y-auto py-1">
            {shown.map((o, i) => {
              const heading = o.group && o.group !== shown[i - 1]?.group;
              const selected = o.value === value;
              return (
                <li key={`${o.group ?? ""}${o.value}${i}`} role="presentation">
                  {heading && <p className="px-3 pb-1 pt-3 text-xs font-medium text-muted">{o.group}</p>}
                  <div
                    role="option"
                    aria-selected={selected}
                    data-i={i}
                    onMouseEnter={() => setActive(i)}
                    onMouseDown={(e) => (e.preventDefault(), pick(o.value))}
                    className={`mx-1 flex cursor-pointer items-center gap-3 rounded-lg px-2.5 py-2 ${i === active ? "bg-hover" : ""}`}
                  >
                    <span className="min-w-0 flex-1">
                      <span className={`block truncate ${o.mono ? "font-mono text-[13px]" : ""} ${selected ? "font-medium" : ""}`}>{o.label}</span>
                      {o.detail && <span className="block truncate font-mono text-xs text-muted">{o.detail}</span>}
                    </span>
                    {o.count !== undefined && (
                      <span className="shrink-0 text-xs tabular-nums text-muted">
                        {o.count} {o.count === 1 ? (o.noun ?? "chats").replace(/s$/, "") : (o.noun ?? "chats")}
                      </span>
                    )}
                    <span className={`w-[15px] ${selected ? "text-fg" : "invisible"}`}>
                      <Check />
                    </span>
                  </div>
                </li>
              );
            })}
            {shown.length === 1 && q && <li className="px-4 py-3 text-sm text-muted">No {noun} match &ldquo;{q}&rdquo;.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
