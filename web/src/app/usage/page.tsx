"use client";

import { useCallback, useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { api, ApiError, ERRORS, type Usage } from "@/lib/api";
import { alsoLine, chatLine, checked, column, dollars, found, inChat, of, shareOf, pct, range, steps, story, unpriced, when, why, type Choice, type Dollars, type Period, type Reason, type Step, type Unknown, type UsageChat, type UsageProject } from "@/lib/usage";
import { OrderSwitch } from "@/components/OrderSwitch";
import { arrange, orderOf, usedLine } from "@/lib/order";
import { allOf } from "@/lib/search";
import { Explain } from "@/components/Explain";
import { nothingIn } from "@/lib/side";
import { Rail } from "@/components/Rail";
import { TopBar } from "@/components/TopBar";
import { HeadSkeleton, RowsSkeleton } from "@/components/Skeleton";
import { HomeTag } from "@/components/HomeTag";
import { Pager, usePage } from "@/components/Pager";
import { Picker } from "@/components/Picker";
import { shortPath } from "@/lib/describe";

// Where your usage went, one level at a time: all projects (the problem) -> one project (its chats)
// -> one chat (each problem with its solution). Every level must make sense with no guide. Read-only.
// Shares are weighted by API price; what your plan's limit counts isn't published, so no "tokens left".
// The level is in the address (?in=&project=&chat=), so Back, F5 and "open in a new tab" work.
// Search (?q=) only narrows the lists: titles and percentages always describe the whole period.

type View = Choice & { home: string; in: string; project: string; chat: string; q: string; sort: string };
const PERIODS: { id: Choice["period"]; label: string }[] = [
  { id: "today", label: "Today" },
  { id: "7d", label: "7 days" },
  { id: "custom", label: "Custom" },
];
const LINK = "underline decoration-line-strong underline-offset-4 hover:text-fg hover:decoration-fg";
const H1 = "text-balance font-display font-extrabold leading-[1.02] tracking-[-0.035em]";
const BIG = `${H1} text-[clamp(2.25rem,5vw,3.75rem)]`;
const SMALLER = `${H1} text-[clamp(1.75rem,4vw,2.5rem)]`;
const count = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

function readQuery(): View {
  const q = new URLSearchParams(location.search);
  const period = PERIODS.find((p) => p.id === q.get("period"))?.id ?? "7d";
  return { home: q.get("home") ?? "all", period, from: q.get("from") ?? "", to: q.get("to") ?? "", in: q.get("in") ?? "", project: q.get("project") ?? "", chat: q.get("chat") ?? "", q: q.get("q") ?? "", sort: q.get("sort") ?? "" };
}

function address(v: View): string {
  const q = new URLSearchParams();
  if (v.home !== "all") q.set("home", v.home);
  if (v.period !== "7d") q.set("period", v.period);
  if (v.period === "custom" && v.from) q.set("from", v.from);
  if (v.period === "custom" && v.to) q.set("to", v.to);
  if (v.in) q.set("in", v.in);
  if (v.project) q.set("project", v.project);
  if (v.chat) q.set("chat", v.chat);
  if (v.q) q.set("q", v.q);
  if (v.sort) q.set("sort", v.sort);
  const s = q.toString();
  return "/usage/" + (s ? `?${s}` : "");
}

const choice = (v: View) => [v.home, v.period, v.from, v.to].join("\n");

export default function UsagePage() {
  const [data, setData] = useState<Usage | null>(null);
  const [usd, setUsd] = useState<Dollars | null>(null);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const [view, setView] = useState<View>({ home: "all", period: "7d", from: "", to: "", in: "", project: "", chat: "", q: "", sort: "" });
  const [shown, setShown] = useState(""); // which choice `data` answers: it arrives after `view` changed
  const newest = useRef(0); // answers can arrive out of order: only the last question counts

  const askDollars = useCallback((fresh = false) => void api.usageDollars(fresh).then(setUsd, () => {}), []);
  const asked = useRef(""); // the choice last asked for

  const load = useCallback(async (v: View) => {
    const n = ++newest.current;
    asked.current = choice(v);
    setError(null);
    try {
      const { since, until } = range(v, new Date());
      const got = await api.usage({ home: v.home === "all" ? "" : v.home, since, until });
      if (n !== newest.current) return;
      setData(got);
      setShown(choice(v));
    } catch (e) {
      if (n === newest.current) setError(e instanceof ApiError ? e.kind : "server");
    }
  }, []);

  useEffect(() => {
    const v = readQuery();
    setView(v);
    load(v).then(() => api.ping().catch(() => {}));
    askDollars();
    const pop = () => {
      const back = readQuery();
      setView(back);
      if (choice(back) !== asked.current) load(back); // Back can also undo a change of period or home
    };
    addEventListener("popstate", pop);
    return () => removeEventListener("popstate", pop);
  }, [load, askDollars]);

  // The first answer can be the last one kept: ask once more when the new one is there.
  useEffect(() => {
    if (!usd?.read?.refreshing) return;
    const t = setTimeout(() => askDollars(), 2000);
    return () => clearTimeout(t);
  }, [usd, askDollars]);

  // While the index is being built, check again every second; while a WSL distro is stopped, now and then.
  useEffect(() => {
    if (!data?.index.running && !data?.stopped.length) return;
    const t = setTimeout(() => load(view), data.index.running ? 1000 : 30_000);
    return () => clearTimeout(t);
  }, [data, view, load]);

  const update = (v: Partial<View>) => {
    const next = { ...view, ...v };
    setView(next);
    history.replaceState(history.state, "", address(next));
    load(next);
  };

  // Search needs no new answer from the server.
  const narrow = (v: Partial<View>) => {
    const next = { ...view, ...v };
    setView(next);
    history.replaceState(history.state, "", address(next));
  };

  const go = (next: View) => {
    history.pushState(null, "", address(next));
    setView(next);
    window.scrollTo(0, 0);
  };

  // A real link that opens the next level without loading the page again.
  const link = (v: Partial<View>) => {
    const next = { ...view, ...v };
    return {
      href: address(next),
      onClick: (e: MouseEvent) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return; // a new tab or window
        e.preventDefault();
        go(next);
      },
    };
  };

  const pick = (v: Partial<View>) => ({ href: address({ ...view, ...v }), onPick: () => go({ ...view, ...v }) });

  const reindex = async () => {
    try {
      await api.reindex();
    } catch {}
    load(view);
    askDollars(true); // waits for a new answer, so the amount matches the shares
  };

  const reading = !!data?.index.running && !data.homes.length;
  const none = data && !data.index.running ? nothingIn(view.home, data.homes.map((h) => h.id), "chats", data.stopped) : "";
  const projects = data?.projects ?? [];
  const project = projects.find((p) => p.home === view.in && p.cwd === view.project);
  const chat = project?.chats.find((c) => c.session === view.chat);
  const judged = projects.some((p) => p.share !== null) ? 1 : null;
  const days = range(view, new Date());
  const spent = usd && dollars(usd, view.home, days.first, days.last);
  const top = link({ in: "", project: "", chat: "" });
  const up = link({ chat: "" });
  const hits = view.q.trim() ? found(project ? [project] : projects, view.q) : null;
  const order = orderOf("usage", view.sort);
  const key = `${shown}\n${view.q}\n${order}`;
  const inOrder = <T,>(list: T[], of: (x: T) => { title?: string; name?: string; last: string }) => arrange(list, order, { name: (x) => of(x).title ?? of(x).name ?? "", when: (x) => Date.parse(of(x).last) });
  const used = (x: { last: string }) => (order === "latest" ? ` · ${usedLine(x.last)}` : "");
  const rows = hits ? Math.max(hits.chats.length, project ? 0 : hits.projects.length) : project ? project.chats.length : projects.length;
  const inProject = (p: UsageProject) => ({ in: p.home, project: p.cwd, chat: "" });
  const sorter = rows > 1 && <OrderSwitch list="usage" value={view.sort} onChange={(sort) => narrow({ sort })} />;
  const filters = (
    <div className="mt-10 flex flex-wrap items-end gap-3 text-sm">
      <Picker
        label="Project"
        noun="projects"
        anyLabel="All projects"
        value={project ? `${project.home}\n${project.cwd}` : ""}
        onChange={(v) => {
          const p = projects.find((x) => `${x.home}\n${x.cwd}` === v);
          go({ ...view, ...(p ? inProject(p) : { in: "", project: "", chat: "" }) });
        }}
        options={projects.map((p) => ({ value: `${p.home}\n${p.cwd}`, label: p.name, detail: `${p.home === "windows" ? "Windows" : "WSL"} · ${shortPath(p.cwd, 4)}`, count: p.chats.length }))}
      />
      {hits && (
        <button onClick={() => narrow({ q: "" })} className="rounded-lg px-3 py-2 text-muted hover:bg-surface hover:text-fg">
          Clear search
        </button>
      )}
    </div>
  );
  const name = project?.name ?? (view.project.replace(/\\/g, "/").split("/").filter(Boolean).pop() || view.project);

  return (
    <div className="flex">
      <Rail active="usage" />
      <div className="min-w-0 flex-1">
        <TopBar
          section="Usage"
          sub={view.q && !view.chat ? `“${view.q}”` : undefined}
          q={view.q}
          onQ={view.chat ? undefined : (q) => narrow({ q })}
          find={view.chat ? undefined : (words) => {
            if (!data || reading) return { hits: [], busy: true };
            const got = found(project ? [project] : projects, words);
            const named = project ? [] : got.projects; // inside a project only its chats are listed
            return {
              hits: [
                ...named.map((p) => ({ key: `${p.home} ${p.cwd}`, title: p.name, text: count(p.chats.length, "chat", "chats"), tag: <><HomeTag id={p.home} />Project</>, ...pick({ ...inProject(p), q: "" }) })),
                ...got.chats.map(({ chat: c, project: p }) => ({ key: String(c.id), title: c.title, text: `${p.name} · ${chatLine(c)}`, tag: <><HomeTag id={p.home} />Chat</>, ...pick({ ...inProject(p), chat: c.session }) })),
              ],
              all: { label: allOf(named.length + got.chats.length), onPick: () => narrow({ q: words }) },
            };
          }}
          placeholder={view.project ? "Search its chats" : "Search projects and chats"}
          homes={data?.sides} home={view.home} onHome={(home) => update({ home })} onReload={reindex} stopped={data?.stopped} />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : (
            <>
              {view.project && <Up {...(view.chat ? up : top)}>{view.chat ? name : "Usage"}</Up>}
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <Switch label="Period" options={PERIODS} value={view.period} onPick={(period) => update({ period })} />
                {view.period === "custom" && (
                  <>
                    <DateInput label="From" value={view.from ?? ""} onChange={(from) => update({ from })} />
                    <DateInput label="To" value={view.to ?? ""} onChange={(to) => update({ to })} />
                  </>
                )}
              </div>

              {!data || reading ? (
                <div className="mt-8">
                  <HeadSkeleton>{data?.index.total ? `Reading chats, ${data.index.done} of ${data.index.total}…` : "Reading chats…"}</HeadSkeleton>
                  <RowsSkeleton cells={1} className="mt-10" />
                </div>
              ) : view.project && view.chat && !chat ? (
                <Empty title={`This chat wasn't used ${when(view.period)}.`} />
              ) : view.project && !project ? (
                <Empty title={`${name} wasn't used ${when(view.period)}.`} />
              ) : !projects.length ? (
                (none ? <Empty title={none} hint="Once you use Claude Code there, its usage shows up here." /> : <Empty title={`No chats ${when(view.period)}.`} hint={view.home === "all" ? "Pick another period." : undefined} />)
              ) : project && chat ? (
                <ChatPage key={chat.id} chat={chat} project={project} period={view.period} />
              ) : project ? (
                <>
                  <p className="mt-8 flex items-center gap-2 text-lg" title={project.cwd}>
                    <HomeTag id={project.home} />
                    <span className="truncate font-medium">{project.name}</span>
                    {project.share !== null && <span className="shrink-0 text-muted">{pct(project.share)} {of(view.period)}</span>}
                  </p>
                  <Headline title={story(project.reasons, view.period, project.share)} also={alsoLine(project.reasons, project.share)} small />
                  <NotCounted list={project.unknown} />
                  {filters}
                  {hits && !hits.chats.length && <NoMatch q={view.q} period={view.period} />}
                  <Rows key={`${shown} ${project.home} ${project.cwd}`} title={hits ? matching(hits.chats.length, "chat", "chats", view.q) : "Its chats"} sorter={sorter} filters={key} heads={["Project", column(view.period)]}>
                    {inOrder(hits ? hits.chats.map((h) => h.chat) : project.chats, (c) => c).map((c) => (
                      <Row key={c.id} title={c.title} line={chatLine(c) + used(c)} share={shareOf(c.share, project.share)} second={c.share} {...link({ chat: c.session })} />
                    ))}
                  </Rows>
                </>
              ) : (
                <>
                  <Headline title={story(data.reasons, view.period, judged)} also={alsoLine(data.reasons, judged)} />
                  <Explain about="token" />
                  <NotCounted list={data.unknown} />
                  {filters}
                  {hits && !hits.chats.length && !hits.projects.length && <NoMatch q={view.q} period={view.period} />}
                  <Rows key={shown} title={hits ? matching(hits.projects.length, "project", "projects", view.q) : "Your projects"} sorter={sorter} filters={key}>
                    {inOrder(hits ? hits.projects : projects, (p) => p).map((p) => (
                      // The search found the project by its name: inside it, that word would hide its chats.
                      <Row key={`${p.home} ${p.cwd}`} home={p.home} title={p.name} hint={p.cwd} line={count(p.chats.length, "chat", "chats") + used(p)} share={p.share} {...link({ ...inProject(p), q: "" })} />
                    ))}
                  </Rows>
                  {hits && (
                    <Rows key={`${shown} chats`} id="usage-chats" title={matching(hits.chats.length, "chat", "chats", view.q)} sorter={!hits.projects.length && sorter} filters={key} heads={["Project", column(view.period)]}>
                      {inOrder(hits.chats, (h) => h.chat).map(({ chat: c, project: p }) => (
                        <Row key={c.id} home={p.home} title={c.title} hint={p.cwd} line={`${p.name} · ${chatLine(c)}${used(c)}`} share={shareOf(c.share, p.share)} second={c.share} {...link({ ...inProject(p), chat: c.session })} />
                      ))}
                    </Rows>
                  )}
                </>
              )}
              {data?.index.running && !data.index.last && !reading && data.index.total > 0 && (
                <p className="mt-6 text-sm text-warn">Still reading your chats ({data.index.done} of {data.index.total}), so this can change.</p>
              )}
              {data && !reading && !view.project && <Counted data={data} usd={usd} spent={spent ?? null} missing={!!usd && unpriced(usd, view.home, days.first, days.last)} home={view.home} chats={projects.reduce((n, p) => n + p.chats.length, 0)} />}
            </>
          )}
        </main>
      </div>
    </div>
  );
}

