// Text preparation before Markdown rendering. Plain functions (no React) so `npm test` can run them.
//
// Claude Code saves tables already drawn with box characters (┌─┬─┐ │ ├─┼─┤). In a proportional,
// wrapping font they fall apart, so runs of such lines become one preformatted block.
// Memory notes link to each other with [[name]]: those become #wk-note: links the renderer
// turns into buttons. Nothing inside code is touched.

const BOX = /[\u2500-\u257F]/g;
const FENCE = /^\s{0,3}(`{3,}|~{3,})/;
const WIKI = /\[\[([^\]\n|#]+)(?:[|#]([^\]\n]*))?\]\]/g;

function isBoxLine(line: string): boolean {
  const t = line.trim();
  return t.length > 0 && /^[\u2500-\u257F]/.test(t) && (t.match(BOX)?.length ?? 0) >= 2;
}

// Paths: absolute (/home/..., ~/..., C:\\...) or relative with a file extension (docs/spec.md).
// Not after characters that mean a URL, a link target, a mention or a code span.
const ABS = String.raw`(?:~\/|\/(?:home|mnt|Users|tmp|usr|etc|var|opt|root|srv|proc|dev)|[A-Za-z]:\\)[^\s\x60<>"'()\[\]]*`;
const REL = String.raw`(?:[\w.-]+\/)+[\w-][\w.-]*\.[A-Za-z][A-Za-z0-9]{0,7}(?![\w/])`;
const PATH = new RegExp(String.raw`(?<![\w/.:\x60@\[(\\-])(?:${ABS}|${REL})`, "g");

function paths(text: string): string {
  return text.replace(PATH, (m) => {
    const tail = m.match(/[.,;:!?]+$/)?.[0] ?? "";
    const core = tail ? m.slice(0, -tail.length) : m;
    return core.length > 1 ? "\x60" + core + "\x60" + tail : m;
  });
}

function inline(line: string, opts: { wikiLinks?: boolean }): string {
  // Leave inline code spans as they are.
  return line
    .split(/(`+[^`]*`+)/g)
    .map((part, i) => {
      if (i % 2 === 1) return part;
      let out = paths(part);
      if (opts.wikiLinks)
        out = out.replace(WIKI, (_, target: string, alias?: string) => {
          const label = (alias || target).trim().replace(/[[\]]/g, "");
          return `[${label}](#wk-note:${encodeURIComponent(target.trim())})`;
        });
      return out;
    })
    .join("");
}

export function prepare(text: string, opts: { wikiLinks?: boolean } = {}): string {
  const lines = text.split("\n");
  const out: string[] = [];
  let fence: string | null = null; // the opening fence while inside a code block
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const f = line.match(FENCE);
    if (fence) {
      out.push(line);
      if (f && f[1][0] === fence[0] && f[1].length >= fence.length) fence = null;
      continue;
    }
    if (f) {
      fence = f[1];
      out.push(line);
      continue;
    }
    if (isBoxLine(line)) {
      let j = i;
      while (j < lines.length && isBoxLine(lines[j])) j++;
      if (out.length && out[out.length - 1].trim() !== "") out.push("");
      out.push("````text", ...lines.slice(i, j), "````");
      if (j >= lines.length || lines[j].trim() !== "") out.push("");
      i = j - 1;
      continue;
    }
    out.push(inline(line, opts));
  }
  return out.join("\n");
}

