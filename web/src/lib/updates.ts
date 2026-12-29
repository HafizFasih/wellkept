// A new version of wellkept, in words. Tested in tests/updates.test.mts.
import { updated } from "./kept.ts";

/** `newer`: the version that is out, if it is newer than this one. `checked`: seconds. */
export type Updates = { on: boolean; newer: string | null; checked: number | null; failed: boolean };

/** One line that works in bash and in PowerShell. Windows can't replace a program that runs, so it stops first. */
export const UPDATE = "wellkept stop; uv tool upgrade wellkept; wellkept start";
export const whatsNew = (version: string) => `https://github.com/HafizFasih/wellkept/releases/tag/v${version}`;

export function updateLine(u: Updates, mine: string, now: number): string {
  if (!u.on) return "";
  if (u.newer) return `wellkept ${u.newer} is out. You have ${mine}.`;
  const checked = u.checked === null ? "" : `hecked ${updated(now / 1000 - u.checked)}.`;
  if (u.failed) return `Couldn't reach pypi.org. wellkept tries again within the hour.${checked && ` Last c${checked}`}`;
  return `You have the newest version.${checked && ` C${checked}`}`;
}
