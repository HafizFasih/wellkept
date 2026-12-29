"use client";

import { useEffect, useState } from "react";
import { Drawer } from "@/components/Drawer";
import { HomeTag } from "@/components/HomeTag";
import { api, type MovedProject } from "@/lib/api";
import { goneLine, leftOf, sortGone, type Gone } from "@/lib/gone";

const LINK = "text-muted underline decoration-line-strong underline-offset-4 hover:text-fg";

/** What the "old project folders are gone" line opens. Only looks: the names are in ~/.claude.json. */
export function GoneProjects({ list, onClose }: { list: Gone[]; onClose: () => void }) {
  const [all, setAll] = useState(false);
  const [moved, setMoved] = useState<MovedProject[]>([]); // an extra, a moment later
  useEffect(() => {
    let over = false;
    api.moved().then((r) => !over && setMoved(r.moved), () => {});
    return () => void (over = true);
  }, []);
  const { left, bare } = sortGone(list);
  const same = (p: string) => p.replace(/[\\/]+/g, "/").toLowerCase();
  const row = (g: Gone) => {
    const to = moved.find((m) => m.home === g.home && same(m.old) === same(g.project));
    return (
      <li key={g.home + g.project} className="flex items-start gap-3 border-t border-line px-5 py-2.5 first:border-t-0">
        <span className="w-16 shrink-0 pt-0.5"><HomeTag id={g.home} label={g.home === "windows" ? "Windows" : "WSL"} /></span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{g.project.split(/[\\/]/).filter(Boolean).pop()}</span>
          <span title={g.project} className="block break-all font-mono text-xs text-muted">{g.project}</span>
          {(leftOf(g) || to) && (
            <span className="mt-1 block">
              {leftOf(g)}
              {to && <>{leftOf(g) && " · "}<a href="/memory/" title={`Found at ${to.new}`} className={LINK}>Moved? See Memory</a></>}
            </span>
          )}
        </span>
      </li>
    );
  };
  return (
    <Drawer onClose={onClose} title={<span className="text-[17px] font-medium">Old project folders</span>} sub={<p className="mt-1 text-sm text-muted">{goneLine(list.length)} Nothing is broken.</p>}>
      <p className="px-5 py-4 text-sm text-muted">
        Claude Code keeps the name of every folder it was opened in, also after you move or delete it. wellkept only shows them: the names are in ~/.claude.json, which also holds your Claude login, so it doesn&apos;t change that file.
      </p>
      <ul className="border-t border-line text-sm">
        {left.map(row)}
        {bare.length > 0 && (
          // Closed: the last line. Open: the heading of what follows, and it stays in view, so Hide is always there.
          <li className={`flex items-baseline justify-between gap-3 border-t border-line px-5 py-2.5 text-muted first:border-t-0 ${all ? "sticky top-0 bg-bg" : ""}`}>
            <span>{all ? <><span className="font-medium text-fg">Only the name is left</span> {bare.length}</> : `${bare.length} ${left.length ? "more " : ""}where only the name is left`}</span>
            <button onClick={() => setAll(!all)} aria-expanded={all} className={LINK}>{all ? "Hide" : "Show all"}</button>
          </li>
        )}
        {all && bare.map(row)}
      </ul>
    </Drawer>
  );
}
