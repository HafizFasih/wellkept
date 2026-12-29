"use client";

import { useRef, useState, type MouseEvent, type ReactNode } from "react";
import { DASHBOARD, showTab } from "@/lib/tabs";
import { toast } from "../Toast";

const look = "inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-line-strong bg-surface px-3 py-1.5 text-sm hover:border-fg";

function useCopy() {
  const [copied, setCopied] = useState(false);
  const copy = (text: string) =>
    navigator.clipboard.writeText(text).then(
      () => (setCopied(true), setTimeout(() => setCopied(false), 1500)),
      () => toast("The browser didn't allow copying."),
    );
  return { copied, copy };
}

const CopyIcon = () => (
  <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden>
    <path d="M9 9h11v11H9zM5 15H4V4h11v1" />
  </svg>
);

export function CopyPage({ text }: { text: string }) {
  const { copied, copy } = useCopy();
  return (
    <button onClick={() => copy(text)} title="Copy this page as Markdown" className={look}>
      <CopyIcon />
      <span aria-live="polite">{copied ? "Copied" : "Copy page"}</span>
    </button>
  );
}

export function CodeBlock({ children }: { children?: ReactNode }) {
  const pre = useRef<HTMLPreElement>(null);
  const { copied, copy } = useCopy();
  return (
    <div className="docs-code relative">
      <pre ref={pre}>{children}</pre>
      <span className="docs-copy">
        <button onClick={() => copy(pre.current!.innerText.trimEnd())} className="block rounded-md border border-line bg-surface px-2 py-1 text-xs text-muted hover:text-fg">
          <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
        </button>
      </span>
    </div>
  );
}

/** Shows a page of the dashboard, in its own tab when that is open. The browser finds that tab only from a
 * Guide the dashboard opened, and only such a tab was given the key (sessionStorage goes along). */
export function OpenDashboard({ href = "/", className = look, children }: { href?: string; className?: string; children: ReactNode }) {
  const go = (e: MouseEvent) => {
    e.preventDefault();
    if (sessionStorage.getItem("wk_token")) showTab(href, DASHBOARD);
    else toast("Run wellkept open in your terminal. This tab can't reach your dashboard.", "info");
  };
  return (
    <a href={href} onClick={go} className={className}>
      {children}
    </a>
  );
}
