// The short name of the side something is on. Tested in tests/side.test.mts.

/** "WSL", as everywhere. `all`: every side on the page. With two Linux systems there, each has its own name. */
export function sideName(id: string, all: string[] = []): string {
  if (id === "windows") return "Windows";
  if (id === "claude-ai") return "claude.ai";
  if (!id.startsWith("wsl")) return "This machine";
  return id.startsWith("wsl:") && all.filter((x) => x.startsWith("wsl")).length > 1 ? id.slice(4) : "WSL";
}

type Side = { id: string; label: string };

/** The Both / WSL / Windows switch, Windows last. Empty: nothing to choose, so no switch. `home`: what is chosen now;
 *  a side that isn't there (an old link) keeps the switch, or there would be no way back. */
export function sideOptions(sides: Side[], home?: string): Side[] {
  const lost = !!home && home !== "all" && !sides.some((s) => s.id === home);
  if (!sides.length || (sides.length === 1 && !lost)) return [];
  const all = sides.map((s) => s.id);
  const sorted = [...sides].sort((a, b) => Number(a.id === "windows") - Number(b.id === "windows"));
  return [{ id: "all", label: sides.length > 2 ? "All" : "Both" }, ...sorted.map((s) => ({ id: s.id, label: sideName(s.id, all) }))];
}

/** "No chats in WSL yet." when the chosen side has none at all. Not for a stopped WSL: what it holds isn't known. */
export function nothingIn(home: string, has: string[], what: string, stopped: { name: string }[] = []): string {
  if (!home || home === "all" || has.includes(home) || stopped.some((d) => home === `wsl:${d.name}`)) return "";
  const where = home === "windows" ? "on Windows" : home.startsWith("wsl") ? "in WSL" : "on this side";
  return `No ${what} ${where} yet.`;
}
