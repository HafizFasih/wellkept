"use client";

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ERRORS } from "@/lib/api";
import { goBack } from "@/lib/back";
import { badLine, because, groupOf, GROUPS, guardsHref, headingOf, headline, inGroup, isBad, kindName, KINDS, nameOf, nextStep, sub, type Group, type Sync, type SyncRow } from "@/lib/sync";
import { useKept } from "@/lib/useKept";
import { UndoBar, type Done } from "@/components/ItemView";
import { Pager, usePage } from "@/components/Pager";
import { Picker } from "@/components/Picker";
import { Rail } from "@/components/Rail";
import { CopyDialog, type Copy } from "@/components/SyncCopy";
import { SyncItem } from "@/components/SyncItem";
import { PageSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";

// What differs between the WSL home and the Windows home, in groups by what you can do about it. Each row has
// one button, the next step; a click on the row opens its own page, with its files to read (SyncItem.tsx). Copying is in
// SyncCopy.tsx, one row at a time, never by itself.

const EMPTY: Record<Group, string> = {
  copy: "Nothing to copy from one side to the other.",
  hand: "Nothing to set up by hand.",
  same: "Nothing is the same on both sides yet.",
};

export default function SyncPage() {
  const { data, error, load, updated, waiting } = useKept<Sync>("sync", api.sync);
  const [group, setGroup] = useState<Group | "">(""); // "": the first one that has something
  const [kind, setKind] = useState("");
  const [open, setOpen] = useState(""); // the row whose page is shown
  const was = useRef(0); // where the list stood
  const [done, setDone] = useState<Done | null>(null); // the last copy, for Undo
  const [copy, setCopy] = useState<Copy | null>(null);
  const noCopy = useCallback(() => setCopy(null), []);

  useEffect(() => {
    const look = () => {
      const q = new URLSearchParams(location.search);
      setGroup(GROUPS.find((g) => g.id === q.get("show"))?.id ?? "");
      setKind(q.get("kind") ?? "");
      setOpen(q.get("item") ?? "");
    };
    look();
    addEventListener("popstate", look);
    load().then(() => api.ping().catch(() => {}));
    return () => removeEventListener("popstate", look);
  }, [load]);
  const go = (g: Group | "", k: string, item: string) => {
    const q = new URLSearchParams({ ...(g && { show: g }), ...(k && { kind: k }), ...(item && { item }) }).toString();
    const url = location.pathname + (q ? `?${q}` : "");
    if (item) history.pushState(null, "", url);
    else history.replaceState(history.state, "", url);
  };
  const enter = (id: string) => {
    was.current = scrollY;
    setOpen(id);
    go(group, kind, id);
  };
  const back = () => goBack(() => (setOpen(""), go(group, kind, "")));
  const pick = (g: Group | "", k: string) => {
    setGroup(g);
    setKind(k);
    go(g, k, "");
  };

  const all = useMemo(() => data?.rows ?? [], [data]);
  const count = (g: Group) => all.filter((r) => groupOf(r) === g).length;
  const shown = group || GROUPS.find((g) => count(g.id))?.id || "copy";
  const listed = useMemo(() => inGroup(all, shown), [all, shown]);
  const rows = useMemo(() => listed.filter((r) => !kind || r.kind === kind), [listed, kind]);
  const pg = usePage(rows, `${shown} ${kind}`);
  const picked = all.find((r) => r.id === open);
  const inside = !!picked;
  useEffect(() => void window.scrollTo(0, inside ? 0 : was.current), [inside]);
  const bad = badLine(all);

  return (
    <div className="flex">
      <Rail active="sync" />
      <div className="min-w-0 flex-1">
        {picked ? (
          <SyncItem key={picked.id} row={picked} homes={data!.homes} read={data!.generated_at} copying={copy} onCopy={setCopy} onBack={back} />
        ) : (<>
        <TopBar section="Sync" onReload={() => void load(true)} updated={updated} stopped={data?.stopped} />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : !data ? (
            <PageSkeleton cells={1}>{waiting}</PageSkeleton>
          ) : !data.homes.length ? (
            <section className="max-w-3xl">
              <h1 className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">Only one side here.</h1>
              <p className="mt-4 text-lg text-muted">This page compares Claude Code in WSL with Claude Code on Windows, and wellkept found only one of them.</p>
            </section>
          ) : (
            <>
              <section aria-live="polite" className="max-w-3xl">
                <h1 className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">{headline(all)}</h1>
                <p className="mt-4 text-lg">
                  {bad && <span className="font-medium text-bad">{bad} </span>}
                  <span className="text-muted">{sub(all)} Each side has its own Claude Code. Nothing is copied until you confirm.</span>
                </p>
                {data.problems.map((p) => (
                  <p key={p.text} className="mt-3 text-sm text-warn">{p.text}</p>
                ))}
                {data.left_out.length > 0 && <p className="mt-3 text-sm text-muted">Not compared: {data.left_out.join(", ")}.</p>}
              </section>

              {all.length > 0 && (
                <>
                  <div className="mt-10 flex flex-wrap items-end justify-between gap-3 text-sm">
                    <div role="radiogroup" aria-label="Which things" className="flex w-fit max-w-full rounded-lg border border-line bg-surface p-0.5">
                      {GROUPS.map((g) => (
                        <button key={g.id} role="radio" aria-checked={shown === g.id} onClick={() => pick(g.id, "")} className={`whitespace-nowrap rounded-md px-3 py-1.5 transition-colors duration-150 max-sm:px-2 ${shown === g.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
                          <span className="max-sm:hidden">{g.label}</span><span className="sm:hidden">{g.short}</span><span className="ml-1.5 font-mono text-xs tabular-nums opacity-70 dark:opacity-100">{count(g.id)}</span>
                        </button>
                      ))}
                    </div>
                    <Picker
                      label="Kind"
                      noun="kinds"
                      anyLabel="All kinds"
                      value={kind}
                      onChange={(k) => pick(group, k)}
                      options={Object.keys(KINDS)
                        .map((k) => ({ value: k, label: KINDS[k].one, count: listed.filter((r) => r.kind === k).length, noun: "things" }))
                        .filter((o) => o.count || o.value === kind)}
                    />
                  </div>
                  {rows.length ? (
                    <ul id="sync-list" aria-label="Compared" className="mt-4 scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface text-sm">
                      {pg.rows.map((r, k) => (
                        <Fragment key={r.id}>
                          {(k === 0 || headingOf(pg.rows[k - 1]) !== headingOf(r)) && <li className={`border-t border-line bg-bg/60 px-4 py-2 font-medium first:border-t-0 max-sm:px-3 ${isBad(r) ? "text-bad" : "text-muted"}`}>{headingOf(r)}</li>}
                          <Row row={r} copying={copy} onOpen={() => enter(r.id)} onCopy={setCopy} />
                        </Fragment>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-4 rounded-xl border border-line bg-surface px-6 py-10 text-center text-sm text-muted">{kind ? "Nothing here of this kind." : EMPTY[shown]}</p>
                  )}
                  <Pager {...pg} target="#sync-list" />
                  <p className="mt-4 max-w-2xl text-xs leading-relaxed text-muted">
                    Other line endings count as the same. Not compared: skills from claude.ai (it brings them to both sides itself), files inside plugins, plugins of a single project, and login files, which wellkept never opens.
                  </p>
                </>
              )}
            </>
          )}
        </main>
        </>)}
      </div>
      <CopyDialog copy={copy} onClose={noCopy} onDone={(d) => (setDone(d), void load())} />
      {done && <UndoBar done={done} onClose={() => setDone(null)} onUndone={() => load()} />}
    </div>
  );
}

function Row({ row, copying, onOpen, onCopy }: { row: SyncRow; copying: Copy | null; onOpen: () => void; onCopy: (c: Copy) => void }) {
  const [name, more] = nameOf(row);
  const step = nextStep(row);
  const why = because(row);
  const check = groupOf(row) === "copy" && row.flags.length > 0;
  const button = "relative z-10 inline-block whitespace-nowrap rounded-lg border border-line px-3 py-1.5 hover:bg-hover disabled:opacity-50"; // over the row's own click
  return (
    <li className="relative flex items-center gap-x-4 border-t border-line px-4 py-3 transition-colors duration-150 hover:bg-hover/60 max-sm:gap-x-3 max-sm:px-3">
      <span className="w-24 shrink-0 text-muted max-sm:hidden">{kindName(row)}</span>
      <div className="min-w-0 flex-1">
        <button onClick={onOpen} className="text-left font-medium [overflow-wrap:anywhere] after:absolute after:inset-0">{name}</button>
        <p className="text-xs text-muted [overflow-wrap:anywhere]">
          <span className="sm:hidden">{kindName(row)}{more && ", "}</span>
          <span className={row.kind === "setting" ? "font-mono" : ""}>{more}</span>
        </p>
        {why && <p className={`mt-0.5 text-xs [overflow-wrap:anywhere] ${isBad(row) ? "text-bad" : "text-muted"}`}>{why}</p>}
        {check && <p className="mt-0.5 text-xs font-medium text-warn sm:hidden">Check first</p>}
      </div>
      {check && <span className="shrink-0 text-xs font-medium text-warn max-sm:hidden">Check first</span>}
      {step && (
        <span className="shrink-0 text-right">
          {step.to === "guard" ? (
            <a href={guardsHref(row.make!)} aria-label={`${step.label}: ${name}`} className={button}>{step.label}</a>
          ) : (
            <button disabled={step.to === "copy" && !!copying} onClick={() => (step.to === "copy" ? onCopy({ row, to: row.copy_to[0] }) : onOpen())} aria-label={`${step.label}: ${name}`} className={button}>
              {copying?.row.id === row.id ? "Looking…" : step.label}
            </button>
          )}
        </span>
      )}
    </li>
  );
}
