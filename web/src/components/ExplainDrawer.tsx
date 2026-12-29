"use client";

import type { ReactNode } from "react";
import { Drawer } from "@/components/Drawer";
import { toast } from "@/components/Toast";
import type { Explained } from "@/lib/guide";
import { GUIDE, toGuide } from "@/lib/tabs";

/** `like this` in a text is code. */
const Text = ({ children }: { children: string }) => <>{children.split("`").map((t, k) => (k % 2 ? <code key={k} className="font-mono text-[0.92em]">{t}</code> : t))}</>;

export const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section>
    <h3 className="text-sm font-medium text-muted">{title}</h3>
    <div className="mt-1">{children}</div>
  </section>
);

/** One line to paste somewhere, with its Copy button. */
export const CopyLine = ({ text }: { text: string }) => (
  <p className="mt-3 flex items-start gap-3 rounded-lg border border-line bg-bg px-3 py-2.5">
    <span className="min-w-0 flex-1 py-[3px] font-mono text-[13px] leading-6 [overflow-wrap:anywhere]">{text}</span>
    <button onClick={() => navigator.clipboard.writeText(text).then(() => toast("Copied.", "info"), () => toast("Couldn't copy. Select the text instead."))} className="shrink-0 rounded-lg border border-line px-3 py-1 text-sm text-muted hover:border-line-strong hover:text-fg">Copy</button>
  </p>
);

/** What a section's word means, for someone who has never heard it. The text comes from the section's Guide page. */
export function ExplainDrawer({ text, guide, onClose }: { text: Explained; guide: string; onClose: () => void }) {
  return (
    <Drawer
      onClose={onClose}
      title={<span className="text-[17px] font-medium">{text.title}</span>}
      footer={<a href={guide} target={GUIDE} onClick={toGuide} className="text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">Read more in the Guide →</a>}
    >
      <div className="space-y-6 px-5 py-5">
        <p className="text-lg leading-snug"><Text>{text.what}</Text></p>
        <Part title="Example"><Text>{text.example}</Text></Part>
        <Part title="Good to know"><Text>{text.know}</Text></Part>
        <Part title={text.how}>
          <p><Text>{text.steps}</Text></p>
          {text.copy && <CopyLine text={text.copy} />}
        </Part>
      </div>
    </Drawer>
  );
}
