"use client";

import { Fragment, useEffect, useRef, useState, type RefObject } from "react";
import { api, type ChatMessage, type ChatOpen, type Turn } from "@/lib/api";
import { spent, typed } from "@/lib/tokens";
import { PAGE, stepLines, windowStart, type StepLine } from "@/lib/turns";
import { compactionsAt } from "@/lib/compaction";
import { CompactionLine } from "./Compacted";
import { Outline } from "./Outline";
import { Markdown } from "./Markdown";
import { looksLikeMarkdown, splitWrappers, stripLineNumbers, type Part } from "@/lib/markdown";
import { TextSkeleton } from "@/components/Skeleton";

const time = (ts: string | null) => (ts ? new Date(ts).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

const mono = "whitespace-pre-wrap break-words font-mono text-[12.5px] leading-relaxed";

// Tool output text: Markdown when it clearly is Markdown (a file read loses its line numbers first), else exact text.
function ToolText({ text }: { text: string }) {
  const body = stripLineNumbers(text) ?? text;
  return looksLikeMarkdown(body) ? <Markdown text={body} /> : <div className={mono}>{text}</div>;
}

// Claude Code's wrapper tags (see splitWrappers) shown as small panels instead of raw tags.
function Parts({ parts, tool }: { parts: Part[]; tool: boolean }) {
  return (
    <div className="space-y-3">
      {parts.map((p, i) => {
        switch (p.kind) {
          case "persisted":
            return (
              <div key={i} className="space-y-3">
                <p className="rounded-md border border-line bg-surface px-3 py-2 text-[13px] leading-relaxed text-muted">
                  Output too large ({p.size}), so Claude saw only this preview. Full output saved to{" "}
                  <code className="rounded border border-line bg-bg px-1 py-px font-mono text-[12px] text-fg">
                    {p.path.split("/").map((seg, k) => (
                      <Fragment key={k}>
                        {k > 0 && <>/<wbr /></>}
                        {seg}
                      </Fragment>
                    ))}
                  </code>
                </p>
                {p.body && <ToolText text={p.body} />}
              </div>
            );
          case "pasted":
            return (
              <div key={i} className={tool ? "rounded-md border border-line bg-surface/60 px-3 py-2.5" : ""}>
                <p className="mb-1.5 text-xs text-muted">Pasted text</p>
                <Markdown text={p.body} />
              </div>
            );
          case "task":
            return (
              <p key={i} className="text-[14px] leading-relaxed">
                <span className={`mr-2 rounded px-1.5 py-0.5 text-xs ${/fail|error|kill/i.test(p.status) ? "bg-bad-soft text-bad" : "bg-bg text-ok"}`}>
                  Background task {p.status || "update"}
                </span>
                {p.body}
              </p>
            );
          case "command":
            return (
              <p key={i} className="text-[14px] text-muted">
                Ran <code className="rounded border border-line bg-bg px-1.5 py-0.5 font-mono text-[12.5px] text-fg">{p.body}</code>
              </p>
            );
          case "error":
            return (
              <div key={i} className="rounded-md border border-bad/30 bg-bad-soft px-3 py-2 text-[14px] leading-relaxed">
                <p className="mb-0.5 text-xs text-bad">Tool error</p>
                {p.body}
              </div>
            );
          default:
            return tool ? <ToolText key={i} text={p.body} /> : <Markdown key={i} text={p.body} />;
        }
      })}
    </div>
  );
}

function Message({ m, target = false }: { m: ChatMessage; target?: boolean }) {
  const [open, setOpen] = useState(false);
  const [raw, setRaw] = useState(false);
  const call = m.kind === "tool" && m.role === "assistant"; // what Claude sent to a tool: always exact text
  const output = m.kind === "tool" && !call;
  const parts = call ? [] : splitWrappers(m.text);
  const wrapped = parts.some((p) => p.kind !== "text");
  // "Raw" is offered whenever the shown text differs from the exact text.
  const formatted = wrapped || (output && looksLikeMarkdown(stripLineNumbers(m.text) ?? m.text));
  const showRaw = call || (output && !formatted) || raw;
  const long = m.kind === "tool" && m.text.length > 400;
  const who = call ? "Claude used a tool" : output ? "Tool output" : m.kind === "file" ? "Attached by you" : m.role === "user" ? "You" : "Claude";
  return (
    <li
      data-target={target || undefined}
      className={`rounded-lg border px-4 py-3 ${target ? "border-accent bg-accent-soft/40" : m.kind === "tool" ? "border-line bg-bg/50" : "border-line"}`}
    >
      <p className="flex items-baseline justify-between gap-3 text-xs text-muted">
        <span className={m.role === "user" && m.kind === "text" ? "font-medium text-fg" : ""}>{who}{m.older && ", earlier version"}</span>
        <span className="flex items-baseline gap-3">
          {formatted && (
            <button onClick={() => setRaw(!raw)} className="underline decoration-line-strong underline-offset-4 hover:text-fg">
              {raw ? "Formatted" : "Raw"}
            </button>
          )}
          <span>{time(m.ts)}</span>
        </span>
      </p>
      {showRaw ? (
        <div className={`mt-1.5 ${m.kind === "tool" ? mono : "whitespace-pre-wrap break-words text-[15px] leading-relaxed"}`}>{long && !open ? m.text.slice(0, 400) + "…" : m.text}</div>
      ) : (
        <div className={`mt-1.5 ${long && !open ? "max-h-72 overflow-hidden [mask-image:linear-gradient(to_bottom,black_75%,transparent)]" : ""}`}>
          <Parts parts={parts} tool={output} />
        </div>
      )}
      {long && (
        <button onClick={() => setOpen(!open)} className="mt-1 text-xs text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">
          {open ? "Show less" : "Show all"}
        </button>
      )}
    </li>
  );
}


// The chat as a tree (see sessions.turns): level 1 is each prompt and Claude's final reply,
// level 2 the steps between, level 3 a step's full text.

// Level 2: one line per step; opening a line (level 3) shows the note, or the tool call and its output.
export function Step({ line, target }: { line: StepLine; target: number | null }) {
  const hit = line.items.some((m) => m.id === target);
  const [open, setOpen] = useState(hit);
  return (
    <li className="relative pl-5">
      <span className={`absolute left-[-4.5px] top-[0.7em] size-2 rounded-full border ${hit ? "border-accent bg-accent" : "border-line-strong bg-surface"}`} />
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className={`flex w-full min-w-0 items-baseline gap-2 rounded-md px-2 py-1 text-left text-[13.5px] hover:bg-hover ${hit ? "bg-accent-soft/40" : ""}`}
      >
        <span className="w-3 shrink-0 text-muted">{open ? "▾" : "▸"}</span>
        <span className={`shrink-0 ${line.kind === "tool" ? "font-mono text-[12.5px] text-fg" : "text-muted"}`}>{line.name}</span>
        <span className="min-w-0 truncate text-muted">{line.title}</span>
      </button>
      {open && (
        <ol className="mb-2 ml-2 mt-1 space-y-2">
          {line.items.map((m) => (
            <Message key={m.id} m={m} target={m.id === target} />
          ))}
        </ol>
      )}
    </li>
  );
}

// Level 1, read like a chat app: your prompt as a bubble on the right, Claude's reply as plain
// prose. Time and "Raw" show on hover, under the text.
// Messages Claude Code writes as "you" but you never typed: a background task finishing, an interrupt.
const INTERRUPT = /^\[Request interrupted by user[^\]]*\]$/;

