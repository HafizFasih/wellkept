// "Where it lives" tag. WSL is filled, Windows is outlined: readable without colour.

export function HomeTag({ id, label }: { id: string; label?: string }) {
  const wsl = id.startsWith("wsl") || id === "local";
  const text = label ?? (id === "windows" ? "Windows" : id === "local" ? "This machine" : "WSL");
  return (
    <span
      className={`inline-flex items-center rounded-[5px] px-1.5 py-px text-[11px] font-medium leading-4 ${
        wsl ? "bg-fg text-bg" : "border border-fg/70 text-fg"
      }`}
    >
      {text}
    </span>
  );
}
