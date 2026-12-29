import type { App } from "@/lib/api";

// Said only for chats from Claude's desktop app; the terminal is the normal case. Not on a phone:
// there it would leave no room for the title.
export function AppTag({ app }: { app: App }) {
  if (!app) return null;
  return (
    <span className="hidden shrink-0 text-xs text-muted sm:inline" title="Used in the Claude desktop app. You can resume it from the terminal too.">
      {app === "desktop" ? "Desktop" : "Cowork"}
    </span>
  );
}
