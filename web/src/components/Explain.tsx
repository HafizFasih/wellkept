"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import { ExplainDrawer } from "@/components/ExplainDrawer";
import { ASKED, guideHref, type Explained } from "@/lib/guide";

type About = keyof typeof ASKED;
const Texts = createContext<Partial<Record<About, Explained>>>({});

/** The layout reads the texts from the Guide while the dashboard is built. */
export const ExplainTexts = ({ texts, children }: { texts: Record<string, Explained>; children: ReactNode }) => <Texts.Provider value={texts}>{children}</Texts.Provider>;

export const ASK = "text-muted underline decoration-line-strong underline-offset-4 hover:text-fg";

/** "What is memory?": a quiet link that opens the short answer beside the page. */
export function Explain({ about, className = "mt-3 block text-sm" }: { about: About; className?: string }) {
  const text = useContext(Texts)[about];
  const [open, setOpen] = useState(false);
  if (!text) return null;
  return (
    <>
      <button onClick={() => setOpen(true)} aria-haspopup="dialog" className={`${ASK} ${className}`}>{text.title}</button>
      {open && <ExplainDrawer text={text} guide={guideHref(ASKED[about])} onClose={() => setOpen(false)} />}
    </>
  );
}
