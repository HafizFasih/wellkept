"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, ERRORS, type ChatFilters, type ChatHit, type Chats, type ChatSession } from "@/lib/api";
import { shortPath } from "@/lib/describe";
import { allOf, fromMark } from "@/lib/search";
import { orderOf } from "@/lib/order";
import { sources, type Source } from "@/lib/chatSource";
import { nothingIn } from "@/lib/side";
import { skippedText } from "@/lib/skipped";
import { Rail } from "@/components/Rail";
import { HeadSkeleton, RowsSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";
import { HomeTag } from "@/components/HomeTag";
import { AppTag } from "@/components/AppTag";
import { Picker, type PickerOption } from "@/components/Picker";
import { Pager, usePage } from "@/components/Pager";
import { CountUp } from "@/components/CountUp";
import { OrderSwitch } from "@/components/OrderSwitch";
import { UndoBar, type Done } from "@/components/ItemView";
import { takeUndo } from "@/lib/chatDelete";
import { ImportChats } from "@/components/ImportChats";
import { Explain } from "@/components/Explain";

type View = ChatFilters & { msg?: string; chat?: string };
const KEYS: (keyof View)[] = ["q", "home", "project", "branch", "since", "until", "source", "sort", "msg", "chat"];

function readQuery(): View {
  const q = new URLSearchParams(location.search);
  return Object.fromEntries(KEYS.map((k) => [k, q.get(k) ?? ""])) as View;
}
function writeQuery(v: View) {
  const q = new URLSearchParams();
  KEYS.forEach((k) => v[k] && q.set(k, v[k]!));
  const s = q.toString();
  history.replaceState(null, "", location.pathname + (s ? `?${s}` : ""));
}

// "2026-12-02" -> the UTC instant of local midnight that day (+ days), DST-safe via Date.
function localMidnight(d: string | undefined, plusDays = 0): string | undefined {
  const m = d?.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? new Date(+m[1], +m[2] - 1, +m[3] + plusDays).toISOString() : undefined;
}

const shortHome = (id: string) => (id === "windows" ? "Windows" : id === "claude-ai" ? "claude.ai" : "WSL");
const day = (ts: string | null) => (ts ? new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "");

function Snippet({ text }: { text: string }) {
  const parts = text.split(/(\x02[^\x03]*\x03)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith("\x02") ? (
          <mark key={i} className="rounded-sm bg-accent-soft px-0.5 text-fg">{p.slice(1, -1)}</mark>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  );
}

export default function ChatsPage() {
  const [data, setData] = useState<Chats | null>(null);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const [view, setView] = useState<View>({});
  const [done, setDone] = useState<Done | null>(null); // a chat just deleted on its own page
  const typing = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Responses can arrive out of order (typing, filters, the indexing poll): only the newest counts.
  const listReq = useRef(0);

  const load = useCallback(async (v: View) => {
    const n = ++listReq.current;
    setError(null);
    try {
      const { msg: _m, chat: _c, ...filters } = v;
      // Dates are picked in the user's own timezone: send local midnight as an exact instant.
      const res = await api.chats({ ...filters, since: localMidnight(v.since), until: localMidnight(v.until, 1) });
      if (n === listReq.current) setData(res);
    } catch (e) {
      if (n === listReq.current) setError(e instanceof ApiError ? e.kind : "server");
    }
  }, []);

  useEffect(() => {
    const v = readQuery();
    setView(v);
    setDone(takeUndo(sessionStorage));
    load(v).then(() => api.ping().catch(() => {}));
  }, [load]);

  // While the first index is being built, check again every second; while a WSL distro is stopped, now
  // and then, so its new chats show up when it starts.
  useEffect(() => {
    if (!data?.index.running && !data?.stopped.length) return;
    const t = setTimeout(() => load(view), data.index.running ? 1000 : 30_000);
    return () => clearTimeout(t);
  }, [data, view, load]);

  // Old links (?chat= / ?msg= on this page) open the chat page instead.
  useEffect(() => {
    if (view.msg) location.replace(`/chat/?msg=${view.msg}`);
    else if (view.chat) location.replace(`/chat/?id=${view.chat}`);
  }, [view.msg, view.chat]);

  const update = (v: Partial<View>, reload = true) => {
    const next = { ...view, ...v };
    setView(next);
    writeQuery(next);
    if (reload) load(next);
  };

  // The search box asks the server while you type, with the page's own filters.
  const [quick, setQuick] = useState<{ q: string; hits: ChatHit[]; failed: boolean }>({ q: "", hits: [], failed: false });
  const quickReq = useRef(0);
  const onType = (q: string) => {
    const n = ++quickReq.current;
    if (typing.current) clearTimeout(typing.current);
    if (!q.trim()) return;
    typing.current = setTimeout(async () => {
      const { msg: _m, chat: _c, ...filters } = view;
      const hits = await api.chats({ ...filters, q, since: localMidnight(view.since), until: localMidnight(view.until, 1) }).then((r) => r.hits ?? [], () => null);
      if (n === quickReq.current) setQuick({ q, hits: hits ?? [], failed: !hits });
    }, 180);
  };

  const reindex = async () => {
    try {
      await api.reindex();
    } catch {}
    load(view);
  };

  const projects = (data?.facets.projects ?? []).filter((p) => !view.home || view.home === "all" || p.home === view.home);
  const imported = data?.facets.imported ?? 0;
  const inAll = !view.home || view.home === "all"; // claude.ai chats are in neither home
  const code = projects.reduce((n, p) => n + p.chats, 0);
  const from = sources(code, imported, inAll);
  const source = from.find((x) => x.id === (view.source ?? ""));
  const chatCount = source?.count ?? code;
  const filtered = !!(view.project || view.branch || view.since || view.until);
  const filters = [view.home, view.project, view.branch, view.since, view.until, view.source, view.sort, view.q].join("\n");
  const idx = data?.index;
  const none = data && !idx?.running && view.source !== "claude-ai" ? nothingIn(view.home ?? "", data.facets.homes, "chats", data.stopped) : "";

  return (
    <div className="flex">
      <Rail active="chats" />
      <div className="min-w-0 flex-1">
        <TopBar
          section="Chats"
          sub={view.q ? `“${view.q}”` : undefined}
          homes={data?.sides}
          home={view.home || "all"}
          onHome={(id) => update({ home: id === "all" ? "" : id, project: "", branch: "", source: "" })}
          q={view.q ?? ""}
          onQ={(q) => update({ q, msg: "", chat: "" })}
          onType={onType}
          find={(words) => ({
            busy: quick.q !== words,
            message: quick.failed ? "The search didn't work. Is wellkept still running?" : `No message matches “${words.trim()}”. Try fewer words${filtered ? ", or clear the filters" : ""}.`,
            hits: quick.hits.map((h) => ({
              key: String(h.message_id),
              title: h.session.title,
              text: <Snippet text={fromMark(h.snippet)} />,
              tag: <><span className="max-[640px]:hidden">{day(h.ts)}</span><HomeTag id={h.session.home} label={shortHome(h.session.home)} /></>,
              href: `/chat/?msg=${h.message_id}`,
            })),
            all: { label: quick.hits.length === 60 ? "Show the 60 best matches on the page" : allOf(quick.hits.length), onPick: () => update({ q: words, msg: "", chat: "" }) },
          })}
          placeholder={source?.id ? `Search ${source.label} chats` : "Search every chat"}
          onReload={reindex}
          stopped={data?.stopped}
        />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-5">
              <section aria-live="polite" className="max-w-3xl">
                {data && (chatCount > 0 || !idx?.running) ? (
                  <h1
                    className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]"
                  >
                    {none || <><CountUp to={chatCount} /> chats you can search.</>}
                  </h1>
                ) : (
                  <HeadSkeleton line={false} />
                )}
                <p className="mt-4 text-lg text-muted">
                  {idx?.running
                    ? idx.total
                      ? `Reading chats, ${idx.done} of ${idx.total}…`
                      : "Reading chats…"
                    : idx?.error
                      ? "The index couldn't be updated. Check ~/.wellkept/log.txt."
                      : none
                        ? "Once you use Claude Code there, its chats show up here."
                        : "Every word you and Claude wrote" + (data && data.sides.length < 2 ? "" : ", across both homes") + (imported ? " and claude.ai" : "") + ". Press / to search."}
                </p>
                {skippedText(idx?.last) && <p className="mt-2 text-sm text-muted">{skippedText(idx?.last)}</p>}
              </section>
              {data && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm lg:mt-2 lg:flex-col lg:items-end">
                  <ImportChats imported={imported} onDone={() => load(view)} />
                  <Explain about="export" className="" />
                </div>
              )}
              </div>

              {/* Filters */}
              <div className="mt-8 flex flex-wrap items-end gap-3 text-sm">
                {view.source !== "claude-ai" && (
                  <>
                    <Picker
                      label="Project"
                      noun="projects"
                      anyLabel="All projects"
                      value={view.project ?? ""}
                      onChange={(project) => update({ project, branch: "", msg: "", chat: "" })}
                      options={projectOptions(projects, !view.home)}
                    />
                    <Picker
                      label="Branch"
                      noun="branches"
                      anyLabel="Any branch"
                      value={view.branch ?? ""}
                      onChange={(branch) => update({ branch, msg: "", chat: "" })}
                      options={(data?.facets.branches ?? []).map((b) => ({ value: b, label: b, mono: true }))}
                    />
                  </>
                )}
                <div className="flex flex-wrap gap-3">
                  <DateInput label="From" value={view.since ?? ""} onChange={(since) => update({ since, msg: "", chat: "" })} />
                  <DateInput label="To" value={view.until ?? ""} onChange={(until) => update({ until, msg: "", chat: "" })} />
                </div>
                {filtered && (
                  <button onClick={() => update({ project: "", branch: "", since: "", until: "" })} className="rounded-lg px-3 py-2 text-muted hover:bg-surface hover:text-fg">
                    Clear filters
                  </button>
                )}
              </div>

              <div className="mt-6">
                {data && (
                  <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-3 empty:hidden">
                    {from.length > 0 && <SourceSwitch from={from} value={view.source ?? ""} counts={!data.hits} onChange={(source) => update({ source, project: "", branch: "", msg: "", chat: "" })} />}
                    {(data.hits ?? data.sessions ?? []).length > 1 && <OrderSwitch list={data.hits ? "hits" : "chats"} value={view.sort ?? ""} onChange={(sort) => update({ sort })} className="sm:ml-auto" />}
                  </div>
                )}
                {!data ? (
                  <RowsSkeleton rows={8} />
                ) : source?.id === "claude-ai" && !inAll ? (
                  <p className="rounded-xl border border-line bg-surface px-6 py-10 text-center text-muted">Your claude.ai chats belong to neither WSL nor Windows. Choose Both at the top to see them.</p>
                ) : none ? null : data.hits ? (
                  <Hits hits={data.hits} newest={orderOf("hits", view.sort ?? "") === "latest"} filters={filters} q={view.q ?? ""} onOpen={(id) => location.assign(`/chat/?msg=${id}`)} />
                ) : (
                  <SessionList list={data.sessions ?? []} byMessages={orderOf("chats", view.sort ?? "") === "messages"} filters={filters} onOpen={(id) => location.assign(`/chat/?id=${id}`)} />
                )}
              </div>
            </>
          )}
        </main>
      </div>
      {done && <UndoBar done={done} onClose={() => setDone(null)} onUndone={() => load(view)} />}
    </div>
  );
}

