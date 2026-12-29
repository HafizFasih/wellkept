// The short name of the side something is on. Tested in tests/side.test.mts.

/** "WSL", as everywhere. `all`: every side on the page. With two Linux systems there, each has its own name. */
export function sideName(id: string, all: string[] = []): string {
  if (id === "windows") return "Windows";
  if (id === "claude-ai") return "claude.ai";
  if (!id.startsWith("wsl")) return "This machine";
  return id.startsWith("wsl:") && all.filter((x) => x.startsWith("wsl")).length > 1 ? id.slice(4) : "WSL";
}
