"use client";

import { useEffect, useRef, useState } from "react";
import { api, type ChatMessage } from "@/lib/api";
import { Explain } from "./Explain";
import { compactedTimes, compactionText, freedText, nextCompaction, originalTokens, readable, summaryTokens, type Compaction } from "@/lib/compaction";
import { stepLines } from "@/lib/turns";
import { Step } from "./ChatThread";
import { Markdown } from "./Markdown";
import { SaveNoteLink } from "./SaveNote";
import { TextSkeleton } from "@/components/Skeleton";

// Where Claude Code replaced earlier messages with a summary, and which ones.

const link = "underline decoration-line-strong underline-offset-4 hover:text-fg";

type Shown = "summary" | "messages";

export function CompactionLine({ chat, c }: { chat: number; c: Compaction }) {
  const [shown, setShown] = useState<Shown | null>(null);
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [raw, setRaw] = useState(false);
  const [failed, setFailed] = useState(false);
  const show = (what: Shown) => {
    setFailed(false);
    if (shown === what) return setShown(null);
    setShown(what);
    if (what === "summary" && summary === null) api.summary(chat, c.n).then((r) => setSummary(r.text), () => setFailed(true));
    if (what === "messages" && !messages) api.hidden(chat, c.n).then((r) => setMessages(r.messages), () => setFailed(true));
  };
  const when = c.ts ? new Date(c.ts).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  const choice = (what: Shown, label: string, hint: string) => (
    <button title={hint} onClick={() => show(what)} aria-expanded={shown === what} className={`whitespace-nowrap ${link} ${shown === what ? "text-fg" : ""}`}>
      {label} {shown === what ? "\u25be" : "\u25b8"}
    </button>
  );
  const loading = shown === "summary" ? summary === null : messages === null;
  return (
    <div data-compaction={c.n} className="scroll-mt-44">
      <div className="flex items-center gap-3 py-1 text-[13px] font-medium text-accent">
        <span className="h-px flex-1 bg-accent/50" />
        <p className="max-w-[80%] text-center tabular-nums">{compactionText(c, when)}</p>
        <span className="h-px flex-1 bg-accent/50" />
      </div>
      {freedText(c) && <p className="pb-1 text-center text-[13px] tabular-nums text-muted">{freedText(c)}</p>}
      <p className="flex flex-wrap justify-center gap-x-5 gap-y-1 text-[13px] tabular-nums text-muted">
        {c.summary > 0 && choice("summary", `Summary ${summaryTokens(c)}`, "Tokens, estimated from its length")}
        {c.hidden > 0 && choice("messages", `Original messages ${originalTokens(c)}`.trim(), "Tokens, estimated: what was freed plus the summary")}
      </p>
      {shown && (
        <div className="mt-3 rounded-lg border border-line px-4 py-3">
          <div className="flex items-baseline justify-between gap-4 text-[13px] text-muted">
            <span>
              {shown === "summary"
                ? "What Claude Code wrote for Claude to continue from. Claude also kept the newest messages word for word."
                : "Claude now works from a summary of these messages. Nothing was deleted: they are all still in this chat."}
            </span>
            {!loading && !failed && (
              <span className="flex shrink-0 flex-wrap justify-end gap-x-4">
                <SaveNoteLink className={`whitespace-nowrap ${link}`} />
                {shown === "summary" && (
                  <button onClick={() => setRaw(!raw)} className={link}>
                    {raw ? "Formatted" : "Raw"}
                  </button>
                )}
              </span>
            )}
          </div>
          {failed ? (
            <p className="mt-3 text-sm text-bad">Couldn&apos;t load this. Reload the page.</p>
          ) : loading ? (
            <TextSkeleton lines={5} className="mt-3" />
          ) : shown === "summary" ? (
            <div className="mt-3 max-h-[32rem] overflow-y-auto border-t border-line pt-3">
              {raw ? <div className="whitespace-pre-wrap break-words font-mono text-[12.5px] leading-relaxed">{summary}</div> : <Markdown text={readable(summary!)} />}
            </div>
          ) : (
            <ol className="mt-3 max-h-96 space-y-0.5 overflow-y-auto border-l border-line-strong pl-1 opacity-75">
              {stepLines(messages!).map((l) => (
                <Step key={l.items[0].id} line={l} target={null} />
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}

/** The bottom of the sticky header: what is above it is covered. */
const covered = () => document.querySelector("header")?.offsetHeight ?? 0;

/** Which compaction line is on screen; the one last jumped to wins when there are more. */
function onScreen(last: number | null): number | null {
  const head = covered();
  const seen = [...document.querySelectorAll<HTMLElement>("[data-compaction]")]
    .filter((el) => {
      const r = el.getBoundingClientRect();
      return r.bottom > head && r.top < innerHeight;
    })
    .map((el) => Number(el.dataset.compaction));
  return last !== null && seen.includes(last) ? last : (seen[0] ?? null);
}

const LINE = "@decisions.md";

/** Under the chat's title. `onJump` is null while there is nothing to jump to (the fork list). */
export function CompactedNote({ all, onJump }: { all: Compaction[]; onJump: ((n: number) => void) | null }) {
  const [on, setOn] = useState<number | null>(null);
  const last = useRef<number | null>(null);
  useEffect(() => {
    let frame = 0;
    const look = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setOn(onScreen(last.current)));
    };
    look();
    addEventListener("scroll", look, { passive: true });
    const mo = new MutationObserver(look); // another page of turns, or something opened
    mo.observe(document.body, { childList: true, subtree: true });
    return () => (removeEventListener("scroll", look), mo.disconnect(), cancelAnimationFrame(frame));
  }, [onJump === null]); // eslint-disable-line react-hooks/exhaustive-deps
  const jump = (n: number) => {
    last.current = n;
    onJump?.(n);
  };
  const go = (step: 1 | -1) => {
    const turns = [...document.querySelectorAll<HTMLElement>("[data-turn]")];
    const line = covered() + 60; // a turn you jumped to starts 24 px below the header
    const top = turns.filter((el) => el.getBoundingClientRect().top < line).at(-1) ?? turns[0];
    jump(nextCompaction(all, step, { on: onScreen(last.current), turn: Number(top?.dataset.turn ?? 0) }));
  };
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = compactedTimes(all.length);
  if (!text) return null;
  const copy = () => navigator.clipboard.writeText(LINE).then(() => setCopied(true), () => setCopied(false));
  return (
    <div className="border-t border-line px-5 py-2 text-xs leading-relaxed text-muted">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span>{text}</span>
        {onJump && all.length === 1 && (
          <button onClick={() => jump(1)} className={link}>
            Go to it
          </button>
        )}
        {onJump && all.length > 1 && (
          <span className="flex items-center gap-1">
            <Arrow d="M12 19V5M5 12l7-7 7 7" label="Previous compaction" onClick={() => go(-1)} disabled={on === 1} />
            <span className="min-w-[3.5rem] text-center tabular-nums">{on ? `${on} of ${all.length}` : "Go to"}</span>
            <Arrow d="M12 5v14M5 12l7 7 7-7" label="Next compaction" onClick={() => go(1)} disabled={on === all.length} />
          </span>
        )}
        <Explain about="compaction" className="" />
        {all.length > 1 && <span>Start a new chat for the next task.</span>}
        {all.length > 1 && (
          <button onClick={() => setOpen(!open)} aria-expanded={open} className={link}>
            How to keep decisions {open ? "\u25be" : "\u25b8"}
          </button>
        )}
      </p>
      {open && (
        <ul className="mt-2 max-w-2xl list-disc space-y-1 pb-1 pl-4">
          <li>
            Put your key decisions in a file in the project, and name it in CLAUDE.md on a line of its own, like this:{" "}
            <code className="rounded border border-line bg-bg px-1.5 py-0.5 font-mono text-fg">{LINE}</code>{" "}
            <button onClick={copy} className={link}>
              {copied ? "Copied" : "Copy"}
            </button>
            . Claude then gets the file again after every compaction.
          </li>
          <li>Claude re-reads that file with every message, so keep it short: key decisions only. Move old ones to a file CLAUDE.md doesn&apos;t name.</li>
        </ul>
      )}
    </div>
  );
}

function Arrow({ d, label, onClick, disabled }: { d: string; label: string; onClick: () => void; disabled: boolean }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className="grid size-7 place-items-center rounded-md border border-line transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg disabled:opacity-40"
    >
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d={d} />
      </svg>
    </button>
  );
}
