import { asset } from "@/lib/guide";

// The pictures are made from web/logo/ by the build: one for each theme, and a short one for narrow places.
export function Logo({ height, short = false }: { height: number; short?: boolean }) {
  const src = (theme: string) => asset(`/logo-${theme}${short ? "-short" : ""}.png`);
  return (
    <>
      {/* eslint-disable @next/next/no-img-element */}
      <img src={src("light")} alt="" style={{ height }} className="w-auto max-w-none shrink-0 dark:hidden" />
      <img src={src("dark")} alt="" style={{ height }} className="hidden w-auto max-w-none shrink-0 dark:block" />
    </>
  );
}
