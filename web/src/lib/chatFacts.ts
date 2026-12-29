const count = (n: number, one: string) => `${n.toLocaleString("en-US")} ${one}${n === 1 ? "" : "s"}`;

/** How long a chat is. Messages: what you and Claude wrote. */
export const chatFacts = (turns: number, messages: number, tools: number): string =>
  [count(turns, "turn"), count(messages, "message"), tools ? `${count(tools, "tool")} used` : ""].filter(Boolean).join(", ");
