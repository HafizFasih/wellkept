"use client";

import { useState } from "react";
import { api, Refused } from "@/lib/api";
import { shortPath } from "@/lib/describe";
import { costLine, headline, leakLine, SAY_ENV, splitStop, switchTo, whatItDoes, type GuardFile, type GuardPreview, type GuardRemoval, type GuardRow, type Guards, type Idea, type NewGuard, type Place } from "@/lib/guards";
import { ChangeDialog, Diff } from "./ChangeDialog";
import { chatLink, commands, COUNTED, stopped, stopTime, type HookLog } from "@/lib/hooks";
import { HomeTag } from "./HomeTag";
import type { Done } from "./ItemView";
import { Picker } from "./Picker";
import { RowsSkeleton } from "@/components/Skeleton";

// In the Inventory: what stands around the table of guards (the table is the same as every
// section's, see asItem), and the parts of a guard's own page. Making one is two steps: the words, then exactly what is written and what it can't stop.

const button = "shrink-0 rounded-lg border border-line-strong bg-surface px-3 py-1.5 text-sm hover:border-fg";
const quiet = "underline decoration-line-strong underline-offset-4 hover:decoration-fg";
const field = "mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm focus:border-accent focus:outline-none";
const NONE: never[] = [];
const why = (e: unknown, then: string) => (e instanceof Refused ? e.detail : then);
const folder = (p: string) => shortPath(p, 1).replace("…/", "");
const homeName = (id: string) => (id === "windows" ? "Windows" : id === "local" ? "This machine" : "WSL");

type Props = { data: Guards; home: string; q: string; onDone: (d: Done) => void };

const has = (q: string, home: string) => {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return (x: { home: string }) => (home === "all" || x.home === home) && words.every((w) => JSON.stringify(x).toLowerCase().includes(w));
};

export const GuardsFailed = ({ onRetry }: { onRetry: () => void }) => (
  <div role="alert" className="mt-4 rounded-xl border border-line bg-surface px-4 py-4 text-sm">
    <p className="font-medium">wellkept couldn&apos;t read your guards</p>
    <p className="mt-1 text-muted">So it can&apos;t say whether they work. Check ~/.wellkept/log.txt for the error, then try again.</p>
    <button onClick={onRetry} className={`${button} mt-3`}>Read again</button>
  </div>
);

