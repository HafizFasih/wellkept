import { sections } from "@/lib/guide";
import { FILES, PAGES } from "@/lib/guide-files";

// Written once, when the dashboard is built. The search asks for it when it is first opened.
export const dynamic = "force-static";
export const GET = () => Response.json(PAGES.flatMap((p) => sections(p, FILES[p.slug])));
