import { Children, isValidElement, type ComponentProps, type ReactNode } from "react";
import { asset, guideLink, idOf } from "@/lib/guide";
import { CodeBlock } from "./Buttons";
import { Tab, Tabs } from "./Tabs";

// The Mintlify components our pages use, drawn by us. A page that uses another one fails its test.

const words = (n: ReactNode): string => Children.toArray(n).map((c) => (isValidElement<{ children?: ReactNode }>(c) ? words(c.props.children) : String(c))).join("");

function Card({ title, href, children }: { title: string; href?: string; children: ReactNode }) {
  const box = "rounded-xl border border-line bg-surface px-5 py-4";
  const inside = (
    <>
      <p className="docs-card-title">{title}</p>
      <div className="docs-card-text">{children}</div>
    </>
  );
  const to = guideLink(href);
  return to ? <a href={to} className={`${box} docs-card transition-colors duration-150 hover:border-accent`}>{inside}</a> : <div className={box}>{inside}</div>;
}

const TONES = {
  Note: { box: "border-work/35 bg-work/8", icon: "text-work", d: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8v.01" },
  Tip: { box: "border-ok/35 bg-ok/8", icon: "text-ok", d: "M12 3a6 6 0 0 0-4 10.5c.7.8 1 1.5 1 2.5h6c0-1 .3-1.7 1-2.5A6 6 0 0 0 12 3zM10 20h4" },
  Warning: { box: "border-warn/45 bg-warn/10", icon: "text-warn", d: "M12 4 2.5 20h19zM12 10v4M12 17v.01" },
};
const callout = (kind: keyof typeof TONES) =>
  function Callout({ title, children }: { title?: string; children: ReactNode }) {
    const t = TONES[kind];
    return (
      <aside className={`docs-callout flex gap-3 rounded-xl border px-4 py-3.5 ${t.box}`}>
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`mt-[3px] shrink-0 ${t.icon}`}>
          <path d={t.d} />
        </svg>
        <div className="min-w-0 flex-1">
          <p className="font-medium">{title ?? kind}</p>
          {children}
        </div>
      </aside>
    );
  };

export const blocks = {
  Card,
  Columns: ({ cols = 2, children }: { cols?: number; children: ReactNode }) => (
    <div className={`docs-columns grid gap-4 ${cols === 3 ? "min-[700px]:grid-cols-3" : "min-[560px]:grid-cols-2"}`}>{children}</div>
  ),
  Steps: ({ children }: { children: ReactNode }) => <ol className="docs-steps">{children}</ol>,
  Step: ({ title, children }: { title: string; children: ReactNode }) => (
    <li>
      <p className="docs-step-title">{title}</p>
      {children}
    </li>
  ),
  Tabs,
  Tab,
  Note: callout("Note"),
  Tip: callout("Tip"),
  Warning: callout("Warning"),
  h2: ({ children }: { children?: ReactNode }) => {
    const id = idOf(words(children));
    return (
      <h2 id={id}>
        <a href={`#${id}`} className="docs-anchor">
          {children}
        </a>
      </h2>
    );
  },
  a: ({ href, children }: ComponentProps<"a">) => {
    const own = guideLink(href);
    return own ? (
      <a href={own}>{children}</a>
    ) : (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    );
  },
  // eslint-disable-next-line @next/next/no-img-element
  img: ({ src, alt }: ComponentProps<"img">) => <img src={asset(String(src))} alt={alt} />,
  pre: CodeBlock,
  table: ({ children }: { children?: ReactNode }) => (
    <div className="md-table">
      <table>{children}</table>
    </div>
  ),
};