/** Above the table: how many are on, "Make a guard", and .env files at risk. */
export function GuardsHead({ data, home, q, onDone }: Props) {
  const [make, setMake] = useState(false);
  const guards = data.guards.filter((g) => home === "all" || g.home === home);
  const open = data.leaks.filter(has(q, home)).filter((l) => l.state === "not-ignored");
  return (
    <div className="mt-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <p className="max-w-2xl text-muted">
          <span className={guards.some((g) => g.state === "broken" || g.state === "off") ? "text-bad" : "text-fg"}>{headline(guards)}</span> A guard stops a command before it runs and tells Claude what to do instead.
        </p>
        <button onClick={() => setMake(true)} className={`${button} ml-auto max-[760px]:ml-0`}>
          Make a guard
        </button>
      </div>

      {open.length > 0 && (
        <section aria-label=".env files git doesn't ignore" className="mt-5 rounded-xl border border-bad/30 bg-bad-soft px-4 py-3">
          <h3 className="font-medium text-bad">{open.length === 1 ? "A .env file could be committed by mistake" : `${open.length} .env files could be committed by mistake`}</h3>
          <ul className="mt-2 space-y-1.5">
            {open.map((l) => {
              const line = leakLine(l);
              return (
                <li key={l.home + l.project + l.file} className="leading-relaxed">
                  <span className="font-mono text-[13px]">{folder(l.project)}/{l.file}</span>: {line.text} Add <code className="font-mono text-[13px]">{line.fix}</code> to its .gitignore. <Copy text={line.fix ?? ""} />
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {make && <MakeGuard from={{}} places={data.places} home={home} onClose={() => setMake(false)} onDone={onDone} />}
    </div>
  );
}

/** Below the table: rules that could be guards, and what is good to know about .env files. */
export function GuardsMore({ data, home, q, onDone }: Props) {
  const [make, setMake] = useState<Partial<NewGuard> | null>(null);
  const ideas = data.ideas.filter(has(q, home));
  const known = data.leaks.filter(has(q, home)).filter((l) => l.state === "in-git");
  return (
    <div className="text-sm">
      {ideas.length > 0 && (
        <section className="mt-8">
          <h3 className="font-display text-lg font-bold tracking-tight">Rules that could be guards</h3>
          <p className="mt-1 max-w-2xl text-muted">Claude can forget a written rule. These name a command, so a guard can hold them.</p>
          <ul className="mt-3 overflow-hidden rounded-xl border border-line bg-surface">
            {ideas.map((i) => (
              <li key={i.home + i.where + i.stop.join()} className="flex items-start gap-4 border-t border-line px-4 py-3 first:border-t-0 max-[760px]:flex-col max-[760px]:gap-2">
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2">{i.text.replace(/[`*]/g, "")}</p>
                  <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                    <HomeTag id={i.home} label={homeName(i.home)} />
                    <span className="break-all font-mono">{i.where}</span>
                  </p>
                </div>
                <button onClick={() => setMake(i)} className={button}>Make a guard</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {(known.length > 0 || data.unchecked.length > 0) && (
        <div className="mt-6 max-w-2xl space-y-1 text-xs leading-relaxed text-muted">
          {known.map((l) => (
            <p key={l.home + l.project + l.file}><span className="font-mono">{folder(l.project)}/{l.file}</span> {leakLine(l).text}</p>
          ))}
          {data.unchecked.length > 0 && <p>Git couldn&apos;t be asked about .env files in: {data.unchecked.map((p) => folder(p)).join(", ")}.</p>}
        </div>
      )}

      {make && <MakeGuard from={make} places={data.places} home={home} onClose={() => setMake(null)} onDone={onDone} />}
    </div>
  );
}

type Change = "on" | "off" | "update" | "remove";
const WORDS: Record<Change, { ask: string; button: string; done: string }> = {
  on: { ask: "Turn on this guard?", button: "Turn on", done: "The guard is on." },
  off: { ask: "Turn off this guard?", button: "Turn off", done: "The guard is off." },
  update: { ask: "Update this guard?", button: "Update", done: "The guard is updated." },
  remove: { ask: "Remove this guard?", button: "Remove", done: "The guard is removed." },
};

/** On a guard's page, in its header. */
export function GuardButtons({ guard, className, danger, onDone }: { guard: GuardRow; className: string; danger: string; onDone: (d: Done, leave: boolean) => void }) {
  const [change, setChange] = useState<Change | null>(null);
  const to = switchTo(guard);
  return (
    <>
      {to && <button onClick={() => setChange(to)} className={className}>{to === "on" ? "Turn on" : "Turn off"}</button>}
      {guard.stale && <button onClick={() => setChange("update")} className={className}>Update</button>}
      <button onClick={() => setChange("remove")} className={danger}>Remove</button>
      {change && <ChangeGuard guard={guard} what={change} onClose={() => setChange(null)} onDone={(d) => onDone(d, change === "remove")} />}
    </>
  );
}

const FIRST = 5;

/** On a guard's page: every command it stopped, each with its chat. */
export function GuardStops({ guard, log, failed }: { guard: GuardRow; log: HookLog | null; failed: boolean }) {
  const [more, setMore] = useState(false);
  const b = log ? stopped(log.blocks, guard) : undefined;
  if (failed && !log) return null;
  const waiting = !log || (log.running && !b);
  const list = b?.all.slice(0, more ? undefined : FIRST) ?? [];
  return (
    <section aria-label="What it stopped" className="mt-8">
      <h2 className="mb-2 text-sm font-medium text-muted">{b ? `Stopped ${commands(b.n)}` : "Stopped"}</h2>
      {waiting ? (
        <RowsSkeleton rows={1} cells={0} />
      ) : !b ? (
        <p className="rounded-xl border border-line bg-surface px-4 py-3 text-sm">Nothing yet.</p>
      ) : (
        <ul className="overflow-hidden rounded-xl border border-line bg-surface text-sm">
          {list.map((x, n) => (
            <li key={`${x.at} ${n}`} className="border-t border-line first:border-t-0">
              <a href={chatLink({ home: b.home, session: x.session })} className="flex items-baseline gap-4 px-4 py-2.5 transition-colors duration-150 hover:bg-hover max-[760px]:flex-col max-[760px]:gap-0.5">
                <span className="w-32 shrink-0 tabular-nums text-muted">{stopTime(x.at)}</span>
                <span className="min-w-0 max-w-full flex-1 truncate">{x.title}</span>
                <span aria-hidden className="text-muted max-[760px]:hidden">→</span>
              </a>
            </li>
          ))}
          {!more && b.all.length > FIRST && (
            <li className="border-t border-line">
              <button onClick={() => setMore(true)} className="w-full px-4 py-2.5 text-left text-muted hover:bg-hover hover:text-fg">Show {b.all.length - FIRST} more</button>
            </li>
          )}
        </ul>
      )}
      {!waiting && <p className="mt-2 text-xs text-muted">{b && b.n > b.all.length && `The newest ${b.all.length} are listed. `}{COUNTED}</p>}
    </section>
  );
}

function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true), () => setCopied(false))} className={quiet}>
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function MakeGuard({ from, places, home, onClose, onDone }: { from: Partial<Idea>; places: Place[]; home: string; onClose: () => void; onDone: (d: Done) => void }) {
  const [at, setAt] = useState(from.home ?? (home === "all" ? places[0]?.home : home) ?? "");
  const [project, setProject] = useState(from.project ?? "");
  const [kind, setKind] = useState<NewGuard["kind"]>(from.kind ?? "env");
  const [stop, setStop] = useState((from.stop ?? []).join(", "));
  const [say, setSay] = useState(from.say ?? SAY_ENV);
  const [p, setP] = useState<GuardPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const change = <T,>(set: (v: T) => void) => (v: T) => (set(v), setError(null));
  const place = places.find((x) => x.home === at);

  const pick = (k: NewGuard["kind"]) => {
    change(setKind)(k);
    if (k === "env" && !say.trim()) setSay(SAY_ENV);
    if (k === "command" && say === SAY_ENV) setSay("");
  };
  const look = async () => {
    setBusy(true);
    setError(null);
    try {
      setP(await api.guardPreview({ home: at, project: project || null, kind, stop: kind === "env" ? [] : splitStop(stop), say }));
    } catch (e) {
      setP(null);
      setError(why(e, "wellkept couldn't prepare this guard. Try again."));
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (!p) return;
    setBusy(true);
    try {
      const r = await api.globalApply(p.confirm_id);
      onDone({ text: "The guard is on.", name: p.title, undo_id: r.undo_id });
      onClose();
    } catch (e) {
      setError(why(e, "wellkept couldn't confirm whether this finished. Read again to see it as it is now."));
    } finally {
      setBusy(false);
    }
  };

  if (p) {
    const [settings, ...rest] = p.files;
    return (
      <ChangeDialog
        key="confirm"
        open
        title="Turn on this guard?"
        diff={settings.diff}
        diffTitle={settings.name}
        diffWhere={settings.new ? "new file" : settings.where}
        warnings={p.warnings}
        confirmLabel="Turn on"
        busy={busy}
        error={error}
        onConfirm={save}
        onRetry={look}
        onClose={onClose}
        after={
          <>
            {rest.map((f) => <OtherFile key={f.name} f={f} />)}
            <Facts p={p} />
            <p className="mt-4 text-sm text-muted">It works in open chats too, within seconds. If it ever breaks, it lets every command through, and this page shows it in red. Your settings are backed up first, and you can undo this.</p>
          </>
        }
      >
        <p>{whatItDoes({ kind, stop: splitStop(stop) })}</p>
        <p className="mt-1 text-sm text-muted">
          Claude sees: &ldquo;{p.say}&rdquo;{" "}
          <button onClick={() => (setP(null), setError(null))} className={`${quiet} text-fg`}>Change</button>
        </p>
        <p className="mt-1 text-sm text-muted">For {p.project ? `${folder(p.project)}, only for you` : `every project on ${homeName(at)}`}.</p>
      </ChangeDialog>
    );
  }

  const radio = (on: boolean, choose: () => void, name: string, text: string) => (
    <label className="flex cursor-pointer items-baseline gap-2">
      <input type="radio" name={name} checked={on} onChange={choose} className="accent-[var(--accent)]" />
      <span>{text}</span>
    </label>
  );
  return (
    <ChangeDialog key="words" open title="Make a guard" diff={NONE} warnings={NONE} confirmLabel="Preview" busy={busy} waiting={!at || !say.trim() || (kind === "command" && !splitStop(stop).length)} error={error} onConfirm={look} onRetry={look} onClose={onClose}>
      <div className="space-y-4 text-sm">
        {from.text && <p className="text-muted">Your rule: {from.text.replace(/[`*]/g, "")}</p>}
        <fieldset className="space-y-1">
          <legend className="mb-1 font-medium">What to stop</legend>
          {radio(kind === "env", () => pick("env"), "kind", "Printing or committing .env files")}
          {radio(kind === "command", () => pick("command"), "kind", "A command, and say what to do instead")}
        </fieldset>
        {kind === "command" && (
          <label className="block">
            <span className="font-medium">Command</span> <span className="text-muted">(more than one: put a comma between them)</span>
            <input value={stop} onChange={(e) => change(setStop)(e.target.value)} placeholder="npm, npx" spellCheck={false} className={`${field} font-mono text-[13px]`} />
          </label>
        )}
        <label className="block">
          <span className="font-medium">What Claude is told</span>
          <textarea value={say} rows={3} maxLength={500} onChange={(e) => change(setSay)(e.target.value.replace(/\n/g, " "))} placeholder="Example: Use pnpm here, not npm." className={field} />
        </label>
        {places.length > 1 && !from.home && (
          <fieldset className="space-y-1">
            <legend className="mb-1 font-medium">On</legend>
            {places.map((x) => <div key={x.home}>{radio(at === x.home, () => (change(setAt)(x.home), setProject("")), "home", homeName(x.home))}</div>)}
          </fieldset>
        )}
        <Picker
          label="Where"
          noun="projects"
          anyLabel={`Every project on ${homeName(at)}`}
          value={project}
          onChange={change(setProject)}
          options={(place?.projects ?? []).map((x) => ({ value: x, label: `${folder(x)}, only for me`, detail: x }))}
        />
      </div>
    </ChangeDialog>
  );
}

function Facts({ p }: { p: GuardPreview }) {
  return (
    <dl className="mt-5 grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-3 text-sm max-[420px]:grid-cols-1 max-[420px]:gap-y-1">
      <dt className="text-muted">Cost</dt>
      <dd>{costLine(p.cost_ms, p.tools)}</dd>
      {p.allowed.length > 0 && (
        <>
          <dt className="text-muted">Still allowed</dt>
          <dd className="space-y-0.5">{p.allowed.map((a) => <code key={a} className="block break-all font-mono text-[13px]">{a}</code>)}</dd>
        </>
      )}
      <dt className="text-muted">Can&apos;t stop</dt>
      <dd>
        <ul className="space-y-0.5">
          {p.gaps.map((g) => (
            <li key={g.show}><code className="font-mono text-[13px]">{g.show}</code> <span className="text-muted">({g.note})</span></li>
          ))}
        </ul>
      </dd>
    </dl>
  );
}

// The script and git's ignore line: named, with the text one click away.
function OtherFile({ f }: { f: GuardFile }) {
  return (
    <details className="mt-3 rounded-lg border border-line text-sm">
      <summary className="cursor-pointer px-3 py-2">
        <span className="break-all font-mono text-[13px]">{f.name}</span> <span className="text-muted">({f.new ? "new file" : f.text ? "replaces the old script" : "1 line, so git ignores your settings.local.json"})</span>
      </summary>
      <div className="border-t border-line p-2">
        {f.text ? <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all font-mono text-[12px] leading-relaxed text-muted">{f.text}</pre> : <Diff lines={f.diff} />}
      </div>
    </details>
  );
}

// Remove a guard, or give an older one today's script: the same two steps.
function ChangeGuard({ guard, what, onClose, onDone }: { guard: GuardRow; what: Change; onClose: () => void; onDone: (d: Done) => void }) {
  const [p, setP] = useState<GuardPreview | GuardRemoval | null>(null);
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const look = () => {
    setError(null);
    (what === "update" ? api.guardUpdatePreview(guard.id) : what === "remove" ? api.guardRemovePreview(guard.id) : api.guardSwitchPreview(guard.id, what === "on")).then(setP, (e) => setError(why(e, "wellkept couldn't prepare this. Try again.")));
  };
  if (!asked) {
    setAsked(true);
    look();
  }
  const save = async () => {
    if (!p) return;
    setBusy(true);
    try {
      const r = await api.globalApply(p.confirm_id);
      onDone({ text: WORDS[what].done, name: guard.name, undo_id: r.undo_id });
      onClose();
    } catch (e) {
      setError(why(e, "wellkept couldn't confirm whether this finished. Read again to see it as it is now."));
    } finally {
      setBusy(false);
    }
  };
  const settings = p?.files.find((f) => f.diff.length);
  return (
    <ChangeDialog
      open
      title={WORDS[what].ask}
      diff={settings?.diff ?? NONE}
      diffTitle={settings?.name}
      diffWhere={settings?.where}
      warnings={NONE}
      confirmLabel={WORDS[what].button}
      danger={what === "remove"}
      busy={busy}
      waiting={!p}
      error={error}
      onConfirm={save}
      onRetry={look}
      onClose={onClose}
      after={
        p && "gaps" in p ? (
          <>
            {p.files.map((f) => <OtherFile key={f.name} f={f} />)}
            <Facts p={p} />
          </>
        ) : undefined
      }
    >
      {what === "on" ? (
        <p>{p ? `wellkept just tried it, and it works. Claude can't run this any more: ${guard.name}. Open chats follow within a few seconds.` : "wellkept tries the guard first."}</p>
      ) : what === "off" ? (
        <p>Claude can run this again: {guard.name}. The guard keeps its words and its place, and you can turn it on again at any time. Open chats follow within a few seconds.</p>
      ) : what === "update" ? (
        <p>&ldquo;{guard.name}&rdquo; gets the script this wellkept makes. It stops the same things and tells Claude the same words. It stays on meanwhile, the old script is kept in wellkept&apos;s trash, and you can undo this.</p>
      ) : (
        <p>{guard.kind === "unknown" ? "wellkept takes this guard out." : `Claude can run this again: ${guard.name}.`} Its script moves to wellkept&apos;s trash, and you can undo this.</p>
      )}
    </ChangeDialog>
  );
}
