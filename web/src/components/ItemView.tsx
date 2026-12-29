"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { DirtyMark, EditButtons, EditorPane, useEditSession } from "./EditSession";
import { Markdown } from "./Markdown";
import { api, Refused, type GlobalPreview, type HomeInfo, type NoteUndoPreview, type Item, type ItemDeletePreview, type Reach as ReachInfo } from "@/lib/api";
import { ChangeDialog } from "./ChangeDialog";
import { backText } from "@/lib/chatDelete";
import { toast } from "./Toast";
import { fixLabel, notActive, ruleWords, summary, titleOf, type Fix, type RuleAction, scopeName, SCOPES, SECTIONS, shortPath, chatCost, skillState, skillWhere } from "@/lib/describe";
import { FolderNotes } from "./FolderNotes";
import { StartView } from "./StartView";
import { LiveBell } from "@/components/LiveBell";
import { programLine, speedLine, speedWhy, type HookLog, type Speed } from "@/lib/hooks";
import { HomeTag } from "./HomeTag";
import { CONNECTORS, removeWords, turnWords, type Server, type Turn } from "@/lib/mcp";
import { ServerFacts, ServerTools } from "./McpServer";
import { GuardButtons, GuardStops } from "./Guards";
import type { GuardRow } from "@/lib/guards";
import { TextSkeleton } from "@/components/Skeleton";

export function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-3 border-t border-line px-4 py-2.5 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

export const Mono = ({ children }: { children: React.ReactNode }) => <span className="font-mono text-[13px]">{children}</span>;

function List({ items, empty = "None" }: { items: string[]; empty?: string }) {
  return items.length ? (
    <ul className="space-y-0.5">
      {items.map((x) => (
        <li key={x}>
          <Mono>{x}</Mono>
        </li>
      ))}
    </ul>
  ) : (
    <span className="text-muted">{empty}</span>
  );
}

const GuardSpeed = ({ ms }: { ms: number }) => (
  <Row label="Speed">
    <p>{ms} ms</p>
    <p className="mt-1 text-xs text-muted">Measured by wellkept, which starts its own guards to see that they work. The page is loading at the same time, so it can be a few ms high.</p>
  </Row>
);

