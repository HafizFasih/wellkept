// Before every build: the licence texts of everything that can ship in the dashboard, in one file at /licenses.txt.
// Taken from the installed packages, so it follows every update. web/licenses/ holds what no package brings along.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const web = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, web), "utf8").replace(/\r\n/g, "\n").trim();

function licence(folder) {
  const name = existsSync(new URL(folder, web)) && readdirSync(new URL(folder, web)).find((n) => /^licen[cs]e(\.|$)/i.test(n));
  return name ? read(folder + name) : null;
}

export function texts() {
  const locked = JSON.parse(read("package-lock.json")).packages;
  const names = new Set(["tailwindcss"]); // only its styles ship
  const add = (n) => {
    if (names.has(n) || n.startsWith("@types/")) return; // types never ship
    names.add(n);
    Object.keys(locked[`node_modules/${n}`]?.dependencies ?? {}).forEach(add);
  };
  Object.keys(locked[""].dependencies).forEach(add);
  const out = [...names].sort().map((name) => {
    const p = locked[`node_modules/${name}`];
    const text = licence(`node_modules/${name}/`);
    if (!text && name !== "client-only") throw new Error(`${name} has no licence file: look it up and put it in web/licenses/`); // client-only is an empty file
    return text && { name, title: `${name} ${p.version} (${p.license})`, text };
  });
  return [
    { name: "Fonts", title: "Fonts: Inter, Geist, Geist Mono, Bricolage Grotesque (OFL-1.1)", text: read("licenses/fonts.txt") },
    ...out.filter(Boolean),
    { name: "process", title: "process, inside next (MIT)", text: licence("node_modules/next/dist/compiled/process/") },
    { name: "core-js", title: "core-js, inside next (MIT)", text: read("licenses/core-js.txt") },
  ];
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const line = "=".repeat(80);
  const intro = "wellkept itself is under the AGPL-3.0. Its dashboard is built with the fonts and libraries below.\nThese are their licences.\n";
  writeFileSync(new URL("public/licenses.txt", web), [intro, ...texts().map((t) => `${line}\n${t.title}\n${line}\n\n${t.text}\n`)].join("\n"));
}