function Event({ m, parts, target }: { m: ChatMessage; parts: Part[]; target: boolean }) {
  const task = parts.find((p) => p.kind === "task") as Extract<Part, { kind: "task" }> | undefined;
  const failed = !!task && /fail|error|kill/i.test(task.status);
  return (
    <div data-target={target || undefined} className="flex items-center gap-3 py-1" title={time(m.ts)}>
      <span className="h-px flex-1 bg-line" />
      <p className={`max-w-[80%] text-center text-[13px] text-muted ${target ? "rounded-md ring-2 ring-accent ring-offset-4 ring-offset-bg" : ""}`}>
        {task ? (
          <>
            <span className={`mr-1.5 inline-block size-1.5 rounded-full align-middle ${failed ? "bg-bad" : "bg-ok"}`} />
            {task.body || `Background task ${task.status || "update"}`}
          </>
        ) : (
          "You interrupted Claude"
        )}
      </p>
      <span className="h-px flex-1 bg-line" />
    </div>
  );
}

function Said({ m, target, mine, note, more }: { m: ChatMessage; target: boolean; mine: boolean; note?: string; more?: string }) {
  const [raw, setRaw] = useState(false);
  const parts = splitWrappers(m.text);
  if (mine && (parts.every((p) => p.kind === "task") || INTERRUPT.test(m.text.trim()))) return <Event m={m} parts={parts} target={target} />;
  const wrapped = parts.some((p) => p.kind !== "text");
  return (
    <div data-target={target || undefined} className={`group flex flex-col ${mine ? "items-end" : "items-start"}`}>
      {m.older && <p title="You edited this message or asked for another answer; claude.ai shows the newer one." className="mb-1 px-1 text-xs text-muted">Earlier version</p>}
      <div
        className={`${mine ? "max-w-[85%] rounded-2xl bg-line/45 px-4 py-2.5" : "w-full"} ${target ? "rounded-2xl ring-2 ring-accent ring-offset-4 ring-offset-bg" : ""}`}
      >
        {raw ? <div className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{m.text}</div> : <Parts parts={parts} tool={false} />}
      </div>
      <p className={`mt-1 flex flex-wrap gap-x-3 px-1 text-xs text-muted ${mine ? "flex-row-reverse" : ""}`}>
        {note && <span title={more} className="tabular-nums">{note}</span>}
        <span className="flex gap-3 opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100">
          <span>{time(m.ts)}</span>
          {wrapped && (
            <button onClick={() => setRaw(!raw)} className="underline decoration-line-strong underline-offset-4 hover:text-fg">
              {raw ? "Formatted" : "Raw"}
            </button>
          )}
        </span>
      </p>
    </div>
  );
}

