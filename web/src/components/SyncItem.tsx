"use client";

import { useEffect, useState } from "react";
import { api, Refused } from "@/lib/api";
import { at, byFolder, fileMark, groupOf, guardsHref, kindName, nameOf, place, viewsOf, whatIs, type Compared, type SyncDetail, type SyncFile, type SyncRow } from "@/lib/sync";
import { Diff } from "@/components/ChangeDialog";
import { CopyLine } from "@/components/ExplainDrawer";
import { HomeTag } from "@/components/HomeTag";
import { Contents, Icon, Mono, Row, Sep } from "@/components/ItemView";
import { LiveBell } from "@/components/LiveBell";
import { TextSkeleton } from "@/components/Skeleton";
import { CopyButtons, type Copy } from "@/components/SyncCopy";

// One row of the Sync page as a full page, like an Inventory item: what it is, where it is, what to check, and its
// files to read before anything is copied. It only shows; the buttons at the top open the same confirm as the list.

const DIFF = "diff";
const day = (s: number) => new Date(s * 1000).toLocaleDateString(undefined, { dateStyle: "medium" });
const say = (e: unknown) => (e instanceof Refused ? e.detail : "Couldn't read this. Try Read again on the Sync page.");

export function SyncItem({ row, homes, read, copying, onCopy, onBack }: { row: SyncRow; homes: { id: string }[]; read: number; copying: Copy | null; onCopy: (c: Copy) => void; onBack: () => void }) {
  const [name, more] = nameOf(row);
  const { id, state, kind } = row;
  const [detail, setDetail] = useState<SyncDetail | null>(null);
  const [compared, setCompared] = useState<Compared | null>(null);
  const [failed, setFailed] = useState("");
  useEffect(() => {
    let on = true;
    setFailed("");
    const compare = state === "different" && kind !== "mcp" && kind !== "hook";
    Promise.all([api.syncItem(id), compare ? api.syncCompare(id) : null]).then(
      ([d, c]) => on && (setDetail(d), setCompared(c)),
      (e) => on && setFailed(say(e)),
    );
    return () => void (on = false);
  }, [id, state, kind, read]);

  const other = homes.find((h) => h.id !== row.only)?.id ?? "";
  const wide = (detail?.files.length ?? 0) > 1;
  return (
    <>
      <header className="sticky top-0 z-30 bar border-b border-line bg-surface">
        <div className="flex min-h-16 flex-wrap items-center gap-x-4 gap-y-3 px-5 py-3">
          <button onClick={onBack} aria-label="Back" title="Back" className="grid size-9 shrink-0 place-items-center rounded-lg border border-line text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg">
            <Icon d="M15 18l-6-6 6-6" />
          </button>
          <div className="min-w-[12rem] flex-1">
            <h1 className="truncate font-display text-[17px] font-bold leading-tight tracking-[-0.01em]" title={name}>{name}</h1>
            <p className="mt-1 flex min-w-0 items-center gap-2.5 overflow-hidden text-[12.5px] text-muted">
              {row.sides.map((s) => <span key={s.home} className="shrink-0"><HomeTag id={s.home} label={place(s.home)} /></span>)}
              <span className="shrink-0">{kindName(row)}</span>
              {more && <><Sep /><span className={`min-w-0 truncate ${kind === "setting" ? "font-mono" : ""}`}>{more}</span></>}
            </p>
          </div>
          <div className="text-sm">
            {row.make ? (
              <a href={guardsHref(row.make)} className="inline-block rounded-lg border border-line-strong bg-surface px-3 py-1.5 font-medium hover:bg-hover">Make it on {place(row.make)}</a>
            ) : (
              <CopyButtons row={row} copying={copying} onCopy={onCopy} />
            )}
          </div>
          <LiveBell />
        </div>
      </header>
      <main className={`fade-in mx-auto px-6 pb-24 pt-10 ${wide ? "max-w-6xl" : "max-w-3xl"}`}>
        <h2 className="mb-2 text-sm font-medium text-muted">Details</h2>
        <dl className="overflow-hidden rounded-xl border border-line bg-surface [&>div:first-child]:border-t-0">
          <Row label="What it is">{whatIs(row)}</Row>
          {homes.map((h) => {
            const s = row.sides.find((x) => x.home === h.id);
            return <Row key={h.id} label={place(h.id)}>{s ? <Mono>{s.where}</Mono> : <span className="text-muted">Not there</span>}</Row>;
          })}
          {row.changed && <Row label="Changed">{row.changed === "both" ? "On both sides" : `Only ${at(row.changed)}`}, since they were last the same ({day(row.since!)}).</Row>}
          {row.flags.length > 0 && (
            <Row label={groupOf(row) === "copy" ? "Check first" : "Good to know"}>
              <ul className="space-y-1.5 [overflow-wrap:anywhere]">{row.flags.map((f) => <li key={f.to + f.text}>{f.text}</li>)}</ul>
            </Row>
          )}
          {row.why && <Row label="Why no copy"><span className="[overflow-wrap:anywhere]">{row.why}</span></Row>}
          {row.command && <Row label="How to add it">Run this in a terminal {at(other)}:<CopyLine text={row.command} /></Row>}
        </dl>
        {failed ? (
          <p className="mt-8 text-sm text-bad">{failed}</p>
        ) : !detail ? (
          <div className="mt-8"><TextSkeleton lines={8} /></div>
        ) : detail.files.length ? (
          <Files row={row} files={detail.files} compared={compared} read={read} />
        ) : detail.values.length ? (
          <Values detail={detail} compared={compared} />
        ) : null}
      </main>
    </>
  );
}

