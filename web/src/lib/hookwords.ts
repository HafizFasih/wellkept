// A hook in plain words: its script's name, and when it runs (tests/hookwords.test.mts). What it does isn't guessed.
type Detail = Record<string, unknown>;
const s = (v: unknown) => (typeof v === "string" ? v : "");

const TYPES: Record<string, string> = { http: "Call to a web address", prompt: "Question to a Claude model", agent: "Job for an agent", mcp_tool: "Call to an MCP server" };

export function hookTitle(d: Detail): string {
  const guard = s(d.guard).match(/^wellkept-(.+?)(-[0-9a-f]{6})?\.sh$/);
  if (guard) return `Guard: ${guard[1].replaceAll("-", " ")}`;
  return s(d.script) || TYPES[s(d.type)] || "Command without a script";
}

const TOOLS: Record<string, string> = {
  Bash: "a command", PowerShell: "a command",
  Edit: "a file edit", Write: "a file edit", MultiEdit: "a file edit", NotebookEdit: "a file edit",
  Read: "a file read", Glob: "a search", Grep: "a search", WebFetch: "a web lookup", WebSearch: "a web lookup",
  Task: "a job for an agent", Agent: "a job for an agent", ExitPlanMode: "a finished plan", AskUserQuestion: "a question to you",
};
const CHAT: Record<string, string> = { startup: "starts", resume: "is continued", clear: "is cleared", compact: "was compacted" };
const EVENTS: Record<string, string> = {
  Stop: "When Claude finishes an answer",
  UserPromptSubmit: "When you send a message",
  Notification: "When Claude Code has a message for you",
  SessionEnd: "When a chat ends",
  SubagentStart: "When an agent starts",
  SubagentStop: "When an agent finishes",
  PreCompact: "Before a chat is compacted",
  PostCompact: "After a chat is compacted",
};

const or = (list: string[]) => (list.length < 2 ? list.join("") : `${list.slice(0, -1).join(", ")} or ${list[list.length - 1]}`);
const unique = (list: string[]) => [...new Set(list)];

/** The tools a matcher names. "": all of them. */
function tools(matcher: string): string {
  if (["", "*", ".*"].includes(matcher)) return "";
  const parts = matcher.split(/\s*[|,]\s*/);
  const known = parts.map((p) => TOOLS[p] ?? p.match(/^mcp__([\w-]+?)(__[\w.*-]*)?$/)?.[1].replace(/^/, "a tool of ") ?? (/^\w+$/.test(p) ? p : ""));
  return known.every(Boolean) ? or(unique(known)) : `tools that match ${matcher}`;
}

function moment(event: string, matcher: string): string {
  const what = tools(matcher);
  const all = !what;
  switch (event) {
    case "PreToolUse":
      return `Before ${what || "anything Claude does with a tool"}`;
    case "PostToolUse":
      return `After ${what || "anything Claude does with a tool"}`;
    case "PostToolUseFailure":
      return `After ${what || "a tool"} that failed`;
    case "PermissionRequest":
      return matcher === "ExitPlanMode" ? "When Claude asks you to approve its plan" : `When Claude asks your permission${all ? "" : ` for ${what}`}`;
    case "SessionStart": {
      const words = all ? ["starts", "is continued"] : matcher.split("|").map((m) => CHAT[m] ?? "");
      return words.every(Boolean) ? `When a chat ${or(words)}` : `When a chat starts (${matcher})`;
    }
    default:
      return (EVENTS[event] ?? `On ${event}`) + (all ? "" : ` (${matcher})`);
  }
}

export const hookWhen = (d: Detail): string => s(d.matcher) === "wellkept-off" ? "Never: this guard is turned off" : moment(s(d.event), s(d.matcher)) + (s(d.only) && `, only for ${s(d.only)}`);
