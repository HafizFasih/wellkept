"use client";

import { goBack } from "@/lib/back";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ERRORS, type Inventory, type Item } from "@/lib/api";
import { byList, bypassLine, costliestFirst, isRed, matches, notActive, offFiles, scopeName, SECTIONS, shortPath, addsLine, chatCost, costPhone, emptyMemory, leftOut, skillState, status, summary, withoutGlobal, titleOf } from "@/lib/describe";
import { asItem, type Guards } from "@/lib/guards";
import { COUNTED, ONLY_WHEN, otherLine, speedLine, stopped, stoppedShort, withSlow, type HookLog } from "@/lib/hooks";
import { ExplainDrawer } from "@/components/ExplainDrawer";
import { SectionIcon } from "@/components/SectionIcon";
import { guideFor, type Explained } from "@/lib/guide";
import { changedLine, orderOf, ordersFor, sorted } from "@/lib/order";
import { OrderSwitch } from "@/components/OrderSwitch";
import { emptyHalf, hasSwitch, placesOf, sideOf, splitPlaces, type Side } from "@/lib/where";
import { STATUS_ORDER, costLine, headline, lastLine, phoneLine, sortByCost, statusCounts, statusGroup, statusLine, statusTone, withSeen, type Server } from "@/lib/mcp";
import { inventoryHits, sectionFor } from "@/lib/search";
import { useFromChats } from "@/lib/useFromChats";
import { useKept } from "@/lib/useKept";
import { Rail } from "@/components/Rail";
import { GuardsFailed, GuardsHead, GuardsMore } from "@/components/Guards";
import { HomeTag } from "@/components/HomeTag";
import { ItemView, UndoBar, type Done } from "@/components/ItemView";
import { Pager, usePage } from "@/components/Pager";
import { Picker, type PickerOption } from "@/components/Picker";
import { Bar, TextSkeleton } from "@/components/Skeleton";
import { TopBar } from "@/components/TopBar";

const ATTENTION = "attention";
const SCOPE_ORDER = ["managed", "user", "claude.ai", "plugin", "built-in", "elsewhere", "local", "project"];
const NO_PROJECT = "-";
const urgency = (i: Item) => (offFiles([i]).length ? 2 : isRed(i) ? 1 : 0); // under "Needs attention": what turns off the most, first

// View state lives in the query string (?home=&section=&project=&scope=&item=): static export, no
// dynamic routes. Opening an item adds a history step, so Back returns to the list.
type View = { home: string; section: string; project: string; scope: string; status: string; rules: Side | ""; sort: string; item: string | null };
const KINDS = new Set([ATTENTION, ...SECTIONS.map((s) => s.kind)]);

function readQuery(): View {
  const q = new URLSearchParams(location.search);
  const section = q.get("section") ?? "mcp";
  return { home: q.get("home") ?? "all", section: KINDS.has(section) ? section : "mcp", project: q.get("project") ?? "", scope: q.get("scope") ?? "", status: q.get("status") ?? "", rules: q.get("rules") === "projects" || q.get("project") ? "projects" : q.get("rules") === "global" ? "global" : "", sort: q.get("sort") ?? "", item: q.get("item") };
}
function writeQuery(v: View, push = false) {
  const q = new URLSearchParams();
  if (v.home !== "all") q.set("home", v.home);
  if (v.section !== "mcp") q.set("section", v.section);
  if (v.project) q.set("project", v.project);
  if (v.scope) q.set("scope", v.scope);
  if ((v.section === "mcp" || v.section === "start") && v.status) q.set("status", v.status);
  if (v.rules) q.set("rules", v.rules);
  if (v.sort) q.set("sort", v.sort);
  if (v.item) q.set("item", v.item);
  const s = q.toString();
  const url = location.pathname + (s ? `?${s}` : "");
  if (push) history.pushState(null, "", url);
  else history.replaceState(history.state, "", url);
}

