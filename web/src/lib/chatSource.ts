// Where the chats on the Chats page come from: Claude Code, or an imported claude.ai export.

export type Source = { id: "" | "code" | "claude-ai"; label: string; count: number };

/** The switch above the list; empty when nothing was imported. `both`: neither WSL nor Windows is chosen at the top. */
export function sources(code: number, imported: number, both: boolean): Source[] {
  if (!imported) return [];
  const web = both ? imported : 0; // claude.ai chats are on neither side
  return [
    { id: "", label: "All", count: code + web },
    { id: "code", label: "Claude Code", count: code },
    { id: "claude-ai", label: "claude.ai", count: web },
  ];
}
