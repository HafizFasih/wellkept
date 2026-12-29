// Weeks for the week picker, tested in tests/week.test.mts. A day is "2026-12-21" in the user's own time, a week is
// its Monday, a month is "2026-12". Counted in UTC, where every day has 24 hours.

const utc = (day: string) => new Date(`${day}T00:00:00Z`);
const text = (d: Date) => d.toISOString().slice(0, 10);

export function plus(day: string, n: number): string {
  const d = utc(day);
  d.setUTCDate(d.getUTCDate() + n);
  return text(d);
}

export const mondayOf = (day: string) => plus(day, -((utc(day).getUTCDay() + 6) % 7));
export const weekDays = (monday: string) => [0, 1, 2, 3, 4, 5, 6].map((n) => plus(monday, n));

export function monthOf(month: string, by: number): string {
  const d = utc(`${month}-01`);
  d.setUTCMonth(d.getUTCMonth() + by);
  return text(d).slice(0, 7);
}

/** Every week that touches the month. */
export function monthWeeks(month: string): string[][] {
  const out: string[][] = [];
  const end = `${monthOf(month, 1)}-01`;
  for (let m = mondayOf(`${month}-01`); m < end; m = plus(m, 7)) out.push(weekDays(m));
  return out;
}

/** "Dec 21 – 27": the browser knows which parts to leave out. The year only when it isn't this one. */
export function weekName(monday: string, today: string, locale?: string): string {
  const end = plus(monday, 6);
  const year = monday.slice(0, 4) === today.slice(0, 4) ? undefined : ("numeric" as const);
  const f = new Intl.DateTimeFormat(locale, { month: "short", day: "numeric", year, timeZone: "UTC" });
  if (!year && end.slice(0, 4) !== monday.slice(0, 4)) return `${f.format(utc(monday))} – ${f.format(utc(end))}`; // the week of New Year
  return f.formatRange(utc(monday), utc(end)).replace(/\s*–\s*/, " – ").replace(/[\u2009\u202f]/g, " ");
}

/** The weeks that can be picked, oldest first: those with chats, and this one. */
export const weeksWith = (days: Iterable<string>, today: string) => [...new Set([...days, today].map(mondayOf))].sort();

/** The next week with chats before or after this one, also when this one has none. */
export const step = (weeks: string[], now: string, by: 1 | -1) => (by > 0 ? weeks.find((w) => w > now) : weeks.findLast((w) => w < now)) ?? null;

/** The week the address asks for. What isn't a day up to today is this week. */
export function weekFrom(asked: string | null, today: string): string {
  const real = !!asked && /^\d{4}-\d\d-\d\d$/.test(asked) && !Number.isNaN(utc(asked).getTime()) && text(utc(asked)) === asked;
  return mondayOf(real && asked <= today ? asked : today);
}