function Details({ item, speed, guardMs, server }: { item: Item; speed?: Speed; guardMs?: number | null; server?: Server }) {
  const d = item.detail as Record<string, any>;
  switch (item.kind) {
    case "mcp": {
      const removing = removeWords(item);
      const remove = removing && <Row label="Removing it"><Linked text={removing} /></Row>;
      if (d.seen_only) return server ? <><ServerFacts s={server} />{remove}</> : null;
      return (
        <>
          {server && <ServerFacts s={server} />}
          {d.off_ignored && <Row label="For you">On: you turned it off, but that doesn&apos;t count. {d.off_ignored}.</Row>}
          {d.off_for_me && <Row label="For you">Off: turned off in this project&apos;s .claude/settings.local.json</Row>}
          {remove}
          <Row label="Connection">{d.transport === "stdio" ? "Runs a local program" : `Over ${d.transport}`}</Row>
          {d.command && <Row label="Program"><Mono>{d.command}</Mono>{d.args_count ? <span className="text-muted"> with {d.args_count} argument{d.args_count > 1 ? "s" : ""}</span> : null}</Row>}
          {d.url && <Row label="Server"><Mono>{d.url}</Mono></Row>}
          <Row label="Environment"><List items={d.env_names ?? []} /></Row>
          {d.header_names?.length > 0 && <Row label="Headers"><List items={d.header_names} /></Row>}
          <p className="border-t border-line px-4 py-3 text-xs text-muted">Only names are shown here. Values can be API keys, so wellkept never reads them out.</p>
        </>
      );
    }
    case "plugin": {
      const adds = (d.adds ?? {}) as Record<string, string[]>;
      return (
        <>
          <Row label="Version">{d.version ?? <span className="text-muted">Unknown</span>}</Row>
          <Row label="Turned on">{d.enabled === true ? "Yes, in your settings" : d.enabled === false ? "No" : "Not set in your user settings"}</Row>
          {(d.installs ?? []).length > 0 && (
            <Row label="Installed for">
              <ul className="space-y-1">
                {(d.installs as { scope: string; project?: string }[]).map((x, k) => (
                  <li key={k}>
                    {SCOPES[x.scope] ?? x.scope}
                    {x.project && (
                      <span title={x.project} className="block truncate font-mono text-[13px] text-muted">
                        {shortPath(x.project, 3)}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </Row>
          )}
          {Object.entries(adds).map(([k, v]) => (
            <Row key={k} label={`Adds ${k === "mcp" ? "MCP servers" : k}`}>
              <List items={v} />
            </Row>
          ))}
          {d.network && (
            <Row label="Network check">
              <p>{d.network.summary[0].toUpperCase() + d.network.summary.slice(1)}.</p>
              {d.network.files.length > 0 && <div className="mt-1"><List items={d.network.files} /></div>}
              <p className="mt-2 text-xs text-muted">A simple text search for things like curl or http. It can miss hidden calls and can't tell you a plugin is safe.</p>
            </Row>
          )}
        </>
      );
    }
    case "hook":
      return (
        <>
          <Row label="Runs">{summary(item)}</Row>
          {d.about && <Row label="Its note"><p title="What its author wrote at the top of the script" className="whitespace-pre-line">{d.about}</p></Row>}
          {d.command && <Row label="Command"><Mono>{d.command}</Mono></Row>}
          <Row label="Event">{d.event}{d.matcher !== "*" && <>, for <Mono>{d.matcher}</Mono></>}</Row>
          <Row label="Time limit">{d.timeout ? `${d.timeout} s` : <span className="text-muted">Claude Code default</span>}</Row>
          {speed && (
            <Row label="Speed">
              <p>{speedLine(speed)}</p>
              <p className="mt-1 text-xs text-muted">{speedWhy(speed)} {programLine(speed)}</p>
            </Row>
          )}
          {guardMs && <GuardSpeed ms={guardMs} />}
        </>
      );
    case "guard":
      return (
        <>
          {d.state === "unknown" && !d.say ? <Row label="Script"><Mono>{d.script}</Mono></Row> : <Row label="Stops">{item.name}</Row>}
          {d.say && <Row label="What Claude is told"><p className="whitespace-pre-line">{d.say}</p></Row>}
          {guardMs && <GuardSpeed ms={guardMs} />}
        </>
      );
    case "permission":
      return (
        <>
          <Row label="Rule"><Mono>{item.name}</Mono></Row>
          <Row label="List">{d.list[0].toUpperCase() + d.list.slice(1)}{summary(item) && <span className="text-muted"> · {summary(item)}</span>}</Row>
          {d.paused && <Row label="Turned on">No. It does nothing until you turn it on.</Row>}
          {d.note && <Row label="Good to know">{d.note}</Row>}
          {d.trust && <Row label="Trust">{d.trust}</Row>}
        </>
      );
    case "skill":
    case "agent":
      return (
        <>
          <Row label="Description">{d.description || <span className="text-muted">No description, so Claude may never pick it.</span>}</Row>
          {d.tools && <Row label="Tools"><Mono>{d.tools}</Mono></Row>}
          {d.plugin && <Row label="Plugin"><Mono>{d.plugin}</Mono></Row>}
          {d.plugin && item.kind === "skill" && <Row label="Turned on">With its plugin. Claude Code can&apos;t turn off one skill of a plugin.</Row>}
          {chatCost(item) && <Row label="Tokens per chat">{chatCost(item)}</Row>}
          {item.kind === "agent" && d.plugin_on === false && <Row label="Turned on">No, its plugin is off.</Row>}
          {d.state && d.plugin_on !== false && <Row label="Turned on">{d.state === "on" ? "Yes" : d.state === "off" ? "No" : skillState(item)}{d.set_in && d.state !== "on" && <span className="text-muted">, set in <Mono>{d.set_in}</Mono></span>}</Row>}
          {d.differs && <Row label={d.state === "off" ? "But on in" : "But off in"}><List items={d.differs.map((p: string) => shortPath(p, 1))} /></Row>}
        </>
      );
    case "instructions":
      return (
        <>
          <Row label="Size">{d.lines} lines, {d.bytes.toLocaleString()} bytes</Row>
          <Row label="Tokens per chat">{chatCost(item)}{d.load === "yes" && d.imports?.length > 0 && <span className="text-muted">, without its imports</span>}{WHY[d.load] && <p className="mt-1 text-xs text-muted">{WHY[d.load]}</p>}</Row>
          <Row label="Imports"><List items={d.imports ?? []} /></Row>
        </>
      );
    case "memory":
      return d.has_index ? null : <Row label="Index">No MEMORY.md, so Claude won&apos;t find these notes.</Row>;
    case "settings":
      return (
        <>
          <Row label="Keys"><List items={d.keys ?? []} /></Row>
          {d.env_names?.length > 0 && <Row label="Environment"><List items={d.env_names} /></Row>}
        </>
      );
    default:
      return null;
  }
}

export function Icon({ d, size = 16 }: { d: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
export const Sep = () => <span aria-hidden="true" className="h-3 w-px shrink-0 bg-line-strong" />;
const tilde = (p: string) => p.replace(/^\/home\/[^/]+/, "~").replace(/^[A-Za-z]:\\Users\\[^\\]+/, "~");

// One inventory item as a full page, like a memory note: sticky header (back, name, where it
// lives, Edit, Show in folder), problems first, its details, then the whole file. Skills, agents,
// commands and instruction files of the user's own can be edited with the same safe save as notes:
// diff, backup, confirm, undo; refused if the file changed since it was opened.
export type Done = { text: string; name: string; trash_id?: string; undo_id?: string; note_undo_id?: string; chat_trash_id?: string };

export function ItemView({ item, speed, guard, log, logFailed, guardMs, server, pages, homes, onBack, onOpen, onSaved, onDone }: { item: Item; speed?: Speed; guard?: GuardRow; log: HookLog | null; logFailed: boolean; guardMs?: number | null; server?: Server; pages: Item[]; homes: HomeInfo[]; onOpen: (id: string) => void; onBack: () => void; onSaved: () => Promise<void>; onDone: (d: Done, leave: boolean) => void }) {
  const home = homes.find((h) => h.id === item.home);
  const one = SECTIONS.find((s) => s.kind === item.kind)?.one ?? "";
  const title = titleOf(item);
  const fileName = item.source.split(/[\\/]/).filter(Boolean).slice(item.kind === "skill" ? -2 : -1).join("/");

  const [file, setFile] = useState<{ text: string; shown: string; sha: string } | null>(null);
  const [failed, setFailed] = useState<string | null>(null); // why the file can't be shown
  const load = useCallback(async () => {
    if (!item.can_read) return;
    try {
      setFile(await api.itemText(item.id));
      setFailed(null);
    } catch (e) {
      setFile(null);
      setFailed(e instanceof Refused && e.code === "stopped" ? e.detail : "This file can't be shown: it changed, is too big (over 256 KB), or isn't plain text. Read again to refresh.");
    }
  }, [item.id, item.can_read]);
  useEffect(() => {
    setFile(null);
    setFailed(null);
    void load();
  }, [load]);

  const s = useEditSession({
    original: file?.text ?? "",
    preview: (text) => api.itemEditPreview(item.id, text, file?.sha ?? ""),
    onSaved: async () => {
      await load();
      await onSaved();
    },
    saveTitle: () => `Save ${fileName}?`,
    diffTitle: fileName,
    diffWhere: `${item.project ? `${item.project.split(/[\\/]/).filter(Boolean).pop()}, ` : ""}${home?.label ?? item.home}`,
    saveText: (p) => (
      <>
        <p>wellkept backs up {fileName}, then saves this change. {LOADS[item.kind] ?? ""} You can undo this.</p>
        {p.reach && <Reach r={p.reach} />}
      </>
    ),
    undoText: () => `${fileName} goes back to how it was before the save.`,
    savedText: `Saved ${fileName}.`,
  });

  // Delete: preview (what moves, where it applied, warnings to tick) -> move to wellkept's trash.
  const [del, setDel] = useState<ItemDeletePreview | null>(null);
  const [delBusy, setDelBusy] = useState(false);
  const [delError, setDelError] = useState<string | null>(null);
  const askDelete = async () => {
    setDelError(null);
    try {
      setDel(await api.itemDeletePreview(item.id));
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the delete.");
    }
  };
  const confirmDelete = async (acks: string[]) => {
    if (!del) return;
    setDelBusy(true);
    try {
      const r = await api.itemDeleteApply(del.confirm_id, acks);
      setDel(null);
      onDone({ text: `Deleted ${r.name}. It's in wellkept's trash.`, name: r.name, trash_id: r.trash_id }, true);
    } catch (e) {
      setDelError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Read again to see it as it is now.");
    } finally {
      setDelBusy(false);
    }
  };

  // Settings changes (remove a hook, plugin off/on, .mcp.json server off/on for me): masked diff,
  // then the same save as edits (backup, undo).
  const [act, setAct] = useState<{ words: Said; again: () => void; leave: boolean; p: GlobalPreview & { file: string } } | null>(null);
  const [actBusy, setActBusy] = useState(false);
  const [actError, setActError] = useState<string | null>(null);
  const ask = async (words: Said, preview: () => Promise<GlobalPreview & { file: string }>, leave = false) => {
    setActError(null);
    try {
      setAct({ words, leave, again: () => void ask(words, preview, leave), p: await preview() });
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the change.");
    }
  };
  const askAction = (action: Action) => {
    if (isRule(action)) return void ask(ruleWords(item, action), () => api.itemActionPreview(item.id, action), action === "permission-remove");
    const a = actionOf(action, fixes);
    void ask({ ...a, ask: a.ask(title), done: a.done(title), what: a.what.replace("{where}", skillWhere(item)) }, () => api.itemActionPreview(item.id, action), action === "remove-hook");
  };
  const ticks = useMemo(() => [...(act?.words.tick ? [act.words.tick] : []), ...(act?.p.warnings ?? [])].map((text, i) => ({ code: `w${i}`, text })), [act]);
  const askServer = (action: Turn, tool: string | null = null) => {
    if (server) void ask(turnWords(server, action, tool, item.home === "windows" ? "Windows" : "WSL"), () => api.mcpPreview(server.home, server.key, action, tool));
  };
  const confirmAction = async () => {
    if (!act) return;
    setActBusy(true);
    try {
      const r = await api.globalApply(act.p.confirm_id);
      setAct(null);
      onDone({ text: act.words.done, name: title, undo_id: r.undo_id }, act.leave);
    } catch (e) {
      setActError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Read again to see it as it is now.");
    } finally {
      setActBusy(false);
    }
  };

  const fixes = (item.detail.fixes as Fix[] | undefined) ?? [];
  const notes = (item.detail.notes as string[] | undefined) ?? [];
  const quiet = "flex shrink-0 items-center gap-2 rounded-lg border border-line px-3.5 py-2 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg";
  return (
    <>
      <header className="sticky top-0 z-30 bar border-b border-line bg-surface">
        <div className="flex min-h-16 flex-wrap items-center gap-x-4 gap-y-3 px-5 py-3">
          <button
            onClick={() => s.leave(onBack)}
            aria-label="Back"
            title="Back"
            className="grid size-9 shrink-0 place-items-center rounded-lg border border-line text-muted transition-colors duration-150 hover:border-line-strong hover:bg-hover hover:text-fg"
          >
            <Icon d="M15 18l-6-6 6-6" />
          </button>
          <div className="min-w-[12rem] flex-1">
            <h1 className="truncate font-display text-[17px] font-bold leading-tight tracking-[-0.01em]" title={title}>
              {title}
            </h1>
            <p className="mt-1 flex min-w-0 items-center gap-2.5 overflow-hidden text-[12.5px] text-muted">
              <span className="shrink-0 whitespace-nowrap">
                <HomeTag id={item.home} label={home?.label} />
              </span>
              <span className="shrink-0 first-letter:uppercase">{one}</span>
              {item.kind !== "start" && (
                <>
                  <Sep />
                  <span className="shrink-0">{scopeName(item.kind, item.scope)}</span>
                </>
              )}
              {item.project && (
                <>
                  <Sep />
                  <span className="min-w-0 truncate font-mono" title={item.project}>{tilde(item.project)}</span>
                </>
              )}
              {s.editing && (
                <>
                  <Sep />
                  <DirtyMark s={s} />
                </>
              )}
            </p>
          </div>
          {s.editing ? (
            <EditButtons s={s} />
          ) : (
            <>
              {item.can_edit && file && (
                <button
                  onClick={s.start}
                  className="flex shrink-0 items-center gap-2 rounded-lg bg-fg px-3.5 py-2 text-sm font-medium text-bg transition-opacity duration-150 hover:opacity-90"
                >
                  <Icon d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" size={15} />
                  Edit
                </button>
              )}
              {item.can_reveal && (
                <button
                  onClick={() =>
                    api.revealItem(item.id).then(
                      () => toast("Opening the folder…", "info"),
                      (e) => toast(!(e instanceof Refused) ? "Couldn't open the folder." : e.code === "not-found" ? "This item is no longer on disk. Read again to refresh." : e.detail),
                    )
                  }
                  title="Open the folder that holds this item, with it selected"
                  className={quiet}
                >
                  <Icon d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" size={15} />
                  Show in folder
                </button>
              )}
              {item.actions.filter((a) => a in ACTION).map((a) => (
                <button key={a} onClick={() => askAction(a)} className={actionOf(a).danger ? danger : quiet}>
                  <Icon d={actionOf(a).icon} size={15} />
                  {actionOf(a).label}
                </button>
              ))}
              {item.actions.filter(isRule).map((a) => (
                <button key={a} onClick={() => askAction(a)} className={a === "permission-remove" ? danger : quiet}>
                  <Icon d={a === "permission-remove" ? BIN : POWER} size={15} />
                  {a === "permission-remove" ? "Remove" : a === "permission-on" ? "Turn on" : "Turn off"}
                </button>
              ))}
              {server?.can && (
                <button onClick={() => askServer(server.can!)} className={quiet}>
                  <Icon d={POWER} size={15} />
                  {server.can === "off" ? "Turn off" : "Turn on"}
                </button>
              )}
              {guard && <GuardButtons guard={guard} className={quiet} danger={danger} onDone={onDone} />}
              {item.can_delete && (
                <button
                  onClick={askDelete}
                  className="flex shrink-0 items-center gap-2 rounded-lg border border-bad/40 px-3.5 py-2 text-sm text-bad transition-colors duration-150 hover:bg-bad-soft"
                >
                  <Icon d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14" size={15} />
                  Delete
                </button>
              )}
            </>
          )}
          <LiveBell />
        </div>
      </header>

      {s.ui}
      <ChangeDialog
        open={!!act}
        title={act?.words.ask ?? ""}
        diff={act?.p.diff ?? []}
        diffTitle={act?.p.file}
        diffWhere={act?.p.home_label}
        warnings={ticks}
        confirmLabel={act?.words.confirm ?? ""}
        danger={!!act?.words.danger}
        busy={actBusy}
        error={actError}
        onConfirm={confirmAction}
        onRetry={() => act?.again()}
        onClose={() => (setAct(null), setActError(null))}
      >
        {act && (
          <p>
            <Linked text={act.words.what} />
            {act.p.created ? ` wellkept creates ${act.p.file} for this.` : ` wellkept backs up ${act.p.file} first.`} Values that can be keys are hidden below. You can undo this.
          </p>
        )}
      </ChangeDialog>
      <ChangeDialog
        open={!!del}
        title={del ? `Delete ${del.name}?` : ""}
        diff={[]}
        warnings={del?.warnings ?? []}
        confirmLabel="Move to trash"
        danger
        busy={delBusy}
        error={delError}
        onConfirm={confirmDelete}
        onRetry={askDelete}
        onClose={() => (setDel(null), setDelError(null))}
      >
        {del && (
          <>
            <p>
              wellkept moves <span className="font-mono text-[13px]">{del.what}</span>
              {del.files > 1 ? ` (${del.files} files)` : ""} to its trash. Claude Code stops seeing this {one} in new chats. You can undo this.
            </p>
            <Reach r={del.reach} gone />
          </>
        )}
      </ChangeDialog>
      {s.editing ? (
        <EditorPane s={s} label={`${one} ${title}`} hint={`${reachHint(item, home?.label ?? item.home)} ${HINT[item.kind] ?? "Markdown. Ctrl+S saves."}`} />
      ) : item.kind === "start" ? (
        <StartView item={item} pages={pages} onOpen={onOpen} onDone={onDone} />
      ) : (
        <main key={item.id} className="fade-in mx-auto max-w-3xl px-6 pb-24 pt-10">
          {(item.badges.length > 0 || notActive(item)) && (
            <ul className="mb-6 space-y-1.5">
              {notActive(item) && <Problem text={`${notActive(item)}.`} note="Open that file under Settings files to see what to fix." />}
              {item.badges.map((b) => {
                const fix = fixes.find((f) => f.text === b.text);
                const action = fix && item.actions.find((a) => a === `fix:${fix.key}`);
                return (
                  <Problem key={b.text} text={/[.?]$/.test(b.text) ? b.text : `${b.text}.`} amber={b.level === "warn"} note={b.text.startsWith("Whole file is off") ? OFF_NOTE + (action ? "" : " Correct this one in a text editor.") : undefined}>
                    {action && <button onClick={() => askAction(action)} className="shrink-0 rounded-lg border border-current/40 px-3 py-1 hover:bg-surface">Fix…</button>}
                  </Problem>
                );
              })}
            </ul>
          )}
          {notes.length > 0 && <div className="mb-6 space-y-1 text-sm text-muted">{notes.map((n) => <p key={n}>{n}</p>)}</div>}
          <h2 className="mb-2 text-sm font-medium text-muted">Details</h2>
          <dl className="overflow-hidden rounded-xl border border-line bg-surface [&>div:first-child]:border-t-0">
            {item.detail.seen_only ? <Row label="From"><span className="inline-block first-letter:uppercase">{item.source}</span></Row> : <Row label={item.kind === "memory" ? "Folder" : "File"}>{item.source ? <Mono>{item.source}</Mono> : "Not in any settings file"}</Row>}
            {item.project && <Row label="Project"><Mono>{item.project}</Mono></Row>}
            <Details item={item} speed={speed} guardMs={guardMs} server={server} />
          </dl>
          {guard && <GuardStops guard={guard} log={log} failed={logFailed} />}
          {server && <ServerTools s={server} onTurn={askServer} />}
          {typeof item.detail.remove_cmd === "string" && <RemoveCommand cmd={item.detail.remove_cmd} gone={!!item.detail.folder_gone} />}
          {item.kind === "memory" && <FolderNotes item={item} />}
          {item.can_read && <Contents title={item.kind === "memory" ? "MEMORY.md, the list Claude starts from" : "Contents"} text={file?.shown ?? null} failed={failed} />}
          <p className="mt-3 text-sm text-muted">
            {item.can_edit
              ? "Edit changes this file on disk, after you see the exact change; you can undo it."
              : guard
                ? "Each button shows exactly what is written first, and you can undo it."
              : item.actions.length || server?.can || server?.tools.some((t) => t.can)
                ? "Changes show the exact edit to the settings file first; you can undo them."
                : item.edit_note ?? (typeof item.detail.remove_cmd === "string" ? "" : "Read-only: wellkept shows this item but doesn't change it.")}
          </p>
        </main>
      )}
    </>
  );
}

const projectName = (p: string | null) => (p ?? "").split(/[\\/]/).filter(Boolean).pop() ?? "";

// Before typing: how far a change reaches, from what the page already knows.
function reachHint(item: Item, homeLabel: string): string {
  if (item.scope === "user") return `Applies to every project you open on ${homeLabel}.`;
  if (item.scope === "project") return `Applies to ${projectName(item.project)}, and to everyone who gets it from the repo.`;
  if (item.scope === "local") return `Applies to ${projectName(item.project)}, only for you.`;
  return "";
}

// In the save dialog: where the change applies, with the server's project count and the
// same-named item in the other home (which keeps its old text).
function Reach({ r, gone = false }: { r: ReachInfo; gone?: boolean }) {
  const n = r.projects ?? 0;
  const verb = gone ? "Gone from" : "Applies to";
  const line =
    r.scope === "user" ? (
      <>
        {verb} <strong>every project</strong> you open in Claude Code on {r.home_label}
        {n > 0 ? `: ${n} ${n === 1 ? "project" : "projects"} with chats so far.` : "."}
      </>
    ) : r.scope === "project" ? (
      <>
        {verb} <strong>one project</strong>, {r.project}, and for everyone who gets it from the repo once you commit it.
      </>
    ) : r.scope === "local" ? (
      <>
        {verb} <strong>one project</strong>, {r.project}, only for you.
      </>
    ) : null;
  return (
    <ul className="mt-3 space-y-1.5 rounded-lg border border-line bg-bg px-3.5 py-2.5 text-sm">
      {line && <li>{line}</li>}
      {r.elsewhere.map((e) => (
        <li key={e.home_label + e.name} className="text-muted">
          {e.home_label} has its own <strong className="font-medium text-fg">{e.name}</strong>. {gone ? "It stays." : "It keeps its old text."}
        </li>
      ))}
    </ul>
  );
}

const OFF_NOTE = "Claude Code uses nothing from this file until it is fixed: no hooks, no guards, no permission rules.";

/** One line about what is wrong; red, or amber when it only costs time. */
function Problem({ text, note, amber = false, children }: { text: string; note?: string; amber?: boolean; children?: React.ReactNode }) {
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg px-3 py-2 text-sm ${amber ? "bg-warn/10 text-warn" : "bg-bad-soft text-bad"}`}>
      <div className="flex min-w-[12rem] flex-1 gap-2">
        <span aria-hidden className="font-bold">!</span>
        <div className="min-w-0 break-words">
          <p>{text}</p>
          {note && <p className="mt-0.5 text-fg">{note}</p>}
        </div>
      </div>
      {children}
    </li>
  );
}

type Action = Item["actions"][number];
type Said = { ask: string; confirm: string; what: string; done: string; danger?: boolean; tick?: string };
const isRule = (a: Action): a is RuleAction => a.startsWith("permission-");
type Known = Exclude<Action, `fix:${string}` | RuleAction>;
type Words = { label: string; icon: string; danger: boolean; ask: (n: string) => string; confirm: string; what: string; done: (n: string) => string };
function actionOf(a: Action, fixes: Fix[] = []): Words {
  if (a in ACTION) return ACTION[a as Known];
  const f = fixes.find((x) => `fix:${x.key}` === a);
  const label = f ? fixLabel(f) : "Fix";
  return {
    label, icon: "", danger: f?.fix === "remove", ask: (n) => `${label} in ${n}?`, confirm: f?.fix === "remove" ? "Remove" : "Fix",
    what: "Only this setting changes; everything else in the file stays as it is. Claude Code reads the file again in new chats.",
    done: (n) => `Fixed ${n}.`,
  };
}
const danger = "flex shrink-0 items-center gap-2 rounded-lg border border-bad/40 px-3.5 py-2 text-sm text-bad transition-colors duration-150 hover:bg-bad-soft";
const WHY: Record<string, string> = {
  no: "Claude Code doesn't read this file at the start of a chat here. What loads says why.",
  later: "A rule for certain files: Claude reads it when it works on one of them.",
  twin: "This is a link to a file that loads already.",
};
const BIN = "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14";
const POWER = "M12 3v9M6.4 6.4a8 8 0 1 0 11.2 0";
const ACTION: Record<Known, Words> = {
  "remove-hook": {
    label: "Remove hook", icon: "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14", danger: true,
    ask: (n) => `Remove the ${n}?`, confirm: "Remove",
    what: "Claude Code stops running this hook in new chats; the other settings in the file stay as they are.",
    done: (n) => `Removed the ${n}.`,
  },
  "plugin-off": {
    label: "Turn off", icon: POWER, danger: false,
    ask: (n) => `Turn off ${n}?`, confirm: "Turn off",
    what: "The plugin stays installed, but Claude Code stops loading its skills, agents, hooks and servers in new chats.",
    done: (n) => `Turned off ${n}.`,
  },
  "plugin-on": {
    label: "Turn on", icon: POWER, danger: false,
    ask: (n) => `Turn on ${n}?`, confirm: "Turn on",
    what: "Claude Code loads this plugin again in new chats.",
    done: (n) => `Turned on ${n}.`,
  },
  "skill-off": {
    label: "Turn off", icon: POWER, danger: false,
    ask: (n) => `Turn off ${n}?`, confirm: "Turn off",
    what: "{where} Claude no longer sees this skill, and it leaves the / menu. Its files stay as they are. Open chats follow too.",
    done: (n) => `Turned off ${n}.`,
  },
  "skill-on": {
    label: "Turn on", icon: POWER, danger: false,
    ask: (n) => `Turn ${n} back on?`, confirm: "Turn on",
    what: "{where} Claude can use this skill again, and it is back in the / menu. Open chats follow too.",
    done: (n) => `Turned ${n} back on.`,
  },
  "agent-off": {
    label: "Turn off", icon: POWER, danger: false,
    ask: (n) => `Turn off ${n}?`, confirm: "Turn off",
    what: "{where} Claude no longer sees this agent and can't start it. This is one deny rule; the agent's file stays as it is. An open chat can't start it any more either.",
    done: (n) => `Turned off ${n}.`,
  },
  "agent-on": {
    label: "Turn on", icon: POWER, danger: false,
    ask: (n) => `Turn ${n} back on?`, confirm: "Turn on",
    what: "{where} Claude can start this agent again.",
    done: (n) => `Turned ${n} back on.`,
  },
  "mcp-off": {
    label: "Turn off for me", icon: POWER, danger: false,
    ask: (n) => `Turn off ${n} for you?`, confirm: "Turn off for me",
    what: "Claude Code stops starting this server for you in this project. The project's shared .mcp.json isn't changed, so teammates keep it.",
    done: (n) => `Turned off ${n} for you.`,
  },
  "mcp-on": {
    label: "Turn on for me", icon: POWER, danger: false,
    ask: (n) => `Turn ${n} back on for you?`, confirm: "Turn on",
    what: "Claude Code starts this server for you again in this project.",
    done: (n) => `Turned ${n} back on for you.`,
  },
};

/** The same text, with the way to your claude.ai connectors as a link. */
function Linked({ text }: { text: string }) {
  const [before, after] = text.split(CONNECTORS.text);
  if (after === undefined) return text;
  return (
    <>
      {before}
      <a href={CONNECTORS.href} target="_blank" rel="noopener noreferrer" className="underline decoration-line-strong underline-offset-4 hover:decoration-fg">{CONNECTORS.text}</a>
      {after}
    </>
  );
}

// Servers kept in ~/.claude.json: wellkept never writes that file (it holds your login), so it
// gives Claude Code's own command to run instead.
function RemoveCommand({ cmd, gone }: { cmd: string; gone: boolean }) {
  return (
    <section className="mt-6 rounded-xl border border-line bg-surface px-4 py-3.5 text-sm">
      <p className="font-medium">To remove this server</p>
      <p className="mt-1 text-muted">
        {gone && <span className="mb-2 block text-fg">This project&apos;s folder isn&apos;t there any more: it was moved or deleted. While it&apos;s gone, Claude Code never loads this server, so you can also leave it.</span>}
        It&apos;s kept in ~/.claude.json, which also holds your Claude login, so wellkept doesn&apos;t change that file. Run Claude Code&apos;s own command in a terminal:
      </p>
      <div className="mt-2.5 flex items-center gap-2">
        <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap rounded-lg border border-line bg-bg px-3 py-2 font-mono text-[13px]">{cmd}</code>
        <button
          onClick={() => navigator.clipboard.writeText(cmd).then(() => toast("Copied.", "info"), () => toast("Couldn't copy. Select the text instead."))}
          className="shrink-0 rounded-lg border border-line px-3 py-2 text-sm text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg"
        >
          Copy
        </button>
      </div>
      {gone && <p className="mt-2 text-xs text-muted">The command only works from that folder, so it makes an empty one there first. Delete that folder afterwards.</p>}
      <p className="mt-2 text-xs text-muted">wellkept can&apos;t undo this one. To add it back later, use claude mcp add.</p>
    </section>
  );
}

const LOADS: Record<string, string> = {
  skill: "Claude Code reads the new text in the next chat it starts.",
  agent: "Claude Code reads the new text in the next chat it starts.",
  command: "Claude Code reads the new text in the next chat it starts.",
  instructions: "Claude Code reads it at the start of each new chat.",
};

const HINT: Record<string, string> = {
  skill: "Markdown. The --- block at the top needs name and description: Claude uses the description to decide when to use the skill. Ctrl+S saves.",
  agent: "Markdown. The --- block at the top needs name and description, or Claude Code skips the agent. Ctrl+S saves.",
  command: "Markdown. The text is the prompt the command sends. Ctrl+S saves.",
  instructions: "Markdown. Claude Code loads all of it into every chat, so keep it short. Ctrl+S saves.",
};

// The whole file, formatted with the same safe Markdown viewer as chats. The --- block at the top is
// left out there (Details shows it); Raw shows all of it. Passwords in URLs are hidden in both, not in Edit.
export const FRONT = /^\uFEFF?---\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/;

/** A file to read. `plain`: it isn't Markdown, so there is only its text. */
export function Contents({ title, text, failed, plain = false, className = "mt-8" }: { title: string; text: string | null; failed: string | null; plain?: boolean; className?: string }) {
  const [raw, setRaw] = useState(false);
  const body = text === null ? "" : text.replace(FRONT, "").trim();
  const tab = (on: boolean) =>
    `rounded-md px-2.5 py-1 text-xs transition-colors duration-150 ${on ? "bg-fg text-bg" : "text-muted hover:text-fg"}`;
  return (
    <section className={className}>
      <div className="mb-2 flex items-center justify-between gap-3">
        <h2 className="min-w-0 text-sm font-medium text-muted [overflow-wrap:anywhere]">{title}</h2>
        {text !== null && !plain && (
          <div role="group" aria-label="How to show the file" className="flex gap-0.5 rounded-lg border border-line p-0.5">
            <button onClick={() => setRaw(false)} aria-pressed={!raw} className={tab(!raw)}>Formatted</button>
            <button onClick={() => setRaw(true)} aria-pressed={raw} className={tab(raw)}>Raw</button>
          </div>
        )}
      </div>
      <div className="rounded-xl border border-line bg-surface px-6 py-5">
        {failed ? (
          <p className="text-sm text-muted">{failed}</p>
        ) : text === null ? (
          <TextSkeleton lines={8} />
        ) : raw || plain ? (
          <pre className="overflow-x-auto whitespace-pre-wrap break-words font-mono text-[13px] leading-relaxed">{text}</pre>
        ) : body ? (
          <Markdown text={body} />
        ) : (
          <p className="text-sm text-muted">The file has no text beyond its header.</p>
        )}
      </div>
    </section>
  );
}

export const undoneNote = (u: NoteUndoPreview) =>
  `${u.file} moves to wellkept's trash. ${u.exact ? "MEMORY.md goes back to exactly how it was." : u.diff.length ? "MEMORY.md changed since, so only this note's line is taken out." : "MEMORY.md no longer has its line, so it stays as it is."}`;

// After a delete or a settings change: "<what happened>. Undo". Undo asks first (with the masked
// diff for a settings change), then puts things back.
/** `dock`: the page has a dock at the bottom (Inventory), so the bar sits above it. */
export function UndoBar({ done, dock = false, onClose, onUndone }: { done: Done; dock?: boolean; onClose: () => void; onUndone: () => Promise<void> }) {
  const [p, setP] = useState<{ confirm_id: string; text: string; diff: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = async () => {
    setError(null);
    try {
      if (done.trash_id) {
        const u = await api.itemUndoPreview(done.trash_id);
        setP({ confirm_id: u.confirm_id, text: `wellkept moves ${u.what} from its trash back to where it was in ${u.home_label}, byte for byte.`, diff: [] });
      } else if (done.chat_trash_id) {
        const u = await api.chatUndoPreview(done.chat_trash_id);
        setP({ confirm_id: u.confirm_id, text: backText(u.home_label), diff: [] });
      } else if (done.note_undo_id) {
        const u = await api.noteUndoPreview(done.note_undo_id);
        setP({ confirm_id: u.confirm_id, text: undoneNote(u), diff: u.diff });
      } else if (done.undo_id) {
        const u = await api.globalUndoPreview(done.undo_id);
        setP({ confirm_id: u.confirm_id, text: u.guard ?? `The file goes back to exactly how it was before (${u.home_label}).`, diff: u.diff });
      }
    } catch (e) {
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the undo.");
    }
  };
  const confirm = async () => {
    if (!p) return;
    setBusy(true);
    try {
      await (done.trash_id ? api.itemUndoApply(p.confirm_id) : done.chat_trash_id ? api.chatUndoApply(p.confirm_id) : done.note_undo_id ? api.noteUndoApply(p.confirm_id) : api.globalUndoApply(p.confirm_id));
      setP(null);
      onClose();
      await onUndone();
      toast(done.note_undo_id ? "Undone. The note is in wellkept's trash." : "Undone. It's back exactly as it was.", "info");
    } catch (e) {
      setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Read again to see it as it is now.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div role="status" className={`fade-in fixed ${dock ? "bottom-[112px] max-[760px]:bottom-[164px]" : "bottom-5"} left-1/2 z-[55] flex w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-3 rounded-xl bg-fg px-4 py-3 text-sm text-bg shadow-lg`}>
        <span>{done.text}</span>
        <button onClick={ask} className="font-medium underline underline-offset-4">Undo</button>
        <button onClick={onClose} aria-label="Dismiss" className="opacity-70 hover:opacity-100">✕</button>
      </div>
      <ChangeDialog
        open={!!p}
        title={done.trash_id || done.chat_trash_id ? `Put ${done.name} back?` : done.note_undo_id ? `Undo the note ${done.name}?` : "Undo the change?"}
        diff={p?.diff ?? []}
        warnings={[]}
        confirmLabel={done.note_undo_id ? "Undo" : "Put back"}
        busy={busy}
        error={error}
        onConfirm={confirm}
        onRetry={ask}
        onClose={() => (setP(null), setError(null))}
      >
        {p && <p>{p.text}</p>}
      </ChangeDialog>
    </>
  );
}
