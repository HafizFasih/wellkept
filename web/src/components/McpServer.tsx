"use client";

import { useState } from "react";
import { about } from "@/lib/describe";
import { costLine, lastLine, SAVES_LITTLE, STAYS, statusLine, statusTone, type Server, type Turn } from "@/lib/mcp";
import { Pager, usePage } from "./Pager";
import { ToolDrawer } from "./ToolDrawer";

const Line = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div className="grid grid-cols-[8.5rem_1fr] gap-3 border-t border-line px-4 py-2.5 text-sm">
    <dt className="text-muted">{label}</dt>
    <dd className="min-w-0 break-words">{children}</dd>
  </div>
);

/** What the chats say about one server: rows for the Details card. */
export function ServerFacts({ s }: { s: Server }) {
  const t = s.tokens;
  const parts = t && [
    t.names > 0 && `the names of ${s.listed} tool${s.listed === 1 ? "" : "s"} ${about(t.names)}`,
    t.instructions > 0 && `its instructions ${about(t.instructions)}`,
    t.loaded > 0 && `tools that are always loaded ${about(t.loaded)}`,
  ].filter(Boolean).join(", ");
  return (
    <>
      <Line label="Status">
        {s.off ? s.off : statusLine(s) ? <span className={statusTone(s)}>{statusLine(s)}</span> : <span className="text-muted">No chat has had it yet</span>}
        {!s.off && s.status && s.seen && <span className="text-muted"> in your last chat that had it, {new Date(s.seen).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}</span>}
        {!s.off && s.status === "login" && <p className="mt-0.5 text-muted">Run /mcp in Claude Code and choose it to log in.</p>}
        {!s.off && s.status === "failed" && <p className="mt-0.5 text-muted">Claude is told about the failure in every chat, which costs a little too.</p>}
        {s.unclear && <p className="mt-0.5 text-muted">Your settings also turn servers off by address or command (deniedMcpServers). wellkept can&apos;t tell whether this is one of them.</p>}
        {s.ignored && <p className="mt-0.5 text-bad">You turned it off, but that doesn&apos;t count. {s.ignored}.</p>}
      </Line>
      {t && (
        <Line label="Tokens per chat">
          {costLine(s) || <span className="text-muted">None while it is off</span>}
          <p className="mt-0.5 text-muted">{s.off ? "Before: " : ""}{parts}.</p>
        </Line>
      )}
      {(s.status || s.calls > 0) && (
        <Line label="Last used">
          {lastLine(s)}
          <span className="text-muted">{s.calls ? `, ${s.calls} call${s.calls === 1 ? "" : "s"}` : ""} in the chats on this computer</span>
        </Line>
      )}
      {(s.from === "claude.ai" || s.why) && <Line label="Turning it off">{s.why ?? STAYS}</Line>}
    </>
  );
}

/** Every tool the last chat listed, the used ones first, each with its own switch. */
export function ServerTools({ s, onTurn }: { s: Server; onTurn: (action: Turn, tool: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null); // the tool in the drawer
  const rows = s.tools.filter((t) => t.name.toLowerCase().includes(q.trim().toLowerCase())).sort((a, b) => b.calls - a.calls || a.name.localeCompare(b.name));
  const pg = usePage(rows, q);
  if (!s.tools.length) return null;
  const at = rows.findIndex((t) => t.name === open);
  const switches = s.tools.some((t) => t.can);
  return (
    <section id="server-tools" className="mt-8 scroll-mt-24">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-muted">Tools <span className="font-mono tabular-nums">{s.tools.length}</span></h2>
        {s.tools.length > 10 && (
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search its tools" aria-label="Search its tools" className="w-56 rounded-lg border border-line bg-surface px-3 py-1.5 text-sm outline-none focus:border-line-strong" />
        )}
      </div>
      {switches && <p className="mb-3 text-sm text-muted">Blocking one tool: {SAVES_LITTLE[0].toLowerCase() + SAVES_LITTLE.slice(1)}. To save tokens, turn the whole server off.</p>}
      <ul className="overflow-hidden rounded-xl border border-line bg-surface">
        {pg.rows.length === 0 && <li className="px-4 py-6 text-center text-sm text-muted">Nothing matches &quot;{q}&quot;.</li>}
        {pg.rows.map((t) => (
          <li key={t.name} className="relative flex min-h-12 items-center gap-3 border-t border-line px-4 py-2 text-sm first:border-t-0 transition-colors duration-150 hover:bg-hover/60">
            <div className="min-w-0 flex-1">
              {/* The whole row opens it; Block stays on top. */}
              <button onClick={() => setOpen(t.name)} aria-haspopup="dialog" title={t.name} className={`block max-w-full truncate text-left font-mono text-[13px] after:absolute after:inset-0 ${t.blocked ? "text-muted line-through" : ""}`}>{t.name}</button>
              {t.blocked && !t.can && <p className="truncate text-xs text-muted">Blocked by the rule {t.blocked}</p>}
            </div>
            <span className={`shrink-0 text-xs text-muted ${t.last ? "" : "max-[760px]:hidden"}`}>{t.last ? `${t.calls}× · ${lastLine({ ...s, last: t.last })}` : s.missed ? "No use found" : "Never used"}</span>
            {t.can && (
              <button onClick={() => onTurn(t.can!, t.name)} aria-label={`${t.can === "block" ? "Block" : "Unblock"} ${t.name}`} className="relative shrink-0 rounded-lg border border-line px-3 py-1 text-muted transition-colors duration-150 hover:border-line-strong hover:text-fg">
                {t.can === "block" ? "Block" : "Unblock"}
              </button>
            )}
          </li>
        ))}
      </ul>
      <Pager {...pg} target="#server-tools" />
      {rows[at] && (
        <ToolDrawer
          s={s}
          tool={rows[at]}
          onMove={(by) => rows[at + by] && setOpen(rows[at + by].name)}
          onTurn={() => {
            setOpen(null);
            onTurn(rows[at].can!, rows[at].name);
          }}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  );
}
