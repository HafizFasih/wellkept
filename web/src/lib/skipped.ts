// Chats the index couldn't read. Plain helper, tested in tests/skipped.test.mts.

export function skippedText(last: { unreadable: number } | null | undefined): string {
  const n = last?.unreadable ?? 0;
  if (!n) return "";
  const [chats, them] = n === 1 ? ["chat", "it"] : ["chats", "them"];
  return `${n} ${chats} couldn't be read completely, so some of ${them} may be missing or out of date here. ~/.wellkept/log.txt names ${them}.`;
}
