// The Guide: its pages (docs/guide/*.mdx, in the order of docs.json), the rules for their text, and its links.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { evaluate } from "@mdx-js/mdx";
import remarkGfm from "remark-gfm";
import * as runtime from "react/jsx-runtime";
import { SECTIONS } from "../src/lib/describe.ts";
import { ASKED, explained, find, guideFor, guideLink, headings, INVENTORY, openLabel, pagesOf, parse, plainMarkdown, sections } from "../src/lib/guide.ts";

const ROOT = new URL("../../", import.meta.url), DIR = new URL("docs/guide/", ROOT);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
const config = JSON.parse(read("docs/guide/docs.json"));
const slugs = readdirSync(DIR, { recursive: true }).map(String).filter((f) => f.endsWith(".mdx")).map((f) => f.replace(".mdx", "").replaceAll("\\", "/"));
const files = Object.fromEntries(slugs.map((s) => [s, read(`docs/guide/${s}.mdx`)]));
const PAGES = pagesOf(config, files);
const body = (slug: string) => parse(files[slug]).body;
const noCode = (md: string) => md.replace(/```[\s\S]*?```/g, "").replace(/`[^`\n]*`/g, "");

// All the words the dashboard and the command line can show, without the Guide itself.
const sources = (dir: URL): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((f) =>
    f.isDirectory() ? (f.name === "docs" ? [] : sources(new URL(`${f.name}/`, dir))) : /\.tsx?$/.test(f.name) && !/^guide/i.test(f.name) ? [readFileSync(new URL(f.name, dir), "utf8")] : [],
  );
const plain = (s: string) => s.replace(/&apos;|[‘’]/g, "'").replace(/&[lr]dquo;|[“”]/g, '"').replace(/\s+/g, " ");
const cli = read("src/wellkept/cli.py");
const uninstall = read("src/wellkept/uninstall.py") + read("src/wellkept/features/uninstall.py");
const shown = plain([...sources(new URL("web/src/", ROOT)), cli, uninstall].join("\n"));
const quotes = (text: string) => [...text.matchAll(/"([^"]+)"/g)].flatMap((m) => m[1].split(/\d+|…/)).map((b) => b.trim()).filter((b) => b.length > 1);

test("docs.json is what Mintlify needs, and lists exactly the files", () => {
  assert.ok(config.theme && config.name && /^#[0-9a-f]{6}$/i.test(config.colors.primary));
  assert.deepEqual(PAGES.map((p) => p.slug).sort(), slugs.sort());
  assert.equal(PAGES[0].slug, "start");
  assert.deepEqual([...new Set(PAGES.map((p) => p.tab))], ["Guide", "Features", "Reference"]);
});

test("every page has a title and one line, and nothing Mintlify wouldn't know", () => {
  const known = ["title", "sidebarTitle", "description", "dashboard"]; // dashboard: ours, the "Open …" button
  const parts = ["Steps", "Step", "Columns", "Card", "Tabs", "Tab", "Note", "Tip", "Warning"];
  for (const s of slugs) {
    const { meta } = parse(files[s]);
    assert.ok(meta.title && meta.description, s);
    for (const k of Object.keys(meta)) assert.ok(known.includes(k), `${s}: ${k}`);
    const text = noCode(body(s));
    assert.ok(!/^# /m.test(text), `${s}: the title is in the header block`);
    for (const [, tag] of text.matchAll(/<\/?([\w]+)/g)) assert.ok(parts.includes(tag), `${s}: <${tag}>`);
    assert.doesNotMatch(text, /^(import|export) |className|style=/m, s);
  }
});

test("every page is valid MDX", async () => {
  for (const s of slugs) assert.equal(typeof (await evaluate(body(s), { ...runtime, remarkPlugins: [remarkGfm] })).default, "function", s);
});

test("the sidebar has every screen and section of the dashboard, each with its ?", () => {
  assert.deepEqual(INVENTORY, Object.fromEntries(SECTIONS.map((x) => [x.kind, x.title])));
  const features = config.navigation.tabs[1].groups;
  const rail = [...read("web/src/components/Rail.tsx").matchAll(/^  \{ id: "\w+", label: "(\w+)"/gm)].map((m) => m[1]).filter((l) => l !== "Guide");
  assert.deepEqual(features.map((g: { group: string }) => g.group), [...rail, "Open chats"]);
  for (const x of SECTIONS) {
    const page = PAGES.find((p) => guideFor("Inventory", x.title) === `/docs/${p.slug}/`);
    assert.equal(page?.name, x.title);
    assert.equal(page?.dashboard, `/inventory/?section=${x.kind}`);
    assert.equal(page?.sub, "Sections");
  }
  for (const l of rail) assert.ok(PAGES.some((p) => p.group === l && guideFor(l) === `/docs/${p.slug}/`), l);
});

test("a feature page: a story, What it does, an Open button; the tested parts come all together", () => {
  for (const p of PAGES.filter((p) => p.tab === "Features")) {
    const parts = headings(body(p.slug)).map((h) => h.text);
    assert.deepEqual(parts, parts.length === 1 ? ["What it does"] : ["What it does", "Try it", "What it costs", "What it can't do"], p.slug);
    // An Inventory section's page starts with its explanation; that box isn't the story.
    const story = body(p.slug).split("## ")[0].replace(p.sub === "Sections" ? /^<Note[\s\S]*?^<\/Note>/m : "", "");
    assert.ok(story.trim().length > 150, `${p.slug}: no story`);
    assert.ok(p.dashboard, p.slug);
    if (parts.length > 1) assert.match(body(p.slug).split("## Try it")[1].split("\n## ")[0], /<Steps>/, p.slug);
  }
});

test("every Inventory section is explained at the top of its page: four short parts", () => {
  for (const x of SECTIONS) {
    const slug = PAGES.find((p) => p.name === x.title && p.sub === "Sections")!.slug;
    const e = explained(files[slug]);
    assert.match(e.title, /^What (is|does) .+\?$/, slug);
    assert.match(e.how, /^How to /, slug);
    for (const part of [e.what, e.example, e.know, e.steps]) assert.ok(part.length > 20 && !/\*\*|\]\(|</.test(part), `${slug}: ${part}`);
    assert.equal(e.what.match(/[.!?](\s|$)/g)?.length, 1, `${slug}: one plain sentence`);
    const words = [e.what, e.example, e.know, e.steps].join(" ").split(/\s+/).length;
    assert.ok(words <= 125, `${slug}: ${words} words don't fit without scrolling`);
    assert.doesNotMatch([e.title, e.what, e.example, e.know, e.steps].join(" "), /\b(tokens?|context|frontmatter|repo|config|API|subagents?)\b/i, slug);
    assert.doesNotMatch([e.example, e.know, e.steps].join(" "), /\b(here|this (list|page|section))\b/i, `${slug}: it is read in two places`);
    if (x.kind === "guard") assert.ok(e.steps.includes('"Make a guard"') && !e.copy); // a button of ours, nothing to copy
    else assert.ok(e.copy && !e.copy.includes("\n"), `${slug}: one line to copy`);
  }
});

