// The token line under each message of a chat. No imports, so the tests run without a build.

// One turn, from Claude Code's own counts. null when it saved none.
export type TurnTokens = { read: number; wrote: number; times: number; helpers_read: number; helpers_wrote: number };

const KEPT = 20_000; // letters of one message wellkept keeps (TEXT_CAP in parse/transcript.py)

export function amount(n: number): string {
  if (n < 1000) return String(n);
  const [value, unit] = n < 999_500 ? [n / 1000, "k"] : [n / 1_000_000, "M"];
  return (value < 9.95 ? value.toFixed(1).replace(/\.0$/, "") : String(Math.round(value))) + unit;
}

const tokens = (n: number) => `${amount(n)} ${n === 1 ? "token" : "tokens"}`;

// Your own message isn't counted by Claude Code, so this is a guess: about 4 letters to a token.
export function typed(text: string): string {
  const n = Math.ceil(text.trim().length / 4);
  return !n ? "" : text.length >= KEPT ? `more than ${tokens(KEPT / 4)}` : `≈ ${tokens(n)}`;
}

export function spent(t: TurnTokens): { line: string; more: string } {
  const helpers = t.helpers_read || t.helpers_wrote ? ` · helpers wrote ${amount(t.helpers_wrote)}, read ${amount(t.helpers_read)}` : "";
  const exact = (n: number) => n.toLocaleString("en-US");
  return {
    line: `Claude wrote ${tokens(t.wrote)} · read ${amount(t.read)} (${t.times === 1 ? "the whole chat" : `the chat, ${exact(t.times)} times`})${helpers}`,
    more: `Wrote ${exact(t.wrote)} tokens, with its thinking and steps. Read ${exact(t.read)} tokens: the chat again before each answer or step. Reading again costs far less than writing.`,
  };
}
