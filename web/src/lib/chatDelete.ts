// Deleting a chat, in words, and Undo handed over to the Chats page (the chat's own page is gone by then).
import type { ChatDeletePreview } from "./api";
import { sizeName } from "./retention.ts";

const some = (n: number, one: string) => (n ? `${n.toLocaleString("en-US")} ${one}${n === 1 ? "" : "s"}` : "");

export function goes(p: ChatDeletePreview): string {
  const parts = ["The chat", some(p.helpers, "helper chat"), some(p.results, "tool result")].filter(Boolean);
  const last = parts.length > 1 ? ` and ${parts.pop()}` : "";
  return `${parts.join(", ")}${last} (${sizeName(p.bytes)})`;
}

export const deletedText = (title: string) => `Deleted “${title.length > 40 ? `${title.slice(0, 40).trimEnd()}…` : title}”. It's in wellkept's trash.`;

export const backText = (home: string) => (home === "claude.ai" ? "The chat comes back to wellkept." : `The chat goes back to where it was in ${home}, with everything that belongs to it.`);

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
const KEY = "wellkept-deleted-chat";

export const keepUndo = (store: Store, chat_trash_id: string, name: string) => store.setItem(KEY, JSON.stringify({ text: deletedText(name), name, chat_trash_id }));

export function takeUndo(store: Store): { text: string; name: string; chat_trash_id: string } | null {
  const raw = store.getItem(KEY);
  store.removeItem(KEY);
  try {
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