export default function InventoryPage({ explained }: { explained: Record<string, Explained> }) {
  const { data: inv, error, load, updated, waiting } = useKept<Inventory>("inventory", api.inventory);
  const { data: guards, error: guardsError, load: loadGuards } = useKept<Guards>("guards", api.guards);
  const [view, setView] = useState<View>({ home: "all", section: "mcp", project: "", scope: "", status: "", rules: "", sort: "", item: null });
  const [q, setQ] = useState("");
  const [explain, setExplain] = useState(false);
  const [log, logFailed] = useFromChats(api.hooks, inv?.generated_at);
  const [mcp, mcpFailed] = useFromChats(api.mcp, inv?.generated_at);
  const [done, setDone] = useState<Done | null>(null); // the last delete or settings change, for Undo

  useEffect(() => {
    setView(readQuery());
    load().then(() => api.ping().catch(() => {})).then(() => loadGuards());
    const pop = () => setView(readQuery());
    addEventListener("popstate", pop);
    return () => removeEventListener("popstate", pop);
  }, [load, loadGuards]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view.item]);

  const update = (v: Partial<View>) => {
    const next = { ...view, ...v };
    setView(next);
    writeQuery(next, !!next.item && next.item !== view.item);
  };
  const openSection = (kind: string) => {
    update({ section: kind, project: "", scope: "", status: "", rules: "" });
    // Bring the new section's heading, filters and first rows into view.
    requestAnimationFrame(() => {
      document.getElementById("section-head")?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    });
  };
  const back = () => goBack(() => update({ item: null }));

  // A hook's recorded times come from the chats, a moment later than the page itself.
  const servers = useMemo(() => new Map((mcp?.servers ?? []).filter((s) => !mcp?.reading.includes(s.home)).flatMap((s) => s.items.map((id) => [id, s] as const))), [mcp]);
  const all = useMemo(() => (inv ? [...withSeen(inv.items, mcp), ...(guards?.guards ?? []).map(asItem)] : []), [inv, mcp, guards]);
  const stoppedByOthers = view.section === "hook" && log && !log.running && guards ? otherLine(log.blocks.filter((b) => view.home === "all" || b.home === view.home), guards.guards) : "";
  const items = useMemo(() => withSlow(all, log?.speeds), [all, log]);
  const inHome = useMemo(
    () => items.filter((i) => (view.home === "all" || i.home === view.home) && matches(i, q)),
    [items, view.home, q],
  );
  // A guard is also a hook: a broken one is listed once, as the guard.
  const attention = useMemo(() => inHome.filter((i) => i.badges.length && guardOf(i, guards)?.state !== "broken"), [inHome, guards]);
  const inSection = useMemo(() => (view.section === ATTENTION ? attention : inHome.filter((i) => i.kind === view.section)), [inHome, attention, view.section]);
  // In two halves, with a switch. Not decided by the search words or by WSL/Windows, or it would come and go.
  const ofKind = useMemo(() => items.filter((i) => i.kind === view.section), [items, view.section]);
  const split = hasSwitch(view.section, ofKind.length);
  const side = view.rules || sideOf(ofKind.filter((i) => view.home === "all" || i.home === view.home), all); // until you choose: the one that has something
  const rules = useMemo(() => splitPlaces(inSection, all), [inSection, all]);
  const listed = split ? rules[side] : inSection;
  const placed = useCallback((i: Item): string[] => placesOf(i, all) ?? (i.project ? [i.project] : []), [all]);
  // Nothing to filter by: a section with one row, and items of one kind that apply everywhere.
  const everywhere = split && side === "global";
  const single = view.section !== ATTENTION && ofKind.length < 2;
  const filters = !single && !(everywhere && view.section !== "mcp" && new Set(listed.map((i) => i.scope)).size < 2);
  const isStart = view.section === "start";
  const byStatus = view.section === "mcp" && !!mcp && !!view.status; // known only once the chats answered
  const byFiles = isStart ? view.status : "";
  const orders = listed.length > 1 ? ordersFor(view.section) : [];
  const order = orderOf(view.section, view.sort);
  const when = useCallback((i: Item): number | null => (i.kind === "mcp" ? Date.parse(servers.get(i.id)?.last ?? "") || null : i.changed && i.changed * 1000), [servers]);
  const rows = useMemo(() => {
      const placedRows = listed
        .filter((i) => (!view.project || (placed(i).length ? placed(i) : [NO_PROJECT]).includes(view.project)) && (!view.scope || i.scope === view.scope) && (!byStatus || statusGroup(servers.get(i.id)) === view.status) && (!byFiles || leftOut(i) === (byFiles === "left")))
        .sort((a, b) => (view.section === ATTENTION ? urgency(b) - urgency(a) : 0) || a.home.localeCompare(b.home) || SCOPE_ORDER.indexOf(a.scope) - SCOPE_ORDER.indexOf(b.scope) || byList(a, b) || a.name.localeCompare(b.name));
      if (order === "latest" || order === "name") return sorted(placedRows, order, when);
      return view.section === "mcp" ? sortByCost(placedRows, (i) => servers.get(i.id)) : COSTS[view.section] ? costliestFirst(placedRows) : placedRows;
    }, [listed, view.section, view.project, view.scope, view.status, byStatus, byFiles, servers, placed, order, when]);
  const pg = usePage(rows, [view.home, view.section, view.project, view.scope, view.status, side, order, q].join("\n"));

  // The dock shows once the table reaches the upper half of the screen (not at the top of the page).
  const [tableInView, setTableInView] = useState(false);
  const hasTable = !!inv && !view.item;
  useEffect(() => {
    const el = document.getElementById("item-list");
    if (!hasTable || !el) return setTableInView(false);
    const io = new IntersectionObserver(([e]) => setTableInView(e.isIntersecting), { rootMargin: "0px 0px -45% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [hasTable, view.section === "guard" && !guards && !!guardsError]); // eslint-disable-line react-hooks/exhaustive-deps

  const readAll = async (fresh?: unknown) => {
    await Promise.all([load(fresh), loadGuards(fresh)]);
  };
  const homes = inv?.homes ?? [];
  const shownHomes = homes.filter((h) => view.home === "all" || h.id === view.home);
  const selected = items.find((i) => i.id === view.item) ?? null;
  const section = SECTIONS.find((s) => s.kind === view.section);
  const columns = COLUMNS[view.section] ?? [];
  const showProject = rows.some((r) => placed(r).length > 0);
  const isMcp = view.section === "mcp";
  const isGuard = view.section === "guard";
  const ready = isGuard ? !!inv && !!guards : !!inv;
  const guard = selected?.kind === "guard" ? guards?.guards.find((g) => g.id === selected.id) : undefined;
  const grouped = view.home === "all" && homes.length > 1;
  const filtered = !!(view.project || view.scope || ((isMcp || isStart) && view.status));

  return (
    <div className="flex">
      <Rail active="inventory" detail={!!selected} />
      {done && <UndoBar dock={!selected} done={done} onClose={() => setDone(null)} onUndone={readAll} />}
      <div className="min-w-0 flex-1">
        {selected ? (
          <ItemView
            speed={log?.speeds[selected.id]}
            server={servers.get(selected.id)}
            guard={guard}
            log={log}
            logFailed={logFailed}
            guardMs={(guard ?? guardOf(selected, guards))?.ran_ms}
            key={selected.id}
            item={selected}
            pages={inv?.items ?? []}
            onOpen={(id) => update({ item: id })}
            homes={homes}
            onBack={back}
            onSaved={() => (setDone(null), load())} // the save has its own Undo bar, in the same place
            onDone={(d, leave) => {
              setDone(d);
              if (leave) back();
              void (guard ? readAll() : load());
            }}
          />
        ) : (
        <>
        <TopBar
          section="Inventory"
          sub={view.section === ATTENTION ? "Needs attention" : section?.title}
          homes={homes}
          home={view.home}
          onHome={(id) => update({ home: id, project: "" })}
          q={q}
          onQ={setQ}
          find={(words) => {
            if (!inv) return { hits: [], busy: true };
            const hits = inventoryHits(items.filter((i) => view.home === "all" || i.home === view.home), words);
            const kind = hits.length ? sectionFor(hits, view.section) : "";
            return {
              hits: hits.map((i) => ({
                key: i.id,
                title: titleOf(i),
                text: summary(i),
                tag: <>{i.project && <span className="max-[640px]:hidden">{shortPath(i.project, 1)}</span>}<HomeTag id={i.home} />{SECTIONS.find((s) => s.kind === i.kind)?.title}</>,
                onPick: () => update({ item: i.id }),
              })),
              all: {
                label: `Show the matches in ${SECTIONS.find((s) => s.kind === kind)?.title ?? "the table"}`,
                onPick: () => {
                  setQ(words);
                  update({ section: kind, project: "", scope: "", status: "", rules: sideOf(hits.filter((i) => i.kind === kind), all) });
                },
              },
            };
          }}
          placeholder="Search the inventory"
          onReload={() => {
            void api.reindex().catch(() => {}); // new chats too: what guards stopped, hook times, MCP. Not waited for: they ask again until it's done
            void readAll(true);
          }}
          updated={updated}
          stopped={inv?.stopped}
        />

        <main className="mx-auto max-w-6xl px-6 pb-36 pt-10 max-[760px]:pb-48">
          {error ? (
            <div className="fade-in mx-auto mt-16 max-w-md rounded-xl border border-line bg-surface p-8">
              <h1 className="font-display text-2xl font-bold tracking-tight">{ERRORS[error].title}</h1>
              <p className="mt-2 text-muted">{ERRORS[error].body}</p>
              {(error === "offline" || error === "server") && (
                <button onClick={load} className="mt-5 rounded-lg bg-fg px-4 py-2 text-sm text-bg">
                  Read again
                </button>
              )}
            </div>
          ) : (
            <>
              {/* The open section, by name; the dock at the bottom switches sections. */}
              <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
                <h1 id="section-head" className="flex scroll-mt-24 items-baseline gap-3 font-display text-[clamp(1.75rem,4vw,2.5rem)] font-extrabold leading-[1.1] tracking-[-0.03em]">
                  <span className={view.section === ATTENTION ? "text-bad" : ""}>{view.section === ATTENTION ? "Needs attention" : section?.title}</span>
                  {inv && <span className="font-mono text-base font-normal text-muted tabular-nums">{ready ? inSection.length : ""}</span>}
                </h1>
                {section && explained[section.kind] && (
                  <button onClick={() => setExplain(true)} aria-haspopup="dialog" className="text-sm text-muted underline decoration-line-strong underline-offset-4 hover:text-fg">{explained[section.kind].title}</button>
                )}
              </div>
              {!inv && waiting && <p role="status" className="fade-in mt-3 text-muted">{waiting}</p>}
              {explain && section && <ExplainDrawer text={explained[section.kind]} guide={guideFor("Inventory", section.title)} onClose={() => setExplain(false)} />}
              {inv && (
                <SectionDock
                  shown={tableInView}
                  active={view.section}
                  onPick={openSection}
                  sections={[
                    ...(attention.length ? [{ kind: ATTENTION, title: "Needs attention", n: attention.length, bad: true }] : []),
                    ...SECTIONS.map((x) => ({ kind: x.kind, title: x.title, n: inHome.filter((i) => i.kind === x.kind).length, always: x.kind === "guard" })),
                  ]}
                />
              )}

              {isGuard && (guards ? <GuardsHead data={guards} home={view.home} q={q} onDone={(d) => (setDone(d), void readAll())} /> : guardsError ? <GuardsFailed onRetry={() => void loadGuards(true)} /> : <TextSkeleton lines={1} className="mt-4" />)}

              {view.section === "mcp" && mcp && (
                <div className="mt-3 max-w-2xl space-y-1 text-sm">
                  {shownHomes.map((h) => ({ h, line: mcp.reading.includes(h.id) ? `Reading your chats in ${h.label}: costs and last use come next.` : headline(mcp.totals.find((t) => t.home === h.id), h.label.endsWith("on WSL") ? "WSL" : h.label) })).filter((x) => x.line).map((x) => <p key={x.h.id}>{x.line}</p>)}
                  <p className="text-muted">Estimated from what your chats recorded. It is written once per chat, then re-read with every reply at the much lower cached price.</p>
                </div>
              )}

              {inv && COSTS[view.section] && inSection.length > 0 && (
                <div className="mt-3 max-w-2xl space-y-1 text-sm">
                  {!q && !isStart && shownHomes.map((h) => ({ h, line: addsLine(rules.global.filter((i) => i.home === h.id), COSTS[view.section].what, h.label.endsWith("on WSL") ? "WSL" : h.label) })).filter((x) => x.line).map((x) => <p key={x.h.id}>{x.line}</p>)}
                  <p className="text-muted">{COSTS[view.section].how}</p>
                </div>
              )}

              {inv && view.section === "hook" && listed.length > 0 && (
                <p className="mt-3 max-w-2xl text-sm text-muted">
                  The time beside a hook is the middle of its recorded runs. {ONLY_WHEN}, so normal runs may be faster. wellkept never runs your hooks to time them, only its own guards.
                </p>
              )}

              {inv && view.section === "permission" && <PermissionNotes home={view.home} loaded={updated} />}

              {inv && view.section === "permission" && (
                <RulesSwitch rules={rules} label="Which rules" value={side} onChange={(v) => update({ rules: v, project: "", scope: "", status: "" })}>
                  {side === "projects"
                    ? "Each counts only in its own project."
                    : `These count in every project.${!q && rules.global.length ? withoutGlobal(inSection, shownHomes.filter((h) => h.exists)).map((h) => ` ${h.label} has none.`).join("") : ""}`}
                </RulesSwitch>
              )}

              {inv && split && view.section !== "permission" && ofKind.length > 0 && (
                <RulesSwitch rules={rules} label={`Which ${section?.title}`} value={side} onChange={(v) => update({ rules: v, project: "", scope: "", status: "" })}>
                  {listed.length > 0 && (side === "projects" ? `Each ${view.section === "hook" ? "runs" : "applies"} only in the projects shown with it.` : `These ${view.section === "hook" ? "run" : "apply"} in every project.`)}
                  {isMcp && mcp && <span className="block text-xs">{statusCounts(listed.map((i) => servers.get(i.id)))}</span>}
                </RulesSwitch>
              )}

              {/* Filters, like Chats and Memory */}
              {inv && ready && (filters || orders.length > 0) && listed.length > 0 && (
                <div className="mt-5 flex flex-wrap items-end gap-3 text-sm">
                  {filters && !everywhere && (
                    <Picker label="Project" noun="projects" anyLabel="All projects" value={view.project} onChange={(project) => update({ project })} options={projectOptions(listed.flatMap((i) => (placed(i).length ? placed(i).map((project) => ({ ...i, project })) : [i])), grouped, homes, isStart)} />
                  )}
                  {filters && (isStart ? (
                    <Picker
                      label="Files"
                      noun="choices"
                      anyLabel="Any"
                      value={view.status}
                      onChange={(status) => update({ status })}
                      options={[
                        { value: "all", label: "All loaded", count: listed.filter((i) => !leftOut(i)).length, noun: "projects" },
                        { value: "left", label: "Something left out", detail: "A file isn't read, or can be dropped", count: listed.filter(leftOut).length, noun: "projects" },
                      ]}
                    />
                  ) : <Picker
                    label={isMcp ? "Comes from" : "Lives in"}
                    noun={isMcp ? "types" : "places"}
                    anyLabel={isMcp ? "All types" : "Anywhere"}
                    value={view.scope}
                    onChange={(scope) => update({ scope })}
                    options={SCOPE_ORDER.filter((sc) => listed.some((i) => i.scope === sc)).map((sc) => ({
                      value: sc,
                      label: scopeName(view.section, sc),
                      detail: SCOPE_HINT[sc],
                      count: listed.filter((i) => i.scope === sc).length,
                      noun: isMcp ? "servers" : "items",
                    }))}
                  />)}
                  {filters && isMcp && mcp && (
                    <Picker
                      label="Last status"
                      noun="statuses"
                      anyLabel="Any status"
                      value={view.status}
                      onChange={(status) => update({ status })}
                      options={STATUS_ORDER.map((st) => ({ value: st, label: st, count: listed.filter((i) => statusGroup(servers.get(i.id)) === st).length, noun: "servers" })).filter((o) => o.count || o.value === view.status)}
                    />
                  )}
                  {filtered && (
                    <button onClick={() => update({ project: "", scope: "", status: "" })} className="rounded-lg px-3 py-2 text-muted hover:bg-surface hover:text-fg">
                      Clear filters
                    </button>
                  )}
                  {orders.length > 0 && <OrderSwitch list={view.section} value={view.sort} onChange={(sort) => update({ sort })} className="ml-auto max-[760px]:ml-0" />}
                </div>
              )}

              {/* Table, 20 rows a page */}
              {!(isGuard && !guards && guardsError) && <section id="item-list" aria-label={section?.title ?? "Needs attention"} className="mt-4 scroll-mt-24 overflow-hidden rounded-xl border border-line bg-surface">
                <table className="w-full table-fixed text-left text-sm">
                  <thead className="border-b border-line text-muted">
                    <tr>
                      <th className={`px-4 py-2.5 font-normal ${isMcp ? "sm:w-[33%]" : columns.length ? "sm:w-[40%]" : "sm:w-[46%]"}`}>Name</th>
                      {columns.map((c) => <th key={c} className="hidden px-4 py-2.5 font-normal sm:table-cell sm:w-[14%]">{c}</th>)}
                      <th className="hidden px-4 py-2.5 font-normal sm:table-cell">{isMcp ? "Comes from" : "Lives in"}</th>
                      {showProject && !isMcp && <th className="hidden px-4 py-2.5 font-normal lg:table-cell">Project</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {!ready &&
                      [0, 1, 2, 3, 4, 5].map((k) => (
                        <tr key={k} className="border-t border-line">
                          <td className="px-4 py-3"><Bar className={`h-4 ${k % 2 ? "w-1/2" : "w-1/3"}`} /><Bar className="mt-2 h-3 w-4/5" /></td>
                          {[...columns, ""].map((c) => <td key={c} className="hidden px-4 py-3 sm:table-cell"><Bar className="h-4 w-16" /></td>)}
                        </tr>
                      ))}
                    {ready && rows.length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-4 py-10 text-center text-muted">
                          {q ? `Nothing ${split && inSection.length ? "on this side of the switch " : ""}matches "${q}".` : filtered ? "Nothing here matches these filters." : split && view.section !== "permission" && inSection.length && section ? emptyHalf(section.one, side) : view.section !== "permission" ? section?.empty : side === "projects" ? "No project has rules of its own." : "No rules that count everywhere. Add one with /permissions in Claude Code and save it to user settings."}
                        </td>
                      </tr>
                    )}
                    {pg.rows.map((i, n) => (
                      <ItemRow key={i.id} date={order === "latest" ? changedLine(i.kind, when(i)) : ""} columns={view.section === ATTENTION ? 0 : columns.length} mcp={isMcp ? { server: servers.get(i.id), waiting: mcp ? mcp.reading.includes(i.home) : !mcpFailed } : undefined} speed={hookSpeed(i, log, guards)} stops={i.kind === "guard" ? stopsOf(i, log, logFailed) : undefined} item={i} places={placed(i)} n={n} showProject={showProject} homeLabel={homes.find((h) => h.id === i.home)?.label} onOpen={() => update({ item: i.id })} />
                    ))}
                  </tbody>
                </table>
              </section>}
              <Pager {...pg} target="#item-list" />
              {view.section === "memory" && emptyMemory(shownHomes) && <p className="mt-3 text-xs text-muted">{emptyMemory(shownHomes)}</p>}
              {isGuard && guards && <GuardsMore data={guards} home={view.home} q={q} onDone={(d) => (setDone(d), void readAll())} />}
              {stoppedByOthers && <p className="mt-4 max-w-2xl text-xs leading-relaxed text-muted">{stoppedByOthers} {COUNTED}</p>}
              {view.section === "permission" && (
                <p className="mt-4 max-w-2xl text-xs leading-relaxed text-muted">
                  Not shown: rules from the Windows registry, your organisation&apos;s server or the command line. A project&apos;s shared allow rules count only after you trust its folder; wellkept can&apos;t see whether you have.
                </p>
              )}
            </>
          )}
        </main>
        </>
        )}
      </div>
    </div>
  );
}

const SCOPE_HINT: Record<string, string> = {
  managed: "In a file your administrator put on this computer",
  user: "In your user config, so it's on in every project",
  "claude.ai": "Added in claude.ai and synced down",
  plugin: "Comes with an installed plugin",
  "built-in": "Part of Claude Code itself",
  elsewhere: "Your chats had it this week, but no settings file here sets it up",
  local: "Set for one project, but only for you: not checked into its repo",
  project: "Checked into one project's repo, so everyone who clones it gets it",
};

function projectOptions(items: Item[], grouped: boolean, homes: { id: string; label: string }[], start: boolean): PickerOption[] {
  const by = new Map<string, Item[]>();
  for (const i of items) by.set(i.project ?? NO_PROJECT, [...(by.get(i.project ?? NO_PROJECT) ?? []), i]);
  const short = (h: string) => (h === "windows" ? "Windows" : "WSL");
  return [...by.entries()]
    .sort(([a], [b]) => Number(b === NO_PROJECT) - Number(a === NO_PROJECT) || shortPath(a, 1).localeCompare(shortPath(b, 1)))
    .map(([p, list]) => ({
      value: p,
      label: p === NO_PROJECT ? (start ? "Projects with no own instructions" : "Not tied to a project") : p.split(/[\\/]/).filter(Boolean).pop() ?? p,
      detail: p === NO_PROJECT ? (start ? "What loads in every other folder" : "User-wide items and plugins") : p,
      mono: p !== NO_PROJECT,
      count: start ? undefined : list.length, // one row for each
      noun: "items",
      group: grouped && p !== NO_PROJECT ? short(list[0].home) : undefined,
    }));
}

// The section switcher: a light frosted dock at the bottom, in the page's own colours. Moving the
// pointer along it magnifies the icon under the pointer and, less, its neighbours (by distance, like
// a desktop dock) without changing the dock's width; the name and count show above. Frosted glass:
// the page shows through, blurred, but not through the tile under the pointer, which stands out above it. Only the open section has a solid tile and a
// bar under it; "Needs attention" is told by its red icon alone, or two sections would look open.
const BASE = 40; // icon tile at rest, px
const GROW = 24; // extra px right under the pointer (1.6x)
const SLOT = 50; // each icon's fixed slot. Icons grow by scaling and the others slide aside to make
// room (transforms only), so the dock keeps one width; its end padding leaves room for the slide.
const REACH = 120; // px either side the magnification reaches

function SectionDock({ sections, active, onPick, shown }: { sections: { kind: string; title: string; n: number; bad?: boolean; always?: boolean }[]; active: string; onPick: (kind: string) => void; shown: boolean }) {
  const [x, setX] = useState<number | null>(null); // pointer x, null when away
  const [centers, setCenters] = useState<number[]>([]); // icon centres at rest
  const [focus, setFocus] = useState<number | null>(null);
  // Too narrow for one row: the icons wrap into two and stay still, so every section can be reached.
  const still = typeof window !== "undefined" && matchMedia("(prefers-reduced-motion: reduce), (max-width: 759px)").matches;

  const measure = (ol: HTMLOListElement) => setCenters([...ol.querySelectorAll("button")].map((b) => { const r = b.getBoundingClientRect(); return r.left + r.width / 2; }));
  const size = (k: number) => {
    if (still) return BASE;
    if (x === null || centers[k] === undefined) return focus === k ? BASE + GROW * 0.6 : BASE;
    const f = Math.max(0, 1 - Math.abs(x - centers[k]) / REACH);
    return BASE + (GROW * (1 - Math.cos(f * Math.PI))) / 2; // eased falloff
  };
  // Slide: each icon moves by the growth of the icons before it, minus half the total, so the
  // row spreads out from the pointer and stays centred.
  const extra = sections.map((_, k) => size(k) - BASE);
  const total = extra.reduce((a, b) => a + b, 0);
  const shift = (k: number) => extra.slice(0, k).reduce((a, b) => a + b, 0) + extra[k] / 2 - total / 2;
  const near = x === null ? focus : centers.reduce((best, c, k) => (Math.abs(x - c) < Math.abs(x - (centers[best] ?? Infinity)) ? k : best), 0);

  return (
    <nav
      aria-label="Inventory sections"
      aria-hidden={!shown}
      inert={!shown}
      className={`fixed bottom-5 left-1/2 z-30 -translate-x-1/2 transition-[opacity,translate] duration-300 ease-[cubic-bezier(.4,0,.2,1)] motion-reduce:transition-opacity ${shown ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-6 opacity-0"}`}
    >
      <ol
        onMouseEnter={(e) => { measure(e.currentTarget); setX(e.clientX); }}
        onMouseMove={(e) => setX(e.clientX)}
        onMouseLeave={() => setX(null)}
        className="pane flex h-[70px] items-center max-[760px]:h-auto max-[760px]:w-max max-[760px]:max-w-[calc(100vw-1.5rem)] max-[760px]:flex-wrap max-[760px]:justify-center max-[760px]:gap-y-3 rounded-[24px] border border-white/70 bg-linear-to-b from-white/60 to-white/25 px-7 max-[760px]:px-2 max-[760px]:py-3.5 shadow-[0_18px_44px_-18px_rgb(90_60_30/0.45),inset_0_1px_0_rgb(255_255_255/0.9),inset_0_-1px_0_rgb(255_255_255/0.25)] backdrop-blur-2xl backdrop-saturate-150 dark:border-line dark:bg-none dark:shadow-[0_18px_44px_-18px_rgb(0_0_0/0.7),inset_0_1px_0_rgb(255_255_255/0.08)]"
      >
        {sections.map((s, k) => {
          const on = s.kind === active;
          const px = size(k);
          return (
            <li
              key={s.kind}
              className="relative flex items-center transition-transform duration-150 ease-out"
              style={{ transform: `translateX(${still ? 0 : shift(k)}px)` }}
            >
              <div className="relative flex w-(--slot) flex-col items-center max-[760px]:w-[45px]" style={{ "--slot": `${SLOT}px` } as React.CSSProperties}>
                {near === k && (
                  // 8 px above the button, which grows upwards; never lower than the dock's edge.
                  <span style={{ marginBottom: Math.max(px - BASE, 16) + 8 }} className="pointer-events-none absolute bottom-full flex items-center max-[760px]:hidden gap-2 whitespace-nowrap rounded-lg bg-fg px-2.5 py-1 text-xs text-bg shadow-md">
                    {s.title}
                    <span className={s.n ? "font-mono tabular-nums opacity-60" : "opacity-60"}>{s.n || "none yet"}</span>
                  </span>
                )}
                <button
                  onFocus={() => setFocus(k)}
                  onBlur={() => setFocus(null)}
                  onClick={() => onPick(s.kind)}
                  aria-label={s.n === 0 ? `${s.title}, none yet` : `${s.title}, ${s.n}`}
                  aria-current={on || undefined}
                  style={{ width: BASE, height: BASE, transform: `scale(${px / BASE})` }}
                  className={`grid origin-bottom place-items-center rounded-xl border transition-[transform,background-color,color,border-color] duration-150 ease-out ${
                    on
                      ? `border-transparent text-bg ${s.bad ? "bg-bad" : "bg-accent"}`
                      : `${s.bad ? "text-bad" : near === k ? "text-fg" : "text-muted"} ${
                        near === k
                          ? "border-white bg-white shadow-[0_6px_16px_-8px_rgb(90_60_30/0.4),inset_0_1px_0_rgb(255_255_255)] dark:shadow-none dark:border-white/25 dark:bg-[#3c3c3f]"
                          : "border-white/70 bg-white/35 shadow-[inset_0_1px_0_rgb(255_255_255/0.7)] dark:shadow-none dark:border-white/10 dark:bg-white/5"
                        }`
                  } ${s.n === 0 && !on && !s.always && near !== k ? "opacity-45" : ""}`}
                >
                  <SectionIcon kind={s.kind} />
                </button>
                <span aria-hidden className={`absolute -bottom-[9px] h-[3px] w-5 rounded-full ${!on ? "bg-transparent" : s.bad ? "bg-bad" : "bg-accent"}`} />
              </div>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

const COLUMNS: Record<string, string[]> = { mcp: ["Tokens per chat", "Last used", "Last status"], skill: ["Status", "Tokens per chat"], plugin: ["Status"], guard: ["Status", "Stopped"], permission: ["Status"], agent: ["Status", "Tokens per chat"], instructions: ["Tokens per chat"], start: ["Tokens per chat"] };

/** Sections with "Tokens per chat" from the files themselves: what the sum is of, and where it comes from. */
const COSTS: Record<string, { what: string; how: string }> = {
  skill: { what: "skills", how: "Tokens per chat are estimated from each skill's name and description. That is all Claude gets until it uses the skill." },
  agent: { what: "agents", how: "Tokens per chat are estimated from each agent's name, description and tools. That is all Claude gets until it starts the agent." },
  instructions: { what: "instruction files", how: "Tokens per chat are estimated from each file's length. What a file pulls in with @ isn't in its number; What loads has the sum for each project." },
  start: { what: "", how: "Tokens per chat are estimated from each file's length, with everything it pulls in with @." },
};

/** null: still on its way. */
function stopsOf(i: Item, log: HookLog | null, failed: boolean): string | null {
  const b = log ? stopped(log.blocks, { home: i.home, script: String(i.detail.script) }) : undefined;
  return b || (log && !log.running) ? stoppedShort(b) : failed ? "Not known" : null;
}

const guardOf = (i: Item, guards: Guards | null) => (i.detail.guard ? guards?.guards.find((g) => g.home === i.home && g.script === i.detail.guard) : undefined);

function hookSpeed(i: Item, log: HookLog | null, guards: Guards | null): string {
  if (i.kind !== "hook") return "";
  if (i.detail.guard) return guardOf(i, guards)?.ran_ms ? `${guardOf(i, guards)?.ran_ms} ms` : "";
  return log?.speeds[i.id] && !(log.running && log.speeds[i.id].ms === null) ? speedLine(log.speeds[i.id]) : "";
}

const PROMPTS = "/fewer-permission-prompts"; // Claude Code's own skill

// Above the permission rules: which list wins, what to do about too many questions, and (only when
// there are any) the chats that ran in bypass mode.
function PermissionNotes({ home, loaded }: { home: string; loaded: unknown }) {
  const [chats, setChats] = useState<{ id: number; home: string; title: string }[]>([]);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>, gone = false;
    const ask = () =>
      api.bypass().then(
        (r) => {
          if (gone) return;
          setChats(r.chats);
          if (r.running) timer = setTimeout(ask, 2000); // chats are being read
        },
        () => {}, // an extra line: the page works without it
      );
    void ask();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [loaded]);
  const shown = chats.filter((c) => home === "all" || c.home === home);
  return (
    <div className="mt-3 max-w-2xl space-y-2 text-sm text-muted">
      <p>Deny beats ask, ask beats allow, whichever file they are in.</p>
      <p>
        Asked too often? Run <code className="font-mono text-[13px] text-fg">{PROMPTS}</code> in Claude Code.{" "}
        <button onClick={() => navigator.clipboard.writeText(PROMPTS).then(() => setCopied(true), () => setCopied(false))} className="text-fg underline decoration-line-strong underline-offset-4 hover:decoration-fg">
          {copied ? "Copied" : "Copy"}
        </button>
      </p>
      {shown.length > 0 && (
        <details>
          <summary className="cursor-pointer text-warn">{bypassLine(shown.length)}</summary>
          <ul className="mt-1.5 space-y-1 pl-4">
            {shown.map((c) => (
              <li key={c.id} className="truncate">
                <a href={`/chat/?id=${c.id}`} className="text-fg underline decoration-line-strong underline-offset-4 hover:decoration-fg">{c.title}</a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

// Everywhere or some projects: which half the table shows. A red ! says that side holds something broken.
function RulesSwitch({ rules, label, value, onChange, children }: { label: string; rules: Record<Side, Item[]>; value: Side; onChange: (v: Side) => void; children: React.ReactNode }) {
  return (
    <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line bg-surface p-0.5">
        {(["global", "projects"] as const).map((k) => (
          <button key={k} role="radio" aria-checked={value === k} onClick={() => onChange(k)} className={`rounded-md px-3 py-1 transition-colors duration-150 ${value === k ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
            {k === "global" ? "Everywhere" : "Some projects"} <span className="font-mono text-xs tabular-nums opacity-70 dark:opacity-100">{rules[k].length}</span>
            {rules[k].some((i) => i.badges.length || notActive(i)) && <span className="ml-1.5 rounded bg-bad-soft px-1 font-bold text-bad" aria-label="Needs attention">!</span>}
          </button>
        ))}
      </div>
      <div className="text-muted">{children}</div>
    </div>
  );
}

const inWords = (places: string[], keep = 2): string => (places.length === 1 ? shortPath(places[0], keep) : `${places.length} projects: ${places.map((p) => shortPath(p, 1).replace("…/", "")).join(", ")}`);

function ItemRow({ item, date, columns, places, mcp, stops, speed, n, showProject, homeLabel, onOpen }: { item: Item; date: string; columns: number; mcp?: { server?: Server; waiting: boolean }; stops?: string | null; speed: string; places: string[]; n: number; showProject: boolean; homeLabel?: string; onOpen: () => void }) {
  const s = mcp?.server;
  const soon = mcp?.waiting && <Bar className="h-4 w-14" />;
  const list = item.kind === "permission" ? String(item.detail.list) : "";
  const name = titleOf(item);
  // Plain words stay in the UI font; only the code (command, URL) is set in mono.
  const d = item.detail;
  const state = !mcp && columns && item.kind !== "instructions" && item.kind !== "start" ? status(item) : null; // a column of its own, on a phone under the name
  const tone = state?.on ? "text-ok" : state?.bad ? "text-bad" : "text-muted";
  const costs = columns > 0 && item.kind in COSTS;
  const adds = costs ? costPhone(item) : "";
  const [lead, code] =
    item.kind === "mcp" && !d.seen_only
      ? [d.transport === "stdio" ? "Runs " : "Connects to ", String(d.command ?? d.url ?? "")]
      : [summary(item), ""];
  return (
    <tr
      onClick={onOpen}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onOpen())}
      tabIndex={0}
      className="fade-in cursor-pointer border-t border-line align-top transition-colors duration-150 hover:bg-hover/60 focus-visible:bg-hover/60"
      style={{ animationDelay: `${Math.min(n, 12) * 18}ms` }}
    >
      <td className="px-4 py-3">
        <div className="flex items-baseline gap-2">
          {(item.badges.length > 0 || notActive(item)) && <span className={`font-bold ${isRed(item) ? "text-bad" : "text-warn"}`} aria-label="Needs attention">!</span>}
          {list && <span className={`shrink-0 font-medium ${list === "deny" ? "text-bad" : list === "ask" ? "text-warn" : "text-ok"}`}>{list[0].toUpperCase() + list.slice(1)}</span>}
          <span title={list ? name : undefined} className={list ? "truncate font-mono text-[13px]" : `truncate font-medium ${skillState(item) === "Off" || state?.on === false ? "text-muted" : ""}`}>{name}</span>
          {!state && skillState(item) && <span className="shrink-0 rounded-md border border-line px-1.5 py-px text-xs text-muted">{skillState(item)}</span>}
          {speed && <span className="ml-auto shrink-0 pl-2 text-xs tabular-nums text-muted">{speed}</span>}
        </div>
        {(lead || code) && (
          <p className="mt-0.5 truncate text-muted">
            {lead}
            {code && <span className="font-mono text-xs">{code}</span>}
          </p>
        )}
        {mcp && places.length > 0 && <p title={places.join("\n")} className="mt-0.5 truncate font-mono text-xs text-muted">{inWords(places)}</p>}
        {s && (
          <p className="mt-1 text-xs text-muted sm:hidden">
            {phoneLine(s)}
            {statusLine(s) && <> · <span className={statusTone(s)}>{statusLine(s)}</span></>}
          </p>
        )}
        {state && (
          <p className="mt-1 text-xs text-muted sm:hidden">
            <span className={tone}>{state.text}</span>
            {adds && ` · ${adds}`}
            {stops && (stops === "Nothing yet" ? " · stopped nothing yet" : stops !== "Not known" && ` · stopped ${stops}`)}
          </p>
        )}
        {!state && adds && <p className="mt-1 text-xs text-muted sm:hidden">{adds}</p>}
        {typeof item.detail.note === "string" && list && <p className="mt-0.5 text-xs text-muted">{item.detail.note}</p>}
        {date && <p className="mt-0.5 text-xs text-muted">{date}</p>}
        <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted sm:hidden">
          <HomeTag id={item.home} label={item.home === "windows" ? "Windows" : "WSL"} />
          {item.kind !== "start" && scopeName(item.kind, item.scope)}
          {!mcp && places.length > 0 && <span className="min-w-0 truncate font-mono">{inWords(places, 1)}</span>}
        </div>
        {notActive(item) && <p className="mt-1 text-xs text-bad">{notActive(item)}</p>}
        {item.badges.map((b) => (
          <p key={b.text} className={`mt-1 text-xs ${b.level === "warn" ? "text-warn" : "text-bad"} ${list ? "" : "truncate"}`}>
            {b.text}
          </p>
        ))}
      </td>
      {mcp && (
        <>
          <td className="hidden px-4 py-3 tabular-nums sm:table-cell">{s ? costLine(s) : soon}</td>
          <td className="hidden px-4 py-3 text-muted sm:table-cell">{s ? lastLine(s) : soon}</td>
          <td className={`hidden px-4 py-3 sm:table-cell ${s ? statusTone(s) : ""}`}>{s ? statusLine(s) : soon}</td>
        </>
      )}
      {state && <td className={`hidden px-4 py-3 sm:table-cell ${tone}`}>{state.text}</td>}
      {state && stops !== undefined && <td className="hidden px-4 py-3 text-muted sm:table-cell">{stops ?? <Bar className="h-4 w-14" />}</td>}
      {costs && <td className={`hidden px-4 py-3 tabular-nums sm:table-cell ${/\d$/.test(chatCost(item)) ? "" : "text-muted"}`}>{chatCost(item)}</td>}
      <td className="hidden px-4 py-3 sm:table-cell">
        <div className="flex flex-wrap items-center gap-2">
          <HomeTag id={item.home} label={item.home === "windows" ? "Windows" : homeLabel?.endsWith("on WSL") ? "WSL" : homeLabel} />
          {item.kind !== "start" && <span className="text-muted">{scopeName(item.kind, item.scope)}</span>}
        </div>
        {!mcp && places.length > 0 && <p title={places.join("\n")} className="mt-1 truncate font-mono text-xs text-muted lg:hidden">{inWords(places, 1)}</p>}
      </td>
      {showProject && !mcp && (
        <td className="hidden px-4 py-3 lg:table-cell">
          {places.length > 0 && (
            <span title={places.join("\n")} className="block truncate font-mono text-xs text-muted">
              {inWords(places)}
            </span>
          )}
        </td>
      )}
    </tr>
  );
}
