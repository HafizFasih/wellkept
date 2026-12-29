// The Guide as a public website (GitHub Pages), in web/site/: the same build, without the dashboard's pages.
import { execSync } from "node:child_process";
import { cpSync, readdirSync, rmSync, writeFileSync } from "node:fs";

const base = "/wellkept"; // the repository's name is the site's folder
const web = new URL("../", import.meta.url), out = new URL("out/", web), site = new URL("site/", web);
execSync("npm run build", { cwd: web, stdio: "inherit", env: { ...process.env, NEXT_PUBLIC_SITE_BASE: base } });
rmSync(site, { recursive: true, force: true });
const keep = (name) => ["docs", "_next", "images", "licenses.txt"].includes(name) || /^(logo|icon).*\.png$/.test(name);
for (const name of readdirSync(out).filter(keep)) cpSync(new URL(name, out), new URL(name, site), { recursive: true });
rmSync(out, { recursive: true }); // its addresses are the site's: it must never end up in the package
const go = `<!doctype html><meta charset="utf-8"><title>wellkept guide</title><meta http-equiv="refresh" content="0; url=${base}/docs/"><a href="${base}/docs/">The wellkept guide</a>\n`;
writeFileSync(new URL("index.html", site), go);
writeFileSync(new URL("404.html", site), go); // an old or mistyped address
writeFileSync(new URL(".nojekyll", site), ""); // or GitHub leaves _next out
