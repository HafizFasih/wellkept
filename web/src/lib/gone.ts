// Projects Claude Code remembers whose folder is no longer there, in words (tests/gone.test.mts).
import { what } from "./moved.ts";
import type { GoneProject } from "./api";

export type Gone = GoneProject & { home: string };

export const goneLine = (n: number): string => `${n} old project ${n === 1 ? "folder is" : "folders are"} gone.`;

export const leftOf = (g: Gone): string => [what(g.notes, g.chats), g.servers && `${g.servers} MCP ${g.servers === 1 ? "server" : "servers"}`].filter(Boolean).join(", ");

/** The ones with something left, and those where only the name is. */
export function sortGone(list: Gone[]): { left: Gone[]; bare: Gone[] } {
  const sorted = [...list].sort((a, b) => a.project.localeCompare(b.project));
  return { left: sorted.filter((g) => leftOf(g)), bare: sorted.filter((g) => !leftOf(g)) };
}
