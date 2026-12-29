"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { prepare, safeHref } from "@/lib/markdown";

// Chat and memory text rendered as Markdown, safely:
// - raw HTML is shown as text, never rendered (the text is untrusted);
// - images are never loaded (that would be a network request): they show as text;
// - only web/mail links are clickable, and they open in a new tab without a referrer;
// - box-drawn tables (how Claude Code saves tables) stay in a monospace, scrollable block.

type Node = { type: string; value?: string; children?: Node[] };

// remark plugin: turn raw HTML nodes into plain text.
function htmlAsText() {
  const walk = (n: Node) => {
    if (n.type === "html") n.type = "text";
    n.children?.forEach(walk);
  };
  return (tree: Node) => walk(tree);
}

export function Markdown({ text, onNote, noteExists }: { text: string; onNote?: (target: string) => void; noteExists?: (target: string) => boolean }) {
  const components: Components = {
    a({ href, children }) {
      const h = safeHref(href);
      if (h?.startsWith("#wk-note:")) {
        const target = decodeURIComponent(h.slice("#wk-note:".length));
        return onNote && noteExists?.(target) ? (
          <button type="button" onClick={() => onNote(target)} className="text-accent underline decoration-accent/40 underline-offset-4 hover:decoration-accent">
            {children}
          </button>
        ) : (
          <span className="text-muted" title="Not written yet">
            {children}
          </span>
        );
      }
      if (!h) return <span>{children}</span>;
      return (
        <a href={h} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
          {children}
        </a>
      );
    },
    img({ alt, src }) {
      return (
        <span className="text-muted" title={typeof src === "string" ? src : undefined}>
          [image{alt ? `: ${alt}` : ""}]
        </span>
      );
    },
    table({ children }) {
      return (
        <div className="md-table">
          <table>{children}</table>
        </div>
      );
    },
  };
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm, htmlAsText]} components={components}>
        {prepare(text, { wikiLinks: !!onNote })}
      </ReactMarkdown>
    </div>
  );
}
