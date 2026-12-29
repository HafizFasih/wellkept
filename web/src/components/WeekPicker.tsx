"use client";

import { useEffect, useRef, useState } from "react";
import { monthOf, monthWeeks, step, weekName } from "@/lib/week";

const Arrow = ({ d }: { d: string }) => (
  <svg aria-hidden viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
    <path d={d} />
  </svg>
);
const LEFT = "m15 6-6 6 6 6";
const RIGHT = "m9 6 6 6-6 6";
const DOWN = "m6 9 6 6 6-6";
const STEP = "grid size-9 shrink-0 place-items-center rounded-lg text-muted transition-colors duration-150 enabled:hover:bg-hover enabled:hover:text-fg disabled:opacity-35";

const named = (day: string, o: Intl.DateTimeFormatOptions) => new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, { ...o, timeZone: "UTC" });

/** One week: the arrows go to the next one with chats, the button opens a calendar where a click picks a whole week.
 * `weeks`: the Mondays that can be picked, oldest first. `days`: the days with a dot. */
export function WeekPicker({ week, weeks, days, today, onPick }: { week: string; weeks: string[]; days: Set<string>; today: string; onPick: (week: string) => void }) {
  const [month, setMonth] = useState<string | null>(null); // the one shown; null: closed
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const open = month !== null;
  const thisWeek = weeks.at(-1)!;

  useEffect(() => {
    if (!open) return;
    (panel.current?.querySelector<HTMLElement>("[aria-pressed=true]:enabled") ?? panel.current)?.focus();
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setMonth(null);
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  useEffect(() => {
    // The arrow that was clicked is switched off at the last month, or its week is gone: the keys go on working.
    const at = document.activeElement;
    if (month && (!panel.current?.contains(at) || (at as HTMLButtonElement).disabled)) panel.current?.focus();
  }, [month]);

  const close = () => (setMonth(null), button.current?.focus());
  const pick = (w: string) => (onPick(w), close());
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") return void (e.preventDefault(), close());
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const all = [...panel.current!.querySelectorAll<HTMLElement>("[data-week]:enabled")];
    const at = all.indexOf(document.activeElement as HTMLElement);
    all[at < 0 ? 0 : Math.min(all.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))]?.focus();
  };

  const go = (by: 1 | -1) => {
    const to = step(weeks, week, by);
    return <button onClick={() => to && onPick(to)} disabled={!to} aria-label={by < 0 ? "Earlier week" : "Later week"} title={by < 0 ? "Earlier week" : "Later week"} className={STEP}><Arrow d={by < 0 ? LEFT : RIGHT} /></button>;
  };
  const shift = (by: 1 | -1) => {
    const to = monthOf(month!, by);
    const none = by < 0 ? to < weeks[0].slice(0, 7) : to > today.slice(0, 7);
    return <button onClick={() => setMonth(to)} disabled={none} aria-label={by < 0 ? "Month before" : "Month after"} className={STEP}><Arrow d={by < 0 ? LEFT : RIGHT} /></button>;
  };

  return (
    <div ref={box} className="relative flex items-center gap-1 text-sm max-sm:w-full">
      {go(-1)}
      <button
        ref={button}
        onClick={() => setMonth(open ? null : week.slice(0, 7))}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Week: ${weekName(week, today)}`}
        className={`flex min-w-[11rem] items-center justify-between gap-2 rounded-lg border bg-surface px-3 py-2 transition-colors duration-150 hover:border-line-strong max-sm:flex-1 ${open ? "border-accent" : "border-line"}`}
      >
        <span className="tabular-nums">{weekName(week, today)}</span>
        <span className="text-muted"><Arrow d={DOWN} /></span>
      </button>
      {go(1)}

      {open && (
        <div ref={panel} role="dialog" aria-label="Pick a week" tabIndex={-1} onKeyDown={keys} className="pane toast-in absolute right-0 top-full z-40 mt-1.5 w-[20rem] rounded-xl border border-line-strong bg-surface p-3 shadow-[0_16px_40px_-16px_rgb(0_0_0/0.35)] outline-none max-sm:w-full">
          <div className="flex items-center justify-between">
            {shift(-1)}
            <p className="font-medium" aria-live="polite">{named(`${month}-01`, { month: "long", year: "numeric" })}</p>
            {shift(1)}
          </div>
          <div aria-hidden className="mt-2 grid grid-cols-7 text-center text-xs text-muted">
            {monthWeeks(month)[0].map((d) => <span key={d} className="py-1">{named(d, { weekday: "short" }).slice(0, 2)}</span>)}
          </div>
          {monthWeeks(month).map((w) => (
            <button
              key={w[0]}
              data-week
              onClick={() => pick(w[0])}
              disabled={!weeks.includes(w[0])}
              aria-pressed={w[0] === week}
              aria-label={weekName(w[0], today)}
              className={`grid w-full grid-cols-7 rounded-lg text-center tabular-nums transition-colors duration-150 disabled:opacity-40 ${w[0] === week ? "bg-fg text-bg" : "enabled:hover:bg-hover"}`}
            >
              {w.map((d) => (
                <span key={d} className={`relative py-2 ${d.startsWith(month) ? "" : "opacity-50"} ${d === today ? "font-bold" : ""}`}>
                  {Number(d.slice(8))}
                  {days.has(d) && <span className="absolute inset-x-0 bottom-1 mx-auto size-1 rounded-full bg-current" />}
                </span>
              ))}
            </button>
          ))}
          <div className="mt-2 flex items-center justify-between gap-3 border-t border-line pt-2.5 text-xs text-muted">
            <span className="flex items-center gap-1.5"><span className="size-1 rounded-full bg-current" />You used Claude</span>
            {week !== thisWeek && <button onClick={() => pick(thisWeek)} className="text-sm underline decoration-line-strong underline-offset-4 hover:text-fg">This week</button>}
          </div>
        </div>
      )}
    </div>
  );
}
