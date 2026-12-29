"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, ERRORS, type OwnSettings } from "@/lib/api";
import { POPUPS, type PopupKind, type PopupSetting } from "@/lib/live";
import { sizeName } from "@/lib/retention";
import { CHOICES } from "@/lib/theme";
import { useTheme } from "@/lib/useTheme";
import { PopupSender } from "@/components/PopupSender";
import { PopupRow } from "@/components/PopupRow";
import { UpdateSwitch } from "@/components/UpdateSwitch";
import { Rail } from "@/components/Rail";
import { toast } from "@/components/Toast";
import { PageSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";

// wellkept's own settings. They are saved at once (switching back is the undo); only the popups' name, which is
// a registry key, asks first. Claude Code's settings are in the Inventory.

const PARTS: { id: keyof OwnSettings["data"]["parts"]; label: string; href?: string }[] = [
  { id: "index", label: "Search index" },
  { id: "archive", label: "Chats you keep forever", href: "/retention/" },
  { id: "claude-ai", label: "Chats imported from claude.ai", href: "/chats/" },
  { id: "trash", label: "Trash", href: "/trash/" },
];
const COMMANDS = [
  { label: "Stop wellkept", text: "wellkept stop" },
  { label: "Remove wellkept", text: "wellkept uninstall" },
];
const small = "shrink-0 rounded-lg border border-line px-3 py-1 text-sm text-muted hover:border-line-strong hover:text-fg";

const Group = ({ title, children }: { title: string; children: ReactNode }) => (
  <section aria-label={title} className="mt-10">
    <h2 className="font-display text-xl font-bold tracking-[-0.01em]">{title}</h2>
    <div className="mt-3 divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface text-sm">{children}</div>
  </section>
);
/** `beside`: small enough to stay next to its words on a phone too. */
const Row = ({ label, about, beside, children }: { label: ReactNode; about?: string; beside?: boolean; children?: ReactNode }) => (
  <div className={`flex items-center gap-x-4 gap-y-2 px-4 py-3 ${beside ? "" : "flex-wrap"}`}>
    <div className={`min-w-0 flex-1 ${beside ? "" : "basis-52"}`}>
      <p>{label}</p>
      {about && <p className="mt-0.5 text-[13px] text-muted">{about}</p>}
    </div>
    {children}
  </div>
);

export default function SettingsPage() {
  const [s, setS] = useState<OwnSettings | null>(null);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const theme = useTheme();

  const load = useCallback(async () => {
    setError(null);
    try {
      setS(await api.settings());
    } catch (e) {
      setError(e instanceof ApiError ? e.kind : "server");
    }
  }, []);
  useEffect(() => {
    load().then(() => api.ping().catch(() => {}));
  }, [load]);

  const changed = (kind: PopupKind, now: Partial<PopupSetting>) => setS((x) => x && { ...x, popup: { ...x.popup, [kind]: { ...x.popup[kind], ...now } } });
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => toast("Copied.", "info"), () => toast("Couldn't copy. Select the text instead."));

  return (
    <div className="flex">
      <Rail active="settings" />
      <div className="min-w-0 flex-1">
        <TopBar section="Settings" onReload={load} />
        <main className="mx-auto max-w-6xl px-6 pb-24 pt-10">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
            </div>
          ) : !s ? (
            <div className="max-w-3xl"><PageSkeleton cells={1} /></div>
          ) : (
            <div className="max-w-3xl">
              <h1 className="font-display text-[clamp(2.25rem,5vw,3.75rem)] font-extrabold leading-[1.02] tracking-[-0.035em]">Settings</h1>
              <p className="mt-4 text-lg text-muted">
                These are wellkept&apos;s own settings. Claude Code&apos;s are in the Inventory, under <a href="/inventory/?section=settings" className="underline decoration-line-strong underline-offset-4 hover:text-fg">Settings files</a>.
              </p>

              <Group title="Notifications">
                {!s.popups ? (
                  <Row label="wellkept can't show popups on this system" about="They work on Windows and in WSL. The bell at the top shows the same chats." />
                ) : s.windows ? (
                  <>
                    <Row label="Popups come from wellkept on Windows" about="It runs there too, so this one stays quiet and nothing comes twice. Change these settings there. Only the popup below comes from here: each side knows only the chats you pinned in it." />
                    {POPUPS.flatMap((g) => g.popups).filter((p) => p.kind === "pinned").map((p) => <PopupRow key={p.kind} popup={p} now={s.popup[p.kind]} onChange={(now) => changed(p.kind, now)} />)}
                  </>
                ) : (
                  <>
                    {POPUPS.map((g) => (
                      <div key={g.title} role="group" aria-label={g.title} className="divide-y divide-line">
                        <h3 className="bg-bg/50 px-4 py-2 text-[13px] text-muted">{g.title}</h3>
                        {g.popups.map((p) => <PopupRow key={p.kind} popup={p} now={s.popup[p.kind]} onChange={(now) => changed(p.kind, now)} />)}
                      </div>
                    ))}
                    <PopupSender />
                  </>
                )}
              </Group>

              <Group title="Look">
                <Row label="Theme">
                  <div role="radiogroup" aria-label="Theme" className="flex rounded-lg border border-line bg-bg p-0.5">
                    {CHOICES.map(([id, label]) => (
                      <button key={id} role="radio" aria-checked={theme.choice === id} onClick={() => theme.choose(id)} className={`whitespace-nowrap rounded-md px-3 py-1 transition-colors max-sm:px-2 duration-150 ${theme.choice === id ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
                        {label}
                      </button>
                    ))}
                  </div>
                </Row>
              </Group>

              <Group title="New versions">
                <UpdateSwitch version={s.version} />
              </Group>

              <Group title="Your data">
                <Row label={<><span className="font-mono text-[13px]">~/.wellkept</span> holds {sizeName(s.data.total)}</>} about="Everything wellkept keeps, on this computer only.">
                  <button onClick={() => api.revealOwn().catch(() => toast("Couldn't open the folder."))} className={small}>Show in folder</button>
                </Row>
                {PARTS.filter((p) => s.data.parts[p.id]).map((p) => (
                  <Row beside key={p.id} label={p.href ? <a href={p.href} className="underline decoration-line-strong underline-offset-4">{p.label}</a> : p.label}>
                    <span className="shrink-0 tabular-nums text-muted">{sizeName(s.data.parts[p.id])}</span>
                  </Row>
                ))}
              </Group>

              <Group title="About">
                <Row label={`wellkept ${s.version}, running on ${s.system}`} />
                {COMMANDS.map((c) => (
                  <Row key={c.text} label={c.label}>
                    <code className="font-mono text-[13px] text-muted">{c.text}</code>
                    <button onClick={() => copy(c.text)} aria-label={`Copy ${c.text}`} className={small}>Copy</button>
                  </Row>
                ))}
              </Group>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