type Go = { href: string; onClick: (e: MouseEvent) => void };

function Up({ children, ...go }: Go & { children: ReactNode }) {
  return (
    <a {...go} className="-ml-2 mb-4 flex w-fit max-w-full items-center gap-1.5 rounded-lg px-2 py-1 text-sm text-muted transition-colors duration-150 hover:bg-surface hover:text-fg">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0">
        <path d="M15 18l-6-6 6-6" />
      </svg>
      <span className="sr-only">Back to </span>
      <span className="truncate">{children}</span>
    </a>
  );
}

function Empty({ title, hint = "Pick another period, or Both at the top." }: { title: string; hint?: string }) {
  return (
    <section aria-live="polite" className="mt-8">
      <h1 className={SMALLER}>{title}</h1>
      <p className="mt-4 text-lg text-muted">{hint}</p>
    </section>
  );
}

function Headline({ title, also, small }: { title: string; also: string; small?: boolean }) {
  return (
    <section aria-live="polite" className={`max-w-3xl ${small ? "mt-3" : "mt-8"}`}>
      <h1 className={small ? SMALLER : BIG}>{title}</h1>
      {also && <p className="mt-4 text-lg text-muted">{also}</p>}
    </section>
  );
}

const matching = (n: number, one: string, many: string, q: string) => `${count(n, one, many)} ${n === 1 ? "matches" : "match"} “${q.trim()}”`;

