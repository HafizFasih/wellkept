"use client";

import { useEffect, useState } from "react";

// A strip of ticks on the right edge, one per turn on screen (like a document outline). Pointing at a tick
// shows that message's first line beside it; clicking jumps there. The turn on screen is highlighted,
// and turns with a compaction are in the accent colour.

export function Outline({ turns, onJump }: { turns: { index: number; title: string; compacted?: boolean }[]; onJump: (turn: number) => void }) {
  const [active, setActive] = useState(0);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    let frame = 0;
    const look = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        // The last turn whose top has passed under the sticky header.
        let seen: number | null = null;
        for (const el of document.querySelectorAll<HTMLElement>("[data-turn]")) {
          if (el.getBoundingClientRect().top < 140) seen = Number(el.dataset.turn);
          else break;
        }
        const first = document.querySelector<HTMLElement>("[data-turn]");
        setActive(seen ?? (first ? Number(first.dataset.turn) : 0));
      });
    };
    look();
    addEventListener("scroll", look, { passive: true });
    const mo = new MutationObserver(look);
    mo.observe(document.body, { childList: true, subtree: true });
    return () => (removeEventListener("scroll", look), mo.disconnect(), cancelAnimationFrame(frame));
  }, []);

  if (turns.length < 2) return null;
  const ticks = turns;
  const near = (i: number) => i === active;
  const label = (t: { index: number; title: string }) => t.title || "Before your first message";

  // Pointing at a tick magnifies it and its neighbours and shows only that turn's title beside it.
  const width = (k: number) => {
    if (hover === null) return near(ticks[k].index) ? 20 : 12;
    const d = Math.abs(k - hover);
    return d === 0 ? 34 : d === 1 ? 24 : d === 2 ? 17 : 12;
  };

  return (
    <nav aria-label="Jump to a message" className="fixed right-3 top-1/2 z-20 hidden -translate-y-1/2 xl:block" onMouseLeave={() => setHover(null)}>
      <ol className="flex flex-col items-end py-2">
        {ticks.map((t, k) => (
          <li key={t.index} className="relative">
            <button
              onMouseEnter={() => setHover(k)}
              onFocus={() => setHover(k)}
              onBlur={() => setHover(null)}
              onClick={() => onJump(t.index)}
              aria-label={label(t) + (t.compacted ? ", compacted here" : "")}
              aria-current={near(t.index) || undefined}
              className="flex h-4 w-12 items-center justify-end pr-1 outline-none"
            >
              <span
                style={{ width: width(k) }}
                className={`block rounded-full transition-all duration-150 ease-out ${
                  hover === k ? "h-[3px] bg-accent" : near(t.index) ? "h-[2px] bg-fg" : t.compacted ? "h-[2px] bg-accent" : "h-[2px] bg-line-strong"
                }`}
              />
            </button>
            {hover === k && (
              <span className="pointer-events-none absolute right-full top-1/2 mr-2 max-w-xs -translate-y-1/2 truncate whitespace-nowrap rounded-lg border border-line bg-surface px-3 py-1.5 text-[13px] text-fg shadow-md">
                {label(t)}
                {t.compacted && <span className="text-muted"> · compacted here</span>}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
