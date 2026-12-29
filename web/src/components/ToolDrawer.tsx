"use client";

import { useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { about } from "@/lib/describe";
import { inputType, lastLine, type Server, type Tool, type ToolInfo } from "@/lib/mcp";
import { Drawer } from "./Drawer";
import { HomeTag } from "./HomeTag";
import { toast } from "./Toast";
import { TextSkeleton } from "@/components/Skeleton";

const day = (ts: string) => new Date(ts).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="border-t border-line px-5 py-4 first:border-t-0">
    <h3 className="mb-1.5 text-sm text-muted">{title}</h3>
    {children}
  </section>
);

/** One tool of an MCP server, from the right: what it does, what it takes, where it was used. */
export function ToolDrawer({ s, tool, onMove, onTurn, onClose }: { s: Server; tool: Tool; onMove: (by: 1 | -1) => void; onTurn: () => void; onClose: () => void }) {
  const [info, setInfo] = useState<ToolInfo | null>(null);
  const [failed, setFailed] = useState(false);
  const [whole, setWhole] = useState(false);

  useEffect(() => {
    let live = true;
    setInfo(null);
    setFailed(false);
    setWhole(false);
    api.mcpTool(s.home, s.key, tool.name).then((r) => live && setInfo(r), () => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [s.home, s.key, tool.name]);

  const text = info?.description;
  const long = !!text && (text.length > 420 || text.split("\n").length > 7);
  return (
    <Drawer
      about={`${s.home} ${s.key} ${tool.name}`}
      onArrow={onMove}
      onClose={onClose}
      title={<span className={`break-words font-mono text-[15px] font-medium ${tool.blocked ? "text-muted line-through" : ""}`}>{tool.name}</span>}
      sub={
        <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">
          <HomeTag id={s.home} />
          {s.name}
        </p>
      }
      footer={tool.can && <button onClick={onTurn} className="rounded-lg border border-line px-4 py-2 text-sm hover:border-line-strong hover:bg-hover">{tool.can === "block" ? "Block this tool" : "Unblock this tool"}</button>}
    >
      {failed ? (
        <p className="px-5 py-6 text-muted">wellkept couldn&apos;t read this. Close it and try again.</p>
      ) : !info ? (
        <TextSkeleton lines={4} className="p-5" />
      ) : (
        <>
          {tool.blocked && <Part title="Blocked">Claude can&apos;t use it: the rule <span className="break-all font-mono text-[13px]">{tool.blocked}</span></Part>}
          {text ? (
            <Part title="What it does">
              <p className={`whitespace-pre-line break-words ${long && !whole ? "line-clamp-6" : ""}`}>{text}</p>
              {long && <button onClick={() => setWhole(!whole)} aria-expanded={whole} className="mt-1.5 text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">{whole ? "Show less" : "Show all"}</button>}
              <p className="mt-2 text-xs text-muted">The server&apos;s own words, from a chat of {day(info.seen!)}.</p>
            </Part>
          ) : (
            <Part title="What it does">
              <p>No description in your chats yet.</p>
              <p className="mt-1 text-sm text-muted">Claude Code only gives Claude this tool&apos;s name until it needs the tool.</p>
            </Part>
          )}
          {text && (
            <Part title="What Claude fills in">
              {info.inputs.length ? (
                <ul className="space-y-3">
                  {info.inputs.map((i) => (
                    <li key={i.name}>
                      <p className="flex flex-wrap items-baseline gap-x-2.5">
                        <span className="break-all font-mono text-[13px] font-medium">{i.name}</span>
                        <span className="text-sm text-muted">{[inputType(i), i.required && "required"].filter(Boolean).join(", ")}</span>
                      </p>
                      {i.description && <p className="whitespace-pre-line break-words text-sm text-muted">{i.description}</p>}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>Nothing. It runs as it is.</p>
              )}
            </Part>
          )}
          <Part title="Used">
            <p>{tool.last ? `${tool.calls}×, last ${lastLine({ ...s, last: tool.last })}` : s.missed ? "No use found. Some chats couldn't be read." : "Never, in the chats on this computer"}</p>
            {info.chats.length > 0 && (
              <ul className="-mx-3 mt-1.5 text-sm">
                {info.chats.map((c) => (
                  <li key={c.chat}>
                    <a href={c.message ? `/chat/?msg=${c.message}` : `/chat/?id=${c.chat}`} title={c.message ? "Open the chat at this call" : "Open the chat"} className="flex items-baseline gap-3 rounded-lg px-3 py-1.5 hover:bg-hover">
                      <span className="min-w-0 flex-1 truncate">{c.title || "Untitled chat"}</span>
                      <span className="shrink-0 text-xs text-muted">{c.calls > 1 && `${c.calls}× · `}{day(c.last)}</span>
                    </a>
                  </li>
                ))}
                {info.more > 0 && <li className="px-3 py-1.5 text-muted">and {info.more} older {info.more === 1 ? "chat" : "chats"}</li>}
              </ul>
            )}
          </Part>
          {info.tokens !== null && <Part title="Size">{about(info.tokens)} tokens while it is loaded in a chat</Part>}
          <Part title="Full name">
            <p className="flex items-start gap-3">
              <span className="min-w-0 flex-1 break-all font-mono text-[13px] leading-6">{info.full}</span>
              <button onClick={() => navigator.clipboard.writeText(info.full).then(() => toast("Copied.", "info"), () => toast("Couldn't copy. Select the text instead."))} className="shrink-0 rounded-lg border border-line px-3 py-1 text-sm text-muted hover:border-line-strong hover:text-fg">Copy</button>
            </p>
          </Part>
        </>
      )}
    </Drawer>
  );
}
