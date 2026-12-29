import { evaluate } from "@mdx-js/mdx";
import remarkGfm from "remark-gfm";
import * as runtime from "react/jsx-runtime";
import { guideHref, headings, openLabel, parse, plainMarkdown, SITE } from "@/lib/guide";
import { FILES, PAGES, VERSION } from "@/lib/guide-files";
import { blocks } from "./blocks";
import { CopyPage, OpenDashboard } from "./Buttons";
import { Header, PageList } from "./Header";
import { OnThisPage } from "./OnThisPage";

// One page of the Guide: a site of its own, in its own tab (layout of Mintlify's docs sites). It needs no
// key: the text is the same for everybody and shows nothing from this computer.

const pageOf = (slug: string) => PAGES.find((p) => p.slug === slug)!;
export const titleOf = (slug: string) => ({ title: `${pageOf(slug).name} · wellkept guide`, description: pageOf(slug).description });

export async function DocsPage({ slug }: { slug: string }) {
  const page = pageOf(slug), at = PAGES.indexOf(page);
  const { body } = parse(FILES[slug]);
  const { default: Content } = await evaluate(body, { ...runtime, remarkPlugins: [remarkGfm] });
  const before = PAGES[at - 1], after = PAGES[at + 1];
  const copy = <CopyPage text={plainMarkdown(FILES[slug])} />; // beside the title, on a phone below it
  return (
    <>
      <Header pages={PAGES} slug={slug} version={VERSION} />
      <div className="mx-auto flex max-w-[88rem] gap-12 px-5 min-[1000px]:px-10">
        <aside className="sticky top-[104px] h-[calc(100vh-104px)] w-60 shrink-0 overflow-y-auto py-9 max-[999px]:hidden">
          <PageList pages={PAGES.filter((p) => p.tab === page.tab)} slug={slug} />
        </aside>
        <main className="min-w-0 max-w-[46rem] flex-1 pb-20 pt-9 min-[1240px]:mx-auto">
          <p className="text-sm font-medium text-accent">{page.group}</p>
          <div className="mt-2 flex items-start gap-6">
            <h1 className="min-w-0 flex-1 text-balance font-display text-[clamp(1.9rem,4vw,2.5rem)] font-extrabold leading-[1.1] tracking-[-0.03em]">{page.title}</h1>
            <div className="max-[640px]:hidden">{copy}</div>
          </div>
          <p className="mt-3 text-lg leading-relaxed text-muted">{page.description}</p>
          <div className="mt-5 flex flex-wrap gap-2">
            {page.dashboard && !SITE && <OpenDashboard href={page.dashboard}>{openLabel(page.dashboard)}</OpenDashboard>}
            <div className="min-[641px]:hidden">{copy}</div>
          </div>
          <div className="md docs mt-9">
            <Content components={blocks} />
          </div>
          <nav aria-label="Previous and next page" className="mt-14 flex justify-between gap-4 border-t border-line pt-6 text-sm">
            {before ? (
              <a href={guideHref(before.slug)} className="group">
                <span className="block text-muted">Previous</span>
                <span className="font-medium group-hover:text-accent">‹ {before.name}</span>
              </a>
            ) : (
              <span />
            )}
            {after && (
              <a href={guideHref(after.slug)} className="group text-right">
                <span className="block text-muted">Next</span>
                <span className="font-medium group-hover:text-accent">{after.name} ›</span>
              </a>
            )}
          </nav>
        </main>
        <aside className="sticky top-[104px] w-52 shrink-0 self-start py-10 max-[1239px]:hidden">
          <OnThisPage list={headings(body)} />
        </aside>
      </div>
    </>
  );
}
