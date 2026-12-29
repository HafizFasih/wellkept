"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { api, ApiError, ERRORS, Refused, type GlobalPreview, type ChatUndoPreview, type ItemUndoPreview, type NoteUndoPreview, type MovedUndoPreview, type RepoUndoPreview, type TrashEntry, type UndoPreview, type Warning } from "@/lib/api";
import { OrderSwitch } from "@/components/OrderSwitch";
import { arrange, orderOf } from "@/lib/order";
import { shortPath } from "@/lib/describe";
import { backText } from "@/lib/chatDelete";
import { undoWords } from "@/lib/place";
import { sizeName } from "@/lib/retention";
import { allOf } from "@/lib/search";
import { sideName } from "@/lib/side";
import { dayOfRow, find, groupOf, GROUPS, headline, isUndo, KINDS, kindOf, kindsIn, said, whyNot, type Group } from "@/lib/trash";
import { ChangeDialog, Diff } from "@/components/ChangeDialog";
import { HomeTag } from "@/components/HomeTag";
import { undoneNote } from "@/components/ItemView";
import { UndoMovedWords } from "@/components/MovedProjects";
import { Pager, usePage } from "@/components/Pager";
import { Picker } from "@/components/Picker";
import { Rail } from "@/components/Rail";
import { toast } from "@/components/Toast";
import { PageSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";

// Everything in ~/.wellkept/trash, in three groups: what can come back, what can be taken back, and what is only
// history. The list only reads; Undo and Restore are the ones the other
// pages already have. Nothing is ever erased from here.

type Dialog = { entry: TrashEntry; error?: string } & (
  | { kind: "memory"; p: UndoPreview }
  | { kind: "item"; p: ItemUndoPreview }
  | { kind: "chat"; p: ChatUndoPreview }
  | { kind: "new-note"; p: NoteUndoPreview }
  | { kind: "repo"; p: RepoUndoPreview }
  | { kind: "project"; p: MovedUndoPreview }
  | { kind: "edit"; p: GlobalPreview }
);
const NONE: Warning[] = [];
const full = (s: number) => new Date(s * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const clock = (s: number) => new Date(s * 1000).toLocaleTimeString(undefined, { timeStyle: "short" });
const say = (e: unknown) => (e instanceof Refused ? e.detail : "That didn't work. Try Read again.");

const EMPTY: Record<Group, string> = {
  deleted: "Nothing to restore. Chats, notes, skills, agents and commands you delete here come to this list.",
  changed: "No change to undo.",
  finished: "Nothing is finished yet. What you undo, or can't undo any more, comes to this list.",
};

export default function TrashPage() {
  const [items, setItems] = useState<TrashEntry[] | null>(null);
  const [homes, setHomes] = useState<{ id: string; label: string }[]>([]);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const [home, setHome] = useState("all");
  const [sort, setSort] = useState("");
  const [group, setGroup] = useState<Group | "">(""); // "": the first one that has something
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const r = await api.allTrash();
      setItems(r.items);
      setHomes(r.homes);
    } catch (e) {
      setError(e instanceof ApiError ? e.kind : "server");
    }
  }, []);
  useEffect(() => {
    const asked = new URLSearchParams(location.search);
    setSort(asked.get("sort") ?? "");
    setGroup(GROUPS.find((g) => g.id === asked.get("show"))?.id ?? "");
    setKind(asked.get("kind") ?? "");
    load().then(() => api.ping().catch(() => {}));
  }, [load]);

  const undo = async (entry: TrashEntry) => {
    try {
      if (entry.undo === "memory") setDialog({ entry, kind: "memory", p: await api.undoPreview(entry.id) });
      else if (entry.undo === "new-note") setDialog({ entry, kind: "new-note", p: await api.noteUndoPreview(entry.id) });
      else if (entry.undo === "repo") setDialog({ entry, kind: "repo", p: await api.repoUndoPreview(entry.id) });
      else if (entry.undo === "project") setDialog({ entry, kind: "project", p: await api.movedUndoPreview(entry.id) });
      else if (entry.undo === "item") setDialog({ entry, kind: "item", p: await api.itemUndoPreview(entry.id) });
      else if (entry.undo === "chat") setDialog({ entry, kind: "chat", p: await api.chatUndoPreview(entry.id) });
      else if (entry.undo === "edit") setDialog({ entry, kind: "edit", p: await api.globalUndoPreview(entry.id) });
      else if (entry.undo === "archive") {
        // Moves only inside wellkept's own folder, so there is nothing to confirm.
        await api.unkeepUndo(entry.id);
        toast(`wellkept keeps ${entry.title} again.`, "info");
        await load();
      }
    } catch (e) {
      setDialog(null);
      toast(say(e));
    }
  };
  const confirm = async (acks: string[]) => {
    if (!dialog) return;
    setBusy(true);
    try {
      if (dialog.kind === "memory") await api.undoApply(dialog.p.confirm_id);
      else if (dialog.kind === "new-note") await api.noteUndoApply(dialog.p.confirm_id);
      else if (dialog.kind === "repo") await api.repoUndoApply(dialog.p.confirm_id, acks);
      else if (dialog.kind === "project") await api.movedUndoApply(dialog.p.confirm_id, acks);
      else if (dialog.kind === "item") await api.itemUndoApply(dialog.p.confirm_id);
      else if (dialog.kind === "chat") await api.chatUndoApply(dialog.p.confirm_id);
      else await api.globalUndoApply(dialog.p.confirm_id);
      toast(dialog.kind === "new-note" ? "Undone. The note is in wellkept's trash." : dialog.kind === "repo" ? "Undone. The notes are back in the old folder." : dialog.kind === "project" ? `Undone. ${dialog.entry.title} is filed under its old folder again.` : dialog.kind === "edit" ? "The edit is undone." : `${dialog.entry.title} is back.`, "info");
      setDialog(null);
      await load();
    } catch (e) {
      setDialog({ ...dialog, error: say(e) });
    } finally {
      setBusy(false);
    }
  };
  const close = useCallback(() => setDialog(null), []);

  const show = (v: { sort?: string; group?: Group | ""; kind?: string }) => {
    const n = { sort, group, kind, ...v };
    setSort(n.sort);
    setGroup(n.group);
    setKind(n.kind);
    const at = new URLSearchParams({ ...(n.group && { show: n.group }), ...(n.kind && { kind: n.kind }), ...(n.sort && { sort: n.sort }) }).toString();
    history.replaceState(history.state, "", location.pathname + (at && `?${at}`));
  };

  const here = (items ?? []).filter((t) => home === "all" || t.home === home);
  const found = find(here, q);
  const count = (g: Group) => found.filter((t) => groupOf(t) === g).length;
  const open = group || GROUPS.find((g) => count(g.id))?.id || "deleted";
  const inGroup = found.filter((t) => groupOf(t) === open);
  const kinds = kindsIn(inGroup);
  const only = kinds.some((k) => k.value === kind) ? kind : ""; // one this group doesn't have hides nothing
  const by = orderOf("trash", sort);
  const list = arrange(inGroup.filter((t) => !only || kindOf(t) === only), by, { name: (t) => said(t)[0], when: (t) => t.at, size: (t) => t.size });
  const pg = usePage(list, [home, open, only, sort, q].join("\n"));
  const total = here.reduce((n, t) => n + t.size, 0);
  const changes = here.filter((t) => groupOf(t) === "changed").length;

  return (
    <div className="flex">
      <Rail active="trash" />
      <div className="min-w-0 flex-1">
        <TopBar section="Trash" homes={homes} home={home} onHome={setHome}
          q={q}
          onQ={setQ}
          find={(words) => {
            if (!items) return { hits: [], busy: true };
            const got = find(here, words);
            const go = (t: TrashEntry) => (setQ(words), show({ group: groupOf(t), kind: "" }));
            return {
              hits: got.map((t) => ({
                key: t.id,
                title: said(t).filter(Boolean).join(" "),
                more: `${KINDS[kindOf(t)].one}, ${GROUPS.find((g) => g.id === groupOf(t))!.label.toLowerCase()}, ${dayOfRow(t.at)}`,
                tag: t.home && <HomeTag id={t.home} label={sideName(t.home, homes.map((h) => h.id))} />,
                onPick: () => go(t),
              })),
              all: { label: allOf(got.length), onPick: () => go(got.find((t) => groupOf(t) === open) ?? got[0]) },
            };
          }}
          placeholder="Search the trash"
          onReload={load}
        />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : !items ? (
            <PageSkeleton cells={1} />
          ) : (
            <>
              <section aria-live="polite" className="max-w-3xl">
                <h1 className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">{headline(here)}</h1>
                <p className="mt-4 text-lg text-muted">
                  {changes > 0 && `${changes} ${changes === 1 ? "change" : "changes"} can be undone. `}
                  {total > 0 && `${sizeName(total)} in all. `}wellkept keeps what it removed or changed for you, and never empties it.
                </p>
              </section>
              {here.length > 0 && (
                <section aria-label="In the trash" className="mt-10">
                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <div className="flex flex-wrap items-end gap-3 text-sm max-sm:w-full">
                      <div role="radiogroup" aria-label="Which things" className="flex w-fit max-w-full rounded-lg border border-line bg-surface p-0.5">
                        {GROUPS.map((g) => (
                          <button key={g.id} role="radio" aria-checked={open === g.id} onClick={() => show({ group: g.id, kind: "" })} className={`whitespace-nowrap rounded-md px-3 py-1.5 transition-colors duration-150 max-sm:px-2 ${open === g.id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
                            {g.label}<span className="ml-1.5 font-mono text-xs tabular-nums opacity-70 dark:opacity-100">{count(g.id)}</span>
                          </button>
                        ))}
                      </div>
                      <Picker label="Kind" value={only} options={kinds} anyLabel="All kinds" noun="kinds" onChange={(k) => show({ kind: k })} />
                    </div>
                    {list.length > 1 && <OrderSwitch list="trash" value={sort} onChange={(s) => show({ sort: s })} />}
                  </div>
                  {list.length ? (
                    <ul id="trash-list" className="mt-4 scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface text-sm">
                      {pg.rows.map((t, k) => {
                        const day = dayOfRow(t.at);
                        const [name, did] = said(t);
                        const side = t.home && <HomeTag id={t.home} label={sideName(t.home, homes.map((h) => h.id))} />;
                        const time = by === "latest" ? clock(t.at) : day;
                        return (
                          <Fragment key={t.id}>
                            {by === "latest" && (k === 0 || dayOfRow(pg.rows[k - 1].at) !== day) && <li className="border-t border-line bg-bg/60 px-4 py-2 max-sm:px-3 font-medium text-muted first:border-t-0">{day}</li>}
                            <li className="flex items-center gap-x-4 border-t border-line px-4 py-3 first:border-t-0 max-sm:gap-x-2 max-sm:px-3">
                              <span className="w-24 shrink-0 text-muted max-sm:hidden">{KINDS[kindOf(t)].one}</span>
                              <div className="min-w-0 flex-1">
                                <p className="[overflow-wrap:anywhere]"><span className="font-medium">{name}</span>{did && <span className="text-muted"> {did}</span>}</p>
                                <p className="mt-1 flex items-center gap-x-2 text-xs text-muted sm:hidden">{side}{time}</p>
                                <p className="mt-0.5 truncate text-xs text-muted" title={t.where ?? undefined}><span className="sm:hidden">{KINDS[kindOf(t)].one}{t.where && ", "}</span>{t.where && shortPath(t.where, 3)}<span className={by === "size" ? "" : "max-sm:hidden"}>{t.where && ", "}{sizeName(t.size)}</span></p>
                              </div>
                              <span className="w-20 shrink-0 max-sm:hidden">{side}</span>
                              <span className="w-24 shrink-0 text-right tabular-nums text-muted max-sm:hidden" title={full(t.at)}>{time}</span>
                              {t.undo ? (
                                <span className="w-20 shrink-0 text-right">
                                  <button onClick={() => undo(t)} aria-label={`${isUndo(t.undo) ? "Undo" : "Restore"}: ${[name, did].filter(Boolean).join(" ")}`} className="rounded-lg border border-line px-3 py-1.5 hover:bg-hover">
                                    {isUndo(t.undo) ? "Undo" : "Restore"}
                                  </button>
                                </span>
                              ) : (
                                <span className="w-40 shrink-0 text-right text-xs text-muted max-sm:w-24">{whyNot(t)}</span>
                              )}
                            </li>
                          </Fragment>
                        );
                      })}
                    </ul>
                  ) : (
                    <p className="mt-4 rounded-xl border border-line bg-surface px-6 py-10 text-center text-sm text-muted">{q ? <>Nothing here matches &ldquo;{q}&rdquo;.</> : EMPTY[open]}</p>
                  )}
                  <Pager {...pg} target="#trash-list" />
                </section>
              )}
            </>
          )}
        </main>
      </div>
      <ChangeDialog
        open={!!dialog}
        title={dialog?.kind === "project" ? `Undo the reconnect of ${dialog.entry.title}?` : dialog?.kind === "repo" ? `Undo moving the notes of ${dialog.entry.title}?` : dialog?.kind === "new-note" ? `Undo the note ${dialog.entry.title}?` : dialog?.kind === "edit" ? (dialog.p.guard ? "Undo this change?" : (dialog.entry.about ? `Undo “${said(dialog.entry).join(" ")}”?` : `Undo the edit of ${dialog.entry.title}?`)) : `Restore ${dialog?.entry.title ?? ""}?`}
        diff={dialog && "diff" in dialog.p ? dialog.p.diff : []}
        warnings={dialog?.kind === "repo" ? dialog.p.warnings : NONE}
        confirmLabel={dialog?.kind === "new-note" || dialog?.kind === "repo" || dialog?.kind === "project" ? "Undo" : dialog?.kind === "edit" ? (dialog.p.guard ? "Undo" : "Undo edit") : "Restore"}
        busy={busy}
        error={dialog?.error ?? null}
        onConfirm={confirm}
        onRetry={() => dialog && undo(dialog.entry)}
        onClose={close}
        after={
          dialog?.kind === "project" ? (
            <Diff lines={dialog.p.settings} title="settings.local.json" />
          ) : dialog?.kind === "edit" && dialog.p.copies?.length ? (
            <div className="mt-3 space-y-3">
              {dialog.p.copies.map((c, i) => (
                <Diff key={i} lines={c.diff} title={c.file ?? "Copy"} where={c.home_label} />
              ))}
            </div>
          ) : undefined
        }
      >
        {dialog?.kind === "memory" && (
          <p>
            <span className="font-mono text-[13px]">{dialog.p.note.file}</span> goes back to {shortPath(dialog.p.note.project, 2)}.{" "}
            {dialog.p.exact ? "MEMORY.md hasn't changed since, so both come back exactly as they were." : "MEMORY.md changed since, so check where its line goes below."}
          </p>
        )}
        {dialog?.kind === "new-note" && <p>{undoneNote(dialog.p)}</p>}
        {dialog?.kind === "repo" && <p>{undoWords(dialog.p)}</p>}
        {dialog?.kind === "project" && <UndoMovedWords p={dialog.p} />}
        {dialog?.kind === "item" && (
          <p>
            The {dialog.p.kind} {dialog.p.name} goes back to where it was in {dialog.p.home_label}. Claude Code sees it from the next chat.
          </p>
        )}
        {dialog?.kind === "chat" && <p>{backText(dialog.p.home_label)}</p>}
        {dialog?.kind === "edit" && <p>{dialog.p.guard ?? (dialog.p.removes ? "wellkept created this file, so it moves to the trash." : "The file goes back to what it was before this edit.")}</p>}
      </ChangeDialog>
    </div>
  );
}
