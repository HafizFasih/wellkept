"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { hold, landed, nextLook, waitingFor, type KeptPage, type ReadInfo, type StoppedDistro } from "@/lib/kept";

export type Updated = { at: number; checking: boolean; failed: boolean };

/** A page's data: the server's last result at once, then the refreshed one when it is ready.
    `busy`: other reasons to look again (e.g. the chat index is still being read). */
export function useKept<T extends { generated_at: number; read: ReadInfo; stopped: StoppedDistro[] }>(page: KeptPage, get: (fresh: boolean) => Promise<T>, busy?: (d: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError["kind"] | null>(null);
  const [updated, setUpdated] = useState<(Updated & { again: boolean; later: boolean }) | null>(null);
  const [waiting, setWaiting] = useState("");
  const shown = useRef<T | null>(null);
  const request = useRef(0); // answers can arrive out of order: only the newest question counts

  const show = useCallback(
    (r: T, how: "show" | "same" | "later") => {
      const later = how === "later";
      if (how !== "same" && !later) {
        shown.current = r;
        setData(r);
      }
      const checking = r.read.refreshing || later;
      const at = later && shown.current ? shown.current.generated_at * 1000 : Date.now() - r.read.age * 1000;
      setUpdated({ at, checking, failed: r.read.failed, again: checking || !!busy?.(r), later });
    },
    [busy],
  );

  // Asked for by you (opening the page, Read again, after a save): always shown.
  const load = useCallback(
    async (fresh?: unknown) => { // a click handler passes its event: only `true` is Read again
      const n = ++request.current;
      setError(null);
      setUpdated((u) => u && { ...u, checking: true, again: false, later: false });
      try {
        const r = await get(fresh === true);
        if (n === request.current) show(r, "show");
      } catch (e) {
        if (n !== request.current) return;
        const kind = e instanceof ApiError ? e.kind : "server";
        if (shown.current && kind === "server") setUpdated((u) => u && { ...u, checking: false, failed: true, again: false, later: false });
        else setError(kind);
      }
    },
    [get, show],
  );

  // In the background: until the refresh is done, and not while you edit or a dialog is open.
  // While a WSL distro is stopped it looks again now and then, so the page fills in when it starts.
  const asleep = !!data?.stopped.length;
  useEffect(() => {
    const look = async () => {
      const n = ++request.current;
      try {
        const r = await get(false);
        if (n !== request.current) return;
        const how = landed(shown.current, r, hold.on());
        // Same report, but other fields can have moved on (the index's progress).
        show(r, how === "same" && busy && !hold.on() ? "show" : how);
      } catch {
        if (n === request.current) setUpdated((u) => u && { ...u, checking: false, failed: true, again: false, later: false });
      }
    };
    const when = nextLook(updated, asleep, hold.on());
    if (when === null) return;
    if (when === "release") return hold.released(look);
    const t = setTimeout(look, when);
    return () => clearTimeout(t);
  }, [updated, asleep, get, show, busy]);

  useEffect(() => {
    if (data || error) return;
    const t = setTimeout(() => api.reading().then((r) => setWaiting(waitingFor(r, page)), () => {}), 250);
    return () => clearTimeout(t);
  }, [data, error, page]);

  return { data, error, load, updated, waiting: data ? "" : waiting };
}
