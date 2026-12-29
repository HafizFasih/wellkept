"use client";

import { useEffect, useState } from "react";
import { UpdateActions } from "@/components/UpdateActions";
import { api, Refused } from "@/lib/api";
import { updateLine, type Updates } from "@/lib/updates";

// The switch on the Settings page. Off until the user wants it: it is the only thing that uses the internet.

export function UpdateSwitch({ version }: { version: string }) {
  const [now, setNow] = useState<Updates | null>(null);
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    api.updates().then(setNow, () => setProblem("Couldn't read this setting."));
  }, []);
  const on = !!now?.on;
  const flip = async () => {
    setProblem("");
    setAsking(!on);
    try {
      setNow(await api.setUpdates(!on));
    } catch (e) {
      setProblem(e instanceof Refused ? e.detail : "Couldn't save that.");
    }
    setAsking(false);
  };
  const said = problem || (asking ? "Asking pypi.org…" : now ? updateLine(now, version, Date.now()) : "");

  return (
    <div className="px-4 py-3">
      <div className="flex items-center gap-x-4">
        <div className="min-w-0 flex-1">
          <p id="updates">Look for a new wellkept once a day</p>
          <p className="mt-0.5 text-[13px] text-muted">Asks pypi.org which version is the newest. Nothing about you or your chats is sent.</p>
        </div>
        <button role="switch" aria-checked={on} aria-labelledby="updates" disabled={!now || asking} onClick={flip} className={`relative h-6 w-11 shrink-0 rounded-full border transition-colors duration-150 ${on ? "border-accent bg-accent" : "border-line-strong bg-bg"}`}>
          <span aria-hidden className={`absolute left-0.5 top-1/2 size-4.5 -translate-y-1/2 rounded-full transition-[translate,background-color] duration-150 motion-reduce:transition-none ${on ? "translate-x-5 bg-bg" : "bg-muted"}`} />
        </button>
      </div>
      <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {said && <p className={`mt-2 min-w-0 flex-1 basis-52 text-[13px] ${problem ? "text-bad" : now?.newer ? "" : "text-muted"}`}>{said}</p>}
        {!asking && now?.newer && <span className="mt-2"><UpdateActions version={now.newer} /></span>}
      </div>
    </div>
  );
}
