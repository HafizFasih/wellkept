import { DocsPage, titleOf } from "@/components/docs/DocsPage";
import { PAGES } from "@/lib/guide-files";

// All pages are known when the dashboard is built, so each gets an address of its own.
type Props = { params: Promise<{ slug: string[] }> };
export const dynamicParams = false;
export const generateStaticParams = () => PAGES.filter((p) => p.slug !== "start").map(({ slug }) => ({ slug: slug.split("/") }));
export const generateMetadata = async ({ params }: Props) => titleOf((await params).slug.join("/"));
export default async function Page({ params }: Props) {
  return <DocsPage slug={(await params).slug.join("/")} />;
}