/** The files, and the one that is picked. With a single file there is nothing to pick. */
function Files({ row, files, compared, read }: { row: SyncRow; files: SyncFile[]; compared: Compared | null; read: number }) {
  const [picked, setPicked] = useState("");
  const file = files.find((f) => f.name === picked) ?? files[0];
  if (files.length === 1) return <File row={row} file={file} compared={compared} read={read} className="mt-8" />;
  return (
    <div className="mt-8 grid grid-cols-[minmax(0,1fr)] items-start gap-6 md:grid-cols-[17rem_minmax(0,1fr)]">
      <nav aria-label="Files">
        <h2 className="mb-2 py-1 text-sm font-medium text-muted">{files.length} files</h2>
        <div className="max-h-[70vh] overflow-y-auto rounded-xl border border-line bg-surface p-1.5 text-sm max-md:max-h-60">
          {byFolder(files).map((g) => (
            <div key={g.folder}>
              {g.folder && <p className="px-2.5 pb-1 pt-2.5 text-xs text-muted [overflow-wrap:anywhere]">{g.folder}/</p>}
              {g.files.map((f) => {
                const mark = f.keys ? "Not shown" : fileMark(row, f);
                return (
                  <button key={f.name} onClick={() => setPicked(f.name)} aria-current={f === file || undefined} className={`flex w-full items-baseline justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left transition-colors duration-150 ${g.folder ? "pl-5" : ""} ${f === file ? "bg-hover font-medium" : "text-muted hover:text-fg"}`}>
                    <span className="min-w-0 [overflow-wrap:anywhere]">{g.folder ? f.name.slice(g.folder.length + 1) : f.name}</span>
                    {mark && <span className={`shrink-0 text-xs font-normal ${mark === "Different" ? "text-warn" : "text-muted"}`}>{mark}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>
      <File key={file.name} row={row} file={file} compared={compared} read={read} />
    </div>
  );
}

function File({ row, file, compared, read, className = "" }: { row: SyncRow; file: SyncFile; compared: Compared | null; read: number; className?: string }) {
  const views = viewsOf(file);
  const [want, setView] = useState("");
  const view = views.includes(want) ? want : views[0];
  const diff = compared?.files.find((f) => f.name === file.name);
  return (
    <div className={className}>
      <Switch views={views} view={view} onView={setView} />
      {view === DIFF ? (
        !diff ? <p className="text-sm text-muted">wellkept can&apos;t show this difference. Look at both sides instead.</p>
        : diff.diff.length ? <Lines name={file.name} diff={diff.diff} />
        : <p className="text-sm">{diff.hidden ? "The lines that differ aren't shown, because they can hold a key." : "The difference isn't in a line of text: a picture, or only the last line break."}</p>
      ) : (
        <Text key={view} row={row.id} home={view} name={file.name} read={read} />
      )}
    </div>
  );
}

function Text({ row, home, name, read }: { row: string; home: string; name: string; read: number }) {
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    api.syncText(row, home, name).then(
      (r) => on && (setText(r.text), setFailed(null)),
      (e) => on && (setText(null), setFailed(say(e))),
    );
    return () => void (on = false);
  }, [row, home, name, read]);
  return <Contents title={name} text={text} failed={failed} plain={!name.endsWith(".md")} className="" />;
}

/** A setting or a hook: its entry on each side. Two lists are compared by what only one of them has. */
function Values({ detail, compared }: { detail: SyncDetail; compared: Compared | null }) {
  const lines = compared?.files.find((f) => f.diff.length);
  const sides = detail.values.map((v) => v.home);
  const views = lines || compared?.names ? [DIFF, ...sides] : sides;
  const [want, setView] = useState("");
  const view = views.includes(want) ? want : views[0];
  return (
    <div className="mt-8">
      <Switch views={views} view={view} onView={setView} />
      {view !== DIFF ? (
        <Contents title="In settings.json" text={detail.values.find((v) => v.home === view)!.text} failed={null} plain className="" />
      ) : compared?.names ? (
        <div className="space-y-4 rounded-xl border border-line bg-surface px-6 py-5 text-sm">
          {compared.names.every((s) => !s.only.length) && <p>Both have the same entries. Only their order is different.</p>}
          {compared.names.filter((s) => s.only.length).map((s) => (
            <div key={s.home}>
              <h3 className="font-medium text-muted">Only {at(s.home)}</h3>
              <ul className="mt-1 space-y-0.5">{s.only.map((n) => <li key={n} className="[overflow-wrap:anywhere]">{n}</li>)}</ul>
            </div>
          ))}
        </div>
      ) : (
        <Lines name="settings.json" diff={lines!.diff} />
      )}
    </div>
  );
}

const Lines = ({ name, diff }: { name: string; diff: string[] }) => (
  <>
    <p className="mb-3 text-sm text-muted">Lines with <span className="font-mono text-bad">−</span> are only in WSL, lines with <span className="font-mono text-ok">+</span> only on Windows.</p>
    <Diff lines={diff} title={name} tall />
  </>
);

function Switch({ views, view, onView }: { views: string[]; view: string; onView: (v: string) => void }) {
  if (views.length < 2) return null;
  return (
    <div role="radiogroup" aria-label="Which version" className="mb-4 flex w-fit max-w-full rounded-lg border border-line bg-surface p-0.5 text-sm">
      {views.map((v) => (
        <button key={v} role="radio" aria-checked={view === v} onClick={() => onView(v)} className={`whitespace-nowrap rounded-md px-3 py-1.5 transition-colors duration-150 ${view === v ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
          {v === DIFF ? "Differences" : place(v)}
        </button>
      ))}
    </div>
  );
}
