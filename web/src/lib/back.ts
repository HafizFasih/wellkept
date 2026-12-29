/** The page's own Back button: to where you were in wellkept, whichever page that was. `list` is for when
 * there is nothing to go back to (a new tab, or another site before this).
 * Not document.referrer: our server tells the browser never to send it, so it is always empty. */
export function goBack(list: () => void): void {
  const nav = (globalThis as { navigation?: { canGoBack: boolean } }).navigation; // knows of wellkept's own pages only
  if (nav ? nav.canGoBack : history.length > 1) history.back();
  else list();
}
