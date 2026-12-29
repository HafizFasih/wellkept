// Before every build: the Guide's pictures (docs/guide/images) go where the site serves them, at /images.
import { cpSync, rmSync } from "node:fs";

const to = new URL("../public/images/", import.meta.url);
rmSync(to, { recursive: true, force: true });
cpSync(new URL("../../docs/guide/images/", import.meta.url), to, { recursive: true });
