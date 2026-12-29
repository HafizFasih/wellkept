import type { MouseEvent } from "react";

// The dashboard and the Guide each keep one tab, found by its name. Going to a page there isn't enough: Chrome
// and Edge on Windows load it but leave the tab in the background, so it is brought to the front too.
export const DASHBOARD = "wellkept";
export const GUIDE = "wellkept-guide";

export const showTab = (href: string, name: string) => window.open(href, name)?.focus();

/** For a link to the Guide. With Ctrl or the middle button the browser does what it always does. */
export const toGuide = (e: MouseEvent<HTMLAnchorElement>) => {
  if (e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  showTab(e.currentTarget.href, GUIDE);
};
