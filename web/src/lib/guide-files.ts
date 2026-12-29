import { readFileSync } from "node:fs";
import { join } from "node:path";
import { type Config, pagesOf, slugsOf } from "./guide";

// Runs only while the dashboard is built: the Guide needs no server call and no network.
const root = join(process.cwd(), "..");
// Git on Windows may write the files with \r\n.
const read = (path: string) => readFileSync(join(root, path), "utf8").replace(/\r\n/g, "\n");
const config: Config = JSON.parse(read("docs/guide/docs.json"));

export const FILES = Object.fromEntries(config.navigation.tabs.flatMap((t) => t.groups.flatMap(slugsOf)).map(({ slug }) => [slug, read(`docs/guide/${slug}.mdx`)]));
export const PAGES = pagesOf(config, FILES);
export const VERSION = read("src/wellkept/__init__.py").match(/__version__ = "(.+)"/)![1];