function TurnView({ chat, t, target, startOpen, moved }: { chat: number; t: Turn; target: number | null; startOpen: boolean; moved: RefObject<boolean> }) {
  const [open, setOpen] = useState(startOpen);
  const [steps, setSteps] = useState<ChatMessage[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open || steps || failed) return;
    api.steps(chat, t.index).then((r) => setSteps(r.steps), () => setFailed(true));
  }, [open, steps, failed, chat, t.index]);
  useEffect(() => {
    // A search hit inside the steps: bring it into view once they are drawn, unless you went elsewhere since.
    if (!steps || !startOpen || moved.current) return;
    moved.current = true;
    document.querySelector("[data-target]")?.scrollIntoView({ block: "center" });
  }, [steps, startOpen, moved]);
  const lines = steps ? stepLines(steps) : [];
  const used = t.tokens && spent(t.tokens);
  return (
    <li data-turn={t.index} className="scroll-mt-[calc(var(--head,4.5rem)+1.5rem)] space-y-3">
      {t.prompt && <Said m={t.prompt} target={t.prompt.id === target} mine note={typed(t.prompt.text)} more="An estimate from its length (about 4 letters to a token). Pictures aren't counted." />}
      {t.steps > 0 && (
        <div className={open ? "border-l border-line-strong" : ""}>
          <button onClick={() => setOpen(!open)} aria-expanded={open} className="rounded-md px-2 py-1 text-[13px] text-muted hover:bg-surface hover:text-fg">
            {open ? "▾" : "▸"} {t.steps} {t.steps === 1 ? "step" : "steps"}
            {t.tools ? `, ${t.tools} ${t.tools === 1 ? "tool" : "tools"} used` : ""}
          </button>
          {open && (
            <ol className="mt-1 space-y-0.5 pb-1">
              {failed && <li className="pl-5 text-sm text-bad">Couldn&apos;t load these steps. Reload the page.</li>}
              {!steps && !failed && <li className="py-1 pl-5"><TextSkeleton /></li>}
              {lines.map((l) => (
                <Step key={l.items[0].id} line={l} target={target} />
              ))}
            </ol>
          )}
        </div>
      )}
      {t.reply ? (
        <Said m={t.reply} target={t.reply.id === target} mine={false} note={used?.line} more={used?.more} />
      ) : (
        <>
          {t.prompt && t.steps > 0 && <p className="text-xs text-muted">No final reply (the turn ended on a step, or was interrupted).</p>}
          {used && <p title={used.more} className="px-1 text-xs tabular-nums text-muted">{used.line}</p>}
        </>
      )}
    </li>
  );
}

