import type { Updates } from "./updates";
import type { Compaction } from "./compaction";
import type { GuardPreview, GuardRemoval, Guards, NewGuard } from "./guards";
import type { ReadInfo, Reading, StoppedDistro } from "./kept";
import type { LiveChat, PopupKind, PopupSetting, Sender, Sound } from "./live";
import type { HookLog } from "./hooks";
import type { McpLog, ToolInfo } from "./mcp";
import type { Retention } from "./retention";
import type { Compared, CopyPreview, Sync, SyncDetail } from "./sync";
import type { Dollars, Total, Unknown, UsageProject } from "./usage";
import type { TurnTokens } from "./tokens";
import type { WatchChange, WatchHour, WatchStart, WatchUpdate } from "./watch";
// Talks to the local wellkept server. The per-run key arrives in the URL fragment
// (#t=...), which browsers never send to servers; we move it to sessionStorage and
// clear it from the address bar, then send it as a header on every call.
export type Badge = { level: "error" | "warn"; text: string };

export type Item = {
  id: string;
  home: string;
  kind: string;
  scope: string;
  project: string | null;
  name: string;
  source: string;
  detail: Record<string, unknown>;
  badges: Badge[];
  changed: number | null; // seconds; null: it has no file of its own
  can_reveal: boolean; // has its own file or folder on disk, so "Show in folder" can work
  can_read: boolean; // a skill, agent, command or instruction file whose whole text can be shown
  can_edit: boolean; // ...and it's the user's own file (not synced from claude.ai, not from a plugin)
  edit_note: string | null; // why a shown file can't be edited here
  can_delete: boolean; // one of the user's own skills, agents or commands: can go to wellkept's trash
  actions: ("remove-hook" | "plugin-off" | "plugin-on" | "mcp-off" | "mcp-on" | "skill-off" | "skill-on" | "agent-off" | "agent-on" | "permission-off" | "permission-on" | "permission-remove" | `fix:${string}`)[]; // small settings changes
};

/** A project Claude Code remembers whose folder is no longer there, and what is left of it. */
export type GoneProject = { project: string; chats: number; notes: number; servers: number };

export type HomeInfo = {
  id: string;
  label: string;
  config_dir: string;
  exists: boolean;
  custom_config_dir: boolean;
  projects_total: number;
  empty_memory: number;
  gone: GoneProject[];
};

export type LoadedFile = { path: string; tokens: number; by: string | null; depth: number };
export type StartDetail = {
  files: LoadedFile[]; // loaded when Claude Code starts, in order
  dropped: LoadedFile[]; // imports outside the start folder
  ignored: (LoadedFile & { because: string | null; fix: { item: string; line: string } | null; why: "above" | "link" | null })[]; // AGENTS.md files; why: no fix here
  later: LoadedFile[]; // rules for certain files
  tokens: number;
  subfolder: { files: number; tokens: number };
};
export type Below = { files: { path: string; tokens: number; loads: boolean; rule: boolean }[]; whole: boolean };

export type Inventory = {
  generated_at: number;
  read: ReadInfo;
  stopped: StoppedDistro[];
  homes: HomeInfo[];
  items: Item[];
  summary: Record<string, { counts: Record<string, number>; badges: number }>;
};

export type MemIssue = { level: "error" | "warn" | "info"; code: string; folder: string; note: string | null; text: string };

export type MemFolder = {
  id: string;
  home: string;
  home_label: string;
  project: string;
  known_project: boolean;
  source: string;
  twin_folders: string[];
  in_git: boolean;
  moved: { missing: boolean; left: number; uncommitted: number | null; in_repo: string | null; undo: string | null } | null; // autoMemoryDirectory
  index: { exists: boolean; lines: number; bytes: number; entries: { line: number; title: string; file: string; hook: string; found: boolean }[] };
};

