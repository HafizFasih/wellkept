// The logo comes from web/logo/: light.png and dark.png (for the two themes), and light-short.png and
// dark-short.png (for narrow places). To change it, replace those four (transparent background) and run
// ./scripts/build.sh. This makes what is used: the page's, the browser tab's and the Windows popup's.
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import sharp from "sharp";

const web = join(import.meta.dirname, "..");
const [out] = process.argv.slice(2); // a folder for all of them: only the test uses it
const to = (rel) => (out ? join(out, rel.split("/").pop()) : join(web, rel));
const png = { palette: true, compressionLevel: 9, effort: 10 };
const POPUP_MAX = 6000; // bytes: it travels inside a Windows command, which can't be longer than 32,000 characters
const source = (name) => sharp(join(web, "logo", `${name}.png`));

for (const name of ["light", "dark", "light-short", "dark-short"]) await source(name).resize({ height: 88 }).png(png).toFile(to(`public/logo-${name}.png`));

// The tab and the popup stand on light and on dark, and get one picture: the dark theme's, on a dark tile.
async function tile(size, colours = 256) {
  const back = Buffer.from(`<svg width="${size}" height="${size}"><rect width="${size}" height="${size}" rx="${size * 0.2}" fill="#0e0e10"/></svg>`);
  const mark = await source("dark-short").resize({ width: Math.round(size * 0.84) }).png().toBuffer();
  return sharp(back).composite([{ input: mark }]).png({ ...png, colours }).toBuffer();
}
writeFileSync(to("src/app/icon.png"), await tile(96));

let popup;
for (const colours of [256, 128, 64, 32, 16, 8]) {
  popup = await tile(144, colours);
  if (popup.length <= POPUP_MAX) break;
}
if (popup.length > POPUP_MAX) throw new Error("web/logo/dark-short.png has too much detail for a Windows popup. Use a simpler picture.");
writeFileSync(to("../src/wellkept/assets/popup-logo.png"), popup);
