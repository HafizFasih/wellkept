"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { CountUp } from "@/components/CountUp";
import { GoneProjects } from "@/components/GoneProjects";
import { HomeTag } from "@/components/HomeTag";
import { Rail } from "@/components/Rail";
import { SectionIcon } from "@/components/SectionIcon";
import { Bar, HeadSkeleton, RowsSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";
import { UpdateActions } from "@/components/UpdateActions";
import { api, ERRORS, type Inventory, type Memory, type Usage } from "@/lib/api";
import { about, counted, things } from "@/lib/describe";
import type { Guards } from "@/lib/guards";
import { withSlow } from "@/lib/hooks";
import { withSeen, type McpLog } from "@/lib/mcp";
import { costs, needs, oldLink, startedLine, usedMost, verdict, type Need } from "@/lib/overview";
import type { Retention } from "@/lib/retention";
import { pct, range } from "@/lib/usage";
import { useFromChats } from "@/lib/useFromChats";
import { useKept } from "@/lib/useKept";

// The first page: what needs you, what you add to every new chat, where the usage went, what there is.
// Read-only. Each part asks for its own data, so a slow one doesn't hold up the others.

const NO_ANSWER: McpLog = { running: false, reading: [], servers: [], totals: [] };
const LINK = "underline decoration-line-strong underline-offset-4 hover:text-fg hover:decoration-fg";
const ROWS = [
  { key: "mcp", title: "MCP servers", section: "mcp" },
  { key: "skill", title: "Skills", section: "skill" },
  { key: "start", title: "Instructions", section: "start" },
] as const;

export default function OverviewPage() {
  const inv = useKept<Inventory>("inventory", api.inventory);
  const guards = useKept<Guards>("guards", api.guards);
  const chats = useKept<Retention>("retention", api.retention);
  const notes = useKept<Memory>("memory", api.memory);
  const [asks, mcpFailed] = useFromChats(api.mcp, inv.data?.generated_at);
  const [log] = useFromChats(api.hooks, inv.data?.generated_at);
  const mcp = asks ?? (mcpFailed ? NO_ANSWER : null); // else its numbers would stay grey for ever
  const [home, setHome] = useState("all");
  const [ready, setReady] = useState(false); // not before the address was read: an old link leaves this page
  const [showGone, setShowGone] = useState(false);
  const [asked, setAsked] = useState(0); // Read again, for the usage

  const usage = useWeek(home, asked, ready);
  const [newer, setNewer] = useState<string | null>(null); // a wellkept that is out: only if the user switched that on
  useEffect(() => {
    if (ready) api.updates().then((u) => setNewer(u.newer), () => {});
  }, [ready, asked]);

  const loads = [inv.load, guards.load, chats.load, notes.load];
  const readAll = useCallback((fresh?: unknown) => Promise.all(loads.map((f) => f(fresh))), loads); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const to = oldLink(location.search);
    if (to) return location.replace(to);
    setHome(new URLSearchParams(location.search).get("home") ?? "all");
    setReady(true);
    readAll().then(() => api.ping().catch(() => {}));
  }, [readAll]);
  const pick = (id: string) => {
    setHome(id);
    history.replaceState(history.state, "", id === "all" ? "/" : `/?home=${id}`);
  };

  const homes = inv.data?.homes ?? [];
  const shown = homes.filter((h) => home === "all" || h.id === home);
  const items = useMemo(() => withSlow(withSeen(inv.data?.items ?? [], mcp), log?.speeds), [inv.data, mcp, log]);
  const here = items.filter((i) => home === "all" || i.home === home);
  const list = needs({ items, homes, guards: guards.data, retention: chats.data, memory: notes.data }, home);
  const parts = [{ ...guards, what: "guards" }, { ...chats, what: "chats" }, { ...notes, what: "notes" }];
  const reading = !!chats.data?.index.running && chats.data.unread > 0;
  const said = verdict(list, parts.filter((p) => !p.data && !p.error).length + Number(reading), parts.filter((p) => p.error && !p.data).map((p) => p.what));
  const gone = shown.flatMap((h) => h.gone.map((g) => ({ ...g, home: h.id })));

  return (
    <div className="flex">
      <Rail active="overview" />
      <div className="min-w-0 flex-1">
        <TopBar
          section="Overview"
          homes={homes}
          home={home}
          onHome={pick}
          onReload={() => {
            void api.reindex().catch(() => {}); // new chats too; not waited for
            setAsked((n) => n + 1);
            void readAll(true);
          }}
          updated={inv.updated}
          stopped={inv.data?.stopped}
        />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {inv.error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[inv.error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[inv.error].body}</p>
              {(inv.error === "offline" || inv.error === "server") && (
                <button onClick={() => void readAll()} className="mt-5 rounded-lg bg-fg px-4 py-2 text-sm text-bg">Read again</button>
              )}
            </div>
          ) : !inv.data ? (
            <>
              <HeadSkeleton>{inv.waiting}</HeadSkeleton>
              <RowsSkeleton rows={3} cells={1} className="mt-20" />
              <div className="mt-20 grid gap-6 lg:grid-cols-2"><RowsSkeleton rows={4} /><RowsSkeleton rows={4} cells={1} /></div>
            </>
          ) : (
            <>
              <h1 className="max-w-3xl text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">
                <CountUp to={things(here)} /> {things(here) === 1 ? "thing" : "things"} {shown.length > 1 ? "across two homes" : `in ${shown[0]?.label ?? "this home"}`}.
              </h1>
              <p className="mt-4 text-lg text-muted">Everything Claude Code is set up with. Read from {shown.map((h) => h.label).join(" and ")}.</p>
              {newer && (
                <section aria-label="New version" className="fade-in mt-6 flex max-w-3xl flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-line bg-surface px-4 py-3 text-sm">
                  <p>wellkept {newer} is out.</p>
                  <UpdateActions version={newer} />
                </section>
              )}

              <Part id="needs" title="Needs you">
                {said === "Still looking…" ? (
                  <><span role="status" className="sr-only">{said}</span><RowsSkeleton rows={1} cells={0} bare /></>
                ) : said && <p role="status" className={`px-4 py-3 ${said === "Nothing needs you." ? "text-ok" : "text-warn"}`}>{said}</p>}
                {list.length > 0 && <ul>{list.map((n) => <Line key={n.key} need={n} onOpen={() => setShowGone(true)} />)}</ul>}
              </Part>
              {showGone && gone.length > 0 && <GoneProjects list={gone} onClose={() => setShowGone(false)} />}

              <div className="grid gap-x-6 lg:grid-cols-2">
                <Part id="costs" title="What you add to every new chat">
                  <table className="w-full text-left">
                    {shown.length > 1 && (
                      <thead className="text-muted">
                        <tr>
                          <th className="px-4 py-2.5 font-normal"><span className="sr-only">What</span></th>
                          {shown.map((h) => <th key={h.id} className="px-4 py-2.5 text-right font-normal"><HomeTag id={h.id} label={h.id === "windows" ? "Windows" : "WSL"} /></th>)}
                        </tr>
                      </thead>
                    )}
                    <tbody className="tabular-nums">
                      {ROWS.map((r) => (
                        <tr key={r.key} className="border-t border-line first:border-t-0">
                          <th scope="row" className="px-4 py-2.5 font-normal"><a href={`/inventory/?section=${r.section}${home === "all" ? "" : `&home=${home}`}`} className={LINK}>{r.title}</a></th>
                          {shown.map((h) => <Tokens key={h.id} n={costs(items, mcp, h.id)[r.key]} />)}
                        </tr>
                      ))}
                      <tr className="border-t border-line-strong font-medium">
                        <th scope="row" className="px-4 py-2.5 font-medium">Together, in tokens</th>
                        {shown.map((h) => <Tokens key={h.id} n={costs(items, mcp, h.id).total} />)}
                      </tr>
                    </tbody>
                  </table>
                  <div className="space-y-1 border-t border-line px-4 py-3 text-[13px] text-muted">
                    {shown.flatMap((h) => (usage?.data?.starts ?? []).filter((x) => x.home === h.id)).map((x) => <p key={x.home} className="text-fg">{startedLine(x)}</p>)}
                    {!usage && <Bar className="h-3.5 w-5/6" />}
                    <p>The table is only your part, estimated. On top come Claude Code&apos;s own part, the project&apos;s files and your first message.</p>
                  </div>
                </Part>
                <UsedMost home={home} now={usage} />
              </div>

              <Part id="have" title="What you have">
                <ul className="-mb-px grid sm:grid-cols-2 lg:grid-cols-3">
                  {counted(here).map((x) => (
                    <li key={x.kind} className="border-b border-line">
                      <a href={`/inventory/?section=${x.kind}${home === "all" ? "" : `&home=${home}`}`} className="group flex h-full items-center gap-3 px-4 py-3 transition-colors duration-150 hover:bg-hover">
                        <span className="grid size-9 shrink-0 place-items-center rounded-xl border border-line text-muted group-hover:text-accent"><SectionIcon kind={x.kind} /></span>
                        <span className="min-w-0 flex-1">
                          <span className="block font-medium">{x.title}</span>
                          <span className="block text-[13px] text-muted">{x.what}</span>
                        </span>
                        <span className="font-mono tabular-nums">{x.n}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              </Part>
            </>
          )}
        </main>
      </div>
    </div>
  );
}

const Part = ({ id, title, children }: { id: string; title: string; children: ReactNode }) => (
  <section aria-labelledby={id} className="mt-10 min-w-0">
    <h2 id={id} className="font-display text-xl font-bold tracking-tight">{title}</h2>
    <div className="mt-3 overflow-hidden rounded-xl border border-line bg-surface text-sm">{children}</div>
  </section>
);

function Line({ need: n, onOpen }: { need: Need; onOpen: () => void }) {
  const look = "flex w-full items-start gap-3 px-4 py-3 text-left transition-colors duration-150 hover:bg-hover/60";
  const inside = (
    <>
      <span aria-hidden className={`w-2 shrink-0 text-center font-bold ${n.tone === "bad" ? "text-bad" : n.tone ? "text-warn" : "text-muted"}`}>{n.tone ? "!" : "·"}</span>
      <span className="min-w-0 flex-1">
        <span className={`block [overflow-wrap:anywhere] ${n.tone ? "font-medium" : ""}`}>{n.title}</span>
        {n.text && <span className="block text-muted [overflow-wrap:anywhere]">{n.text}</span>}
      </span>
      <span className="shrink-0 text-muted">Show</span>
    </>
  );
  return <li className="border-t border-line first:border-t-0">{n.href ? <a href={n.href} className={look}>{inside}</a> : <button onClick={onOpen} aria-haspopup="dialog" className={look}>{inside}</button>}</li>;
}

const Tokens = ({ n }: { n: number | null | undefined }) => (
  <td className={`whitespace-nowrap py-2.5 pr-4 text-right ${typeof n === "number" ? "" : "text-muted"}`}>{n === undefined ? <Bar className="ml-auto h-4 w-16" /> : n === null ? "Not known" : n ? about(n) : "0"}</td>
);

type Week = { home: string; data: Usage | null }; // data null: it couldn't be read

/** The usage of the last 7 days, as on the Usage page. null: not there yet. */
function useWeek(home: string, asked: number, ready: boolean): Week | null {
  const [got, setGot] = useState<Week | null>(null);
  useEffect(() => {
    if (!ready) return;
    let over = false, timer: ReturnType<typeof setTimeout>;
    const ask = () => {
      const { since } = range({ period: "7d" }, new Date());
      api.usage({ home: home === "all" ? "" : home, since }).then(
        (data) => {
          if (over) return;
          setGot({ home, data });
          if (data.index.running) timer = setTimeout(ask, 2000);
        },
        () => !over && setGot({ home, data: null }),
      );
    };
    ask();
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [home, asked, ready]);
  return got?.home === home ? got : null;
}

function UsedMost({ home, now }: { home: string; now: Week | null }) {
  const { top, rest, others } = usedMost(now?.data?.projects ?? []);
  return (
    <Part id="usage" title="Where your usage went">
      {!now ? (
        <><span role="status" className="sr-only">Adding up your last 7 days</span><RowsSkeleton rows={3} cells={1} bare /></>
      ) : !now.data ? (
        <p className="px-4 py-3 text-warn">Your usage couldn&apos;t be read.</p>
      ) : !top.length ? (
        <p className="px-4 py-3 text-muted">{now.data.index.running ? "Still reading your chats." : "No use in the last 7 days."}</p>
      ) : (
        <ul>
          {top.map((p) => (
            <li key={`${p.home} ${p.cwd}`} className="border-t border-line first:border-t-0">
              <a href={`/usage/?${new URLSearchParams({ ...(home === "all" ? {} : { home }), in: p.home, project: p.cwd })}`} title={p.cwd} className="block px-4 py-2.5 transition-colors duration-150 hover:bg-hover/60">
                <span className="flex items-center gap-3">
                  <span className="min-w-0 flex-1 truncate font-medium">{p.name}</span>
                  {home === "all" && <HomeTag id={p.home} label={p.home === "windows" ? "Windows" : "WSL"} />}
                  <span className="w-10 text-right tabular-nums">{pct(p.share!)}</span>
                </span>
                <span aria-hidden className="mt-2 block h-1.5 overflow-hidden rounded-full bg-line"><span className="block h-full rounded-full bg-accent" style={{ width: `${p.share! * 100}%` }} /></span>
              </a>
            </li>
          ))}
          {others > 0 && <li className="flex justify-between border-t border-line px-4 py-2.5 text-muted"><span>{others} more {others === 1 ? "project" : "projects"}</span><span className="tabular-nums">{pct(rest)}</span></li>}
        </ul>
      )}
      <p className="border-t border-line px-4 py-3 text-[13px] text-muted">The last 7 days. <a href={home === "all" ? "/usage/" : `/usage/?home=${home}`} className={LINK}>See the reasons in Usage</a></p>
    </Part>
  );
}
