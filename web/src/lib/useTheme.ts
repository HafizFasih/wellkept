import { useEffect, useState } from "react";
import { choice, choose, type Choice } from "./theme";

/** The colours now, and what was chosen. Also when something else on the page, or another tab, changes them. */
export function useTheme() {
  const [now, setNow] = useState<{ dark: boolean; choice: Choice }>({ dark: false, choice: "system" });
  useEffect(() => {
    const root = document.documentElement;
    const look = () => setNow({ dark: root.dataset.theme === "dark", choice: choice() });
    look();
    const seen = new MutationObserver(look);
    seen.observe(root, { attributeFilter: ["data-theme"] });
    return () => seen.disconnect();
  }, []);
  return { ...now, choose, toggle: () => choose(now.dark ? "light" : "dark") };
}
