"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, ERRORS, type Watch } from "@/lib/api";
import { dateOf as date, dayOf, days, events, fresh, headline, SETTINGS, show, startLine, why, type Day, type Field, type WatchEvent, type WatchStart } from "@/lib/watch";
import { weekFrom, weekName, weekDays, weeksWith } from "@/lib/week";
import { nothingIn, sideName } from "@/lib/side";
import { Explain } from "@/components/Explain";
import { Rail } from "@/components/Rail";
import { HeadSkeleton, RowsSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";
import { HomeTag } from "@/components/HomeTag";
import { Pager, usePage } from "@/components/Pager";
import { SettingDrawer, Values } from "@/components/SettingDrawer";
import { WeekPicker } from "@/components/WeekPicker";

// Did something change, was it me, what can I do? What new chats start with on each side, one line per
// change, and the days of one week. Read-only. Values come from every reply in the transcripts.

const CHANGELOG = "https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md";
function dayName(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const t = new Date(y, m - 1, d);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diff = Math.round((today.getTime() - t.getTime()) / 86_400_000);
  return diff === 0 ? "Today" : diff === 1 ? "Yesterday" : t.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

export default function VersionsPage() {
  const [data, setData] = useState<Watch | null>(null);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const [home, setHome] = useState("all");
  const [kind, setKind] = useState<Kind>("all");
  const [week, setWeek] = useState(""); // its Monday; "" is this week
  const [open, setOpen] = useState<Field | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await api.watch());
    } catch (e) {
      setError(e instanceof ApiError ? e.kind : "server");
    }
  }, []);

  useEffect(() => {
    const q = new URLSearchParams(location.search);
    const h = q.get("home");
    if (h) setHome(h);
    if (KINDS.some((k) => k.id === q.get("show"))) setKind(q.get("show") as Kind);
    const w = weekFrom(q.get("week"), dayOf(new Date()));
    if (w !== weekFrom(null, dayOf(new Date()))) setWeek(w);
    load().then(() => api.ping().catch(() => {}));
  }, [load]);

  // While the index is being built (first run, or after an update), check again every second; while a
  // WSL distro is stopped, now and then, so the page fills in when it starts.
  useEffect(() => {
    if (!data?.index.running && !data?.stopped.length) return;
    const t = setTimeout(load, data.index.running ? 1000 : 30_000);
    return () => clearTimeout(t);
  }, [data, load]);

  // "Read again" first brings the chat index up to date (new replies, a new version), like the Chats page.
  const reindex = async () => {
    try {
      await api.reindex();
    } catch {}
    load();
  };

  const address = (h: string, k: Kind, w: string) => {
    const q = new URLSearchParams({ ...(h !== "all" && { home: h }), ...(k !== "all" && { show: k }), ...(w && { week: w }) }).toString();
    history.replaceState(history.state, "", location.pathname + (q && `?${q}`));
  };
  const pick = (id: string) => (setHome(id), address(id, kind, week));
  const pickKind = (k: Kind) => (setKind(k), address(home, k, week));
  const pickWeek = (w: string) => {
    const v = w === weekFrom(null, dayOf(new Date())) ? "" : w;
    setWeek(v);
    address(home, kind, v);
  };

  const homes = useMemo(() => (data?.starts ?? []).map((c) => ({ id: c.home, label: c.home_label })), [data]);
  const sides = homes.map((h) => h.id);
  const mine = <T extends { home: string }>(list: T[]) => (home === "all" ? list : list.filter((x) => x.home === home));
  const starts = mine(data?.starts ?? []);
  const all = useMemo(() => {
    const side = <T extends { home: string }>(list: T[]) => (home === "all" ? list : list.filter((x) => x.home === home));
    return events(side(data?.changes ?? []), side(data?.updates ?? []));
  }, [data, home]);
  const rows = useMemo(() => days(home === "all" ? data?.hours ?? [] : (data?.hours ?? []).filter((h) => h.home === home)), [data, home]);
  const now = Date.now();
  const other = fresh(all, now);
  const reading = !!data?.index.running && !data.hours.length;

  return (
    <div className="flex">
      <Rail active="versions" />
      <div className="min-w-0 flex-1">
        <TopBar section="Versions" homes={data?.sides} home={home} onHome={pick} onReload={reindex} stopped={data?.stopped} />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : (
            <>
              <section aria-live="polite" className="max-w-3xl">
                {!data || reading ? (
                  <HeadSkeleton>{reading && (data.index.total ? `Reading chats, ${data.index.done} of ${data.index.total}…` : "Reading chats…")}</HeadSkeleton>
                ) : starts.length ? (
                  <>
                    <h1 className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">
                      {headline(all, now).text}
                    </h1>
                    <p className="mt-4 text-lg text-muted">{startLine(starts)}</p>
                    <Explain about="effort" />
                  </>
                ) : (
                  <>
                    <h1 className="font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">{nothingIn(home, sides, "chats", data.stopped) || "No replies yet."}</h1>
                    <p className="mt-4 text-lg text-muted">Once you chat with Claude Code, its version and settings show up here, day by day.</p>
                  </>
                )}
              </section>
              {(!data || reading) && <RowsSkeleton rows={4} className="mt-10" />}

              {other.length > 0 && !reading && <Answered list={other} />}
              {starts.length > 0 && !reading && <StartTable sides={sides} starts={starts} all={all} onOpen={setOpen} />}
              {starts.length > 0 && !reading && <Changed sides={sides} all={all} kind={kind} onKind={pickKind} home={home} onOpen={setOpen} />}
              {rows.length > 0 && !reading && <Week sides={sides} rows={rows} week={week} onWeek={pickWeek} side={home === "all" ? "" : sideName(home, sides)} both={home === "all" && homes.length > 1} />}
            </>
          )}
        </main>
      </div>
      {open && <SettingDrawer field={open} starts={starts} events={all} onClose={() => setOpen(null)} />}
    </div>
  );
}

