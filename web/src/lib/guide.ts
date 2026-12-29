// The Guide (docs/guide): Mintlify's file format, read by our own site at /docs. Plain functions, tested in
// tests/guide.test.mts. Every component tag in a page stands on a line of its own, its content two spaces in.

export type Config = { navigation: { tabs: { tab: string; groups: Group[] }[] } };
/** A group inside a group folds open and closed in the sidebar. */
export type Group = { group: string; expanded?: boolean; pages: (string | Group)[] };
export type GuidePage = { slug: string; tab: string; group: string; sub?: string; title: string; name: string; description: string; dashboard?: string };
export type Section = { href: string; page: string; group: string; heading: string; text: string };

export const idOf = (heading: string) => heading.toLowerCase().replace(/['’`]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** The Inventory's sections, as in SECTIONS (describe.ts). Each has a page of the same name. */
export const INVENTORY: Record<string, string> = { mcp: "MCP servers", skill: "Skills", plugin: "Plugins", hook: "Hooks", guard: "Guards", permission: "Permissions", agent: "Agents", command: "Commands", instructions: "Instruction files", start: "What loads", memory: "Memory", settings: "Settings files" };

/** Which screens' "?" opens which page, named as the top bar names them. Every other screen: Start here. */
const ABOUT: Record<string, string> = {
  Overview: "overview/what-needs-you",
  Inventory: "inventory/overview",
  ...Object.fromEntries(Object.values(INVENTORY).map((t) => [`Inventory / ${t}`, `inventory/${idOf(t)}`])),
  Memory: "memory/notes",
  Chats: "chats/search",
  Usage: "usage/where-your-usage-went",
  Retention: "retention/when-chats-are-deleted",
  Versions: "versions/what-changed",
  Sync: "sync/compare-both-sides",
  Trash: "trash/trash-and-undo",
  Settings: "settings/wellkepts-own-settings",
};

/** Set only for the public docs site (scripts/site.mjs), which lies in a folder: "/wellkept". Its visitors have no dashboard. */
export const SITE = process.env.NEXT_PUBLIC_SITE_BASE ?? "";
export const asset = (path: string) => SITE + path;
export const guideHref = (slug: string) => asset(slug === "start" ? "/docs/" : `/docs/${slug}/`);
export const guideFor = (section: string, sub?: string) => guideHref(ABOUT[`${section} / ${sub}`] ?? ABOUT[section] ?? "start");

/** The words on a page's button, from where it goes: "Open Guards", "Open Chats". */
export function openLabel(dashboard: string): string {
  const to = INVENTORY[dashboard.split("section=")[1]] ?? Object.keys(ABOUT).find((k) => dashboard === `/${k.toLowerCase()}/`);
  return `Open ${to ?? "dashboard"}`;
}

/** A link as the pages write it ("/inventory/guards#try-it", as on the Mintlify site). Null: not one of ours. */
export function guideLink(href: string | undefined): string | null {
  const m = href?.match(/^\/([a-z0-9-]+(?:\/[a-z0-9-]+)*)(#[a-z0-9-]+)?$/);
  return m ? guideHref(m[1]) + (m[2] ?? "") : null;
}

export function parse(file: string): { meta: Record<string, string>; body: string } {
  const m = file.match(/^---\n([\s\S]*?)\n---\n+([\s\S]*)$/);
  if (!m) return { meta: {}, body: file };
  return { meta: Object.fromEntries(m[1].split("\n").map((l) => [l.slice(0, l.indexOf(":")), l.slice(l.indexOf(":") + 1).trim().replace(/^"(.*)"$/, "$1")])), body: m[2] };
}

export const slugsOf = (g: Group): { slug: string; sub?: string }[] => g.pages.flatMap((p) => (typeof p === "string" ? [{ slug: p }] : slugsOf(p).map(({ slug }) => ({ slug, sub: p.group }))));

export const pagesOf = (config: Config, files: Record<string, string>): GuidePage[] =>
  config.navigation.tabs.flatMap((t) =>
    t.groups.flatMap((g) =>
      slugsOf(g).map(({ slug, sub }) => {
        const { meta } = parse(files[slug] ?? "");
        return { slug, tab: t.tab, group: g.group, sub, title: meta.title, name: meta.sidebarTitle ?? meta.title, description: meta.description, dashboard: meta.dashboard };
      }),
    ),
  );

export const headings = (body: string) => [...body.replace(/```[\s\S]*?```/g, "").matchAll(/^## (.+)$/gm)].map((m) => ({ text: m[1].replace(/`/g, ""), id: idOf(m[1]) }));

/** What "Copy page" copies: the page as Markdown, without the components. */
export function plainMarkdown(file: string): string {
  const { meta, body } = parse(file);
  const out = [`# ${meta.title}`, "", meta.description, ""];
  let depth = 0, step = 0, fence = false, quote = false;
  const add = (line: string) => {
    if (!line && !fence && /^>?$/.test(out.at(-1)!)) return;
    out.push(quote ? `> ${line}`.trimEnd() : line);
  };
  for (const raw of body.trimEnd().split("\n")) {
    const tag = fence ? null : raw.match(/^\s*<(\/?)([A-Z]\w*)([^>]*)>$/);
    if (!tag) {
      if (/^\s*```/.test(raw)) fence = !fence;
      add(raw.slice(Math.min(depth * 2, raw.search(/\S|$/))));
      continue;
    }
    const [, closing, name, attributes] = tag;
    const box = ["Note", "Tip", "Warning"].includes(name);
    if (closing) {
      depth--;
      if (box) {
        if (out.at(-1) === ">") out.pop();
        quote = false;
      }
      add("");
      continue;
    }
    depth++;
    if (name === "Steps") step = 0;
    const title = attributes.match(/title="([^"]*)"/)?.[1] ?? (box ? name : "");
    add("");
    if (box) quote = true;
    if (title) (add(`**${name === "Step" ? `${++step}. ` : ""}${title}**`), add(""));
  }
  return out.join("\n").trimEnd() + "\n";
}

/** A page cut at its headings, as plain words, for the search. */
export function sections(page: GuidePage, file: string): Section[] {
  const words = (md: string) => md.replace(/^(> )?```.*$/gm, "").replace(/!?\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[*`]|^>|^- /gm, "").replace(/\s+/g, " ").trim();
  return plainMarkdown(file).replace(/^# .+\n/, "").split(/^## /m).map((part, i) => {
    const heading = i ? part.slice(0, part.indexOf("\n")).replace(/`/g, "") : "";
    return { href: guideHref(page.slug) + (heading && `#${idOf(heading)}`), page: page.name, group: page.group, heading, text: words(i ? part.slice(part.indexOf("\n")) : part) };
  });
}

/** Every word must be there. A page's own name comes first, then a heading, then the text. */
export function find(all: Section[], query: string): Section[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const has = (s: string) => words.every((w) => s.toLowerCase().includes(w));
  const rank = (s: Section) => (!s.heading && has(s.page) ? 0 : has(s.heading) ? 1 : has(`${s.page} ${s.heading} ${s.text}`) ? 2 : 3);
  return !words.length ? [] : all.map((s) => ({ s, r: rank(s) })).filter((x) => x.r < 3).sort((a, b) => a.r - b.r).map((x) => x.s);
}

export type Explained = { title: string; what: string; example: string; know: string; how: string; steps: string; copy: string };

/** The questions on the other pages, like "What is memory?", and the Guide page that holds the answer. Only where a
 * page uses a word that not everybody knows. */
export const ASKED = { memory: "inventory/memory", token: "usage/where-your-usage-went", retention: "retention/when-chats-are-deleted", effort: "versions/what-changed", compaction: "chats/compaction", export: "chats/claude-ai-import" };

/** The explanation at the top of a Guide page, which the dashboard shows too. It is written only
 * there; a page without it, or with a part missing, stops the build. */
export function explained(file: string): Explained {
  const { meta, body } = parse(file);
  const m = body.match(/^<Note title="([^"]+)">\n  (.+)\n\n  \*\*Example:\*\* (.+)\n\n  \*\*Good to know:\*\* (.+)\n\n  \*\*(How to [^*]+):\*\* (.+)\n(?:\n  ```text\n  (.+)\n  ```\n)?<\/Note>\n/);
  if (!m) throw new Error(`The Guide page "${meta.title}" must start with its explanation (see explained in guide.ts)`);
  const [, title, what, example, know, how, steps, copy = ""] = m;
  return { title, what, example, know, how, steps, copy };
}

/** The part of a result's text around the first word asked for. */
export function around(text: string, query: string): string {
  const word = query.toLowerCase().split(/\s+/).filter(Boolean).find((w) => text.toLowerCase().includes(w));
  const at = word ? text.toLowerCase().indexOf(word) : 0;
  const from = at < 50 ? 0 : text.indexOf(" ", at - 40) + 1;
  return (from ? "… " : "") + text.slice(from, from + 130) + (text.length > from + 130 ? " …" : "");
}