export type Note = {
  id: string;
  home: string;
  folder: string;
  file: string;
  source: string;
  name: string;
  description: string;
  type: string;
  modified: string;
  lines: number;
  bytes: number;
  body: string;
  text: string; // the whole file, for the editor
  sha: string;
  in_index: boolean;
  links: { target: string; note: string | null }[];
  same_text_as: string[];
};

export type GlobalFile = {
  home: string;
  home_label: string;
  file: string;
  exists: boolean;
  text: string | null; // exact, for the editor
  shown: string | null; // passwords in URLs hidden
  sha: string; // the file as read; a save names it, so a newer file is never overwritten
  lines: number;
  imports: { ref: string; found: boolean; text: string | null }[];
};
export type Reach = { scope: string; home_label: string; projects: number | null; project: string | null; elsewhere: { home_label: string; name: string }[] };
export type ItemDeletePreview = { confirm_id: string; name: string; kind: string; what: string; files: number; bytes: number; home_label: string; reach: Reach; warnings: Warning[] };
// Deleting a chat. `helpers`: helper chats that go with it; `results`: tool results.
export type ChatDeletePreview = { confirm_id: string; title: string; home_label: string; imported: boolean; helpers: number; results: number; bytes: number; warnings: Warning[] };
export type ChatUndoPreview = { confirm_id: string; title: string; home_label: string };
export type ItemUndoPreview = { confirm_id: string; name: string; kind: string; what: string; home_label: string };
export type GlobalPreview = { confirm_id: string; diff: string[]; created?: boolean; removes?: boolean; index_stale?: boolean;
  // Where an inventory item's change applies (user scope: every project in that home).
  reach?: Reach;
  warnings?: string[]; // header problems that make Claude Code ignore part of the file (each needs a tick)
  // Exact copies of a note (same body elsewhere). confirm_all saves the note and every copy listed with a diff.
  copies?: { id?: string; name?: string; file?: string; home: string; home_label: string; project?: string; diff: string[]; skip?: string }[];
  confirm_all?: string | null; home_label: string;
  guard?: string | null }; // undoing a guard: what happens, in words
export type Memory = {
  generated_at: number;
  sides: { id: string; label: string }[]; // for the switch: also a side with nothing in it
  read: ReadInfo;
  stopped: StoppedDistro[];
  global: GlobalFile[];
  folders: MemFolder[];
  notes: Note[];
  issues: MemIssue[];
  moved: MovedProject[];
  summary: { folders: number; notes: number; issues: Record<"error" | "warn" | "info", number> };
};

// Keep notes in the repo.
type FileChange = { where: string; new: boolean; diff: string[] };
export type RepoPreview = { confirm_id: string; project: string; home_label: string; notes: number; files: string[]; to: string; settings: FileChange; exclude: FileChange | null; warnings: Warning[] };
export type LeftPreview = { confirm_id: string; project: string; home_label: string; notes: { file: string; as: string | null }[]; diff: string[]; warnings: Warning[] };
export type RepoUndoPreview = { confirm_id: string; name: string; project: string; home_label: string; joined: boolean; exact: boolean; added?: number; changed?: number; gone?: string[]; in_git?: boolean; diff: string[]; warnings: Warning[] };

// A project folder that was moved.
export type MovedProject = { id: string; home: string; home_label: string; old: string; new: string; chats: number; notes: number; setting: boolean; to: string | null }; // `to`: moved to the other side, so its notes are copied there
export type NotesCopyPreview = { confirm_id: string; home: string; to: string; old: string; new: string; joined: boolean; files: CopyPreview["files"]; renamed: { file: string; as: string }[]; left_out: string[]; bad_names: string[]; notes: string[]; warnings: Warning[]; diff: string[] };
export type MovedPreview = { confirm_id: string; home: string; home_label: string; old: string; new: string; chats: number; notes: { file: string; as: string | null }[]; joined: boolean; diff: string[]; settings: string[]; steps: string[]; warnings: Warning[] };
export type MovedUndoPreview = { confirm_id: string; name: string; home_label: string; old: string; new: string; exact: boolean; chats: number; notes: number; added: number; changed: number; diff: string[]; settings: string[]; warnings: Warning[] };

