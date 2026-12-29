// Grey shapes where something is about to be, so the page doesn't jump when it comes. Only for a first look:
// what is already on the page stays there while it's refreshed. They show after 150 ms (`late`), so a fast
// answer never flashes grey. tests/skeleton.test.mts
import type { ReactNode } from "react";

const WIDTHS = ["w-1/3", "w-1/2", "w-2/5", "w-1/4"]; // uneven, as real text is
const pick = (n: number) => WIDTHS[n % WIDTHS.length];

/** One bar. */
export const Bar = ({ className = "h-4 w-full" }: { className?: string }) => <span aria-hidden className={`skeleton block rounded ${className}`} />;

/** What a screen reader hears. Rows go beside one of the others, so they stay silent. */
const Said = () => <span role="status" className="sr-only">Loading</span>;

/** A page's big headline and the line below it. `children`: what is being waited for, in words. */
export const HeadSkeleton = ({ line = true, children }: { line?: boolean; children?: ReactNode }) => (
  <div className="max-w-3xl">
    <Said />
    <Bar className="h-[1.02em] w-3/4 text-[clamp(2.25rem,5vw,3.75rem)]" />
    {line && <Bar className="mt-5 h-5 w-full max-w-xl" />}
    {children && <div className="fade-in mt-4 text-muted">{children}</div>}
  </div>
);

/** Rows as in the lists and tables: a name, a line below it, and `cells` short columns (not on a phone).
 * `bare`: inside something that already has a frame. */
export const RowsSkeleton = ({ rows = 6, cells = 2, bare = false, className = "" }: { rows?: number; cells?: number; bare?: boolean; className?: string }) => (
  <div aria-hidden className={`late ${bare ? "" : "overflow-hidden rounded-xl border border-line bg-surface"} ${className}`}>
    {Array.from({ length: rows }, (_, n) => (
      <div key={n} className="flex items-center gap-6 border-t border-line px-4 py-3 first:border-t-0">
        <div className="min-w-0 flex-1 space-y-2">
          <Bar className={`h-4 ${pick(n)}`} />
          <Bar className={`h-3 max-w-full ${n % 2 ? "w-3/5" : "w-4/5"}`} />
        </div>
        {Array.from({ length: cells }, (_, k) => <Bar key={k} className="hidden h-4 w-20 shrink-0 sm:block" />)}
      </div>
    ))}
  </div>
);

/** Lines of text: a file, a summary, the steps of a turn. */
export const TextSkeleton = ({ lines = 3, className = "" }: { lines?: number; className?: string }) => (
  <div className={`space-y-2.5 ${className}`}>
    <Said />
    {Array.from({ length: lines }, (_, n) => <Bar key={n} className={`h-4 ${n === lines - 1 ? "w-1/2" : n % 2 ? "w-11/12" : "w-full"}`} />)}
  </div>
);

/** A whole page: headline, line, rows. */
export const PageSkeleton = ({ rows, cells, children }: { rows?: number; cells?: number; children?: ReactNode }) => (
  <>
    <HeadSkeleton>{children}</HeadSkeleton>
    <RowsSkeleton rows={rows} cells={cells} className="mt-10" />
  </>
);