// All chats, or only those of Claude Code or claude.ai: the same switch as "Everywhere / Some projects" in the
// Inventory. No numbers beside a search: they would count chats, not what was found.
function SourceSwitch({ from, value, counts, onChange }: { from: Source[]; value: string; counts: boolean; onChange: (id: string) => void }) {
  return (
    <div role="radiogroup" aria-label="Source" className="flex w-fit max-w-full rounded-lg border border-line bg-surface p-0.5 text-sm">
      {from.map((x) => (
        <button key={x.id} role="radio" aria-checked={value === x.id} onClick={() => onChange(x.id)} className={`whitespace-nowrap rounded-md px-3 py-1 transition-colors duration-150 max-sm:px-1.5 max-sm:text-[13px] ${value === x.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
          {x.label}{counts && <span className="ml-1 font-mono text-xs tabular-nums opacity-70 dark:opacity-100">{x.count}</span>}
        </button>
      ))}
    </div>
  );
}

// Projects as picker rows: the folder's own name, its path below; grouped by home when both show
// (WSL first, most recent first inside each group, as the server sorts them).
function projectOptions(list: Chats["facets"]["projects"], grouped: boolean): PickerOption[] {
  const rows = list.map((p) => ({
    value: p.cwd,
    label: p.cwd.split(/[\\/]/).filter(Boolean).at(-1) ?? p.cwd,
    detail: shortPath(p.cwd, 4),
    count: p.chats,
    group: grouped ? shortHome(p.home) : undefined,
  }));
  return grouped ? [...rows.filter((r) => r.group === "WSL"), ...rows.filter((r) => r.group !== "WSL")] : rows;
}

function DateInput({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-muted">{label}</span>
      <input type="date" value={value} onChange={(e) => onChange(e.target.value)} className="rounded-lg border border-line bg-surface px-3 py-2 focus:border-accent focus:outline-none" />
    </label>
  );
}

function Hits({ hits, newest, filters, q, onOpen }: { hits: ChatHit[]; newest: boolean; filters: string; q: string; onOpen: (id: number) => void }) {
  const pg = usePage(hits, filters);
  if (!hits.length)
    return <p className="rounded-xl border border-line bg-surface px-6 py-10 text-center text-muted">No message matches &ldquo;{q}&rdquo;. Try fewer words, or clear the filters.</p>;
  return (
    <>
    <section id="hits" aria-label="Matching messages" className="scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface">
      <p className="border-b border-line px-4 py-2.5 text-sm text-muted">
        {hits.length === 60 ? `The 60 ${newest ? "newest" : "best"} matches` : `${hits.length} ${hits.length === 1 ? "message matches" : "messages match"}`}
      </p>
      <ul>
        {pg.rows.map((h) => (
          <li key={h.message_id} className="border-t border-line first:border-t-0">
            <button onClick={() => onOpen(h.message_id)} className="block w-full px-4 py-3 text-left transition-colors duration-150 hover:bg-hover/60">
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <HomeTag id={h.session.home} label={shortHome(h.session.home)} />
                <AppTag app={h.session.app} />
                <span className="font-medium">{h.session.title}</span>
                <span className="text-muted">{h.session.read_only ? "read-only" : shortPath(h.session.cwd, 2)}{h.session.gone && " · folder is gone"}{h.older && " · earlier version"}</span>
                <span className="ml-auto text-xs text-muted">{day(h.ts)}</span>
              </span>
              <span className="mt-1.5 block text-[15px] leading-relaxed">
                <span className="mr-1.5 text-xs text-muted">{h.kind === "tool" ? "Tool" : h.role === "user" ? "You" : "Claude"}</span>
                <Snippet text={h.snippet} />
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
    <Pager {...pg} target="#hits" />
    </>
  );
}

function SessionList({ list, byMessages, filters, onOpen }: { list: ChatSession[]; byMessages: boolean; filters: string; onOpen: (id: number) => void }) {
  const pg = usePage(list, filters);
  if (!list.length) return <p className="rounded-xl border border-line bg-surface px-6 py-10 text-center text-muted">No chats match these filters.</p>;
  return (
    <>
    <section id="chat-list" aria-label="Chats" className="scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface">
      <table className="w-full table-fixed text-left text-sm">
        <thead className="text-muted">
          <tr className="border-b border-line">
            <th className="px-4 py-2.5 font-normal">Chat</th>
            <th className="hidden w-56 px-4 py-2.5 font-normal md:table-cell">Project</th>
            <th className="hidden w-28 px-4 py-2.5 text-right font-normal sm:table-cell">Messages</th>
            <th className="w-32 px-4 py-2.5 text-right font-normal">Last active</th>
          </tr>
        </thead>
        <tbody>
          {pg.rows.map((s) => (
            <tr
              key={s.id}
              tabIndex={0}
              onClick={() => onOpen(s.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onOpen(s.id))}
              className="cursor-pointer border-t border-line transition-colors duration-150 first:border-t-0 hover:bg-hover/60 focus-visible:bg-hover/60"
            >
              <td className="px-4 py-3">
                <span className="flex items-center gap-2">
                  <HomeTag id={s.home} label={shortHome(s.home)} />
                  <AppTag app={s.app} />
                  <span className="truncate font-medium">{s.title}</span>
                </span>
                {byMessages && <span className="mt-1 block text-xs text-muted sm:hidden">{s.messages.toLocaleString()} {s.messages === 1 ? "message" : "messages"}</span>}
              </td>
              <td className="hidden truncate px-4 py-3 text-muted md:table-cell" title={s.cwd}>
                {s.read_only ? "read-only" : shortPath(s.cwd, 2)}
                {s.gone && <span className="block text-xs">folder is gone</span>}
              </td>
              <td className="hidden px-4 py-3 text-right font-mono text-xs tabular-nums text-muted sm:table-cell">{s.messages}</td>
              <td className="px-4 py-3 text-right text-muted">{day(s.ended)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
    <Pager {...pg} target="#chat-list" />
    </>
  );
}