test("the other pages have such a question where they use a word not everybody knows", () => {
  assert.deepEqual(Object.values(ASKED).map((slug) => explained(files[slug]).title), ["What is memory?", "What is a token?", "What is retention?", "What is effort?", "What is compaction?", "What is a claude.ai export?"]);
  for (const [name, slug] of Object.entries(ASKED)) {
    const e = explained(files[slug]);
    assert.match(e.how, /^How to /, slug);
    assert.equal(e.what.match(/[.!?](\s|$)/g)?.length, 1, `${slug}: one plain sentence`);
    assert.ok([e.what, e.example, e.know, e.steps].join(" ").split(/\s+/).length <= 125, slug);
    assert.doesNotMatch([e.example, e.know, e.steps].join(" "), /\b(here|this (list|page|section))\b/i, `${slug}: it is read in two places`);
    const screens = ["app/memory/page", "app/usage/page", "app/retention/page", "app/versions/page", "components/Compacted", "app/chats/page"].map((f) => readFileSync(new URL(`../src/${f}.tsx`, import.meta.url), "utf8"));
    assert.equal(screens.filter((x) => x.includes(`<Explain about="${name}"`)).length, 1, `${name} is asked on one screen`);
  }
});

test("a page whose explanation lacks a part stops the build", () => {
  const box = (parts: string) => `---\ntitle: "T"\n---\n\n<Note title="What is a T?">\n  A thing.\n\n${parts}</Note>\n\nStory.\n`;
  const all = "  **Example:** Sara has one.\n\n  **Good to know:** It is `small`.\n\n  **How to add one:** Type this.\n\n  ```text\n  /t a\n  ```\n";
  assert.deepEqual(explained(box(all)), { title: "What is a T?", what: "A thing.", example: "Sara has one.", know: "It is `small`.", how: "How to add one", steps: "Type this.", copy: "/t a" });
  assert.equal(explained(box(all.split("\n  ```")[0])).copy, "");
  assert.throws(() => explained(box(all.replace("Good to know", "Hm"))), /T/);
  assert.throws(() => explained("---\ntitle: \"T\"\n---\n\nStory.\n\n<Note title=\"x\">\n  A.\n</Note>\n"), /T/);
});

