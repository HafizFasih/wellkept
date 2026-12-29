"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ERRORS, Refused, type KeepPreview, type RestorePreview, type UnkeepPreview, type Warning } from "@/lib/api";
import { useKept } from "@/lib/useKept";
import { OrderSwitch } from "@/components/OrderSwitch";
import { arrange, orderOf } from "@/lib/order";
import { shortPath } from "@/lib/describe";
import { copyState, goesNow, headline, leaves, sizeName, type KeptChat, type Retention, type RetentionChat, type RetentionHome, type Shortener } from "@/lib/retention";
import { ChangeDialog } from "@/components/ChangeDialog";
import { Explain } from "@/components/Explain";
import { Rail } from "@/components/Rail";
import { PageSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";
import { HomeTag } from "@/components/HomeTag";
import { Pager, usePage } from "@/components/Pager";
import { toast } from "@/components/Toast";

// Which chats Claude Code's own cleanup will delete, and when. Pins and copies of kept
// chats live in wellkept's own folder; the only write to ~/.claude is Restore (confirm + undo).

type Dialog = { id: string; error?: string } & (
  | { kind: "keep"; p: KeepPreview }
  | { kind: "unkeep"; p: UnkeepPreview }
  | { kind: "restore"; p: RestorePreview }
  | { kind: "undo-restore"; p: { confirm_id: string; title: string; warnings: Warning[] } }
);
type Done = { text: string; undo?: () => void };

const Sep = () => <span aria-hidden="true" className="h-3 w-px shrink-0 bg-line-strong" />;
const shortHome = (id: string) => (id === "windows" ? "Windows" : id.startsWith("wsl") ? "WSL" : "This machine");
const Mono = ({ children }: { children: React.ReactNode }) => <span className="break-all font-mono text-[13px] text-fg">{children}</span>;
const date = (s: number) => new Date(s * 1000).toLocaleDateString(undefined, { dateStyle: "medium" });
const when = (s: number) => new Date(s * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const TONE = { bad: "text-bad", warn: "text-warn", ok: "" };

// While chats are still being read, or a stale copy is being updated: look again.
const stillReading = (d: Retention) => d.index.running || d.refreshing;

export default function RetentionPage() {
  const { data, error, load, updated, waiting } = useKept("retention", api.retention, stillReading);
  const [home, setHome] = useState("all");
  const [sort, setSort] = useState("");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Done | null>(null);

  useEffect(() => {
    const q = new URLSearchParams(location.search);
    const h = q.get("home");
    setSort(q.get("sort") ?? "");
    if (h) setHome(h);
    load().then(() => api.ping().catch(() => {}));
  }, [load]);

  // A ?home= this run didn't find would hide everything: show all homes instead.
  useEffect(() => {
    if (data && home !== "all" && !data.homes.some((h) => h.home === home)) setHome("all");
  }, [data, home]);

  // "Read again" also brings the chat index up to date, so new chats have their titles.
  const reload = async () => {
    try {
      await api.reindex();
    } catch {
      toast("wellkept couldn't read your chats again, so this may be out of date. Try once more, or restart wellkept.");
    }
    load(true);
  };

  const keep = (key: string, value: string) => {
    const q = new URLSearchParams(location.search);
    if (value) q.set(key, value);
    else q.delete(key);
    history.replaceState(history.state, "", location.pathname + (q.size ? `?${q}` : ""));
  };
  const pick = (id: string) => {
    setHome(id);
    keep("home", id === "all" ? "" : id);
  };
  const order = (s: string) => {
    setSort(s);
    keep("sort", s);
  };

  const pin = async (id: string, pinned: boolean) => {
    try {
      await api.pin(id, pinned);
      await load();
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "The pin wasn't saved. Try Read again.");
    }
  };

  const say = (e: unknown) => (e instanceof Refused ? e.detail : "That didn't work. Try Read again.");
  const ask = async (kind: Dialog["kind"], id: string) => {
    setDone(null);
    try {
      if (kind === "keep") setDialog({ kind, id, p: await api.keepPreview(id) });
      else if (kind === "unkeep") setDialog({ kind, id, p: await api.unkeepPreview(id) });
      else if (kind === "restore") setDialog({ kind, id, p: await api.restorePreview(id) });
      else setDialog({ kind, id, p: await api.restoreUndoPreview(id) });
    } catch (e) {
      setDialog(null);
      toast(say(e));
    }
  };
  const undoUnkeep = async (trash: string) => {
    setDone(null);
    try {
      await api.unkeepUndo(trash);
      await load();
    } catch (e) {
      toast(say(e));
    }
  };
  const confirm = async (acks: string[]) => {
    if (!dialog) return;
    setBusy(true);
    try {
      const { id, kind, p } = dialog;
      if (kind === "keep") {
        const { skipped } = await api.keepApply(p.confirm_id);
        setDone({ text: skipped ? `wellkept now keeps its own copy, except ${skipped} ${skipped === 1 ? "file" : "files"} it couldn't read. It will try again.` : "wellkept now keeps its own copy." });
      } else if (kind === "unkeep") {
        const r = await api.unkeepApply(p.confirm_id);
        setDone({ text: "The chat is unpinned, and its copy is in wellkept's trash.", undo: () => undoUnkeep(r.trash_id) });
      } else if (kind === "restore") {
        await api.restoreApply(p.confirm_id, acks);
        setDone({ text: "The chat is back.", undo: () => ask("undo-restore", id) });
      } else {
        await api.restoreUndoApply(p.confirm_id, acks);
        setDone({ text: "Undone. wellkept still keeps its copy." });
      }
      setDialog(null);
      await load();
    } catch (e) {
      setDialog({ ...dialog, error: say(e) });
    } finally {
      setBusy(false);
    }
  };
  const closeDialog = useCallback(() => setDialog(null), []);

  const mine = <T extends { home: string }>(list: T[]) => (home === "all" ? list : list.filter((x) => x.home === home));
  const chats = useMemo(() => (home === "all" ? data?.chats ?? [] : (data?.chats ?? []).filter((c) => c.home === home)), [data, home]);
  const homes = mine(data?.homes ?? []);
  const shorteners = mine(data?.shorteners ?? []);
  const lost = mine(data?.lost_pins ?? []);
  const pausedProjects = mine(data?.paused_projects ?? []);
  const head = headline(homes, shorteners, data?.soon_days, !!data?.index.running && data.unread > 0);
  const keptSoon = homes.reduce((n, h) => n + h.kept_soon, 0);
  const pinnedSoon = homes.reduce((n, h) => n + h.pinned_soon, 0);

  return (
    <div className="flex">
      <Rail active="retention" />
      <div className="min-w-0 flex-1">
        <TopBar section="Retention" homes={(data?.homes ?? []).map((h) => ({ id: h.home, label: h.home_label }))} home={home} onHome={pick} onReload={reload} updated={updated} stopped={data?.stopped} />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : !data ? (
            <PageSkeleton>{waiting}</PageSkeleton>
          ) : (
            <>
              <section aria-live="polite" className="max-w-3xl">
                <h1 className={`text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em] ${TONE[head.tone]}`}>{head.text}</h1>
                <p className="mt-4 text-lg text-muted">
                  {pinnedSoon > 0 && <span className="font-medium text-bad">{pinnedSoon} pinned {pinnedSoon === 1 ? "chat is" : "chats are"} among those leaving soon. </span>}
                  {keptSoon > 0 && `${keptSoon} ${keptSoon === 1 ? "chat" : "chats"} wellkept keeps will leave Claude Code soon; you can restore ${keptSoon === 1 ? "it" : "them"} here. `}
                  Claude Code deletes a chat once its file hasn&apos;t changed for the number of days set. Memory isn&apos;t deleted.
                  {data.unread > 0 && ` ${data.unread} ${data.unread === 1 ? "chat hasn't" : "chats haven't"} been read yet, so a project that shortens this may be missing.`}
                </p>
                <Explain about="retention" />
              </section>

              {shorteners.length > 0 && <Shorteners list={shorteners} homes={homes} />}
              {lost.length > 0 && (
                <section aria-label="Pinned chats that are gone" className="mt-6 rounded-xl border border-bad/40 bg-surface p-4 text-sm">
                  <p className="font-medium text-bad">{lost.length === 1 ? "A pinned chat is gone" : `${lost.length} pinned chats are gone`}</p>
                  <ul className="mt-2 space-y-2">
                    {lost.map((p) => (
                      <li key={p.id} className="flex items-center gap-2.5">
                        <HomeTag id={p.home} label={shortHome(p.home)} />
                        <span className="min-w-0 flex-1 truncate">{p.title}</span>
                        <button onClick={() => pin(p.id, false)} className="rounded-lg border border-line px-3 py-1.5 hover:bg-hover">Dismiss</button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {mine(data.kept).length > 0 && <Kept list={mine(data.kept)} onAsk={ask} />}
              <HomesCard homes={homes} />
              {!shorteners.length && <ForEveryProject homes={homes} />}
              {pausedProjects.length > 0 && (
                <section aria-label="Projects that pause the cleanup" className="mt-6 rounded-xl border border-line bg-surface p-4 text-sm">
                  <p className="font-medium">Cleanup doesn&apos;t run for chats started in these projects</p>
                  <ul className="mt-1.5 space-y-1.5 text-muted">
                    {pausedProjects.map((p) => (
                      <li key={`${p.home} ${p.file}`} className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                        <HomeTag id={p.home} label={shortHome(p.home)} />
                        <Mono>{p.file}</Mono>
                        <span>{p.paused}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {chats.length > 0 && <ChatTable chats={chats} sort={sort} onSort={order} home={home} now={data.generated_at} soonDays={data.soon_days} both={home === "all" && data.homes.length > 1} onPin={pin} onAsk={ask} />}
            </>
          )}
        </main>
      </div>

      {done && (
        <div role="status" className="fade-in fixed bottom-5 left-1/2 z-[55] flex w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-3 rounded-xl bg-fg px-4 py-3 text-sm text-bg shadow-lg">
          <span>{done.text}</span>
          {done.undo && (
            <button onClick={done.undo} className="font-medium underline underline-offset-4">
              Undo
            </button>
          )}
          <button onClick={() => setDone(null)} aria-label="Dismiss" className="opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}
      <ChangeDialog
        open={!!dialog}
        title={dialog ? TITLES[dialog.kind] : ""}
        diff={[]}
        warnings={dialog && "warnings" in dialog.p ? dialog.p.warnings : NONE}
        confirmLabel={dialog ? LABELS[dialog.kind] : ""}
        danger={dialog?.kind === "unkeep" || dialog?.kind === "undo-restore"}
        busy={busy}
        error={dialog?.error ?? null}
        onConfirm={confirm}
        onRetry={() => dialog && ask(dialog.kind, dialog.id)}
        onClose={closeDialog}
      >
        {dialog && <DialogText d={dialog} />}
      </ChangeDialog>
    </div>
  );
}

const NONE: Warning[] = [];
const TITLES = { keep: "Keep this chat forever?", unkeep: "Stop keeping this chat?", restore: "Restore this chat?", "undo-restore": "Undo the restore?" };
const LABELS = { keep: "Keep forever", unkeep: "Unpin and move copy", restore: "Restore chat", "undo-restore": "Move chat to trash" };

function DialogText({ d }: { d: Dialog }) {
  const name = <span className="font-medium">{d.p.title}</span>;
  if (d.kind === "keep")
    return (
      <p>
        wellkept copies {name} with its subagents and tool results into its own private folder: {sizeName(d.p.bytes)}. The copy is updated while wellkept runs. If Claude Code deletes the chat, you can restore it here. The chat itself isn&apos;t changed.
      </p>
    );
  if (d.kind === "unkeep")
    return (
      <p>
        This moves wellkept&apos;s copy of {name} ({sizeName(d.p.bytes)}) to its trash and unpins the chat.{" "}
        {d.p.only_copy ? <span className="font-medium text-bad">Claude Code already deleted this chat, so this is the only copy left.</span> : "The chat itself stays in Claude Code until its cleanup."} You can undo this.
      </p>
    );
  if (d.kind === "restore")
    return (
      <>
        <p>
          wellkept writes {name} back into {d.p.home_label}, as it was on {when(d.p.copied_at)}: {d.p.files} {d.p.files === 1 ? "file" : "files"}, {sizeName(d.p.bytes)}. Nothing is overwritten. Its days start again from today, and wellkept keeps its copy. File checkpoints, used to rewind code, don&apos;t come back.
        </p>
        <Older n={d.p.older} folder={d.p.older_folder} />
        <p className="mt-3 text-sm text-muted">Then open it with</p>
        <p className="mt-1"><Mono>{d.p.resume}</Mono></p>
        {d.p.cwd_missing && <p className="mt-3 text-sm text-warn">Its project folder is gone, so run that command in the folder you want to work in.</p>}
      </>
    );
  return <p>{name} moves from Claude Code to wellkept&apos;s trash. wellkept still keeps its own copy, so you can restore it again.</p>;
}

// The chat was rewritten at some point, so what Restore writes isn't all wellkept has.
function Older({ n, folder }: { n: number; folder: string | null }) {
  if (!folder) return null;
  return (
    <p className="mt-2 text-sm text-warn">
      {n === 1 ? "A file of this chat was" : `Files of this chat were`} rewritten after wellkept copied {n === 1 ? "it. The earlier version is" : `them. ${n} earlier versions are`} in <Mono>~/.wellkept/{folder}</Mono>, not in what Restore writes.
    </p>
  );
}

// Chats wellkept still has after Claude Code deleted them.
function Kept({ list, onAsk }: { list: KeptChat[]; onAsk: (kind: Dialog["kind"], id: string) => void }) {
  const btn = "rounded-lg border border-line px-3 py-1.5 hover:bg-hover";
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied.", "info");
    } catch {
      toast("The browser didn't allow copying. Select the command instead.");
    }
  };
  return (
    <section aria-label="Kept by wellkept" className="mt-6 overflow-hidden rounded-xl border border-line-strong bg-surface text-sm">
      <h2 className="border-b border-line px-4 py-2.5 font-medium">Kept by wellkept</h2>
      <ul>
        {list.map((k) => (
          <li key={k.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line px-4 py-3 first:border-t-0">
            <div className="min-w-0 flex-1 basis-64">
              <p className="flex items-center gap-2">
                <HomeTag id={k.home} label={shortHome(k.home)} />
                <span className="truncate font-medium">{k.title}</span>
              </p>
              <p className="mt-1 text-muted">
                {k.state === "gone" ? "Deleted from Claude Code" : `Restored ${k.restored_at ? when(k.restored_at) : ""}`}, copied {when(k.copied_at)}, {sizeName(k.size)}
              </p>
              {k.state === "gone" && <Older n={k.older} folder={k.older_folder} />}
              {k.resume && <p className="mt-1"><Mono>{k.resume}</Mono></p>}
            </div>
            <div className="flex gap-2">
              {k.state === "gone" ? (
                <>
                  <button onClick={() => onAsk("restore", k.id)} className="rounded-lg bg-fg px-3 py-1.5 font-medium text-bg hover:opacity-90">Restore</button>
                  <button onClick={() => onAsk("unkeep", k.id)} className={btn}>Stop keeping</button>
                </>
              ) : (
                <>
                  {k.resume && <button onClick={() => copy(k.resume!)} className={btn}>Copy command</button>}
                  <button onClick={() => onAsk("undo-restore", k.id)} className={btn}>Undo restore</button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

// The loudest thing on the page: a file in one project that decides for every chat.
function Shorteners({ list, homes }: { list: Shortener[]; homes: RetentionHome[] }) {
  return (
    <section role="alert" aria-label="Projects that shorten retention for every chat" className="mt-8 rounded-xl border-2 border-bad bg-bad-soft p-5 shadow-[0_6px_18px_-10px_rgb(0_0_0/0.25)]">
      <ul className="space-y-5">
        {list.map((s) => (
          <li key={`${s.home} ${s.file}`}>
            <p className="flex flex-wrap items-center gap-2">
              <HomeTag id={s.home} label={s.home_label} />
              <span className="break-all font-mono text-[15px] font-semibold text-bad">{s.file}</span>
            </p>
            <p className="mt-2 font-medium">
              Start Claude Code in {shortPath(s.project, 2)} and it deletes chats older than {s.days} {s.days === 1 ? "day" : "days"} in every project, not only this one.
            </p>
            <p className="mt-1 text-sm">
              {goesNow(s)}. Everywhere else, chats are kept {s.home_days} days.
            </p>
            <p className="mt-2 text-sm">
              To stop it, {s.file.endsWith("settings.local.json") ? "remove the" : "remove that file's"} <Mono>cleanupPeriodDays</Mono> line
              {!s.file.endsWith("settings.local.json") && (
                <>
                  , or, if the file is shared with a team, put <Mono>{`"cleanupPeriodDays": ${s.home_days}`}</Mono> in the <Mono>settings.local.json</Mono> next to it. That one wins, for you only
                </>
              )}
              .
            </p>
          </li>
        ))}
      </ul>
      <ForEveryProject homes={homes.filter((h) => list.some((s) => s.home === h.home))} />
    </section>
  );
}

// One setting that beats every project's. Only text to copy: it needs an administrator, and wellkept
// never runs or writes it.
function ForEveryProject({ homes }: { homes: RetentionHome[] }) {
  const list = homes.filter((h) => h.fix);
  if (!list.length) return null;
  return (
    <details className="mt-6 text-sm">
      <summary className="cursor-pointer font-medium">Stop any project from shortening this</summary>
      <div className="mt-2 rounded-xl border border-line bg-surface p-4">
        <p className="max-w-2xl text-muted">An administrator&apos;s setting beats every project&apos;s, also in a repo you clone tomorrow. WSL and Windows each have their own. wellkept only shows the command; you run it.</p>
        <ul className="mt-4 space-y-4">
          {list.map(({ home, home_label, fix }) => (
            <li key={home}>
              <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <HomeTag id={home} label={home_label} />
                <span className="text-muted">
                  {fix!.state === "add" ? <>As administrator, add this line to <Mono>{fix!.file}</Mono></> : home === "windows" || fix!.command.startsWith("New-Item") ? "In PowerShell, opened as administrator" : "In a terminal there; it asks for your password"}
                </span>
              </p>
              <div className="mt-1.5 flex items-start gap-3 rounded-lg border border-line bg-bg px-3 py-2">
                <code className="min-w-0 flex-1 break-words font-mono text-xs leading-relaxed">{fix!.command}</code>
                <CopyText text={fix!.command} />
              </div>
            </li>
          ))}
        </ul>
        <ul className="mt-4 max-w-2xl list-disc space-y-1 pl-5 text-muted">
          <li>It keeps chats {[...new Set(list.map((h) => h.fix!.days))].join(" or ")} days, for every user and every project on that system.</li>
          <li>It beats your own settings.json too: to change the number later, edit managed-settings.json.</li>
          {list.some((h) => h.desktop > 0) && <li>It counts for your Desktop chats too, and beats a limit you set for them. Without any limit, Claude Code keeps those for good.</li>}
          <li>If your company manages Claude Code another way, that can still win.</li>
          <li>A command never replaces a file that is already there. To undo, delete the file it made, or take an added line out again.</li>
        </ul>
      </div>
    </details>
  );
}

function CopyText({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true), () => setCopied(false))} className="shrink-0 underline decoration-line-strong underline-offset-4 hover:decoration-fg">
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function HomesCard({ homes }: { homes: RetentionHome[] }) {
  return (
    <section aria-label="How long chats are kept" className="mt-10 rounded-xl border border-line-strong bg-surface p-4 text-sm shadow-[0_6px_18px_-10px_rgb(0_0_0/0.25)]">
      <p className="font-medium">How long chats are kept</p>
      <ul className="mt-1.5 space-y-2.5 text-muted">
        {homes.map((h) => (
          <li key={h.home}>
            <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <HomeTag id={h.home} label={h.home_label} />
              {h.paused ? (
                <span className="font-medium text-warn">Cleanup paused</span>
              ) : (
                <span className="text-fg">{h.days} days</span>
              )}
              <Sep />
              {h.paused ? (
                <span className="break-all">{h.paused}</span>
              ) : h.source === "default" ? (
                <span>Claude Code&apos;s default, nothing is set</span>
              ) : (
                <span>set {h.source === "managed" && "for every user and project "}in <Mono>{h.file}</Mono></span>
              )}
              <Sep />
              <span>{h.last_cleanup ? `last cleanup ${when(h.last_cleanup)}` : "no cleanup recorded"}</span>
            </p>
            {h.paused ? (
              <p className="mt-1">No chat is deleted while this lasts. Once the file is fixed, the cleanup starts again.</p>
            ) : (
              h.source === "default" && (
                <p className="mt-1">
                  To keep chats for a year, add <Mono>&quot;cleanupPeriodDays&quot;: 365</Mono> to <Mono>{h.file}</Mono>.
                </p>
              )
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function ChatTable({ chats: all, sort, onSort, home, now, soonDays, both, onPin, onAsk }: { chats: RetentionChat[]; sort: string; onSort: (s: string) => void; home: string; now: number; soonDays: number; both: boolean; onPin: (id: string, pinned: boolean) => void; onAsk: (kind: Dialog["kind"], id: string) => void }) {
  const order = orderOf("retention", sort);
  const chats = arrange(all, order, { name: (c) => c.title, when: (c) => c.modified, size: (c) => c.size });
  const pg = usePage(chats, `${home}\n${order}`);
  return (
    <section aria-label="Chats" className="mt-10">
      <h2 className="font-display text-xl font-bold tracking-tight">Chats</h2>
      <p className="mt-1 max-w-3xl text-sm text-muted">
        Using a chat again restarts its days. Old tool results and file checkpoints can go earlier, even from a chat that stays. A pin makes a chat&apos;s warning stand out; it can&apos;t stop the deletion. Pin a chat, then choose Keep forever, and wellkept holds its own copy you can restore.
      </p>
      {all.length > 1 && <OrderSwitch list="retention" value={sort} onChange={onSort} className="mt-4 sm:ml-auto" />}
      <div id="retention-list" className="mt-3 scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface">
        <table className="w-full table-fixed text-left text-sm">
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2.5 font-normal">Chat</th>
              <th className="hidden w-44 px-4 py-2.5 font-normal lg:table-cell">Project</th>
              <th className="hidden w-24 px-4 py-2.5 text-right font-normal md:table-cell">Size</th>
              <th className="hidden w-36 px-4 py-2.5 font-normal sm:table-cell">Last changed</th>
              <th className="hidden w-36 px-4 py-2.5 font-normal sm:table-cell">Deleted</th>
              <th className="w-24 px-2 py-2.5 font-normal sm:w-28"><span className="sr-only">Pin</span></th>
            </tr>
          </thead>
          <tbody>
            {pg.rows.map((c) => {
              const soon = c.expires !== null && c.expires <= now + soonDays * 86400;
              const goes = (
                <>
                  <span className={soon ? `font-medium ${c.pinned && !c.kept ? "text-bad" : "text-warn"}` : "text-muted"}>{leaves(c.expires, now, c.stays)}</span>
                  {c.stays && <span className="block text-xs text-muted">{c.app === "cowork" ? "Cowork chat" : "Desktop chat"}</span>}
                  {c.expires !== null && c.expires > now && <span className="block text-xs text-muted">{date(c.expires)}</span>}
                  {c.kept && (
                    <span className={`block text-xs font-medium ${copyState(c.kept) === "stale" ? "text-warn" : "text-ok"}`}>
                      {copyState(c.kept) === "stale" ? `Copied ${date(c.kept.copied_at)}, changed since` : `✓ Copied ${date(c.kept.copied_at)}`}
                    </span>
                  )}
                </>
              );
              return (
                <tr key={c.id} className={`border-t border-line align-top first:border-t-0 ${c.pinned ? "bg-accent-soft/40 shadow-[inset_3px_0_0_var(--accent)]" : ""}`}>
                  <td className="px-4 py-3">
                    <span className="flex items-center gap-2">
                      {both && <HomeTag id={c.home} label={shortHome(c.home)} />}
                      {c.chat !== null ? (
                        <a href={`/chat/?id=${c.chat}`} className="truncate font-medium underline decoration-transparent underline-offset-4 hover:decoration-fg">{c.title}</a>
                      ) : (
                        <span className="truncate font-medium">{c.title}</span>
                      )}
                    </span>
                    {(order === "size" || order === "latest") && <span className={`mt-1 block text-muted ${order === "size" ? "md:hidden" : "sm:hidden"}`}>{order === "size" ? sizeName(c.size) : `Changed ${date(c.modified)}`}</span>}
                    <span className="mt-1 block sm:hidden">{goes}</span>
                  </td>
                  <td className="hidden truncate px-4 py-3 text-muted lg:table-cell" title={c.cwd ?? c.folder}>{c.cwd ? shortPath(c.cwd, 1) : "Unknown folder"}</td>
                  <td className="hidden px-4 py-3 text-right tabular-nums text-muted md:table-cell">{sizeName(c.size)}</td>
                  <td className="hidden px-4 py-3 text-muted sm:table-cell">{date(c.modified)}</td>
                  <td className="hidden px-4 py-3 sm:table-cell">{goes}</td>
                  <td className="px-2 py-2 text-right">
                    <button
                      onClick={() => (c.kept ? onAsk("unkeep", c.id) : onPin(c.id, !c.pinned))}
                      aria-pressed={c.pinned}
                      aria-label={`Pin ${c.title}`}
                      className={`rounded-lg border px-2.5 py-1 ${c.pinned ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:bg-hover hover:text-fg"}`}
                    >
                      {c.kept ? "Kept" : c.pinned ? "Pinned" : "Pin"}
                    </button>
                    {c.pinned && !c.kept && (
                      <button onClick={() => onAsk("keep", c.id)} aria-label={`Keep forever: ${c.title}`} className="mt-1.5 block w-full whitespace-nowrap text-right text-xs font-medium text-accent underline decoration-accent/40 underline-offset-4 hover:decoration-accent">
                        Keep forever
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Pager {...pg} target="#retention-list" />
    </section>
  );
}