function NoMatch({ q, period }: { q: string; period: Period }) {
  return (
    <p aria-live="polite" className="mt-8 rounded-xl border border-line bg-surface px-6 py-10 text-center text-muted">
      Nothing matches “{q.trim()}” {when(period)}. Try fewer words, or clear the search.
    </p>
  );
}

const PER_PAGE = 5; // biggest first unless you choose otherwise, so the first page already shows where it went

function Rows({ id = "usage-list", title, sorter, filters, heads, children }: { id?: string; title: string; sorter: ReactNode; filters: string; heads?: string[]; children: ReactNode[] }) {
  const pg = usePage(children, filters, PER_PAGE);
  if (!children.length) return null;
  return (
    <section aria-label={title} className="mt-12">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <h2 className="min-w-0 font-display text-xl font-bold tracking-tight">{title}</h2>
        {sorter}
      </div>
      {heads && (
        <div className="mt-4 flex justify-end gap-3 pr-[42px]">
          <span className="sr-only">Share of:</span>
          {heads.map((h) => (
            <span key={h} className="w-12 shrink-0 text-right text-sm text-muted">{h}</span>
          ))}
        </div>
      )}
      <ul id={id} className={`${heads ? "mt-2" : "mt-4"} scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface`}>{pg.rows}</ul>
      <Pager {...pg} target={`#${id}`} />
    </section>
  );
}

