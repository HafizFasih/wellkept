"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { afterMiss, ago, bellLabel, bellText, needsYou, says, SOON_COPIES, soonText, tab, untestedNote, type LiveChat } from "@/lib/live";
import { HomeTag } from "@/components/HomeTag";

// Every open Claude Code chat behind one bell. While chats wait for you it widens to say how many,
// and so does the tab's title (so it keeps looking while the tab is hidden). It counts both homes whatever the page's WSL/Windows switch says, so none is missed. It only reads.

const EVERY = 3000;
const DOT: Record<string, string> = { waiting: "bg-warn", dialog: "border border-warn", working: "bg-work", done: "bg-ok", idle: "bg-line-strong", unknown: "border border-line-strong" };

export function LiveBell() {
  const [chats, setChats] = useState<LiveChat[] | null>(null); // null: can't tell right now
  const [top, setTop] = useState<number | null>(null); // where the open list starts; null: closed
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const open = top !== null;

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let over = false;
    let asking = false;
    let misses = 0;
    const look = async () => {
      if (asking) return;
      asking = true;
      clearTimeout(timer);
      let again = true;
      try {
        const r = await api.live();
        misses = 0;
        if (over) return;
        setChats(r.ready ? r.chats : null);
      } catch (e) {
        misses++;
        again = !(e instanceof ApiError && (e.kind === "bad-key" || e.kind === "no-key"));
        if (!over) setChats((x) => afterMiss(x, misses, !again));
      }
      asking = false;
      if (!over && again) timer = setTimeout(look, EVERY);
    };
    const seen = () => {
      if (!document.hidden) look();
    };
    look();
    document.addEventListener("visibilitychange", seen);
    return () => {
      over = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", seen);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setTop(null);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setTop(null);
      button.current?.focus();
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const list = chats ?? [];
  const waiting = needsYou(list);
  const text = bellText(list);
  useEffect(() => {
    tab.waiting(waiting);
    return () => tab.waiting(0);
  }, [waiting]);
  const note = untestedNote(list);
  return (
    <div ref={box} className="shrink-0">
      <button
        ref={button}
        onClick={() => setTop(open ? null : button.current!.getBoundingClientRect().bottom + 8)}
        aria-expanded={open}
        aria-label={bellLabel(list)}
        title={bellLabel(list)}
        className={`flex h-9 items-center justify-center gap-2 rounded-lg transition-colors duration-150 ${text ? "whitespace-nowrap bg-accent px-3 text-sm font-medium text-bg hover:bg-accent/90" : `w-9 hover:bg-hover hover:text-fg ${open ? "bg-hover text-fg" : "text-muted"}`}`}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {text && <span className="tabular-nums">{text}</span>}
      </button>
      {open && (
        <section
          aria-label="Open chats"
          style={{ top, maxHeight: `calc(100vh - ${top + 16}px)` }}
          className="pane fade-in fixed right-3 z-40 flex w-[min(24rem,calc(100vw-1.5rem))] flex-col overflow-hidden rounded-xl border border-line-strong bg-surface shadow-[0_10px_30px_-12px_rgb(0_0_0/0.35)]"
        >
          <h2 className="border-b border-line px-4 py-2.5 text-sm font-medium">Open chats</h2>
          {list.length ? (
            <ul className="divide-y divide-line overflow-y-auto">
              {list.map((c) => (
                <li key={c.key}>
                  <Chat c={c} />
                  {c.soon !== null && <Soon c={c} />}
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-4 py-5 text-sm text-muted">{chats ? "No Claude Code chat is open right now." : "wellkept can't tell which chats are open right now."}</p>
          )}
          {note && <p className="border-t border-line px-4 py-2 text-xs text-muted">{note}.</p>}
          <a href="/settings/" className="shrink-0 border-t border-line px-4 py-2.5 text-[13px] text-muted transition-colors duration-150 hover:bg-hover hover:text-fg">Notification settings</a>
        </section>
      )}
    </div>
  );
}

function Soon({ c }: { c: LiveChat }) {
  const [copied, setCopied] = useState("");
  return (
    <div className="-mt-1.5 pb-3 pl-9 pr-4 text-xs text-muted">
      <p className="tabular-nums">{soonText(c)}</p>
      <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {SOON_COPIES.map((x) => (
          <button
            key={x.name}
            title={x.hint}
            onClick={() => navigator.clipboard.writeText(x.text).then(() => setCopied(x.name), () => setCopied(""))}
            className="underline decoration-line-strong underline-offset-4 hover:text-fg"
          >
            {copied === x.name ? "Copied" : `Copy "${x.name}"`}
          </button>
        ))}
      </p>
    </div>
  );
}

function Chat({ c }: { c: LiveChat }) {
  const name = c.title ?? c.folder ?? "A chat";
  const time = c.state === "unknown" ? "" : ago(c.seconds);
  const row = `flex items-start gap-3 px-4 py-3 ${c.state === "waiting" ? "bg-warn/10" : ""}`;
  const body = (
    <>
      <span aria-hidden="true" className={`mt-1.5 size-2 shrink-0 rounded-full ${DOT[c.state] ?? DOT.unknown}`} />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{name}</span>
        <span className="mt-0.5 block text-[13px] text-muted">
          <span className={c.state === "waiting" ? "font-medium text-fg" : ""}>{says(c)}</span>
          {time && <span className="tabular-nums"> · {time}</span>}
        </span>
        {c.state === "unknown" && c.why && <span className="mt-0.5 block text-xs text-muted">{c.why}</span>}
        {c.chat === null && <span className="mt-0.5 block text-xs text-muted">Not in Chats yet (Read again there)</span>}
      </span>
      <span className="mt-0.5 shrink-0">
        <HomeTag id={c.home} />
      </span>
    </>
  );
  return c.chat === null ? (
    <div title={c.cwd ?? undefined} className={row}>
      {body}
    </div>
  ) : (
    <a href={`/chat/?id=${c.chat}`} title={c.cwd ?? undefined} className={`${row} transition-colors duration-150 hover:bg-hover`}>
      {body}
    </a>
  );
}