/** At once, no glide: they can be 10,000 pixels apart, and a click during a glide would count from the wrong place. */
function toCompaction(n: number): boolean {
  const el = document.querySelector(`[data-compaction="${n}"]`);
  el?.scrollIntoView({ block: "center" });
  return !!el;
}

// A fixed window of PAGE turns: paging swaps the window instead of growing the page, and the
// outline strip keeps one line per turn on screen (the lines stay; what they point at changes).
export function TurnTree({ open, titles, jump }: { open: ChatOpen; titles: Map<number, string>; jump: { n: number } | null }) {
  const chat = open.page.session.id;
  const total = open.page.total;
  const [turns, setTurns] = useState<Turn[]>(open.page.turns);
  const [busy, setBusy] = useState(false);
  const land = useRef<"top" | "bottom" | number | null>(null); // a number: that compaction
  const moved = useRef(false); // the search hit was shown, or you moved on before it was
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => setTurns(open.page.turns), [open]);
  useEffect(() => {
    if (typeof land.current === "number") toCompaction(land.current);
    // After a page swap: "later" lands on the window's first turn, "earlier" on its last.
    if (!land.current || typeof land.current === "number") return void (land.current = null);
    const items = list.current?.querySelectorAll<HTMLElement>("[data-turn]");
    (land.current === "top" ? items?.[0] : items?.[items.length - 1])?.scrollIntoView({ block: "start" });
    land.current = null;
  }, [turns]);
  const glide = (i: number) => {
    moved.current = true;
    document.querySelector(`[data-turn="${i}"]`)?.scrollIntoView({
      block: "start",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  };
  const first = turns[0]?.index ?? open.page.start;
  const after = (turns.at(-1)?.index ?? first - 1) + 1;
  const page = async (dir: "earlier" | "later") => {
    setBusy(true);
    moved.current = true;
    try {
      const start = windowStart(dir === "later" ? first + PAGE : first - PAGE, total, 0);
      const p = await api.turns(chat, start, PAGE);
      land.current = dir === "later" ? "top" : "bottom";
      setTurns(p.turns);
    } finally {
      setBusy(false);
    }
  };
  const lines = (turn: number) =>
    compactionsAt(open.page.compactions, turn).map((c) => (
      <li key={`c${c.n}`}>
        <CompactionLine chat={chat} c={c} />
      </li>
    ));
  useEffect(() => {
    // The arrows under the title: that compaction may be on another page of turns.
    const c = open.page.compactions.find((x) => x.n === jump?.n);
    if (!c) return;
    moved.current = true;
    if (toCompaction(c.n)) return;
    setBusy(true);
    api
      .turns(chat, windowStart(Math.max(0, c.turn), total), PAGE)
      .then((p) => {
        land.current = c.n;
        setTurns(p.turns);
      }, () => {})
      .finally(() => setBusy(false));
  }, [jump]); // eslint-disable-line react-hooks/exhaustive-deps
  const btn = "rounded-lg border border-line px-3 py-1.5 text-sm text-muted hover:bg-surface hover:text-fg disabled:opacity-50";
  if (total === 0) return <p className="text-muted">This chat has no messages to show.</p>;
  return (
    <div>
      {first > 0 && (
        <div className="mb-6 text-center">
          <button onClick={() => page("earlier")} disabled={busy} className={btn}>
            Previous {Math.min(PAGE, first)} turns ({first} above)
          </button>
        </div>
      )}
      <p className="mb-6 text-center text-xs text-muted tabular-nums">
        Turns {first + 1}–{after} of {total}
      </p>
      <ol ref={list} className="space-y-10">
        {turns.map((t) => (
          <Fragment key={t.index}>
            {t.index === 0 && lines(-1)}
            <TurnView chat={chat} t={t} target={open.target} startOpen={open.step && t.index === open.turn} moved={moved} />
            {lines(t.index)}
          </Fragment>
        ))}
      </ol>
      {after < total && (
        <div className="mt-8 text-center">
          <button onClick={() => page("later")} disabled={busy} className={btn}>
            Next {Math.min(PAGE, total - after)} turns ({total - after} below)
          </button>
        </div>
      )}
      <Outline turns={turns.map((t) => ({ index: t.index, title: titles.get(t.index) ?? "", compacted: compactionsAt(open.page.compactions, t.index).length > 0 }))} onJump={glide} />
    </div>
  );
}