function Row({ home, title, hint, line, share, second, ...go }: Go & { home?: string; title: string; hint?: string; line: string; share: number | null; second?: number | null }) {
  return (
    <li className="border-t border-line first:border-t-0">
      <a {...go} title={hint} className="flex items-center gap-3 px-4 py-3.5 transition-colors duration-150 hover:bg-hover/60">
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            {home && <HomeTag id={home} />}
            <span className="truncate font-medium">{title}</span>
          </span>
          <span className="mt-1 block text-sm text-muted">{line}</span>
        </span>
        <Share value={share} />
        {second !== undefined && <span className="w-12 shrink-0 text-right tabular-nums text-muted">{second === null ? "?" : pct(second)}</span>}
        <Chevron open={false} />
      </a>
    </li>
  );
}

function ChatPage({ chat, project, period }: { chat: UsageChat; project: UsageProject; period: Period }) {
  const [top, setTop] = useState(false);
  const fine = checked(chat);
  return (
    <>
      <section aria-live="polite" className="mt-8">
        <h1 className={SMALLER}>{chat.title}</h1>
        <p className="mt-3 flex items-center gap-2 text-lg text-muted">
          <HomeTag id={project.home} />
          {chat.share === null ? chatLine(chat) : `${pct(shareOf(chat.share, project.share))} of ${project.name} · ${pct(chat.share)} ${of(period)}`}
        </p>
      </section>
      {chat.share !== null && (
        <>
          {!chat.reasons.length && <p className="mt-8 text-lg">Nothing unusual in this chat.</p>}
          <ul className="mt-8 space-y-4">
            {chat.reasons.map((r) => (
              <Problem key={r.kind} chat={chat} reason={r} period={period} />
            ))}
          </ul>
          {fine && <p className="mt-5 max-w-2xl text-sm text-muted">Also checked, nothing to fix: {fine}.</p>}
        </>
      )}
      <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-2">
        {chat.turns.length > 0 && (
          <button onClick={() => setTop(!top)} aria-expanded={top} className="flex items-center gap-1.5 font-medium">
            The messages that used the most <Chevron open={top} />
          </button>
        )}
        <a href={`/chat/?id=${chat.id}`} className={LINK}>Open this chat</a>
      </div>
      {top && (
        <div className="fade-in mt-2">
          <p className="flex justify-end gap-3 px-[17px] text-sm text-muted">
            <span className="sr-only">Share of:</span>
            <span className="w-12 text-right">Chat</span>
            <span className="w-12 text-right">{column(period)}</span>
          </p>
          <ul className="mt-1.5 rounded-xl border border-line bg-surface px-4 py-2">
            {chat.turns.map((t) => (
              <li key={t.index}>
                <a href={`/chat/?id=${chat.id}&turn=${t.index}`} className="group flex items-baseline gap-3 py-1.5">
                  <span className="flex min-w-0 flex-1 flex-col sm:flex-row sm:items-baseline sm:gap-3">
                    <span className="w-16 shrink-0 text-sm tabular-nums text-muted">Turn {t.index + 1}</span>
                    <span className="min-w-0 truncate underline decoration-line-strong underline-offset-4 group-hover:decoration-fg">{t.title || "Before your first message"}</span>
                  </span>
                  <span className="w-12 shrink-0 text-right font-medium tabular-nums">{pct(shareOf(t.share, chat.share))}</span>
                  <span className="w-12 shrink-0 text-right tabular-nums text-muted">{pct(t.share)}</span>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function Problem({ chat, reason, period }: { chat: UsageChat; reason: Reason; period: Period }) {
  const row = "grid gap-x-6 gap-y-1.5 p-5 sm:grid-cols-[6rem_1fr]";
  return (
    <li className="overflow-hidden rounded-xl border border-bad/30 bg-surface">
      <dl>
        <div className={`${row} bg-bad-soft`}>
          <Mark tone="text-bad" d="M12 4L2.5 20h19zM12 10v4.5M12 17.2v.3">Problem</Mark>
          <dd>
            <p className="text-lg font-semibold leading-snug text-bad">{inChat(chat, reason, period)}</p>
            <p className="mt-1">{why(reason)}</p>
          </dd>
        </div>
        <div className={row}>
          <Mark tone="text-ok" d="M5 12.5l4.5 4.5L19 7.5">Solution</Mark>
          <dd>
            <ul className="max-w-2xl space-y-2">
              {steps(reason).map((s) => (
                <li key={s.text} className="flex items-center justify-between gap-4">
                  {s.href ? <a href={s.href} className={LINK}>{s.text}</a> : <span><Sentence step={s} /></span>}
                  {s.copy && <CopyButton text={s.copy} />}
                </li>
              ))}
            </ul>
          </dd>
        </div>
      </dl>
    </li>
  );
}

// "Problem" or "Solution": the icon and the word say it, so nobody depends on the colour.
function Mark({ tone, d, children }: { tone: string; d: string; children: string }) {
  return (
    <dt className="flex items-center gap-2 self-start font-semibold leading-6">
      <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 ${tone}`}>
        <path d={d} />
      </svg>
      {children}
    </dt>
  );
}

function Switch<T extends string>({ label, options, value, onPick }: { label: string; options: { id: T; label: string }[]; value: T; onPick: (id: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line bg-surface p-0.5 text-sm">
      {options.map((o) => (
        <button
          key={o.id}
          role="radio"
          aria-checked={value === o.id}
          onClick={() => onPick(o.id)}
          className={`rounded-md px-3 py-1 transition-colors duration-150 ${value === o.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function DateInput({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="flex items-center gap-2">
      <span className="text-muted">{label}</span>
      <input type="date" value={value} onChange={(e) => onChange(e.target.value)} className="rounded-lg border border-line bg-surface px-3 py-1 focus:border-accent focus:outline-none" />
    </label>
  );
}

function CopyButton({ text }: { text: string }) {
  const [said, setSaid] = useState("Copy");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("Couldn't copy");
    }
    setTimeout(() => setSaid("Copy"), 2000);
  };
  return (
    <button onClick={copy} aria-label={`Copy ${text}`} className="shrink-0 rounded-lg border border-line px-2.5 py-1 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg">
      <span aria-live="polite">{said}</span>
    </button>
  );
}

// The command inside the sentence stands out, so it is clear what to type.
function Sentence({ step }: { step: Step }) {
  if (!step.copy) return <>{step.text}</>;
  const [before, after] = step.text.split(step.copy);
  return (
    <>
      {before}
      <code className="rounded border border-line bg-bg px-1.5 py-0.5 font-mono text-[0.9em]">{step.copy}</code>
      {after}
    </>
  );
}

function Share({ value }: { value: number | null }) {
  return (
    <span className="flex shrink-0 items-center gap-3 tabular-nums">
      <span aria-hidden className="hidden h-1.5 w-28 overflow-hidden rounded-full bg-line sm:block">
        <span className="block h-full rounded-full bg-accent" style={{ width: `${(value ?? 0) * 100}%` }} />
      </span>
      <span className="w-12 text-right font-medium">{value === null ? "?" : pct(value)}</span>
    </span>
  );
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 text-muted transition-transform duration-150 motion-reduce:transition-none ${open ? "rotate-90" : ""}`}>
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

function NotCounted({ list }: { list: Unknown[] }) {
  if (!list.length) return null;
  return (
    <p className="mt-4 text-sm text-warn">
      Not counted, because their price isn&apos;t known: {list.map((u) => `${u.model} (${count(u.replies, "reply", "replies")})`).join(", ")}.
    </p>
  );
}

function Counted({ data, usd, spent, missing, home, chats }: { data: Usage; usd: Dollars | null; spent: number | null; missing: boolean; home: string; chats: number }) {
  const broken = usd?.failed.some((h) => home === "all" || h === home);
  return (
    <section aria-labelledby="counted" className="mt-12 rounded-xl border border-line bg-surface p-5">
      <h2 id="counted" className="font-medium">How is this counted?</h2>
      <ul className="mt-2.5 max-w-3xl list-disc space-y-1.5 pl-5 text-sm text-muted">
        <li>{count(data.replies, "reply", "replies")} from Claude in {count(chats, "chat", "chats")}. Every percentage is a share of all of them together.</li>
        <li>
          Text that Claude writes costs more than text it reads again, so shares follow{" "}
          <a href={data.prices.source} target="_blank" rel="noreferrer noopener" className={LINK}>Anthropic&apos;s API prices</a> of{" "}
          {new Date(`${data.prices.date}T00:00`).toLocaleDateString(undefined, { dateStyle: "medium" })}. Your plan&apos;s limit may count differently, and Claude Code doesn&apos;t save how much of it is left.
        </li>
        <li>The reasons can overlap, so they don&apos;t add up to 100%.</li>
        <li>Only chats still on this computer count. A deleted chat takes its usage with it.</li>
        {spent !== null && <li>Through the API this would have cost about ${spent.toFixed(2)} (from ccusage). It isn&apos;t what your plan charged.</li>}
        {usd && !usd.found && <li>To see dollar amounts, install ccusage.</li>}
        {missing && !broken && <li>ccusage doesn&apos;t know the price of a model you used then, so there is no dollar amount. Updating ccusage may help.</li>}
        {broken && <li>ccusage is installed, but gave no usable answer.</li>}
      </ul>
    </section>
  );
}
