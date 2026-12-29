import { explained, guideFor, INVENTORY } from "@/lib/guide";
import { FILES } from "@/lib/guide-files";
import InventoryPage from "./Inventory";

// Runs while the dashboard is built: the explanations are written once, in the Guide's pages.
const EXPLAINED = Object.fromEntries(Object.entries(INVENTORY).map(([kind, title]) => [kind, explained(FILES[guideFor("Inventory", title).slice("/docs/".length, -1)])]));

export default function Page() {
  return <InventoryPage explained={EXPLAINED} />;
}
