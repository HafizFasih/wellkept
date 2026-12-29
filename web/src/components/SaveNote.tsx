"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, Refused, type ChatSession, type NotePreview, type Warning } from "@/lib/api";
import { shortPath } from "@/lib/describe";
import { fromSelection, MAX_LINE, placeTip } from "@/lib/note";
import { ChangeDialog, Diff } from "./ChangeDialog";
import { UndoBar, type Done } from "./ItemView";

// A decision from a chat becomes a memory note. Claude is only ever sent the note's
// line in MEMORY.md (measured), so the dialog asks for that line first.

const NONE: Warning[] = [];
const field = "mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm focus:border-accent focus:outline-none";

const SIZE = { w: 116, h: 32 };

/** Where the button goes for text selected in the chat: at its end, inside the part of it you can see. */
function tipFor(area: HTMLElement | null): { x: number; y: number } | null {
  const sel = getSelection();
  if (!area || !sel || sel.isCollapsed || !sel.toString().trim() || !area.contains(sel.anchorNode)) return null;
  const end = [...sel.getRangeAt(0).getClientRects()].filter((r) => r.width > 1 && r.height > 1).at(-1);
  if (!end) return null;
  const { left, right } = area.getBoundingClientRect();
  let top = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0;
  let bottom = innerHeight;
  // Text in a box that scrolls by itself (a summary, a long step): stay inside that box.
  for (let el = sel.anchorNode!.parentElement; el && el !== area; el = el.parentElement) {
    if (el.scrollHeight <= el.clientHeight || !/auto|scroll/.test(getComputedStyle(el).overflowY)) continue;
    const r = el.getBoundingClientRect();
    top = Math.max(top, r.top);
    bottom = Math.min(bottom, r.bottom);
  }
  return placeTip(end, { left, right, top, bottom }, SIZE);
}

const Start = createContext<() => void>(() => {});

/** Opens the same dialog without a selection, to type a note yourself. */
export function SaveNoteLink({ className }: { className: string }) {
  const start = useContext(Start);
  return (
    // Pressing the button must not clear the selection.
    <button onMouseDown={(e) => e.preventDefault()} onClick={start} title="Select a decision in the text first, or type it yourself" className={className}>
      Save as note
    </button>
  );
}

