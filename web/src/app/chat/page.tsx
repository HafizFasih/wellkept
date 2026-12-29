"use client";

import { goBack } from "@/lib/back";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, ERRORS, type ChatOpen } from "@/lib/api";
import { Rail } from "@/components/Rail";
import { LiveBell } from "@/components/LiveBell";
import { Bar, TextSkeleton } from "@/components/Skeleton";
import { HomeTag } from "@/components/HomeTag";
import { AppTag } from "@/components/AppTag";
import { TurnTree } from "@/components/ChatThread";
import { chatFacts } from "@/lib/chatFacts";
import { CompactedNote } from "@/components/Compacted";
import { DeleteChat } from "@/components/DeleteChat";
import { ForkPanel, RemoveForkLink } from "@/components/ForkPanel";
import { SaveNote } from "@/components/SaveNote";
import { tab } from "@/lib/live";
import { PAGE, windowStart } from "@/lib/turns";

// One chat as a full page: /chat/?id=<chat> opens at its start, /chat/?msg=<message> opens on that
// message's turn (a search hit), with two turns of lead-in above it; &turn=<n> opens on that turn.
// /chat/?home=<home>&session=<Claude Code's id> keeps working after the chat was read again.
export default function ChatPage() {
  const [open, setOpen] = useState<ChatOpen | null>(null);
  const [error, setError] = useState<ApiError["kind"] | "missing" | null>(null);
  const [copied, setCopied] = useState(false);
  const [forking, setForking] = useState(false);
  const [jump, setJump] = useState<{ n: number } | null>(null); // a compaction to bring into view
  const header = useRef<HTMLElement>(null);
  const [titles, setTitles] = useState<Map<number, string>>(new Map());

  useEffect(() => {
    const q = new URLSearchParams(location.search);
    const msg = Number(q.get("msg")) || null;
    const id = Number(q.get("id")) || null;
    const [home, session] = [q.get("home"), q.get("session")];
    const turn = Math.max(0, Math.trunc(Number(q.get("turn")) || 0));
    const load = async () => {
      const where = msg ? await api.locate(msg) : id ? { chat: id, turn, step: false } : home && session ? await api.locateChat(home, session) : null;
      if (!where) return setError("missing");
      const total = (await api.turns(where.chat, 0, 1)).total;
      const page = await api.turns(where.chat, windowStart(where.turn, total), PAGE);
      setOpen({ page, turn: where.turn, target: msg, step: where.step });
      api.outline(where.chat).then((o) => setTitles(new Map(o.turns.map((t) => [t.index, t.title]))), () => setTitles(new Map()));
      tab.page(`${page.session.title} · wellkept`);
    };
    load().catch((e) => setError(e instanceof ApiError && e.kind !== "server" ? e.kind : "missing"));
  }, []);

  useLayoutEffect(() => {
    // The header grows (compaction note, phone, resume command): turns scroll to just below it.
    const el = header.current!;
    const measure = () => document.documentElement.style.setProperty("--head", `${el.offsetHeight}px`);
    measure(); // before the first scroll
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [open]);

  useEffect(() => {
    // A search hit at level 1: bring it into view (hits inside steps scroll once the steps load).
    if (open?.target) document.querySelector("[data-target]")?.scrollIntoView({ block: "center" });
    else if (open?.turn) document.querySelector(`[data-turn="${open.turn}"]`)?.scrollIntoView({ block: "start" });
  }, [open]);

  const s = open?.page.session;
  const copy = async () => {
    if (!s) return;
    try {
      await navigator.clipboard.writeText(s.resume);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  const back = () => goBack(() => location.assign("/chats/"));

  return (
    <div className="flex">
      <Rail active="chats" detail />
      <div className="min-w-0 flex-1">
        <header ref={header} className="sticky top-0 z-30 bar border-b border-line bg-surface">
          {/* Wraps on a phone: the buttons drop to their own row instead of covering the title. */}
          <div className="flex min-h-16 flex-wrap items-center gap-x-4 gap-y-3 px-5 py-3">
            <button
              onClick={back}
              aria-label="Back"
              title="Back"
              className="grid size-9 shrink-0 place-items-center rounded-lg border border-line text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg"
            >
              <Icon d="M15 18l-6-6 6-6" />
            </button>
            {s ? (
              <div className="min-w-[12rem] flex-1">
                <h1 className="truncate font-display text-[17px] font-bold leading-tight tracking-[-0.01em]" title={s.title}>
                  {s.title}
                </h1>
                <p className="mt-1 flex min-w-0 items-center gap-2.5 text-[12.5px] text-muted">
                  <span className="shrink-0 whitespace-nowrap">
                    <HomeTag id={s.home} label={s.home_label} />
                  </span>
                  <AppTag app={s.app} />
                  {s.read_only ? (
                    <span title="From your claude.ai export. You can read and search it here; it can't be resumed or forked in Claude Code.">read-only</span>
                  ) : (
                    <span className="min-w-[6rem] truncate font-mono" title={s.cwd}>
                      {homeShort(s.cwd)}
                    </span>
                  )}
                  {s.gone && <span className="hidden shrink-0 sm:inline">folder is gone</span>}
                  <span className="hidden h-3 w-px shrink-0 bg-line-strong sm:block" aria-hidden="true" />
                  <span className="hidden shrink-0 tabular-nums sm:inline">
                    {chatFacts(open!.page.total, s.messages, s.tools)}
                  </span>
                  {s.branches.length > 0 && (
                    <>
                      <Sep />
                      {/* One branch by name; many as a count, with the full list on hover. */}
                      <span className="flex min-w-0 shrink items-center gap-1" title={s.branches.join("\n")}>
                        <Icon d="M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9" size={13} />
                        <span className="truncate">{s.branches.length === 1 ? s.branches[0] : `${s.branches.length} branches`}</span>
                      </span>
                    </>
                  )}
                </p>
              </div>
            ) : (
              !error && <div className="flex-1 space-y-2"><Bar className="h-4 w-1/2" /><Bar className="h-3 w-1/3" /></div>
            )}
            {s && (
              <div className="flex shrink-0 items-center gap-2">
                {!s.read_only && (
                <>
                <button
                  onClick={() => {
                    setJump(null);
                    setForking((f) => !f);
                  }}
                  aria-pressed={forking}
                  className={`flex h-9 items-center gap-2 rounded-lg border px-3.5 text-sm transition-colors duration-150 ${
                    forking ? "border-fg bg-bg text-fg" : "border-line text-fg hover:border-line-strong hover:bg-hover"
                  }`}
                >
                  <Icon d="M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9" size={15} small={false} />
                  <span className="sm:hidden">Fork</span>
                  <span className="hidden sm:inline">Fork from a turn</span>
                </button>
                <button
                  onClick={copy}
                  title={s.resume}
                  className="flex h-9 items-center gap-2 rounded-lg bg-fg px-3.5 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90"
                >
                  <Icon d={copied ? "M20 6L9 17l-5-5" : "M4 17l6-6-6-6M12 19h8"} size={15} small={false} />
                  {copied ? "Copied" : <><span className="sm:hidden">Resume</span><span className="hidden sm:inline">Resume this chat</span></>}
                </button>
                </>
                )}
                <DeleteChat chat={s} />
              </div>
            )}
            <LiveBell />
          </div>
          {open && <CompactedNote all={open.page.compactions} onJump={forking ? null : (n) => setJump({ n })} />}
          {s && copied && (
            <p className="border-t border-line px-5 py-2 text-xs text-muted">
              Paste it into {s.home_windows ? "PowerShell" : "your WSL terminal"}:{" "}
              <code className="rounded border border-line bg-bg px-1.5 py-0.5 font-mono text-fg">{s.resume}</code>{" "}
              {s.gone && "Its folder is gone, so run it in the folder you want to work in. "}
              <RemoveForkLink sessionId={s.session_id} />
            </p>
          )}
        </header>
        <main className="mx-auto max-w-3xl px-6 pb-32 pt-8">
          {error ? (
            <div className="mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h2 className="font-display text-2xl font-bold tracking-tight">
                {error === "missing" ? "This chat isn't in the index" : ERRORS[error].title}
              </h2>
              <p className="mt-2 text-muted">
                {error === "missing" ? "It may have been deleted, or the index was rebuilt. Go back to Chats and open it again." : ERRORS[error].body}
              </p>
            </div>
          ) : !open || !s ? (
            <div className="space-y-6">
              <Bar className="ml-auto h-14 w-2/3 rounded-2xl" />
              <TextSkeleton lines={5} />
              <Bar className="ml-auto h-14 w-1/2 rounded-2xl" />
              <Bar className="h-4 w-full" />
              <Bar className="h-4 w-2/3" />
            </div>
          ) : forking ? (
            <ForkPanel session={s} onBack={() => setForking(false)} />
          ) : s.read_only ? (
            <TurnTree open={open} titles={titles} jump={jump} />
          ) : (
            <SaveNote chat={s}>
              <TurnTree open={open} titles={titles} jump={jump} />
            </SaveNote>
          )}
        </main>
      </div>
    </div>
  );
}

/** `small`: also on a phone, where the header's buttons need the room. */
function Icon({ d, size = 16, small = true }: { d: string; size?: number; small?: boolean }) {
  return (
    <svg className={small ? undefined : "hidden sm:block"} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

const Sep = () => <span aria-hidden="true" className="h-3 w-px shrink-0 bg-line-strong" />;

// "/home/jane/projects/x" or "C:\Users\Jane\x" → "~/projects/x" (the full path is in the tooltip).
const homeShort = (p: string) => p.replace(/^\/home\/[^/]+(?=\/|$)/, "~").replace(/^\/mnt\/c\/Users\/[^/]+(?=\/|$)/i, "~").replace(/^[A-Za-z]:\\Users\\[^\\]+(?=\\|$)/i, "~");
