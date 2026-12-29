// One icon per section (24px grid, stroked).
const ICON: Record<string, string> = {
  attention: "M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  mcp: "M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5",
  skill: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
  plugin: "M4 7.5 12 3l8 4.5v9L12 21l-8-4.5zM4 7.5l8 4.5 8-4.5M12 12v9",
  hook: "M18 5.5a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM16 7.5v8a5 5 0 0 1-10 0V12l3 3",
  guard: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.6 5.6l12.8 12.8",
  agent: "M5 9h14v10H5zM12 5v4M12 5h.01M9 14h.01M15 14h.01M2 14h3M19 14h3",
  command: "M4 17l6-6-6-6M12 19h8",
  instructions: "M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6",
  permission: "M12 3l8 3v6c0 4.5-3.4 7.7-8 9-4.6-1.3-8-4.5-8-9V6zM9 12l2 2 4-4",
  start: "M4 6h10M4 12h10M4 18h6M18 9v9M15 15l3 3 3-3",
  memory: "M12 3a6 6 0 0 0-6 6c0 2.5 1.5 3.5 2 5v2h8v-2c.5-1.5 2-2.5 2-5a6 6 0 0 0-6-6zM9 20h6",
  settings: "M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4",
};

export const SectionIcon = ({ kind }: { kind: string }) => (
  <svg viewBox="0 0 24 24" width={19} height={19} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={ICON[kind]} />
  </svg>
);