export type App = "desktop" | "cowork" | null; // null: the terminal, or the chat doesn't say
export type ChatSession = {
  id: number;
  home: string;
  home_label: string;
  home_windows: boolean;
  session_id: string;
  cwd: string;
  title: string;
  started: string | null;
  ended: string | null;
  messages: number; // what you and Claude wrote
  tools: number; // how many Claude used
  branches: string[];
  version_last: string | null;
  bad_lines: number;
  app: App;
  gone: boolean; // its project folder is gone, so `resume` has no cd
  resume: string;
  read_only: boolean; // from the claude.ai export: nothing to resume or fork
};

export type ChatHit = { older: boolean; message_id: number; role: string; kind: string; ts: string | null; branch: string | null; snippet: string; session: Omit<ChatSession, "messages" | "tools"> };

export type IndexState = { running: boolean; done: number; total: number; error: string | null; last: { indexed: number; unchanged: number; removed: number; unreadable: number; files: number; seconds: number } | null };

export type Chats = {
  index: IndexState;
  stopped: StoppedDistro[];
  sides: { id: string; label: string }[]; // for the switch: also a side with nothing in it
  facets: { projects: { cwd: string; home: string; chats: number }[]; branches: string[]; homes: string[]; imported: number };
  hits?: ChatHit[];
  sessions?: ChatSession[];
};

export type ChatMessage = { id: number; role: string; kind: string; ts: string | null; branch: string | null; older?: boolean; text: string; target: boolean };
export type ChatContext = { session: ChatSession; has_before: boolean; has_after: boolean; messages: ChatMessage[] };
// The chat as a tree: each turn is your prompt and Claude's final reply, with the steps between loaded on demand.
export type Turn = { index: number; prompt: ChatMessage | null; reply: ChatMessage | null; steps: number; tools: number; tokens: TurnTokens | null };
export type TurnPage = { session: ChatSession; total: number; start: number; compactions: Compaction[]; turns: Turn[] };
export type ChatOpen = { page: TurnPage; turn: number; target: number | null; step: boolean };

export type ChatFilters = { q?: string; home?: string; project?: string; branch?: string; since?: string; until?: string; source?: string; sort?: string };

export type Imported = { new: number; updated: number; same: number; empty: number; deleted: number };

export type Warning = { code: string; text: string; strong?: boolean };
export type DeletePreview = {
  confirm_id: string;
  note: { name: string; file: string; project: string; home: string; home_label: string };
  diff: string[];
  lines: number[];
  index_exists: boolean;
  warnings: Warning[];
};
export type TrashItem = { id: string; name: string; file: string; project: string; home: string; home_label: string; deleted_at: string };
// One row of the Trash page. `undo` names the existing undo it has; null: none.
export type NotePreview = { confirm_id: string; file: string; project: string; home_label: string; note: string; diff: string[]; warnings: Warning[] };
export type NoteUndoPreview = { confirm_id: string; name: string; file: string; project: string; home_label: string; exact: boolean; diff: string[] };

export type TrashEntry = {
  id: string;
  kind: string; // chat, note, new-note, skill, agent, command, edit, fork, restored-chat, archive, unknown
  title: string;
  where: string | null;
  home: string | null;
  home_label: string | null;
  size: number;
  at: number;
  undo: "memory" | "new-note" | "repo" | "project" | "item" | "edit" | "archive" | "chat" | null;
  undone: boolean;
  blocked: boolean; // an edit whose file changed since, so Undo would refuse
  more: number; // other files saved in the same edit
  about: { what: string; name: string; did: string } | null; // what an edit of a settings file did, when it is known
};
export type UndoPreview = { confirm_id: string; note: DeletePreview["note"]; exact: boolean; placed: string[]; diff: string[] };

