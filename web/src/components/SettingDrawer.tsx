"use client";

import { Drawer } from "@/components/Drawer";
import { CopyLine, Part } from "@/components/ExplainDrawer";
import { HomeTag } from "@/components/HomeTag";
import { guideHref } from "@/lib/guide";
import { GUIDE, toGuide } from "@/lib/tabs";
import { dateOf as date, SETTINGS, show, why, type Field, type WatchEvent, type WatchStart } from "@/lib/watch";
import { sideName } from "@/lib/side";

const SHOWN = 8;
const when = (ts: string) => new Date(ts).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** One setting beside the page: what it is, what it is now, what it was before, how to change it. */
export function SettingDrawer({ field, starts, events, onClose }: { field: Field; starts: WatchStart[]; events: WatchEvent[]; onClose: () => void }) {
  const s = SETTINGS[field];
  const sides = starts.map((h) => h.home);
  const past = events.filter((e) => e.field === field);
  return (
    <Drawer
      onClose={onClose}
      about={field}
      title={<span className="text-[17px] font-medium">{s.label}</span>}
      footer={<a href={guideHref("versions/what-changed")} target={GUIDE} onClick={toGuide} className="text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">Read more in the Guide →</a>}
    >
      <div className="space-y-6 px-5 py-5">
        <p className="text-lg leading-snug">{s.what}</p>
        {field !== "model" && (
          <Part title="New chats start with">
            <ul className="space-y-1">
              {starts.map((h) => (
                <li key={h.home} className="flex items-center gap-2.5">
                  <HomeTag id={h.home} label={sideName(h.home, sides)} />
                  <span>{show(field, h[field])}</span>
                </li>
              ))}
            </ul>
          </Part>
        )}
        <Part title="What changed">
          {past.length ? (
            <ul className="space-y-3">
              {past.slice(0, SHOWN).map((e, k) => (
                <li key={k}>
                  <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                    <span className="font-medium"><Values e={e} /></span>
                    {e.homes.map((h) => <HomeTag key={h} id={h} label={sideName(h, sides)} />)}
                  </p>
                  <p className="mt-0.5 text-sm text-muted">{[date(e.at), why(e)].filter(Boolean).join(". ")}</p>
                  {e.list.map((c, i) => (
                    <p key={i} className="text-sm text-muted">
                      First seen in{" "}
                      <a href={`/chat/?id=${c.chat.id}`} className="text-fg underline decoration-line-strong underline-offset-4 [overflow-wrap:anywhere] hover:decoration-fg">{c.chat.title}</a>
                      {e.list.length > 1 && ` on ${sideName(c.home, sides)}, ${date(c.at)}`}.
                      {c.mixed_until && ` Chats opened before it kept the old value until ${when(c.mixed_until)}.`}
                    </p>
                  ))}
                </li>
              ))}
              {past.length > SHOWN && <li className="text-sm text-muted">{past.length - SHOWN} earlier ones are in the list on the page.</li>}
            </ul>
          ) : (
            <p>Nothing, in the chats you still have.</p>
          )}
        </Part>
        {s.how && (
          <Part title="How to change it">
            <p>{s.how}</p>
            <CopyLine text={s.copy} />
          </Part>
        )}
      </div>
    </Drawer>
  );
}

/** "Opus 5.5 → Opus 5.6". Without the old one when the two sides had different ones. */
export const Values = ({ e }: { e: WatchEvent }) => (
  <>{e.from === null ? "updated to " : <>{show(e.field, e.from)} <span aria-label="to">→</span> </>}{show(e.field, e.to)}</>
);