// Links the dashboard may follow: the web, mail, and its own note links. Everything else
// (javascript:, data:, file:, paths on this server) is shown as text.
export function safeHref(href: string | undefined | null): string | null {
  const h = (href ?? "").trim();
  if (/^https?:\/\//i.test(h) || /^mailto:/i.test(h) || h.startsWith("#wk-note:")) return h;
  return null;
}

// Tool output is usually logs, code or JSON, so it is shown raw unless it clearly is Markdown:
// a heading, a table separator row, bold text, or a list of two or more items.
export function looksLikeMarkdown(text: string): boolean {
  const lines = text.split("\n");
  if (lines.some((l) => /^#{1,6} \S/.test(l) && !/^#!/.test(l))) {
    // A lone "# comment" in a script is not a heading: require other Markdown, or a ## heading.
    if (lines.some((l) => /^#{2,6} \S/.test(l))) return true;
  }
  if (lines.some((l) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(l))) return true;
  if (/\*\*[A-Za-z0-9][^*\n]*[^\s*]\*\*/.test(text)) return true;
  return lines.filter((l) => /^\s*(?:[-*]|\d+\.) \S/.test(l)).length >= 2;
}

// Claude Code's Read tool shows files as "     1\t<line>" (or "1→<line>"). When nearly every
// line has such a number, return the text without them; otherwise null.
const LINE_NO = /^\s*\d+(?:\t|→)/;
export function stripLineNumbers(text: string): string | null {
  const lines = text.split("\n");
  const filled = lines.filter((l) => l.trim() !== "");
  if (filled.length === 0) return null;
  const numbered = filled.filter((l) => LINE_NO.test(l)).length;
  if (numbered / filled.length < 0.8) return null;
  return lines.map((l) => l.replace(LINE_NO, "")).join("\n");
}

// Claude Code wraps some text in its own tags. The known ones become typed parts the
// dashboard shows as small panels; anything else (and any unclosed tag) stays text.
export type Part =
  | { kind: "text" | "pasted" | "command" | "error"; body: string }
  | { kind: "persisted"; size: string; path: string; body: string }
  | { kind: "task"; status: string; body: string };

// A closing tag may repeat attributes; only persisted-output may run to the end (the index cuts long tool output).
const WRAP = /<(persisted-output|pasted_content|task-notification|tool_use_error|command-name)(?:\s[^>]*)?>([\s\S]*?)(?:<\/\1(?:\s[^>]*)?>|$)/g;
const inner = (xml: string, tag: string) => xml.match(new RegExp(`<${tag}>([\\s\\S]*?)</${tag}>`))?.[1].trim() ?? "";

export function splitWrappers(text: string): Part[] {
  const parts: Part[] = [];
  const pushText = (t: string) => {
    const body = t.replace(/^\s*\n|\n\s*$/g, "").replace(/^\n+|\n+$/g, "");
    if (body.trim()) parts.push({ kind: "text", body });
  };
  let last = 0;
  for (const m of text.matchAll(WRAP)) {
    const [whole, tag, body] = m;
    const closed = new RegExp(`</${tag}(?:\\s[^>]*)?>$`).test(whole);
    if (!closed && tag !== "persisted-output") continue; // unclosed: stays text
    let end = m.index! + whole.length;
    pushText(text.slice(last, m.index));
    if (tag === "persisted-output") {
      const head = body.match(/^\s*Output too large \(([^)]*)\)\. Full output saved to: (\S+)\s*\n(?:\s*Preview \([^)]*\):\s*\n)?/);
      parts.push(head ? { kind: "persisted", size: head[1], path: head[2], body: body.slice(head[0].length).replace(/\n+$/, "") } : { kind: "text", body: whole });
    } else if (tag === "pasted_content") {
      parts.push({ kind: "pasted", body: body.replace(/^\n+|\n+$/g, "") });
    } else if (tag === "task-notification") {
      parts.push({ kind: "task", status: inner(body, "status"), body: inner(body, "summary") || inner(body, "result") });
    } else if (tag === "tool_use_error") {
      parts.push({ kind: "error", body: body.trim() });
    } else {
      // <command-name>/x</command-name> [<command-message>…</command-message>] [<command-args>…</command-args>]
      const rest = text.slice(end).match(/^\s*(?:<command-message>[\s\S]*?<\/command-message>)?\s*(?:<command-args>([\s\S]*?)<\/command-args>)?/);
      if (rest) end += rest[0].length;
      parts.push({ kind: "command", body: [body.trim(), rest?.[1]?.trim()].filter(Boolean).join(" ") });
    }
    last = end;
  }
  pushText(text.slice(last));
  return parts.length ? parts : [{ kind: "text", body: text }];
}