type Kind = "all" | "settings" | "updates";
const KINDS: { id: Kind; label: string }[] = [{ id: "all", label: "All" }, { id: "settings", label: "Settings" }, { id: "updates", label: "Updates" }];
const ROWS: (keyof WatchStart & Field)[] = ["requested_model", "effort", "advisor", "cache", "version"];
const H2 = "font-display text-xl font-bold tracking-tight";
const ROW = "cursor-pointer border-t border-line transition-colors duration-150 first:border-t-0 hover:bg-hover/60 focus-visible:bg-hover/60";
/** A whole row opens its panel, by click or key. */
const opens = (go: () => void) => ({ tabIndex: 0, onClick: go, onKeyDown: (e: React.KeyboardEvent) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), go()) });

/** Another model answered than the one asked for: the only thing here that needs a look. */
function Answered({ list }: { list: WatchEvent[] }) {
  return (
    <section aria-label="Another model answered" className="mt-8 space-y-2 rounded-xl border border-warn/40 bg-warn/10 p-4 text-sm">
      {list.map((e, k) => (
        <p key={k}>
          {why(e)} It began on {date(e.at)} in{" "}
          <a href={`/chat/?id=${e.list[0].chat.id}`} className="font-medium underline decoration-line-strong underline-offset-4 hover:decoration-fg">{e.list[0].chat.title}</a>.
        </p>
      ))}
    </section>
  );
}

