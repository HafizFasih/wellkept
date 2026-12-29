"use client";

import { goBack } from "@/lib/back";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ERRORS, Refused, type DeletePreview, type LeftPreview, type MemFolder, type MemIssue, type Memory, type MovedPreview, type MovedUndoPreview, type Note, type NotesCopyPreview, type RepoPreview, type RepoUndoPreview, type TrashItem, type UndoPreview, type Warning } from "@/lib/api";
import { around } from "@/lib/guide";
import { allOf } from "@/lib/search";
import { OrderSwitch } from "@/components/OrderSwitch";
import { arrange, orderOf } from "@/lib/order";
import { nothingIn } from "@/lib/side";
import { useKept } from "@/lib/useKept";
import { NOTE_TYPE, shortPath } from "@/lib/describe";
import { exactChanges, placeOf, undoWords } from "@/lib/place";
import { Explain } from "@/components/Explain";
import { Rail } from "@/components/Rail";
import { HeadSkeleton, RowsSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";
import { HomeTag } from "@/components/HomeTag";
import { CountUp } from "@/components/CountUp";
import { NoteView, tilde } from "@/components/NoteView";
import { toast } from "@/components/Toast";
import { GlobalBanner, GlobalPage } from "@/components/AboutYou";
import { Picker, type PickerOption } from "@/components/Picker";
import { Pager, usePage } from "@/components/Pager";
import { ChangeDialog, Diff } from "@/components/ChangeDialog";
import { UndoBar, type Done } from "@/components/ItemView";
import { Changes } from "@/components/SyncCopy";
import { at, place } from "@/lib/sync";
import { CopyNotesWords, MovedProjects, ReconnectMore, ReconnectWords, UndoMovedWords } from "@/components/MovedProjects";

type View = { home: string; folder: string | null; type: string; sort: string; note: string | null; global: string | null; list: "" | "problems" | "info" | "trash" };
type Dialog = { kind: "delete"; ref: string; p: DeletePreview } | { kind: "undo"; ref: string; p: UndoPreview }
  | { kind: "repo"; ref: string; p: RepoPreview }
  | { kind: "left"; ref: string; p: LeftPreview }
  | { kind: "repo-undo"; ref: string; p: RepoUndoPreview }
  | { kind: "moved"; ref: string; p: MovedPreview }
  | { kind: "moved-copy"; ref: string; p: NotesCopyPreview }
  | { kind: "moved-undo"; ref: string; p: MovedUndoPreview };
type Place = "repo" | "left" | "repo-undo" | "moved" | "moved-copy" | "moved-undo"; // where a project's notes and chats are kept
const NONE: Warning[] = [];
const PROBLEM = new Set(["error", "warn"]);

function readQuery(): View {
  const q = new URLSearchParams(location.search);
  const list = q.get("list");
  return { home: q.get("home") ?? "all", folder: q.get("folder"), type: q.get("type") ?? "", sort: q.get("sort") ?? "", note: q.get("note"), global: q.get("global"), list: list === "problems" || list === "info" || list === "trash" ? list : "" };
}
// Opening a note or the global instructions is a step in the browser's history (so Back returns
// to where you were); filters and lists just rewrite the address.
function writeQuery(v: View, push = false) {
  const q = new URLSearchParams();
  if (v.home !== "all") q.set("home", v.home);
  if (v.list) q.set("list", v.list);
  else if (v.folder) q.set("folder", v.folder);
  if (v.type && !v.list) q.set("type", v.type);
  if (v.sort) q.set("sort", v.sort);
  if (v.note) q.set("note", v.note);
  if (v.global) q.set("global", v.global);
  const s = q.toString();
  const url = location.pathname + (s ? `?${s}` : "");
  if (push) history.pushState(null, "", url);
  else history.replaceState(history.state, "", url);
}

const shortHome = (id: string) => (id === "windows" ? "Windows" : "WSL");

const readMemory = async (fresh: boolean): Promise<Memory & { trash: TrashItem[] }> => {
  const [m, t] = await Promise.all([api.memory(fresh), api.trash()]);
  return { ...m, trash: t.items };
};

export default function MemoryPage() {
  const { data: mem, error, load, updated, waiting } = useKept("memory", readMemory);
  const trash = mem?.trash ?? [];
  const [view, setView] = useState<View>({ home: "all", folder: null, type: "", sort: "", note: null, global: null, list: "" });
  const [q, setQ] = useState("");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [done, setDone] = useState<{ text: string; undo?: string; undoes?: Place } | null>(null);
  const [copied, setCopied] = useState<Done | null>(null); // notes copied to the other side

  useEffect(() => {
    setView(readQuery());
    load().then(() => api.ping().catch(() => {}));
  }, [load]);

  // A refusal (409/404) means nothing changed. Anything else after pressing confirm (a crash, a lost
  // connection) may have happened part-way, so don't promise "nothing changed": reload and say so.
  const fail = (e: unknown) => {
    if (e instanceof Refused) return setDialogError(e.detail);
    setDialogError("wellkept couldn't confirm whether this finished. The lists were reloaded, so check the note and Recently deleted; details are in ~/.wellkept/log.txt.");
    load();
  };

  // Preview first: nothing on disk changes until the dialog's confirm button.
  const askDelete = async (noteId: string) => {
    setDialogError(null);
    setDone(null);
    setCopied(null);
    try {
      setDialog({ kind: "delete", ref: noteId, p: await api.deletePreview(noteId) });
    } catch (e) {
      setDialog(null);
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the delete.");
    }
  };
  const askUndo = async (trashId: string) => {
    setDialogError(null);
    setDone(null);
    setCopied(null);
    try {
      setDialog({ kind: "undo", ref: trashId, p: await api.undoPreview(trashId) });
    } catch (e) {
      setDialog(null);
      toast(e instanceof Refused ? e.detail : "Couldn't prepare the undo.");
    }
  };
  // Notes into the repo, notes left behind, and taking either back.
  const askRepo = async (kind: Place, ref: string) => {
    setDialogError(null);
    setDone(null);
    setCopied(null);
    try {
      if (kind === "repo") setDialog({ kind, ref, p: await api.repoPreview(ref) });
      else if (kind === "left") setDialog({ kind, ref, p: await api.leftPreview(ref) });
      else if (kind === "repo-undo") setDialog({ kind, ref, p: await api.repoUndoPreview(ref) });
      else if (kind === "moved") setDialog({ kind, ref, p: await api.movedPreview(ref) });
      else if (kind === "moved-copy") setDialog({ kind, ref, p: await api.notesCopyPreview(ref) });
      else setDialog({ kind, ref, p: await api.movedUndoPreview(ref) });
    } catch (e) {
      setDialog(null);
      toast(e instanceof Refused ? e.detail : "Couldn't prepare this.");
    }
  };
  const confirm = async (acks: string[]) => {
    if (!dialog) return;
    setBusy(true);
    try {
      if (dialog.kind === "delete") {
        const r = await api.deleteApply(dialog.p.confirm_id, acks);
        update({ note: null });
        setDone({ text: `Deleted ${r.name}. It's in wellkept's trash.`, undo: r.trash_id });
      } else if (dialog.kind === "repo") {
        const r = await api.repoApply(dialog.p.confirm_id, acks);
        setDone({ text: `${r.notes} ${r.notes === 1 ? "note is" : "notes are"} in the repo now. Commit them.`, undo: r.undo_id, undoes: "repo-undo" });
      } else if (dialog.kind === "left") {
        const r = await api.leftApply(dialog.p.confirm_id, acks);
        setDone({ text: `${r.notes} ${r.notes === 1 ? "note" : "notes"} moved too.`, undo: r.undo_id, undoes: "repo-undo" });
      } else if (dialog.kind === "repo-undo") {
        await api.repoUndoApply(dialog.p.confirm_id, acks);
        setDone({ text: "Undone. The notes are back in the old folder." });
      } else if (dialog.kind === "moved") {
        const r = await api.movedApply(dialog.p.confirm_id, acks);
        setDone({ text: `${r.name} is connected to its new folder.`, undo: r.undo_id, undoes: "moved-undo" });
      } else if (dialog.kind === "moved-copy") {
        const r = await api.notesCopyApply(dialog.p.confirm_id, acks);
        setCopied({ text: `The notes of ${r.name} are ${at(r.to)} now.`, name: `the copied notes of ${r.name}`, undo_id: r.undo_id });
      } else if (dialog.kind === "moved-undo") {
        const r = await api.movedUndoApply(dialog.p.confirm_id, acks);
        setDone({ text: `Undone. ${r.name} is filed under its old folder again.` });
      } else {
        const r = await api.undoApply(dialog.p.confirm_id);
        setDone({ text: `Restored ${r.name}.` });
      }
      setDialog(null);
      await load();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const retry = () => (!dialog ? undefined : dialog.kind === "delete" ? askDelete(dialog.ref) : dialog.kind === "undo" ? askUndo(dialog.ref) : askRepo(dialog.kind, dialog.ref));

  const update = (v: Partial<View>) => {
    const next = { ...view, ...v };
    const opens = (!!next.note && next.note !== view.note) || (!!next.global && next.global !== view.global);
    setView(next);
    writeQuery(next, opens);
  };
  // Browser Back/Forward: show whatever the address now says.
  useEffect(() => {
    const pop = () => setView(readQuery());
    addEventListener("popstate", pop);
    return () => removeEventListener("popstate", pop);
  }, []);
  const back = () => goBack(() => update({ note: null, global: null }));

  const homes = useMemo(() => {
    const seen = new Map<string, string>();
    mem?.folders.forEach((f) => seen.set(f.home, f.home_label));
    return [...seen].map(([id, label]) => ({ id, label }));
  }, [mem]);

  const inHome = <T extends { home: string }>(xs: T[]) => xs.filter((x) => view.home === "all" || x.home === view.home);
  const folders = useMemo(
    () => (mem ? inHome(mem.folders).sort((a, b) => Number(a.home === "windows") - Number(b.home === "windows") || a.project.localeCompare(b.project)) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mem, view.home],
  );
  const notes = mem ? inHome(mem.notes) : [];
  const issues = mem ? mem.issues.filter((i) => folders.some((f) => f.id === i.folder)) : [];
  const problems = issues.filter((i) => PROBLEM.has(i.level));
  const infos = issues.filter((i) => i.level === "info" && i.code !== "empty");
  const notesBy = (fid: string) => notes.filter((n) => n.folder === fid);
  const withNotes = folders.filter((f) => notesBy(f.id).length);
  const emptyCount = folders.length - withNotes.length;

  const current = folders.find((f) => f.id === view.folder) ?? null;
  // The table: every note in view, narrowed by the Project and Type pickers, in the order of the switch.
  const shown = arrange(
    notes.filter((n) => (!current || n.folder === current.id) && (!view.type || n.type === view.type)),
    orderOf("notes", view.sort),
    { name: (n) => n.name, when: (n) => Date.parse(n.modified) || null },
  );
  const types = [...new Set(notes.map((n) => n.type).filter(Boolean))].sort() as string[];
  const globals = mem ? mem.global.filter((g) => view.home === "all" || g.home === view.home) : [];
  const globalShown = mem?.global.find((g) => g.home === view.global) ?? null;
  const selected = mem?.notes.find((n) => n.id === view.note) ?? null;
  const results = q.trim() ? search(notes, q) : null;
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view.note, view.global]);

  return (
    <div className="flex">
      <Rail active="memory" detail={!!(selected || globalShown)} />
      <div className="min-w-0 flex-1">
        {mem && selected ? (
          <NoteView key={selected.id} onSaved={load} note={selected} mem={mem} onBack={back} onNote={(id) => update({ note: id })} onDelete={askDelete} />
        ) : mem && globalShown ? (
          <GlobalPage
            key={globalShown.home}
            onSaved={load}
            g={globalShown}
            others={mem.global.filter((g) => g !== globalShown)}
            onBack={back}
            onHome={(home) => update({ global: home })}
          />
        ) : (
        <>
        <TopBar
          section="Memory"
          sub={results ? "Search" : view.list === "problems" ? "Problems" : view.list === "info" ? "Worth knowing" : view.list === "trash" ? "Recently deleted" : current ? shortPath(current.project, 2) : undefined}
          homes={mem?.sides}
          home={view.home}
          onHome={(id) => update({ home: id, folder: null, type: "" })}
          q={q}
          onQ={setQ}
          find={(words) => {
            if (!mem) return { hits: [], busy: true };
            const got = search(notes, words);
            return {
              hits: got.map(({ note, snippet }) => ({
                key: note.id,
                title: note.name,
                text: <Highlight text={around(snippet, words)} q={words} />,
                tag: <><span className="max-[640px]:hidden">{shortPath(folders.find((f) => f.id === note.folder)?.project ?? "", 1)}</span><HomeTag id={note.home} label={shortHome(note.home)} /></>,
                onPick: () => update({ note: note.id }),
              })),
              all: { label: allOf(got.length), onPick: () => setQ(words) },
            };
          }}
          placeholder="Search all notes"
          onReload={() => load(true)}
          updated={updated}
          stopped={mem?.stopped}
        />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : (
            <>
              <section aria-live="polite" className="max-w-3xl">
                {mem ? (
                  <h1 className="text-balance font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">
                    {nothingIn(view.home, mem.notes.map((n) => n.home), "notes", mem.stopped) || <><CountUp to={notes.length} /> notes in <CountUp to={withNotes.length} /> projects.</>}
                  </h1>
                ) : (
                  <HeadSkeleton>{waiting}</HeadSkeleton>
                )}
                {mem && (
                  <p className="mt-4 text-lg">
                    {problems.length ? (
                      <button onClick={() => update({ list: "problems", note: null })} className="font-medium text-bad underline decoration-bad/40 underline-offset-4 hover:decoration-bad">
                        {problems.length} {problems.length === 1 ? "problem" : "problems"} to fix.
                      </button>
                    ) : (
                      <span className="text-ok">Nothing is broken.</span>
                    )}{" "}
                    {infos.length > 0 && (
                      <button onClick={() => update({ list: "info", note: null })} className="text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">
                        {infos.length} {infos.length === 1 ? "thing" : "things"} worth knowing.
                      </button>
                    )}
                    <span className="text-muted"> Claude Code doesn&apos;t delete memory when it cleans up old chats.</span>
                    {trash.length > 0 && (
                      <>
                        {" "}
                        <button onClick={() => update({ list: "trash", note: null })} className="text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">
                          {trash.length} recently deleted.
                        </button>
                      </>
                    )}
                  </p>
                )}
                {mem && <Explain about="memory" />}
              </section>

              {mem && !results && !view.list && (
                <GlobalBanner
                  globals={globals}
                  aboutYou={notes.filter((n) => n.type === "user").length}
                  onRead={(home) => update({ global: home })}
                  onAboutYou={() => update({ type: "user", folder: null })}
                />
              )}

              {mem && !results && !view.list && <MovedProjects list={inHome(mem.moved)} onReconnect={(id) => askRepo("moved", id)} onCopy={(id) => askRepo("moved-copy", id)} />}

              {/* Filters, like the Chats page */}
              {mem && !results && !view.list && (
                <div className="mt-8 flex flex-wrap items-end gap-3 text-sm">
                  <Picker
                    label="Project"
                    noun="projects"
                    anyLabel="All projects"
                    value={current?.id ?? ""}
                    onChange={(folder) => update({ folder: folder || null })}
                    options={projectOptions(withNotes, notesBy, view.home === "all" && homes.length > 1)}
                  />
                  <Picker
                    label="Type"
                    noun="types"
                    anyLabel="Any type"
                    value={view.type}
                    onChange={(type) => update({ type })}
                    options={types.map((t) => ({ value: t, label: NOTE_TYPE[t] ?? t, detail: TYPE_HINT[t], count: notes.filter((n) => n.type === t).length, noun: "notes" }))}
                  />
                  {(current || view.type) && (
                    <button onClick={() => update({ folder: null, type: "" })} className="rounded-lg px-3 py-2 text-muted hover:bg-surface hover:text-fg">
                      Clear filters
                    </button>
                  )}
                  {shown.length > 1 && <OrderSwitch list="notes" value={view.sort} onChange={(sort) => update({ sort })} className="ml-auto max-[760px]:ml-0" />}
                </div>
              )}

              <div className="mt-6">
                {!mem ? (
                  <RowsSkeleton rows={8} />
                ) : results ? (
                  <SearchResults q={q} results={results} folders={folders} onOpen={(id) => update({ note: id })} />
                ) : view.list === "trash" ? (
                  <TrashList items={trash} onUndo={askUndo} />
                ) : view.list ? (
                  <IssueList
                    title={view.list === "problems" ? "Problems to fix" : "Worth knowing"}
                    issues={view.list === "problems" ? problems : infos}
                    folders={folders}
                    notes={mem.notes}
                    onFolder={(id) => update({ folder: id, list: "" })}
                    onNote={(id) => update({ note: id })}
                  />
                ) : (
                  <>
                    {current && <PlaceLine folder={current} notes={notesBy(current.id).length} ask={askRepo} />}
                    {notes.length > 0 && <NoteTable list={shown} filters={[view.home, view.folder, view.type, view.sort, q].join("\n")} folders={folders} issues={issues} onOpen={(id) => update({ note: id })} />}
                    {current && (
                      <FolderView
                        folder={current}
                        issues={issues.filter((i) => i.folder === current.id)}
                        twins={mem.folders.filter((f) => current.twin_folders.includes(f.id))}
                        onNote={(id) => update({ note: id })}
                        onFolder={(id) => update({ folder: id, home: "all" })}
                      />
                    )}
                    {emptyCount > 0 && !current && <p className="mt-3 text-xs text-muted">{emptyCount} empty memory folders not shown.</p>}
                  </>
                )}
              </div>
            </>
          )}
        </main>
        </>
        )}
      </div>

      {done && (
        <div role="status" className="fade-in fixed bottom-5 left-1/2 z-[55] flex -translate-x-1/2 items-center gap-3 rounded-xl bg-fg px-4 py-3 text-sm text-bg shadow-lg">
          <span>{done.text}</span>
          {done.undo && (
            <button onClick={() => (done.undoes ? askRepo(done.undoes, done.undo!) : askUndo(done.undo!))} className="font-medium underline underline-offset-4">
              Undo
            </button>
          )}
          <button onClick={() => setDone(null)} aria-label="Dismiss" className="opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}

      {copied && <UndoBar done={copied} onClose={() => setCopied(null)} onUndone={load} />}

      <ChangeDialog
        open={!!dialog}
        title={dialog ? dialogTitle(dialog) : ""}
        diff={dialog && dialog.kind !== "repo" ? dialog.p.diff : []}
        warnings={dialog && "warnings" in dialog.p ? dialog.p.warnings : NONE}
        confirmLabel={dialog ? { undo: "Restore note", delete: "Delete note", repo: "Move notes", left: "Move them", "repo-undo": "Undo", moved: "Reconnect", "moved-copy": "Copy notes", "moved-undo": "Undo" }[dialog.kind] : ""}
        after={dialog?.kind === "repo" ? <RepoChanges p={dialog.p} /> : dialog?.kind === "moved" ? <ReconnectMore p={dialog.p} /> : dialog?.kind === "moved-copy" ? <Changes p={dialog.p} /> : dialog?.kind === "moved-undo" ? <Diff lines={dialog.p.settings} title="settings.local.json" /> : undefined}
        diffTitle={dialog?.kind === "moved" || dialog?.kind === "moved-undo" ? "MEMORY.md" : undefined}
        danger={dialog?.kind === "delete"}
        busy={busy}
        error={dialogError}
        onConfirm={confirm}
        onRetry={retry}
        onClose={() => (setDialog(null), setDialogError(null))}
      >
        {dialog?.kind === "delete" ? (
          <p>
            <span className="font-mono text-[13px]">{dialog.p.note.file}</span> moves to wellkept&apos;s trash
            {dialog.p.lines.length
              ? `, and its ${dialog.p.lines.length === 1 ? "line" : `${dialog.p.lines.length} lines`} in MEMORY.md ${dialog.p.lines.length === 1 ? "is" : "are"} removed`
              : dialog.p.index_exists
                ? ". MEMORY.md doesn't list it, so the index stays as it is"
                : ""}
            . Claude Code stops seeing it from the next chat. You can undo this.
          </p>
        ) : dialog?.kind === "undo" ? (
          <p>
            <span className="font-mono text-[13px]">{dialog.p.note.file}</span> goes back to {shortPath(dialog.p.note.project, 2)}.{" "}
            {dialog.p.exact
              ? "MEMORY.md hasn't changed since the delete, so both come back exactly as they were."
              : `MEMORY.md changed since the delete, so its line goes back ${placedWords(dialog.p.placed)}. Check the change below.`}
          </p>
        ) : dialog?.kind === "repo" ? (
          <div className="space-y-2">
            <p>
              {dialog.p.notes} {dialog.p.notes === 1 ? "note moves" : "notes move"} to <span className="font-mono text-[13px]">{dialog.p.to}/</span> in {shortPath(dialog.p.project, 2)}. Claude reads them there from the next chat.
            </p>
            <p>Anyone who can open the repo can read them.</p>
            <p>
              Commit them after the move: <span className="whitespace-nowrap font-mono text-[13px]">git clean -fd</span> deletes notes that aren&apos;t committed.
            </p>
          </div>
        ) : dialog?.kind === "left" ? (
          <div className="space-y-2">
            <p>A chat that was open during the move saved these in the old folder, where Claude doesn&apos;t look now. They move to the repo, with their lines in MEMORY.md:</p>
            <ul className="font-mono text-[13px]">
              {dialog.p.notes.map((n) => (
                <li key={n.file} className="break-all">
                  {n.file}
                  {n.as !== n.file && <span className="font-sans text-muted">{n.as ? `, saved as ${n.as} because that name is taken` : ", the repo has this exact note already"}</span>}
                </li>
              ))}
            </ul>
          </div>
        ) : dialog?.kind === "repo-undo" ? (
          <p>{undoWords(dialog.p)}</p>
        ) : dialog?.kind === "moved" ? (
          <ReconnectWords p={dialog.p} />
        ) : dialog?.kind === "moved-copy" ? (
          <CopyNotesWords p={dialog.p} />
        ) : dialog?.kind === "moved-undo" ? (
          <UndoMovedWords p={dialog.p} />
        ) : null}
      </ChangeDialog>
    </div>
  );
}

function dialogTitle(d: Dialog): string {
  if (d.kind === "undo") return `Restore ${d.p.note.name}?`;
  if (d.kind === "delete") return `Delete ${d.p.note.name}?`;
  if (d.kind === "repo") return "Keep these notes in the repo?";
  if (d.kind === "moved") return "Is this the same project?";
  if (d.kind === "moved-copy") return `Copy the notes of ${d.p.new.split(/[\\/]/).filter(Boolean).at(-1)} to ${place(d.p.to)}?`;
  if (d.kind === "moved-undo") return `Undo the reconnect of ${d.p.name}?`;
  return d.kind === "left" ? "Move these notes too?" : d.p.joined ? "Undo moving these notes?" : "Take the notes out of the repo?";
}

// One quiet line above a project's notes: where they are, and the one thing you can do about it.
function PlaceLine({ folder, notes, ask }: { folder: MemFolder; notes: number; ask: (kind: "repo" | "left" | "repo-undo", ref: string) => void }) {
  const at = placeOf(folder, notes);
  const left = folder.moved?.left ?? 0;
  const link = "underline decoration-line-strong underline-offset-4 hover:text-fg";
  return (
    <div className="mb-3 space-y-1 text-sm text-muted">
      <p className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <span>{at.text}</span>
        {at.action === "move" && (
          <button onClick={() => ask("repo", folder.id)} className={link}>
            Keep in the repo
          </button>
        )}
        {at.action === "undo" && (
          <button onClick={() => ask("repo-undo", folder.moved!.undo!)} className={link}>
            Undo
          </button>
        )}
      </p>
      {left > 0 && (
        <p className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <span className="text-warn">
            {left} {left === 1 ? "note is" : "notes are"} still in the old folder, where Claude doesn&apos;t look now.
          </span>
          <button onClick={() => ask("left", folder.id)} className={link}>
            {left === 1 ? "Move it too" : "Move them too"}
          </button>
        </p>
      )}
    </div>
  );
}

function RepoChanges({ p }: { p: RepoPreview }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted hover:text-fg">{exactChanges(p.files.length, !!p.exclude)}</summary>
      <div className="mt-3 space-y-3">
        <ul className="rounded-lg border border-line bg-bg px-3 py-2 font-mono text-[12.5px] text-muted">
          {p.files.map((f) => (
            <li key={f} className="break-all">{f}</li>
          ))}
        </ul>
        <Diff lines={p.settings.diff} title="settings.local.json" where={p.settings.new ? "new, only on this computer" : "only on this computer"} />
        {p.exclude && <Diff lines={p.exclude.diff} title=".git/info/exclude" where="so git ignores that file" />}
      </div>
    </details>
  );
}

const TYPE_HINT: Record<string, string> = {
  user: "who you are, what you know",
  feedback: "how you want Claude to work",
  project: "facts about the work",
  reference: "where to find things",
};
const folderName = (p: string) => p.split(/[\\/]/).filter(Boolean).at(-1) ?? p;

// Projects for the picker: folder name, path below, note count; grouped by home when both show.
function projectOptions(list: MemFolder[], notesBy: (id: string) => Note[], grouped: boolean): PickerOption[] {
  return [...list]
    .sort((a, b) => Number(a.home === "windows") - Number(b.home === "windows") || folderName(a.project).localeCompare(folderName(b.project)))
    .map((f) => ({ value: f.id, label: folderName(f.project), detail: tilde(f.project), count: notesBy(f.id).length, noun: "notes", group: grouped ? shortHome(f.home) : undefined }));
}

// Every note in view as a table like the chat list, 20 rows a page.
function NoteTable({ list, filters, folders, issues, onOpen }: { list: Note[]; filters: string; folders: MemFolder[]; issues: MemIssue[]; onOpen: (id: string) => void }) {
  const pg = usePage(list, filters);
  if (!list.length) return <p className="rounded-xl border border-line bg-surface px-6 py-10 text-center text-muted">No notes match these filters.</p>;
  return (
    <>
      <section id="note-list" aria-label="Notes" className="scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface">
        <table className="w-full table-fixed text-left text-sm">
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2.5 font-normal">Note</th>
              <th className="hidden w-56 px-4 py-2.5 font-normal md:table-cell">Project</th>
              <th className="hidden w-28 px-4 py-2.5 font-normal sm:table-cell">Type</th>
              <th className="w-32 px-4 py-2.5 text-right font-normal">Changed</th>
            </tr>
          </thead>
          <tbody>
            {pg.rows.map((n) => {
              const f = folders.find((x) => x.id === n.folder);
              const worst = issues.find((i) => i.note === n.id && i.level === "error") ?? issues.find((i) => i.note === n.id && i.level === "warn");
              return (
                <tr
                  key={n.id}
                  tabIndex={0}
                  onClick={() => onOpen(n.id)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onOpen(n.id))}
                  className="cursor-pointer border-t border-line align-top transition-colors duration-150 first:border-t-0 hover:bg-hover/60 focus-visible:bg-hover/60"
                >
                  <td className="px-4 py-3">
                    <span className="flex items-center gap-2">
                      <HomeTag id={n.home} label={shortHome(n.home)} />
                      {worst && <span className={`font-bold ${worst.level === "error" ? "text-bad" : "text-warn"}`} title={worst.text}>!</span>}
                      <span className="truncate font-medium">{n.name}</span>
                    </span>
                    <span className="mt-1 block truncate text-muted">{n.description || n.body.slice(0, 140)}</span>
                  </td>
                  <td className="hidden truncate px-4 py-3 text-muted md:table-cell" title={f?.project}>{f ? folderName(f.project) : ""}</td>
                  <td className="hidden px-4 py-3 text-muted sm:table-cell">{n.type ? NOTE_TYPE[n.type] ?? n.type : ""}</td>
                  <td className="px-4 py-3 text-right text-muted">{n.modified && !isNaN(Date.parse(n.modified)) ? new Date(n.modified).toLocaleDateString(undefined, { dateStyle: "medium" }) : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      <Pager {...pg} target="#note-list" />
    </>
  );
}

function placedWords(placed: string[]): string {
  if (placed.every((p) => p === "already there")) return "nowhere: it's already there";
  const w = placed.filter((p) => p !== "already there");
  return w.every((p) => p === "old spot") ? "to its old spot" : w.every((p) => p === "top") ? "to the top" : w.every((p) => p === "end") ? "to the end, since its old neighbour is gone" : "to its old spot where it can, otherwise to the end";
}

function TrashList({ items, onUndo }: { items: TrashItem[]; onUndo: (id: string) => void }) {
  if (!items.length) return <p className="rounded-xl border border-line bg-surface p-8 text-muted">Nothing deleted. Notes you delete here move to wellkept&apos;s trash, and you can bring them back.</p>;
  return (
    <section aria-label="Recently deleted" className="overflow-hidden rounded-xl border border-line bg-surface">
      <h3 className="border-b border-line px-4 py-2.5 text-sm font-medium">Recently deleted</h3>
      <ul>
        {items.map((t) => (
          <li key={t.id} className="flex items-center gap-3 border-t border-line px-4 py-3 text-sm first:border-t-0">
            <HomeTag id={t.home} label={shortHome(t.home)} />
            <span className="min-w-0 flex-1">
              <span className="font-medium">{t.name}</span> <span className="text-muted">in {shortPath(t.project, 2)}</span>
              <span className="block text-xs text-muted">{new Date(t.deleted_at.replace(/([+-]\d\d)(\d\d)$/, "$1:$2")).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>
            </span>
            <button onClick={() => onUndo(t.id)} className="rounded-lg border border-line px-3 py-1.5 hover:bg-hover">
              Undo
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function search(notes: Note[], q: string) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const named = (n: Note) => words.every((w) => n.name.toLowerCase().includes(w));
  return notes
    .map((n) => {
      const hay = `${n.name} ${n.description} ${n.body}`.toLowerCase();
      if (!words.every((w) => hay.includes(w))) return null;
      const body = n.body.replace(/\s+/g, " ");
      const at = body.toLowerCase().indexOf(words[0]);
      const snippet = at < 0 ? n.description : (at > 60 ? "…" : "") + body.slice(Math.max(0, at - 60), at + 120) + (at + 120 < body.length ? "…" : "");
      return { note: n, snippet };
    })
    .filter((x): x is { note: Note; snippet: string } => x !== null)
    .sort((a, b) => Number(named(b.note)) - Number(named(a.note))); // a match in the name first
}

function Highlight({ text, q }: { text: string; q: string }) {
  const w = q.trim().split(/\s+/)[0];
  if (!w) return <>{text}</>;
  const parts = text.split(new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "ig"));
  return <>{parts.map((p, i) => (i % 2 ? <mark key={i} className="rounded-sm bg-accent-soft text-fg">{p}</mark> : p))}</>;
}

function SearchResults({ q, results, folders, onOpen }: { q: string; results: { note: Note; snippet: string }[]; folders: MemFolder[]; onOpen: (id: string) => void }) {
  return (
    <section aria-label="Search results" className="overflow-hidden rounded-xl border border-line bg-surface">
      <p className="border-b border-line px-4 py-2.5 text-sm text-muted">
        {results.length} {results.length === 1 ? "note matches" : "notes match"} &ldquo;{q}&rdquo;
      </p>
      {results.length === 0 && <p className="px-4 py-10 text-center text-muted">Try fewer or different words.</p>}
      <ul>
        {results.map(({ note, snippet }) => {
          const f = folders.find((x) => x.id === note.folder);
          return (
            <li key={note.id} className="border-t border-line first:border-t-0">
              <button onClick={() => onOpen(note.id)} className="block w-full px-4 py-3 text-left transition-colors duration-150 hover:bg-hover/60">
                <span className="flex items-center gap-2">
                  <span className="font-medium">{note.name}</span>
                  <HomeTag id={note.home} label={shortHome(note.home)} />
                  <span className="truncate text-xs text-muted">{f && shortPath(f.project, 2)}</span>
                </span>
                <span className="mt-1 block text-sm text-muted">
                  <Highlight text={snippet} q={q} />
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function IssueList({ title, issues, folders, notes, onFolder, onNote }: { title: string; issues: MemIssue[]; folders: MemFolder[]; notes: Note[]; onFolder: (id: string) => void; onNote: (id: string) => void }) {
  const groups = folders.map((f) => ({ f, list: issues.filter((i) => i.folder === f.id) })).filter((g) => g.list.length);
  return (
    <section aria-label={title} className="space-y-4">
      {groups.length === 0 && <p className="rounded-xl border border-line bg-surface p-8 text-muted">Nothing here.</p>}
      {groups.map(({ f, list }) => (
        <div key={f.id} className="overflow-hidden rounded-xl border border-line bg-surface">
          <button onClick={() => onFolder(f.id)} className="flex w-full items-center gap-2 border-b border-line px-4 py-2.5 text-left text-sm hover:bg-hover/60">
            <HomeTag id={f.home} label={shortHome(f.home)} />
            <span className="font-medium">{shortPath(f.project, 3)}</span>
          </button>
          <ul>
            {list.map((i, k) => {
              const n = notes.find((x) => x.id === i.note);
              return (
                <li key={k} className="border-t border-line first:border-t-0">
                  <IssueLine issue={i} note={n} onNote={onNote} />
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </section>
  );
}

function IssueLine({ issue, note, onNote }: { issue: MemIssue; note?: Note; onNote: (id: string) => void }) {
  const mark = issue.level === "info" ? "i" : "!";
  const tone = issue.level === "error" ? "text-bad" : issue.level === "warn" ? "text-warn" : "text-muted";
  return (
    <div className="flex gap-3 px-4 py-2.5 text-sm">
      <span aria-hidden className={`w-3 shrink-0 text-center font-bold ${tone}`}>{mark}</span>
      <p className="min-w-0">
        {note && (
          <button onClick={() => onNote(note.id)} className="mr-1.5 font-medium underline decoration-line-strong underline-offset-4 hover:decoration-fg">
            {note.name}
          </button>
        )}
        <span className={issue.level === "info" ? "text-muted" : ""}>{issue.text}</span>
      </p>
    </div>
  );
}

function FolderView({ folder, issues, twins, onNote, onFolder }: { folder: MemFolder; issues: MemIssue[]; twins: MemFolder[]; onNote: (id: string) => void; onFolder: (id: string) => void }) {
  const folderIssues = issues.filter((i) => !i.note && i.code !== "twin-home");
  return (
    <section aria-label={folder.project} className="fade-in mt-10 space-y-4">
      <header>
        <h2 className="font-display text-xl font-bold tracking-tight">This project&apos;s index</h2>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
          <HomeTag id={folder.home} label={folder.home_label} />
          <span className="font-mono text-xs">{folder.source}/MEMORY.md</span>
        </p>
        {twins.map((t) => (
          <p key={t.id} className="mt-1 text-sm text-muted">
            This project also keeps memory in{" "}
            <button onClick={() => onFolder(t.id)} className="underline decoration-line-strong underline-offset-4 hover:text-fg">
              {t.home_label}
            </button>
            . The two don&apos;t sync.
          </p>
        ))}
      </header>

      {folderIssues.length > 0 && (
        <ul className="overflow-hidden rounded-xl border border-line bg-surface">
          {folderIssues.map((i, k) => (
            <li key={k} className="border-t border-line first:border-t-0">
              <IssueLine issue={i} onNote={onNote} />
            </li>
          ))}
        </ul>
      )}

      <div className="overflow-hidden rounded-xl border border-line bg-surface">
        <h3 className="border-b border-line px-4 py-2.5 text-sm font-medium">
          MEMORY.md{" "}
          <span className="font-normal text-muted">
            {folder.index.exists ? `(${folder.index.lines} of 200 lines Claude Code loads)` : "(missing)"}
          </span>
        </h3>
        {folder.index.entries.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">{folder.index.exists ? "No entries in the - [Title](file.md) format." : "Without this index, Claude Code won't find the notes."}</p>
        ) : (
          <ol className="text-sm">
            {folder.index.entries.map((e, k) => (
              <li key={k} className="flex gap-3 border-t border-line px-4 py-2 first:border-t-0">
                <span className="w-6 shrink-0 text-right font-mono text-xs leading-5 text-muted">{e.line}</span>
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{e.title}</span> <span className="font-mono text-xs text-muted">{e.file}</span>
                  {e.hook && <span className="block truncate text-muted">{e.hook}</span>}
                </span>
                {!e.found && <span className="shrink-0 text-xs text-bad">file missing</span>}
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  );
}
