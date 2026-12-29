// Light, dark, or the same as the computer (nothing saved). One small script decides it, before the first
// paint so nothing flashes, and again when the computer or another tab changes it.

export type Choice = "system" | "light" | "dark";
export const CHOICES: [Choice, string][] = [["system", "Same as computer"], ["light", "Light"], ["dark", "Dark"]];
const KEY = "wk_theme";

export const SCRIPT = `(function(){var d=document.documentElement,m=matchMedia("(prefers-color-scheme: dark)"),f=function(){var t=null;try{t=localStorage.getItem("${KEY}")}catch(e){}d.dataset.theme=t==="dark"||t==="light"?t:m.matches?"dark":"light"};f();m.addEventListener("change",f);addEventListener("storage",f)})()`;

export function choice(): Choice {
  const t = localStorage.getItem(KEY);
  return t === "light" || t === "dark" ? t : "system";
}

export function choose(c: Choice) {
  if (c === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, c);
  dispatchEvent(new Event("storage")); // the browser tells only the other tabs
}