function StartTable({ sides, starts, all, onOpen }: { sides: string[]; starts: WatchStart[]; all: WatchEvent[]; onOpen: (f: Field) => void }) {
  const since = (f: Field, home: string) => all.flatMap((e) => (e.kind === "setting" ? e.list : [])).filter((c) => c.field === f && c.home === home).map((c) => c.at).sort().at(-1);
  return (
    <section aria-label="What new chats start with" className="mt-10">
      <h2 className={H2}>What new chats start with</h2>
      <div className="mt-4 overflow-hidden rounded-xl border border-line bg-surface">
        <table className="w-full table-fixed text-left text-sm">
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2.5 font-normal max-sm:px-3">Setting</th>
              {starts.map((s) => <th key={s.home} className="px-4 py-2.5 font-normal max-sm:px-2"><HomeTag id={s.home} label={sideName(s.home, sides)} /></th>)}
              <th className="w-10 max-sm:hidden"><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((f) => (
              <tr key={f} {...opens(() => onOpen(f))} className={`${ROW} align-top`}>
                <td className="px-4 py-3 font-medium max-sm:px-3">{SETTINGS[f].label}</td>
                {starts.map((s) => {
                  const at = since(f, s.home);
                  return (
                    <td key={s.home} className="px-4 py-3 max-sm:px-2">
                      {s[f] ? show(f, s[f]) : <span className="text-muted">Not recorded</span>}
                      {at && <span className="block text-xs text-muted">since {date(at)}</span>}
                    </td>
                  );
                })}
                <td className="py-3 pr-4 text-right text-muted max-sm:hidden" aria-hidden>›</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Changed({ sides, all, kind, onKind, home, onOpen }: { sides: string[]; all: WatchEvent[]; kind: Kind; onKind: (k: Kind) => void; home: string; onOpen: (f: Field) => void }) {
  const list = all.filter((e) => kind === "all" || (kind === "updates") === (e.kind === "update"));
  const pg = usePage(list, `${home}\n${kind}`);
  return (
    <section aria-label="What changed" className="mt-10">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={H2}>What changed</h2>
        {all.length > 0 && (
          <div role="radiogroup" aria-label="Which changes" className="flex w-fit max-w-full rounded-lg border border-line bg-surface p-0.5 text-sm">
            {KINDS.map((k) => (
              <button key={k.id} role="radio" aria-checked={kind === k.id} onClick={() => onKind(k.id)} className={`whitespace-nowrap rounded-md px-3 py-1 transition-colors duration-150 ${kind === k.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>{k.label}</button>
            ))}
          </div>
        )}
      </div>
      {list.length ? (
        <ul id="change-list" className="mt-4 scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface text-sm">
          {pg.rows.map((e) => (
            <li key={`${e.kind} ${e.field} ${e.to} ${e.at}`} className="border-t border-line first:border-t-0">
            <button onClick={() => onOpen(e.field)} aria-haspopup="dialog" className="flex w-full items-start gap-x-4 px-4 py-3 text-left transition-colors duration-150 hover:bg-hover/60 focus-visible:bg-hover/60 max-sm:flex-wrap max-sm:gap-x-2.5 max-sm:px-3">
              <span className="w-24 shrink-0 text-muted max-sm:w-auto">{date(e.at)}</span>
              <span className="min-w-0 flex-1 max-sm:order-last max-sm:mt-1 max-sm:basis-full">
                <span className="text-muted">{SETTINGS[e.field].label}</span> <span className="font-medium"><Values e={e} /></span>
                {why(e) && <span className="mt-0.5 block text-muted">{why(e)}</span>}
              </span>
              <span className="flex shrink-0 gap-1.5">{e.homes.map((h) => <HomeTag key={h} id={h} label={sideName(h, sides)} />)}</span>
            </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-4 rounded-xl border border-line bg-surface px-6 py-8 text-center text-sm text-muted">Nothing changed in the chats you still have.</p>
      )}
      <Pager {...pg} target="#change-list" />
      <p className="mt-3 text-sm text-muted">
        wellkept can&apos;t see a change inside the model itself.{" "}
        <a href={CHANGELOG} target="_blank" rel="noreferrer noopener" className="underline decoration-line-strong underline-offset-4 hover:text-fg">What&apos;s new in Claude Code</a>
      </p>
    </section>
  );
}

const COLS: { f: Field; label: string; cls: string }[] = [
  { f: "version", label: "Claude Code", cls: "w-[5.5rem] max-sm:px-2 sm:w-32" },
  { f: "requested_model", label: "Model", cls: "hidden w-40 sm:table-cell" },
  { f: "effort", label: "Effort", cls: "hidden w-28 sm:table-cell" },
  { f: "cache", label: "Cache", cls: "hidden w-28 md:table-cell" },
  { f: "advisor", label: "Advisor", cls: "hidden w-36 lg:table-cell" },
];

/** What the replies of each day ran on, a week at a time. At least a screen high, so the picker stays under the mouse
 * when a shorter week follows, and the calendar has room. */
function Week({ sides, rows, week, onWeek, side, both }: { sides: string[]; rows: Day[]; week: string; onWeek: (w: string) => void; side: string; both: boolean }) {
  const today = dayOf(new Date());
  const now = week || weekFrom(null, today);
  const days = useMemo(() => new Set(rows.map((r) => r.day)), [rows]);
  const weeks = useMemo(() => weeksWith(days, today), [days, today]);
  const inWeek = new Set(weekDays(now));
  const list = rows.filter((r) => inWeek.has(r.day));
  return (
    <section aria-label="Day by day" className="mt-10 min-h-[85vh]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={H2}>Day by day</h2>
        <WeekPicker week={now} weeks={weeks} days={days} today={today} onPick={onWeek} />
      </div>
      {list.length ? (
        <div className="mt-4 overflow-hidden rounded-xl border border-line bg-surface">
          <table className="w-full table-fixed text-left text-sm">
            <thead className="text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2.5 font-normal max-sm:px-3">Day</th>
                {COLS.map((c) => (
                  <th key={c.f} className={`px-4 py-2.5 font-normal ${c.cls}`}>{c.label}</th>
                ))}
                <th className="w-20 px-4 py-2.5 text-right font-normal">Replies</th>
              </tr>
            </thead>
            <tbody>
              {list.map((r, k) => {
                const again = list[k - 1]?.day === r.day; // the other side, under the same day
                return (
                  <tr key={`${r.day} ${r.home}`} className={`align-top ${again ? "" : "border-t border-line first:border-t-0"}`}>
                    <td className="px-4 py-3 max-sm:px-3">
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className={`whitespace-nowrap font-medium sm:w-24 ${again ? "max-sm:sr-only sm:invisible" : ""}`}>{dayName(r.day)}</span>
                        {both && <HomeTag id={r.home} label={sideName(r.home, sides)} />}
                      </span>
                    </td>
                    {COLS.map((c) => (
                      <td key={c.f} className={`px-4 py-3 text-muted ${c.cls}`}>
                        {r.values[c.f].length
                          ? r.values[c.f].map((v) => {
                              const fresh = r.fresh[c.f].has(v);
                              return (
                                <span key={v} className={`block truncate ${fresh ? "font-medium text-accent" : ""}`} title={fresh ? "New since the previous day of chats" : undefined}>
                                  {show(c.f, v)}
                                </span>
                              );
                            })
                          : "Not recorded"}
                      </td>
                    ))}
                    <td className="px-4 py-3 text-right tabular-nums text-muted">{r.n.toLocaleString()}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-4 rounded-xl border border-line bg-surface px-6 py-8 text-center text-sm text-muted">No chats {week ? `in the week ${weekName(now, today)}` : "this week"}{side && ` on ${side}`}.</p>
      )}
      <p className="mt-3 text-sm text-muted">What each day&apos;s replies ran on. In colour: new since that side&apos;s previous day of chats.</p>
    </section>
  );
}
