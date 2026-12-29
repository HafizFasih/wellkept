"use client";

import { useEffect, useState } from "react";

// "On this page": the last heading that has passed the top is the one being read. At the end of the page
// the last ones can't reach the top: there the one just clicked counts, else the last.
export function OnThisPage({ list }: { list: { id: string; text: string }[] }) {
  const [on, setOn] = useState<string | undefined>(list[0]?.id);
  useEffect(() => {
    const look = () => {
      const passed = list.filter((h) => (document.getElementById(h.id)?.getBoundingClientRect().top ?? Infinity) < 160);
      const end = innerHeight + scrollY >= document.documentElement.scrollHeight - 4;
      const asked = list.find((h) => `#${h.id}` === location.hash && document.getElementById(h.id)!.getBoundingClientRect().top >= 0);
      setOn((end && scrollY > 0 ? (asked ?? list.at(-1)) : (passed.at(-1) ?? list[0]))?.id);
    };
    look();
    addEventListener("scroll", look, { passive: true });
    addEventListener("hashchange", look);
    return () => {
      removeEventListener("scroll", look);
      removeEventListener("hashchange", look);
    };
  }, [list]);
  return (
    <nav aria-label="On this page" className="text-sm">
      <p className="mb-2 font-medium">On this page</p>
      {list.map((h) => (
        <a key={h.id} href={`#${h.id}`} aria-current={h.id === on ? "true" : undefined} className={`block border-l py-1 pl-3 transition-colors duration-150 ${h.id === on ? "border-accent text-accent" : "border-line text-muted hover:text-fg"}`}>
          {h.text}
        </a>
      ))}
    </nav>
  );
}
