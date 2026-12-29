import { explained, idOf, INVENTORY } from "@/lib/guide";
import { FILES } from "@/lib/guide-files";
import InventoryPage from "./Inventory";

// Runs while the dashboard is built: the explanations are written once, in the Guide's pages.
const EXPLAINED = Object.fromEntries(Object.entries(INVENTORY).map(([kind, title]) => [kind, explained(FILES[`inventory/${idOf(title)}`])]));

export default function Page() {
  return <InventoryPage explained={EXPLAINED} />;
}