/** Around a chat's messages: selecting any text in them offers to save it as a note. */
export function SaveNote({ chat, children }: { chat: ChatSession; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(false); // opened with some text selected
  const [line, setLine] = useState("");
  const [text, setText] = useState("");
  const [p, setP] = useState<{ of: string; r: NotePreview } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [again, setAgain] = useState(0);
  const [done, setDone] = useState<Done | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null); // the button at the selected text
  const warnings = useRef<Warning[]>(NONE);
  const now = JSON.stringify([line, text]);
  const fresh = p?.of === now; // the change shown is the one for this text

  useEffect(() => {
    let frame = 0;
    let pressed = false; // still dragging: the button would run along with the mouse
    const look = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setTip(pressed ? null : tipFor(area.current)));
    };
    const press = (e: Event) => void ((e as PointerEvent).button === 0 && (pressed = true));
    const release = () => ((pressed = false), look());
    // A press on a scrollbar, or one let go outside the window, may never report its release.
    const move = (e: Event) => void (pressed && (e as PointerEvent).buttons === 0 && release());
    const on: [string, (e: Event) => void][] = [["selectionchange", look], ["scroll", look], ["pointerdown", press], ["pointermove", move], ["pointerup", release], ["pointercancel", release]];
    on.forEach(([e, f]) => document.addEventListener(e, f, { capture: true, passive: true }));
    addEventListener("resize", look);
    return () => {
      on.forEach(([e, f]) => document.removeEventListener(e, f, { capture: true }));
      removeEventListener("resize", look);
      cancelAnimationFrame(frame);
    };
  }, []);

  // The exact change follows what you type.
  useEffect(() => {
    setError(null);
    if (!open || !line.trim()) return;
    let live = true;
    const t = setTimeout(
      () =>
        api.notePreview(chat.home, chat.session_id, line, text).then(
          (r) => live && setP({ of: now, r }),
          (e) => live && setError(e instanceof Refused ? e.detail : "wellkept couldn't prepare this note. Try again."),
        ),
      300,
    );
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [open, now, again]); // eslint-disable-line react-hooks/exhaustive-deps

  // The same list while the warnings stay the same: a new one would clear the ticks.
  const next = line.trim() && p ? p.r.warnings : NONE;
  if (JSON.stringify(next) !== JSON.stringify(warnings.current)) warnings.current = next;

  const start = () => {
    const from = fromSelection(getSelection()?.toString() ?? "");
    setLine(from.line);
    setText(from.text);
    setPicked(!!(from.line || from.text));
    setP(null);
    setOpen(true);
  };
  const close = useCallback(() => setOpen(false), []);
  const save = async (acknowledged: string[]) => {
    if (!p) return;
    setBusy(true);
    try {
      const r = await api.noteApply(p.r.confirm_id, acknowledged);
      setOpen(false);
      setDone({ text: `Saved the note ${r.name}.`, name: r.name, note_undo_id: r.undo_id });
    } catch (e) {
      setP({ ...p, of: "" }); // its confirm id is used up: Save waits for a new preview
      setError(e instanceof Refused ? e.detail : "wellkept couldn't confirm whether this finished. Look on the Memory page.");
    } finally {
      setBusy(false);
    }
  };
  const shown = line.trim() ? p?.r : undefined;
  return (
    <>
      <div ref={area}>
        <Start.Provider value={start}>{children}</Start.Provider>
      </div>
      {tip && !open && (
        <button
          onMouseDown={(e) => e.preventDefault()}
          onClick={start}
          data-note-tip
          style={{ left: tip.x, top: tip.y, width: SIZE.w, height: SIZE.h }}
          className="fixed z-40 whitespace-nowrap rounded-lg bg-fg text-[13px] font-medium text-bg shadow-lg hover:opacity-90"
        >
          Save as note
        </button>
      )}
      <ChangeDialog
        open={open}
        title="Save as note"
        diff={shown?.diff ?? []}
        diffTitle="MEMORY.md"
        diffWhere="1 line added"
        warnings={warnings.current}
        confirmLabel="Save note"
        busy={busy}
        waiting={!fresh || !line.trim()}
        error={error}
        onConfirm={save}
        onRetry={() => setAgain(again + 1)}
        onClose={close}
        after={
          shown && (
            <div className="mt-3">
              <Diff lines={shown.note.trimEnd().split("\n").map((l) => `+${l}`)} title={shown.file} where="new note" />
            </div>
          )
        }
      >
        {!picked && <p className="mb-3 text-sm text-muted">Tip: select a sentence in the text first, and it&apos;s filled in here. Or type it yourself.</p>}
        <label className="block text-sm">
          <span className="font-medium">Decision, in one line</span> <span className="text-muted">(Claude always sees this)</span>
          <input value={line} maxLength={MAX_LINE} onChange={(e) => setLine(e.target.value)} placeholder="Example: Use Stripe, because PayPal doesn't work here" className={field} />
        </label>
        <label className="mt-3 block text-sm">
          <span className="font-medium">Why, and details</span> <span className="text-muted">(Claude opens this when needed)</span>
          <textarea value={text} rows={4} onChange={(e) => setText(e.target.value)} className={field} />
        </label>
        {shown && (
          <p className="mt-3 text-sm text-muted">
            Goes to: <span title={shown.project}>{shortPath(shown.project, 2)}</span> · {shown.home_label}
          </p>
        )}
      </ChangeDialog>
      {done && <UndoBar done={done} onClose={() => setDone(null)} onUndone={async () => {}} />}
    </>
  );
}