export type TimelineItem =
  | { kind: "compaction"; ts: string | null }
  | { kind: "turn"; n: number; prompt: string | null; reply: string | null; ts: string | null; cut: string | null; at: string | null };
export type Timeline = { chat: { id: number; title: string; home: string; home_label: string; cwd: string | null }; items: TimelineItem[] };
export type ForkPreview = { confirm_id: string; title: string; turn: number; prompt: string | null; reply: string | null; messages: number; warnings: Warning[] };
export type ForkResult = { fork_id: string; title: string; resume: string };
export type ForkItem = { id: string; title: string; home: string; home_label: string; created: string; resume: string | null };

export class ApiError extends Error {
  constructor(
    public kind: "no-key" | "bad-key" | "offline" | "server",
    public detail?: string,
  ) {
    super(kind);
  }
}

// A write the server refused as previewed (409) or a thing that's gone (404). `detail` is for the user.
export class Refused extends Error {
  constructor(
    public code: string,
    public detail: string,
  ) {
    super(code);
  }
}

function key(): string | null {
  const m = location.hash.match(/[#&]t=([A-Za-z0-9_-]+)/);
  if (m) {
    sessionStorage.setItem("wk_token", m[1]);
    history.replaceState(null, "", location.pathname + location.search);
  }
  return sessionStorage.getItem("wk_token");
}

async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const token = key();
  if (!token) throw new ApiError("no-key");
  let r: Response;
  try {
    r = await fetch(path, {
      method,
      headers: { "X-Wellkept-Token": token, ...(body instanceof Blob ? { "Content-Type": path.startsWith("/api/import/") ? "application/zip" : "audio/wav" } : body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body instanceof Blob ? body : body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("offline");
  }
  if (r.status === 401) throw new ApiError("bad-key");
  if (r.status === 409 || r.status === 404) {
    const j = await r.json().catch(() => ({}));
    throw new Refused(j.code ?? "refused", j.detail ?? "wellkept refused this change.");
  }
  if (!r.ok) throw new ApiError("server");
  return r.json() as Promise<T>;
}

export type KeepPreview = { confirm_id: string; title: string; home_label: string; bytes: number; files: number };
export type UnkeepPreview = { confirm_id: string; title: string; bytes: number; only_copy: boolean };
export type RestorePreview = {
  confirm_id: string;
  title: string;
  home_label: string;
  cwd: string | null;
  cwd_missing: boolean;
  files: number;
  bytes: number;
  copied_at: number;
  resume: string;
  warnings: Warning[];
  older: number;
  older_folder: string | null;
};

export type Watch = { index: IndexState; stopped: StoppedDistro[]; sides: { id: string; label: string }[]; starts: WatchStart[]; changes: WatchChange[]; updates: WatchUpdate[]; hours: WatchHour[] };

export type Usage = {
  index: IndexState;
  stopped: StoppedDistro[];
  sides: { id: string; label: string }[]; // for the switch: also a side with nothing in it
  homes: { id: string; label: string }[];
  starts: { home: string; low: number; high: number; chats: number }[]; // tokens at the first reply, as recorded
  replies: number;
  projects: UsageProject[];
  reasons: Total[];
  unknown: Unknown[];
  prices: { date: string; source: string };
};

/** wellkept's own settings. `windows`: a wellkept on Windows shows the popups instead of this one. */
export type OwnSettings = {
  popups: boolean; // can this system show them
  windows: boolean;
  popup: Record<PopupKind, PopupSetting>;
  version: string;
  system: string;
  data: { total: number; parts: Record<"index" | "archive" | "claude-ai" | "trash", number> };
};

export const api = {
  usage: (f: { home?: string; since?: string; until?: string }) => call<Usage>("GET", "/api/usage?" + new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][])),
  usageDollars: (fresh = false) => call<Dollars>("GET", "/api/usage/dollars" + (fresh ? "?fresh=true" : "")),
  retention: (fresh = false) => call<Retention>("GET", "/api/retention" + (fresh ? "?fresh=true" : "")),
  sync: (fresh = false) => call<Sync>("GET", "/api/sync" + (fresh ? "?fresh=true" : "")),
  syncPair: () => call<{ pair: boolean }>("GET", "/api/sync/pair"),
  syncCompare: (row: string) => call<Compared>("GET", "/api/sync/compare?row=" + encodeURIComponent(row)),
  syncItem: (row: string) => call<SyncDetail>("GET", "/api/sync/item?" + new URLSearchParams({ row })),
  syncText: (row: string, home: string, name: string) => call<{ text: string }>("GET", "/api/sync/text?" + new URLSearchParams({ row, home, name })),
  syncCopyPreview: (row: string, to: string) => call<CopyPreview>("POST", "/api/sync/copy/preview", { row, to }),
  syncCopyApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; name: string }>("POST", "/api/sync/copy/apply", { confirm_id, acknowledged }),
  reading: () => call<Reading>("GET", "/api/reading"),
  pin: (chat: string, pinned: boolean) => call<{ ok: boolean }>("POST", "/api/retention/pin", { chat, pinned }),
  keepPreview: (chat: string) => call<KeepPreview>("POST", "/api/retention/keep/preview", { chat }),
  keepApply: (confirm_id: string) => call<{ title: string; skipped: number }>("POST", "/api/retention/keep/apply", { confirm_id }),
  unkeepPreview: (chat: string) => call<UnkeepPreview>("POST", "/api/retention/unkeep/preview", { chat }),
  unkeepApply: (confirm_id: string) => call<{ trash_id: string; title: string }>("POST", "/api/retention/unkeep/apply", { confirm_id }),
  unkeepUndo: (trash_id: string) => call<{ title: string }>("POST", "/api/retention/unkeep/undo", { trash_id }),
  restorePreview: (chat: string) => call<RestorePreview>("POST", "/api/retention/restore/preview", { chat }),
  restoreApply: (confirm_id: string, acknowledged: string[]) =>
    call<{ title: string; resume: string }>("POST", "/api/retention/restore/apply", { confirm_id, acknowledged }),
  restoreUndoPreview: (chat: string) => call<{ confirm_id: string; title: string; warnings: Warning[] }>("POST", "/api/retention/restore/undo/preview", { chat }),
  restoreUndoApply: (confirm_id: string, acknowledged: string[]) =>
    call<{ title: string }>("POST", "/api/retention/restore/undo/apply", { confirm_id, acknowledged }),
  watch: () => call<Watch>("GET", "/api/watch"),
  bypass: () => call<{ running: boolean; chats: { id: number; home: string; title: string; at: string }[] }>("GET", "/api/permissions/bypass"),
  inventory: (fresh = false) => call<Inventory>("GET", "/api/inventory" + (fresh ? "?fresh=true" : "")),
  memory: (fresh = false) => call<Memory>("GET", "/api/memory" + (fresh ? "?fresh=true" : "")),
  chats: (f: ChatFilters) => call<Chats>("GET", "/api/chats?" + new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][])),
  importChats: (file: File) => call<Imported>("POST", `/api/import/claude-ai?name=${encodeURIComponent(file.name)}`, file),
  removeImported: () => call<{ removed: number }>("POST", "/api/import/claude-ai/remove"),
  chatMessage: (id: number, around = 4) => call<ChatContext>("GET", `/api/chats/message?id=${id}&around=${around}`),
  chatOpen: (chat: number) => call<ChatContext>("GET", `/api/chats/open?chat=${chat}`),
  turns: (chat: number, start: number, count = 10) => call<TurnPage>("GET", `/api/chats/turns?chat=${chat}&start=${start}&count=${count}`),
  steps: (chat: number, turn: number) => call<{ turn: number; steps: ChatMessage[] }>("GET", `/api/chats/steps?chat=${chat}&turn=${turn}`),
  hidden: (chat: number, n: number) => call<{ messages: ChatMessage[] }>("GET", `/api/chats/hidden?chat=${chat}&n=${n}`),
  summary: (chat: number, n: number) => call<{ text: string }>("GET", `/api/chats/summary?chat=${chat}&n=${n}`),
  notePreview: (home: string, session: string, line: string, text: string) => call<NotePreview>("POST", "/api/chats/note/preview", { home, session, line, text }),
  noteApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; name: string }>("POST", "/api/chats/note/apply", { confirm_id, acknowledged }),
  noteUndoPreview: (trash_id: string) => call<NoteUndoPreview>("POST", "/api/chats/note/undo/preview", { trash_id }),
  noteUndoApply: (confirm_id: string) => call<{ name: string; exact: boolean }>("POST", "/api/chats/note/undo/apply", { confirm_id }),
  outline: (chat: number) => call<{ turns: { index: number; title: string }[] }>("GET", `/api/chats/outline?chat=${chat}`),
  locate: (message: number) => call<{ chat: number; turn: number; step: boolean }>("GET", `/api/chats/locate?message=${message}`),
  locateChat: (home: string, session: string) => call<{ chat: number; turn: number; step: boolean }>("GET", `/api/chats/locate?${new URLSearchParams({ home, session })}`),
  locateLine: (chat: number, uuid: string) =>
    call<{ chat: number; turn: number; step: boolean; message: number }>("GET", `/api/chats/locate?chat=${chat}&uuid=${encodeURIComponent(uuid)}`),
  reindex: () => call<{ index: IndexState }>("POST", "/api/chats/reindex"),
  globalPreview: (home: string, text: string, basis: string) =>
    call<GlobalPreview>("POST", "/api/global/preview", { home, text, basis }),
  noteEditPreview: (note: string, text: string, basis: string) =>
    call<GlobalPreview>("POST", "/api/memory/edit/preview", { note, text, basis }),
  globalApply: (confirm_id: string) => call<{ undo_id: string; created: boolean }>("POST", "/api/global/apply", { confirm_id, acknowledged: [] }),
  guards: (fresh = false) => call<Guards>("GET", "/api/guards" + (fresh ? "?fresh=true" : "")),
  hooks: () => call<HookLog>("GET", "/api/hooks"),
  moved: () => call<{ moved: MovedProject[] }>("GET", "/api/moved"),
  mcp: () => call<McpLog>("GET", "/api/mcp"),
  mcpTool: (home: string, server: string, tool: string) => call<ToolInfo>("GET", `/api/mcp/tool?${new URLSearchParams({ home, server, tool })}`),
  mcpPreview: (home: string, server: string, action: string, tool: string | null) => call<GlobalPreview & { file: string }>("POST", "/api/mcp/preview", { home, server, action, tool }),
  guardPreview: (g: NewGuard) => call<GuardPreview>("POST", "/api/guards/preview", g),
  guardUpdatePreview: (guard: string) => call<GuardPreview>("POST", "/api/guards/update/preview", { guard }),
  guardSwitchPreview: (guard: string, on: boolean) => call<GuardRemoval>("POST", "/api/guards/switch/preview", { guard, on }),
  guardRemovePreview: (guard: string) => call<GuardRemoval>("POST", "/api/guards/remove/preview", { guard }),
  globalUndoPreview: (undo_id: string) => call<GlobalPreview>("POST", "/api/global/undo/preview", { undo_id }),
  globalUndoApply: (confirm_id: string) => call<{ ok: boolean }>("POST", "/api/global/undo/apply", { confirm_id, acknowledged: [] }),
  itemText: (item: string) => call<{ text: string; shown: string; sha: string }>("POST", "/api/inventory/text", { item }),
  itemBelow: (item: string) => call<Below>("POST", "/api/inventory/below", { item }),
  listedText: (item: string, path: string) => call<{ shown: string }>("POST", "/api/inventory/start/text", { item, path }),
  itemActionPreview: (item: string, action: string) => call<GlobalPreview & { file: string }>("POST", "/api/inventory/action/preview", { item, action }),
  itemDeletePreview: (item: string) => call<ItemDeletePreview>("POST", "/api/inventory/delete/preview", { item }),
  itemDeleteApply: (confirm_id: string, acknowledged: string[]) =>
    call<{ trash_id: string; name: string }>("POST", "/api/inventory/delete/apply", { confirm_id, acknowledged }),
  chatDeletePreview: (chat: number) => call<ChatDeletePreview>("POST", "/api/chats/delete/preview", { chat }),
  chatDeleteApply: (confirm_id: string, acknowledged: string[]) => call<{ trash_id: string; title: string }>("POST", "/api/chats/delete/apply", { confirm_id, acknowledged }),
  chatUndoPreview: (trash_id: string) => call<ChatUndoPreview>("POST", "/api/chats/delete/undo/preview", { trash_id }),
  chatUndoApply: (confirm_id: string) => call<{ title: string }>("POST", "/api/chats/delete/undo/apply", { confirm_id }),
  itemUndoPreview: (trash_id: string) => call<ItemUndoPreview>("POST", "/api/inventory/undo/preview", { trash_id }),
  itemUndoApply: (confirm_id: string) => call<{ name: string }>("POST", "/api/inventory/undo/apply", { confirm_id }),
  itemEditPreview: (item: string, text: string, basis: string) =>
    call<GlobalPreview>("POST", "/api/inventory/edit/preview", { item, text, basis }),
  revealItem: (item: string) => call<{ ok: boolean }>("POST", "/api/inventory/reveal", { item }),
  reveal: (note: string) => call<{ ok: boolean }>("POST", "/api/memory/reveal", { note }),
  deletePreview: (note: string) => call<DeletePreview>("POST", "/api/memory/delete/preview", { note }),
  deleteApply: (confirm_id: string, acknowledged: string[]) =>
    call<{ trash_id: string; name: string; lines_removed: number }>("POST", "/api/memory/delete/apply", { confirm_id, acknowledged }),
  trash: () => call<{ items: TrashItem[] }>("GET", "/api/memory/trash"),
  allTrash: () => call<{ homes: { id: string; label: string }[]; items: TrashEntry[] }>("GET", "/api/trash"),
  undoPreview: (trash_id: string) => call<UndoPreview>("POST", "/api/memory/undo/preview", { trash_id }),
  undoApply: (confirm_id: string) => call<{ name: string; exact: boolean }>("POST", "/api/memory/undo/apply", { confirm_id }),
  repoPreview: (folder: string) => call<RepoPreview>("POST", "/api/memory/repo/preview", { folder }),
  repoApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; notes: number }>("POST", "/api/memory/repo/apply", { confirm_id, acknowledged }),
  leftPreview: (folder: string) => call<LeftPreview>("POST", "/api/memory/repo/left/preview", { folder }),
  leftApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; notes: number }>("POST", "/api/memory/repo/left/apply", { confirm_id, acknowledged }),
  movedPreview: (id: string) => call<MovedPreview>("POST", "/api/moved/preview", { id }),
  movedApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; name: string }>("POST", "/api/moved/apply", { confirm_id, acknowledged }),
  notesCopyPreview: (id: string) => call<NotesCopyPreview>("POST", "/api/moved/notes/preview", { id }),
  notesCopyApply: (confirm_id: string, acknowledged: string[]) => call<{ undo_id: string; name: string; to: string; notes: number }>("POST", "/api/moved/notes/apply", { confirm_id, acknowledged }),
  movedUndoPreview: (undo_id: string) => call<MovedUndoPreview>("POST", "/api/moved/undo/preview", { undo_id }),
  movedUndoApply: (confirm_id: string, acknowledged: string[]) => call<{ name: string }>("POST", "/api/moved/undo/apply", { confirm_id, acknowledged }),
  repoUndoPreview: (undo_id: string) => call<RepoUndoPreview>("POST", "/api/memory/repo/undo/preview", { undo_id }),
  repoUndoApply: (confirm_id: string, acknowledged: string[]) => call<{ name: string }>("POST", "/api/memory/repo/undo/apply", { confirm_id, acknowledged }),
  timeline: (chat: number) => call<Timeline>("GET", `/api/chats/timeline?chat=${chat}`),
  forkPreview: (chat: number, cut: string) => call<ForkPreview>("POST", "/api/chats/fork/preview", { chat, cut }),
  forkApply: (confirm_id: string, acknowledged: string[]) => call<ForkResult>("POST", "/api/chats/fork/apply", { confirm_id, acknowledged }),
  forks: () => call<{ items: ForkItem[] }>("GET", "/api/chats/forks"),
  forkUndoPreview: (fork_id: string) => call<{ confirm_id: string; title: string; warnings: Warning[] }>("POST", "/api/chats/fork/undo/preview", { fork_id }),
  forkUndoApply: (confirm_id: string, acknowledged: string[]) => call<{ title: string }>("POST", "/api/chats/fork/undo/apply", { confirm_id, acknowledged }),
  live: () => call<{ ready: boolean; chats: LiveChat[] }>("GET", "/api/live"),
  popupSound: (kind: PopupKind, sound: Sound) => call<{ sound: Sound }>("POST", "/api/live/sound", { kind, sound }),
  ownSound: (kind: PopupKind, file: File) => call<{ sound: Sound }>("POST", `/api/live/sound/own?kind=${kind}`, file),
  removeOwnSound: (kind: PopupKind) => call<{ sound: Sound }>("POST", "/api/live/sound/own/remove", { kind }),
  playSound: (kind: PopupKind, sound: Sound) => call<{ played: boolean }>("POST", "/api/live/sound/play", { kind, sound }),
  popupAfter: (kind: PopupKind, minutes: number) => call<{ after: number }>("POST", "/api/live/popup/after", { kind, minutes }),
  popupExample: (kind: PopupKind) => call<{ shown: boolean }>("POST", "/api/live/popup/example", { kind }),
  settings: () => call<OwnSettings>("GET", "/api/settings"),
  popup: (kind: PopupKind, on: boolean) => call<{ on: boolean }>("POST", "/api/live/popup", { kind, on }),
  updates: () => call<Updates>("GET", "/api/live/updates"),
  setUpdates: (on: boolean) => call<Updates>("POST", "/api/live/updates", { on }),
  revealOwn: () => call<{ ok: boolean }>("POST", "/api/settings/reveal"),
  sender: () => call<{ sender: Sender | null }>("GET", "/api/live/sender"),
  senderPreview: (on: boolean) => call<{ confirm_id: string; diff: string[] }>("POST", "/api/live/sender/preview", { on }),
  senderApply: (confirm_id: string) => call<{ sender: Sender }>("POST", "/api/live/sender/apply", { confirm_id }),
  ping: () => call<{ ok: boolean }>("POST", "/api/ping"),
};

export const ERRORS: Record<ApiError["kind"], { title: string; body: string }> = {
  "no-key": { title: "This page needs its key", body: "Run wellkept open in your terminal. It opens the dashboard with a one-time key in the link." },
  "bad-key": { title: "This key is from an earlier run", body: "wellkept was restarted, so this tab's key no longer works. Run wellkept open to get a fresh tab." },
  offline: { title: "wellkept isn't running", body: "Start it with wellkept start, then this page will load." },
  server: { title: "wellkept couldn't read your setup", body: "Check ~/.wellkept/log.txt for the error, then try Read again." },
};
