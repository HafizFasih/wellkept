import { ORDERS, orderOf, ordersFor } from "@/lib/order";

// The order of a list, at the right above it; on a phone below the filters. `list` says which choices
// it has (lib/order.ts). The first is its usual order, and stays out of the address: onChange gives "".
export function OrderSwitch({ list, value, onChange, className = "" }: { list: string; value: string; onChange: (sort: string) => void; className?: string }) {
  const orders = ordersFor(list);
  const now = orderOf(list, value);
  return (
    <div role="radiogroup" aria-label="Order" className={`flex w-fit max-w-full flex-wrap rounded-lg border border-line bg-surface p-0.5 text-sm ${className}`}>
      {orders.map((o) => (
        <button key={o} role="radio" aria-checked={now === o} onClick={() => onChange(o === orders[0] ? "" : o)} className={`whitespace-nowrap rounded-md px-3 py-1 ${orders.length > 3 ? "max-sm:px-1.5 max-sm:text-[13px]" : ""} transition-colors duration-150 ${now === o ? "bg-fg text-bg" : "text-muted hover:text-fg"}`}>
          {ORDERS[o]}
        </button>
      ))}
    </div>
  );
}
