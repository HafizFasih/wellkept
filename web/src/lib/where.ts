// Where an Inventory item applies: in every project, or only in some (tests/where.test.mts).
import type { Item } from "./api";

type Placed = Pick<Item, "kind" | "home" | "scope" | "project" | "name" | "detail">;
export type Side = "global" | "projects";

/** The projects an item is limited to. null: it applies in every project. [] : nothing says where. */
export function placesOf(i: Placed, all: Placed[]): string[] | null {
  if (i.scope === "elsewhere") return [];
  if (i.scope !== "plugin") return i.scope === "local" || i.scope === "project" ? (i.project ? [i.project] : []) : null;
  // What a plugin brings goes where the plugin is on. A server only known from chats has the plugin in its name.
  const name = i.detail.plugin, short = i.name.match(/^plugin:([^:]+):/)?.[1];
  const plugin = i.kind === "plugin" ? i : all.find((p) => p.kind === "plugin" && p.home === i.home && (name ? p.name === name : !!short && p.name.startsWith(`${short}@`)));
  const installs = (plugin?.detail.installs ?? []) as { scope: string; project: string | null }[];
  if (plugin?.detail.enabled === true || !installs.length || installs.some((x) => !x.project)) return null;
  return [...new Set(installs.map((x) => x.project!))];
}

export function splitPlaces<T extends Placed>(items: T[], all: Placed[]): Record<Side, T[]> {
  const everywhere = (i: T) => placesOf(i, all) === null;
  return { global: items.filter(everywhere), projects: items.filter((i) => !everywhere(i)) };
}

/** What an empty half says when the other one isn't. `one`: "plugin". */
export const emptyHalf = (one: string, side: Side) => `No ${one} here ${side === "projects" ? "is limited to some projects" : "applies in every project"}.`;

/** Does a section get the switch? Every one with something in it, so all pages look alike. "What loads" has a
 * row for each place already, and a note always belongs to a project. n: in WSL and Windows together. */
export const hasSwitch = (kind: string, n: number): boolean =>
  kind === "mcp" || kind === "permission" || (n > 0 && !["start", "memory", "attention"].includes(kind));

/** The side to open for these items: Everywhere, unless only the other one has any. */
export const sideOf = (items: Placed[], all: Placed[]): Side => {
  const { global, projects } = splitPlaces(items, all);
  return !global.length && projects.length ? "projects" : "global";
};