test("nobody is sent to a menu that Claude Code no longer has", () => {
  assert.doesNotMatch(SECTIONS.find((x) => x.kind === "agent")!.empty + files["inventory/agents"], /\/agents` in|with \/agents/);
});

test("a goal leads into Features, and has no steps nobody ran", () => {
  const goals = PAGES.filter((p) => p.group === "Goals");
  assert.equal(goals.length, 4);
  for (const p of goals) {
    const to = [...body(p.slug).matchAll(/^\d\. \*\*\[.+?\]\(\/([^)#]+)/gm)].map((m) => PAGES.find((x) => x.slug === m[1])?.tab);
    assert.ok(to.length >= 3 && to.every((t) => t === "Features"), p.slug);
    assert.doesNotMatch(body(p.slug), /<Steps>/);
  }
});

test("the pages people come to with a problem say how to solve it, step by step", () => {
  for (const s of ["inventory/guards", "chats/search", "chats/fork", "chats/compaction", "retention/keep-forever", "memory/moved-projects", "sync/copy-one-item"]) {
    const steps = body(s).split("## Try it")[1]?.split("\n## ")[0] ?? "";
    assert.ok(steps.match(/<Step /g)!?.length >= 3, `${s}: steps`);
    assert.ok(steps.match(/You should see:/g)!?.length >= 2, `${s}: how you know it worked`);
  }
  assert.match(body("chats/fork").split("## What it does")[0], /files/); // it doesn't bring files back: said first, not last
});

test("three things to look up are a table: the menu, which file Claude reads, whose number of days counts", () => {
  const rows = (slug: string) => (body(slug).match(/^\|.*\|$/gm) ?? []).map((r) => r.slice(1, -1).split("|").map((c) => c.trim()));
  const rail = [...read("web/src/components/Rail.tsx").matchAll(/^  \{ id: "\w+", label: "(\w+)"/gm)].map((m) => `**${m[1]}**`);
  const menu = rows("find-your-way-around").filter((r) => r.length === 3).slice(2);
  assert.deepEqual(menu.map((r) => r[0]), rail); // the menu's names, in its order
  assert.ok(menu.every((r) => r[1] && r[2]));
  assert.ok(rows("inventory/what-loads").some((r) => /@AGENTS\.md/.test(r[0]) && r[1] === "Both"));
  assert.ok(rows("retention/when-chats-are-deleted").some((r) => r[1] === "1" && /all his projects/.test(r[2])));
});

test("a picture is a file of ours, says in words what it shows, and runs and loads nothing", () => {
  const there = readdirSync(new URL("images/", DIR)).map(String);
  const used = slugs.flatMap((s) => [...files[s].matchAll(/!\[([^\]]*)\]\(([^)]+)\)/g)].map((m) => ({ s, alt: m[1], src: m[2] })));
  assert.deepEqual([...new Set(used.map((u) => u.src.replace("/images/", "")))].sort(), there.sort()); // none missing, none left over
  for (const u of used) assert.ok(u.alt.length > 60, `${u.s}: a description for those who can't see it`);
  for (const f of there.filter((f) => f.endsWith(".svg"))) {
    const svg = read(`docs/guide/images/${f}`);
    assert.match(svg, /^<svg [^>]*viewBox="0 0 360 \d+"/, `${f}: readable on a phone`);
    assert.doesNotMatch(svg, /<script|<foreignObject|<image|href=|url\(|@import|\son\w+=/i, f);
    for (const [, size] of svg.matchAll(/font-size[=:]"?([\d.]+)/g)) assert.ok(Number(size) >= 12, `${f}: ${size}`);
  }
  assert.match(read("web/package.json"), /"build": "node scripts\/images\.mjs && node scripts\/licenses\.mjs && next build"/); // Windows builds without build.sh
});

test("the search finds a picture by its description, without the marks around it", () => {
  const [one] = sections(PAGES[0], '---\ntitle: "T"\ndescription: "D."\n---\n\n![A drawing of two chats](/images/x.svg)\n');
  assert.equal(one.text, "D. A drawing of two chats");
});

test("no page is a promise", () => {
  for (const s of slugs) assert.doesNotMatch(files[s], /coming soon|TODO|under construction/i, s);
});

test("Start here: the promise, three gains that each lead on, the hard words, then the tour", () => {
  const [before, after] = body("start").split("## Take a look around");
  assert.ok(after);
  assert.ok(!/^#|uv tool|git clone/m.test(before)); // nothing to install before the gains
  assert.equal(before.match(/<Card [^>]*href="/g)?.length, 3);
  assert.match(before, /won't lower your bill/); // on a subscription
  for (const word of ["token", "WSL"]) assert.match(before, new RegExp(`\\*\\*${word}\\*\\* is`), word);
  for (const page of ["Inventory", "Chats", "Usage"]) assert.match(after, new RegExp(`\\*\\*${page}\\*\\*, the .+ on the left`), `the menu has only pictures: ${page}`);
});

test("Install: Windows first, uv is all it needs, and each part says what you should see", () => {
  const md = body("install");
  assert.ok(md.indexOf('<Tab title="Windows">') < md.indexOf('<Tab title="WSL">'));
  assert.ok(md.includes("uv --version") && md.includes("uv tool install wellkept\n"));
  for (const s of ["install", "update-and-uninstall"]) assert.doesNotMatch(body(s), /git (clone|pull)|npm|Node\.js/, s); // that's for CONTRIBUTING.md
  assert.ok((md.match(/You should see:/g)?.length ?? 0) >= 3);
});

test("names of buttons, and quoted words, are really on the screen", () => {
  for (const s of slugs) {
    const steps = (body(s).match(/<Steps>[\s\S]*?<\/Steps>/g) ?? []).join("\n");
    const does = body(s).split("## What it does\n")[1]?.split("\n## ")[0] ?? "";
    // The stories quote made-up people; the uninstall page quotes the terminal.
    const text = plain(noCode(steps + does + (s === "update-and-uninstall" ? body(s) : "")).replace(/<[^>]+>/g, ""));
    // "**Undo:** yes" is a label, not a button.
    for (const [, name] of text.matchAll(/\*\*(.+?)\*\*/g)) if (!name.endsWith(":")) assert.ok(shown.includes(name), `${s}: ${name}`);
    for (const bit of quotes(text)) assert.ok(shown.includes(bit), `${s}: "${bit}"`);
  }
});

test("no promise of safety, and every number says whose it is", () => {
  for (const s of slugs)
    for (const block of files[s].split(/\n\s*\n|\n(?=\s*- )/)) {
      assert.doesNotMatch(block, /\b(un)?(safe(ly|ty|r|st)?|secur(e|ely|ity))\b/i, `${s}: ${block}`);
      if (/≈|\d ms\b|\d%/.test(block)) assert.match(block, /on the author's setup/i, `${s}: ${block}`);
    }
});

test("Commands lists every command and option there is", () => {
  const real = [...cli.matchAll(/add_parser\("([a-z]+)"/g)].map((m) => m[1]);
  assert.deepEqual(headings(body("reference/commands")).map((h) => h.text).filter((t) => t.startsWith("wellkept ")).map((t) => t.slice(9)).sort(), real.sort());
  for (const [, option] of cli.matchAll(/"(--[a-z-]+)"/g)) assert.ok(body("reference/commands").includes(option), option);
});

test("links are Mintlify's, and lead to a page and a heading that exist", () => {
  assert.equal(guideLink("/inventory/guards"), "/docs/inventory/guards/");
  assert.equal(guideLink("/inventory/guards#try-it"), "/docs/inventory/guards/#try-it");
  assert.equal(guideLink("/start"), "/docs/");
  assert.equal(guideLink("https://example.com/"), null);
  for (const s of slugs)
    for (const [, a, b] of noCode(files[s]).matchAll(/\]\(([^)]+)\)|href="([^"]+)"/g)) {
      const href = a ?? b;
      if (/^https:\/\//.test(href)) continue;
      if (href.startsWith("/images/")) continue; // the test about pictures
      const [page, id] = href.slice(1).split("#");
      assert.ok(href.startsWith("/") && slugs.includes(page), `${s}: ${href}`);
      if (id) assert.ok(headings(body(page)).some((h) => h.id === id), `${s}: ${href}`);
    }
});

test("the ? goes to the page about this screen, and Open says where it goes", () => {
  assert.equal(guideFor("Inventory", "Guards"), "/docs/inventory/guards/");
  assert.equal(guideFor("Inventory", "Needs attention"), "/docs/inventory/overview/");
  assert.equal(guideFor("Memory", "Guards"), "/docs/memory/notes/"); // a memory folder called Guards
  assert.equal(guideFor("Something new"), "/docs/");
  assert.deepEqual(["/inventory/?section=guard", "/chats/", "/"].map(openLabel), ["Open Guards", "Open Chats", "Open dashboard"]);
  for (const p of PAGES) if (p.dashboard && p.dashboard !== "/") assert.notEqual(openLabel(p.dashboard), "Open dashboard", p.slug);
});

test("Copy page gives plain Markdown", () => {
  const md = plainMarkdown('---\ntitle: "T"\ndescription: "D."\n---\n\nHi.\n\n<Columns cols={2}>\n  <Card title="A" href="/guards">\n    Text.\n  </Card>\n</Columns>\n\n<Steps>\n  <Step title="One">\n    Do it:\n\n    ```sh\n      ls <x>\n    ```\n  </Step>\n  <Step title="Two">\n    Done.\n  </Step>\n</Steps>\n\n<Warning title="Careful">\n  Slowly.\n\n  Really.\n</Warning>\n');
  assert.equal(md, "# T\n\nD.\n\nHi.\n\n**A**\n\nText.\n\n**1. One**\n\nDo it:\n\n```sh\n  ls <x>\n```\n\n**2. Two**\n\nDone.\n\n> **Careful**\n>\n> Slowly.\n>\n> Really.\n");
  for (const s of slugs) assert.doesNotMatch(noCode(plainMarkdown(files[s])), /<\/?[A-Z]/, s);
});

test("search: every word must be there, a title beats the text", () => {
  const all = PAGES.flatMap((p) => sections(p, files[p.slug]));
  assert.equal(find(all, "guards")[0].href, "/docs/inventory/guards/");
  assert.ok(find(all, "WHOAMI guard").some((r) => r.href === "/docs/inventory/guards/#try-it"));
  assert.ok(find(all, "what is an mcp server").some((r) => r.href === "/docs/inventory/mcp-servers/"));
  assert.ok(all.every((r) => !/\btext claude mcp\b/.test(r.text)), "a code block's language isn't a word of the page");
  assert.deepEqual(find(all, "whoami zebra"), []);
  assert.deepEqual(find(all, "  "), []);
  assert.ok(all.every((r) => !/<\/?[A-Z]|\*\*|```/.test(r.text)));
});

test("a settings line to copy has no comma at its end: as the last setting it would turn the whole file off", () => {
  for (const s of slugs) for (const [, code] of files[s].matchAll(/```\w*\n([\s\S]*?)```/g)) assert.doesNotMatch(code.trimEnd(), /^\s*"\w+":.*,$/m, s);
});

test("nobody is told to empty the trash: there is no button for it", () => {
  assert.doesNotMatch(shown, /until you empty/i);
});

test("on the public docs site every address starts with the site's folder, and in the dashboard nothing changes", async () => {
  process.env.NEXT_PUBLIC_SITE_BASE = "/wellkept";
  const site = await import(`../src/lib/guide.ts?${"site"}`);
  delete process.env.NEXT_PUBLIC_SITE_BASE;
  assert.equal(site.guideHref("start"), "/wellkept/docs/");
  assert.equal(site.guideLink("/inventory/guards#try-it"), "/wellkept/docs/inventory/guards/#try-it");
  assert.equal(site.asset("/images/fork.svg"), "/wellkept/images/fork.svg");
  const here = await import("../src/lib/guide.ts");
  assert.equal(here.guideHref("start"), "/docs/");
  assert.equal(here.asset("/images/fork.svg"), "/images/fork.svg");
});
