"use client";

import { useRef, useState } from "react";
import { api, Refused } from "@/lib/api";
import { afterLabel, SOUNDS, wavProblem, type POPUPS, type PopupSetting, type Sound } from "@/lib/live";

// One popup on the Settings page: its switch, its sound (which opens the choices) and, for some, a time.

type Props = { popup: (typeof POPUPS)[0]["popups"][0]; now: PopupSetting; onChange: (now: Partial<PopupSetting>) => void };

const small = "rounded-md px-2 py-1 text-xs text-muted transition-colors duration-150 hover:bg-line/60 hover:text-fg";

export function PopupRow({ popup: { kind, label, about, after }, now, onChange }: Props) {
  const { on, sound, yours } = now;
  const [open, setOpen] = useState(false);
  const [playing, setPlaying] = useState<Sound | null>(null);
  const [problem, setProblem] = useState(""); // shown here: a toast would cover these rows
  const picker = useRef<HTMLInputElement>(null);

  const saved = async (work: Promise<Partial<PopupSetting>>, more: Partial<PopupSetting> = {}) => {
    setProblem("");
    try {
      onChange({ ...(await work), ...more });
    } catch (e) {
      setProblem(e instanceof Refused ? e.detail : "Couldn't save that.");
    }
  };
  const choose = (s: Sound) => (s === "yours" && !yours ? picker.current?.click() : saved(api.popupSound(kind, s)));
  const upload = (f: File | undefined) => {
    if (!f) return;
    const why = wavProblem(f);
    if (why) setProblem(why);
    else saved(api.ownSound(kind, f), { yours: true });
  };
  const play = async (s: Sound) => {
    setProblem("");
    setPlaying(s);
    try {
      if (!(await api.playSound(kind, s)).played) setProblem("Windows couldn't play that sound.");
    } catch {
      setProblem("Couldn't play that sound.");
    }
    setPlaying(null);
  };
  const example = async () => {
    setProblem("");
    try {
      if (!(await api.popupExample(kind)).shown) setProblem("This system can't show popups.");
    } catch {
      setProblem("Couldn't show it.");
    }
  };

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
        <div className="min-w-0 flex-1">
          <p id={`popup-${kind}`}>{label}</p>
          {typeof about === "string" ? (
            <p className="mt-0.5 text-[13px] text-muted">{about}</p>
          ) : (
            <p className="mt-0.5 text-[13px] leading-6 text-muted">
              {about[0]}{" "}
              <select value={now.after ?? ""} aria-label={`${label}: ${about[0]}`} onChange={(e) => saved(api.popupAfter(kind, Number(e.target.value)))} className="rounded-md border border-line bg-bg px-1 py-0.5 text-fg hover:border-line-strong">
                {after?.map((n) => <option key={n} value={n}>{afterLabel(n)}</option>)}
              </select>{" "}
              {about[1]}
            </p>
          )}
        </div>
        <button onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Sound for ${label}: ${SOUNDS.find(([id]) => id === sound)?.[1]}`} className="order-3 -ml-2 flex items-center gap-1.5 rounded-lg px-2 py-1 text-muted transition-colors duration-150 hover:bg-hover hover:text-fg sm:order-none sm:ml-0">
          {SOUNDS.find(([id]) => id === sound)?.[1]}
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={`transition-transform duration-150 ${open ? "rotate-180" : ""}`}>
            <path d="M6 9l6 6 6-6" />
          </svg>
        </button>
        <span aria-hidden className="order-2 basis-full sm:hidden" />
        <button role="switch" aria-checked={on} aria-labelledby={`popup-${kind}`} onClick={() => saved(api.popup(kind, !on), { on: !on })} className={`relative order-1 h-6 w-11 shrink-0 rounded-full border transition-colors duration-150 sm:order-none ${on ? "border-accent bg-accent" : "border-line-strong bg-bg"}`}>
          <span aria-hidden className={`absolute left-0.5 top-1/2 size-4.5 -translate-y-1/2 rounded-full transition-[translate,background-color] duration-150 motion-reduce:transition-none ${on ? "translate-x-5 bg-bg" : "bg-muted"}`} />
        </button>
      </div>
      {open && (
        <div role="radiogroup" aria-label={`Sound for ${label}`} className="px-2 pb-2">
          {SOUNDS.map(([id, label]) => {
            const empty = id === "yours" && !yours;
            return (
              <div key={id} className="flex h-9 items-center rounded-lg pr-1 transition-colors duration-150 hover:bg-hover">
                <button role="radio" aria-checked={sound === id} onClick={() => choose(id)} className="flex h-full min-w-0 grow items-center gap-3 rounded-lg px-2 text-left text-sm">
                  <span aria-hidden="true" className={`grid size-4 shrink-0 place-items-center rounded-full border ${sound === id ? "border-accent" : "border-line-strong"}`}>
                    {sound === id && <span className="size-2 rounded-full bg-accent" />}
                  </span>
                  <span className={sound === id ? "font-medium" : ""}>
                    {label}
                    {empty && "…"}
                  </span>
                  {empty && <span className="ml-auto truncate pr-1 text-xs text-muted">.wav, <span className="max-sm:hidden">up to 5 MB, </span>first 5 s</span>}
                </button>
                {id === "yours" && yours && (
                  <>
                    <button onClick={() => picker.current?.click()} title="Choose another .wav, up to 5 MB. The first 5 seconds play." className={small}>
                      Replace
                    </button>
                    <button onClick={() => saved(api.removeOwnSound(kind), { yours: false })} title="Deletes wellkept's copy and goes back to the usual sound. Your own file stays." className={small}>
                      Remove
                    </button>
                  </>
                )}
                {id !== "off" && !empty && (
                  <button
                    onClick={() => play(id)}
                    disabled={playing !== null}
                    aria-label={`Play ${label}`}
                    title="Play"
                    className={`grid size-7 shrink-0 place-items-center rounded-md transition-colors duration-150 hover:bg-line/60 hover:text-fg ${playing === id ? "text-accent" : "text-muted"}`}
                  >
                    <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor" aria-hidden="true">
                      <path d="M1.5 0.5v9l8-4.5z" />
                    </svg>
                  </button>
                )}
              </div>
            );
          })}
          <button onClick={example} className="mt-1 rounded-lg px-2 py-1.5 text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">Show an example</button>
        </div>
      )}
      {problem && (
        <p role="alert" className="px-4 pb-2 text-[13px] text-bad">
          {problem}
        </p>
      )}
      <input
        ref={picker}
        type="file"
        accept=".wav,audio/wav"
        hidden
        onChange={(e) => {
          upload(e.target.files?.[0]);
          e.target.value = ""; // so the same file can be chosen again
        }}
      />
    </div>
  );
}
