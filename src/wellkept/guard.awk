# Reads the tool call that Claude Code sends (one line of JSON) and ends with 42 to stop it, else 0.
# It splits the command the way a shell does (quotes, pipes, $(...), heredocs) and looks at each part.
# KIND=env: stops printing or committing a .env file; loading one stays allowed.
# KIND=command: stops the commands in STOP (one per line).
BEGIN {
  KIND = ENVIRON["KIND"]; F = 0
  RULES = split(ENVIRON["STOP"], RULE, "\n")
}
match($0, /[{,]"command":"/) {
  PS = $0 ~ /"tool_name":"PowerShell"/
  if (KIND == "env" && $0 !~ /\.(\\.|["'\\])*[e?*[{]/) exit 0
  if (KIND == "command") {
    seen = $0 ~ /\\\\|\\"|'/  # quotes or backslashes can hide the word
    for (r = 1; r <= RULES; r++) { split(RULE[r], T, " "); if (index($0, T[1])) seen = 1 }
    if (!seen && !PS) exit 0
  }
  text = unjson(substr($0, RSTART + RLENGTH))
  parse(text, 0)
  exit 0
}
function stop() { exit 42 }

function unjson(s,   out, c) {
  out = ""
  while (match(s, /["\\]/)) {
    out = out substr(s, 1, RSTART - 1)
    if (substr(s, RSTART, 1) == "\"") return out
    c = substr(s, RSTART + 1, 1)
    if (c == "u") { out = out "?"; s = substr(s, RSTART + 6); continue }
    out = out (c == "n" ? "\n" : c == "t" ? "\t" : c == "r" ? "\r" : c == "b" || c == "f" ? " " : c)
    s = substr(s, RSTART + 2)
  }
  return out s
}

# One frame per $(...) or `...`: its words W, the word being read CUR, SAFE = what it prints goes into a
# variable or another program, PEND = this pipeline prints a .env file so far, KEEP = it goes into a
# PowerShell variable. LOOPX / LOOPP: the loop being read exports / prints its lines.
# Places where ( | ; and new lines don't start a command: ARR in x=(...), TST in [[ ]], PAT in a case pattern.
function frame(safe) { F++; N[F] = 0; CUR[F] = ""; HAS[F] = 0; SAFE[F] = safe; PEND[F] = 0; NAMES[F] = 0; TO[F] = ""; IN[F] = OUT[F] = ""; DEEP[F] = KEEP[F] = LOOPX[F] = LOOPP[F] = CALL[F] = ARR[F] = TST[F] = PAT[F] = CASES[F] = 0; return F }
function add(f, c) { CUR[f] = CUR[f] c; HAS[f] = 1 }
# Quoted wildcards aren't wildcards: kept as control characters.
function lit(c) { return c == "*" ? "\003" : c == "?" ? "\004" : c == "[" ? "\005" : c == "{" ? "\006" : c }
function raw(w) { gsub(/\003/, "*", w); gsub(/\004/, "?", w); gsub(/\005/, "[", w); gsub(/\006/, "{", w); return w }

function drop(f) { CUR[f] = ""; HAS[f] = 0 }
function endword(f,   k) {
  if (!HAS[f]) return
  if (!PS && !ARR[f] && TO[f] == "" && CUR[f] ~ /^(\[\[|\]\]|in)$/) {
    k = first(f)
    if (CUR[f] == "[[" && k > N[f]) TST[f] = 1
    else if (CUR[f] == "]]") TST[f] = 0
    else if (CUR[f] == "in" && W[f, k] == "case" && N[f] == k + 1) { CASES[f]++; PAT[f] = 1; N[f] = 0; drop(f); return }
  }
  if (TO[f] == "<") IN[f] = CUR[f]
  else if (TO[f] == ">") OUT[f] = CUR[f]
  else if (TO[f] == "2>") ;
  else W[f, ++N[f]] = CUR[f]
  TO[f] = CUR[f] = ""; HAS[f] = 0
}

function endcmd(f, sep,   r) {
  endword(f)
  if (N[f] || IN[f] != "") {
    r = KIND == "env" ? judge(f) : rules(f)
    if (kept(f)) KEEP[f] = 1
    if (W[f, 1] == "esac" && CASES[f]) CASES[f]--
    if (r == 1 && !SAFE[f] && !KEEP[f]) PEND[f] = 1
    if (r == 2 || OUT[f] == "/dev/null" || isenv(OUT[f], 0)) PEND[f] = 0
  }
  N[f] = 0; IN[f] = OUT[f] = TO[f] = ""
  if (sep != "|") { if (PEND[f]) stop(); NAMES[f] = KEEP[f] = 0 }
  CALL[f] = 0
}

function parse(s, safe,   n, i, c, d, f, q, top, KINDOF, PARENT, SQ, AC, hd, HD, HB, k, j, line, body, e) {
  n = length(s); f = top = frame(safe); q = ""; hd = 0
  for (i = 1; i <= n; i++) {
    c = substr(s, i, 1); d = substr(s, i + 1, 1)
    if (q == "'") { if (c == "'") q = ""; else add(f, lit(c)); continue }
    if (c == "`" && PS) { i++; if (d != "\n") add(f, lit(d)); continue }
    if (c == "\\" && !PS) { i++; if (d != "\n") add(f, lit(d)); continue }
    if (c == "$" && d == "(" && substr(s, i + 2, 1) == "(" && (j = index(substr(s, i), "))"))) { add(f, "0"); i += j; continue }
    if (c == "$" && d == "\"" && q == "" && !PS) continue
    if (c == "$" && d == "'" && q == "" && !PS) {  # $'...': here \' doesn't end the text
      HAS[f] = 1
      for (i += 2; i <= n && (c = substr(s, i, 1)) != "'"; i++) { if (c == "\\") c = substr(s, ++i, 1); add(f, lit(c)) }
      continue
    }
    if (q == "" && PAT[f]) {
      if (c == ")") { PAT[f] = N[f] = 0; drop(f); continue }
      if (c ~ /[ \t\r\n;&|(]/) {
        if (CUR[f] != "esac") { drop(f); continue }
        PAT[f] = N[f] = 0; CASES[f]--; drop(f)
      }
    }
    if (q == "" && ARR[f] && c ~ /[ \t\r\n)]/) {
      endword(f)
      if (c == ")") { N[f] = ARR[f] - 1; ARR[f] = 0; add(f, AC[f] "x") }
      continue
    }
    if (q == "" && TST[f]) {
      if (CUR[f] == "]]" && c ~ /[ \t\r\n;&|)]/) endword(f)
      else if (c ~ /[()|&<>;\n]/) { endword(f); continue }
    }
    if ((c == "$" && d == "(") || (c == "`" && KINDOF[f] != "`")) {
      k = f; f = frame(SAFE[k] || ARR[k] || used(k, s, i)); PARENT[f] = k; SQ[f] = q; KINDOF[f] = c == "`" ? "`" : ")"; q = ""
      if (c == "$") i++
      continue
    }
    if (c == "`" || (c == ")" && q == "" && KINDOF[f] == ")" && !DEEP[f])) {
      endcmd(f, ";"); q = SQ[f]; f = PARENT[f]; add(f, "$v"); continue
    }
    if (c == "$" && d == "{" && (j = index(substr(s, i), "}"))) { add(f, "$v"); i += j - 1; continue }
    if (q == "\"") { if (c == "\"") q = ""; else add(f, lit(c)); continue }
    if (c == "'" || c == "\"") {
      if (PS && !HAS[f] && !CALL[f] && (!N[f] || (N[f] == 2 && kept(f)))) add(f, "\007")  # just text, unless & starts it
      q = c; HAS[f] = 1; continue
    }
    if (c == " " || c == "\t" || c == "\r") { endword(f); continue }
    if (c == "\n") {
      endcmd(f, ";")
      for (k = 1; k <= hd; k++) {  # heredocs that started on this line
        body = ""
        while (i < n) {
          j = index(substr(s, i + 1), "\n"); line = j ? substr(s, i + 1, j - 1) : substr(s, i + 1)
          i += j ? j : length(line)
          e = line; sub(/^\t+/, "", e)
          if (e == HD[k]) break
          if (HB[k] == 2) body = body line "\n"
        }
        if (HB[k] == 2 && !SAFE[f] && code(body)) stop()
      }
      if (hd && i < n && substr(s, i, 1) != "\n") i--
      hd = 0; continue
    }
    if (c == "#" && !HAS[f]) { j = index(substr(s, i), "\n"); if (!j) break; i += j - 2; continue }
    if (c == ";") { endcmd(f, ";"); if (CASES[f] && d ~ /[;&]/) { while (substr(s, i + 1, 1) ~ /[;&]/) i++; PAT[f] = 1 } continue }
    if (PS && c == "=" && (N[f] == 0 && CUR[f] ~ /^\$[A-Za-z_][A-Za-z0-9_:]*\+?$/)) { sub(/\+$/, "", CUR[f]); endword(f); add(f, "="); endword(f); continue }
    if (c == "|") { if (d == "|") { i++; endcmd(f, ";") } else { if (d == "&") i++; endcmd(f, "|") } continue }
    if (c == "&") {
      if (d == ">") { endword(f); continue }
      if (d == "&") i++
      endcmd(f, ";"); CALL[f] = 1; continue
    }
    if (c == "(" && !PS && assign(CUR[f]) && CUR[f] ~ /=$/) { AC[f] = CUR[f]; ARR[f] = N[f] + 1; drop(f); continue }
    if (c == "(") { if (HAS[f] || !N[f]) { endcmd(f, ";") } else if (PS) { k = f; f = frame(SAFE[k] || used(k, s, i)); PARENT[f] = k; SQ[f] = ""; KINDOF[f] = ")"; continue } else endcmd(f, ";"); DEEP[f]++; continue }
    if (c == ")") { if (DEEP[f]) DEEP[f]--; endcmd(f, "|"); continue }
    if (PS && c == "{") {  # a script block: commands of its own, then the pipeline goes on
      j = block(s, i); body = substr(s, i + 1, j - i - 1); i = j
      k = first(f)
      if (k <= N[f] && base(W[f, k]) ~ /^(foreach-object|%)$/ && quiet(body, 1)) PEND[f] = 0
      parse(body, SAFE[f] || KEEP[f] || kept(f)); add(f, "\006"); endword(f); continue
    }
    if (c == "<") {
      if (d == "<" && substr(s, i + 2, 1) == "<") { endword(f); i += 2; continue }
      if (d == "<") {
        if (!match(substr(s, i + 2), /^-?[ \t]*('[^'\n]+'|"[^"\n]+"|\\?[A-Za-z0-9_.!-]+)/)) { i++; continue }
        e = substr(s, i + 2, RLENGTH); i += RLENGTH + 1
        gsub(/^-?[ \t]*|["'\\]/, "", e); endword(f)
        j = body_for(f); line = substr(s, i + 1); sub(/\n.*/, "", line)
        if (line ~ /\|[ \t]*(sudo[ \t]+)?([^ \t|;]*\/)?(ba|z|da|k|s)?sh([ \t;)&|]|$)/) j = 0
        else if (line ~ /\|[ \t]*(python[0-9.]*|node|perl|ruby|php)([ \t;)&|]|$)/) j = 2
        if (j) { HD[++hd] = e; HB[hd] = j }  # 0: a shell runs the lines, so they are read as commands
        continue
      }
      if (d == "(") { endword(f); k = f; f = frame(SAFE[k] || loader(W[k, 1]) || (W[k, 1] == "done" && LOOPX[k] && !LOOPP[k])); PARENT[f] = k; SQ[f] = ""; KINDOF[f] = ")"; i++; continue }
      endword(f); TO[f] = "<"; if (d == "&") i++
      continue
    }
    if (c == ">") {
      e = 1
      if (CUR[f] ~ /^[0-9]$/) { e = CUR[f]; CUR[f] = ""; HAS[f] = 0 }
      endword(f)
      while (substr(s, i + 1, 1) ~ /[>&|]/) i++
      TO[f] = e == 1 ? ">" : "2>"; continue
    }
    add(f, c)
  }
  while (f != top) { endcmd(f, ";"); f = PARENT[f] }
  endcmd(f, ";")
}

function low(w) { return PS ? tolower(w) : w }
function base(w) { w = raw(w); if (PS) gsub(/\\/, "/", w); sub(/.*\//, "", w); sub(/\.(exe|cmd)$/, "", w); return low(w) }
function assign(w) { return w ~ /^[A-Za-z_][A-Za-z0-9_]*\+?=/ }
function loader(w) { return w == "source" || w == "." || w == "export" || w == "eval" }

# PowerShell: $x = ... keeps what the pipeline prints.
function kept(f) { return PS && W[f, 1] ~ /^\$/ && N[f] > 1 && W[f, 2] ~ /^\+?=$/ }
# Where the { at i ends.
function block(s, i,   n, c, q, deep) {
  n = length(s); q = ""; deep = 0
  for (; i <= n; i++) {
    c = substr(s, i, 1)
    if (c == "`" && q != "'") i++
    else if (q != "") { if (c == q) q = "" }
    else if (c == "'" || c == "\"") q = c
    else if (c == "{") deep++
    else if (c == "}" && !--deep) return i
  }
  return n + 1
}
# Does the body of a PowerShell loop keep its lines to itself? load=1: it must also set variables with them.
function quiet(t, load) {
  t = tolower(t)
  if (t ~ /write-|out-|echo|(^|[;{\n])[ \t]*\$[a-z_][a-z0-9_]*[ \t]*([;}\n]|$)/) return 0
  return !load || t ~ /setenvironmentvariable|(set|new)-(item|content)[^;]*env:|\$env:[a-z_][a-z0-9_]*[ \t]*=/
}

# The next word after something that only stands in front of a command (sudo, then, X=1 ...); 0: k is the command.
function past(f, k,   w, o) {
  w = base(W[f, k])
  if (PS && W[f, k] ~ /^\$/ && k < N[f] && W[f, k + 1] ~ /^(\+?=|in)$/) return k + 2
  if (w == "function") return k + 2
  if (assign(W[f, k]) || w ~ /^(do|then|else|elif|if|while|until|!|\{|\}|command|builtin|exec|nohup|&)$/) return k + 1
  if (w !~ /^(sudo|doas|env|xargs|nice|timeout|stdbuf|time)$/) return 0
  for (k++; k <= N[f] && W[f, k] ~ /^-/; k++) {
    o = W[f, k]
    if ((w == "sudo" && o ~ /^-[ugpCDhrT]$/) || (w == "xargs" && o ~ /^-[nPILsda]$/) || (w == "nice" && o == "-n") || (w == "env" && o ~ /^-[uC]$/) || (w == "timeout" && o ~ /^-[ks]$/) || (w == "time" && o ~ /^-[fo]$/)) k++
  }
  return w == "timeout" ? k + 1 : k
}
function first(f,   k, j) { for (k = 1; k <= N[f] && (j = past(f, k)); k = j); return k }

# Is what $(...) prints here used (a variable, an argument) and not shown?
function used(f, s, i,   k, w, j) {
  if (kept(f)) return 1
  k = first(f)
  if (k > N[f]) return assign(CUR[f]) || (N[f] > 0 && base(W[f, 1]) == "env")
  w = base(W[f, k])
  if (w == "for") {  # the loop's body comes after this
    s = substr(s, i); if (j = index(s, "done")) s = substr(s, 1, j - 1)
    return s ~ /(^|[^A-Za-z_])export / && s !~ /(echo|printf|print)[^;\n]*\$/
  }
  if (PS && w == "foreach") return !(j = index(s = substr(s, i), "{")) || quiet(substr(s, j + 1, block(s, j) - j - 1), 0)
  return w !~ /^(echo|printf|print|cat|tee|write-output|write-host)$/
}

# What a heredoc's text is for. 0: a shell runs it. 2: code for another language. 1: just text.
function body_for(f,   w) {
  w = base(W[f, first(f)])
  if (w ~ /^(sh|bash|zsh|dash|ksh|ssh|wsl)$/) return 0
  return w ~ /^(python[0-9.]*|node|perl|ruby|php|bun|deno|uv)$/ ? 2 : 1
}

# The text of `sh -c "..."` or eval is a command too, and what cmd, powershell, iex or Start-Process start.
function inner(f, k,   w, t, j, was, re) {
  w = tolower(base(W[f, k])); t = ""
  if (w ~ /^(cmd|powershell|pwsh|iex|invoke-expression|start-process|saps)$/) {
    re = w == "cmd" ? "^//?[ck]$" : w ~ /^p/ ? "^-c[a-z]*$" : ""
    j = k + 1
    if (re != "") { while (j <= N[f] && tolower(W[f, j]) !~ re) j++; j++ }
    for (; j <= N[f]; j++) if (w !~ /^s/ || W[f, j] !~ /^-/) t = t " " raw(W[f, j])
    was = PS; PS = 1
    if (t != "") parse(t, SAFE[f] || KEEP[f] || (was && kept(f)))
    PS = was; return
  }
  if (w == "eval") { for (j = k + 1; j <= N[f]; j++) t = t " " raw(W[f, j]) }
  else if (w ~ /^(sh|bash|zsh|dash|ksh)$/) { for (j = k + 1; j < N[f]; j++) if (W[f, j] ~ /^-[a-z]*c$/) { t = raw(W[f, j + 1]); break } }
  if (t != "") parse(t, SAFE[f])
}

# ---- KIND=command

function rules(f,   k, r) {
  for (k = 1; k && k <= N[f]; k = past(f, k)) for (r = 1; r <= RULES; r++) if (is_rule(f, k, r)) stop()
  if ((k = first(f)) <= N[f]) inner(f, k)
  return 0
}
function is_rule(f, k, r,   n, T, t, j, i, ok) {
  n = split(RULE[r], T, " ")
  if (base(W[f, k]) != low(T[1]) && raw(W[f, k]) != T[1]) return 0
  j = k + 1
  for (t = 2; t <= n; t++) {
    if (T[t] ~ /^-/) {  # an option may stand anywhere
      if (!has(f, k, T[t], T[1], T[2])) return 0
    } else {            # a word must be the next one that isn't an option
      while (j <= N[f] && W[f, j] ~ /^-/) j += T[1] == "git" && W[f, j] ~ /^-[Cc]$/ ? 2 : 1
      if (j > N[f] || low(raw(W[f, j])) != low(T[t])) return 0
      j++
    }
  }
  return 1
}

# Is this option there, also inside -rfv, split up, or (git, rm) by its long name?
function has(f, k, want,   c, s, i, o, all) {
  for (i = k + 1; i <= N[f]; i++) if (raw(W[f, i]) == want) return 1
  c = base(W[f, k]); s = ""
  if (c == "git") for (i = k + 1; i <= N[f]; i++) { if (W[f, i] ~ /^-[Cc]$/) i++; else if (W[f, i] !~ /^-/) { s = W[f, i]; break } }
  want = short(c, s, want)
  if (want !~ /^-[A-Za-z][A-Za-z]?[A-Za-z]?$/) return 0
  all = ""
  for (i = k + 1; i <= N[f] && W[f, i] != "--"; i++) {
    o = short(c, s, raw(W[f, i]))
    if (c == "git" && s == "commit" && o ~ /^-[A-Za-z]*m/) { if (o ~ /m$/) i++; sub(/m.*/, "m", o) }
    if (o ~ /^-[A-Za-z]+$/ && length(o) < 7) all = all o
  }
  for (i = 2; i <= length(want); i++) if (!index(all, substr(want, i, 1))) return 0
  return 1
}
function short(c, s, o) {
  if (c == "rm" && o ~ /^-[A-Za-z]+$/) gsub(/R/, "r", o)
  if (c != "git" && c != "rm") return o
  if (o == "--force") return "-f"
  if (o == "--recursive") return "-r"
  if (o == "--all") return s == "add" ? "-A" : "-a"
  return s == "commit" && o == "--no-verify" ? "-n" : o
}

# ---- KIND=env

# Does this word name a .env file? wild=1: also when its wildcards are quoted (find -name '*.env*').
function isenv(w, wild,   r, i, c) {
  if (PS) { gsub(/\\/, "/", w); sub(/,.*/, "", w) }
  if (wild) { w = raw(w); sub(/^\*/, "", w) }
  if (w !~ /[*?[{]/) sub(/.*[\/:]/, "", w); else sub(/^[^{]*[\/:]/, "", w)
  if (w ~ /[\003-\006]/ || w ~ /(example|sample|template|dist|defaults?|schema)(\.[a-z]+)?$/) return 0
  if (w !~ /[*?[{]/) return w ~ /^\.env([._~-].*)?$/
  if (w !~ /^[.{]/) return 0
  r = ""
  for (i = 1; i <= length(w); i++) {
    c = substr(w, i, 1)
    if (c == "[") { r = r "["; if (substr(w, i + 1, 1) == "!") { r = r "^"; i++ } while (++i <= length(w) && (c = substr(w, i, 1)) != "]") r = r c; r = r "]" }
    else if (c == "{") r = r "("
    else r = r (c == "}" ? ")" : c == "," ? "|" : c == "*" ? ".*" : c == "?" ? "." : c ~ /[A-Za-z0-9_\/-]/ ? c : "[" c "]")
  }
  if (r ~ /\(/ && r !~ /\)/) return 0
  r = "^(" r ")$"
  return ".env" ~ r || ".env.local" ~ r
}
# The value of an exclude option isn't a file that is read.
function anyenv(f, k,   j, zip) {
  zip = base(W[f, k - 1]) == "zip"
  for (j = k; j <= N[f]; j++) {
    if (W[f, j] ~ /^--(exclude|ignore|exclude-from)$/) { j++; continue }
    if (zip && W[f, j] == "-x") { while (j < N[f] && W[f, j + 1] !~ /^-/) j++; continue }
    if (W[f, j] !~ /^-/ && isenv(W[f, j], 0)) return 1
  }
  return 0
}
function opt(f, k, re,   j) { for (j = k + 1; j <= N[f]; j++) if (W[f, j] ~ re) return 1; return 0 }

# Program text (python -c, a heredoc) that opens a .env file and prints something.
function code(t) {
  if (t !~ /(open|readFileSync|readFile|Path|read_text|file_get_contents|File\.read)\( *[rfb]?["'`]([^"'`]*\/)?\.env(\.[a-z]+)?["'`]/) return 0
  return t !~ /\.env\.(example|sample|template)["'`]/ && t ~ /print|console\.|stdout|puts|echo/
}

# Only the names, never a value: s/=.*// or s/=.*/=***/
function names_only(w) { w = raw(w); return w ~ /^s(\/=\.\*\$?\/[^&\/\\]*\/|\|=\.\*\$?\|[^&|\\]*\|)[gp]*$/ }

# One command. 1: it prints a .env file. 2: whatever came through the pipe isn't printed. 0: neither.
function judge(f,   k, w, j, s, hit, p, x) {
  k = first(f)
  if (k > N[f]) return isenv(IN[f], 0)
  w = base(W[f, k]); hit = anyenv(f, k + 1); x = 0
  for (j = 1; j < k; j++) if (base(W[f, j]) == "xargs") x = NAMES[f]
  inner(f, k)
  if (base(W[f, 1]) == "do") LOOPX[f] = LOOPP[f] = 0
  if (w == "export") LOOPX[f] = 1
  if (w ~ /^(echo|printf|print|cat|tee)$/ && OUT[f] == "") for (j = k + 1; j <= N[f]; j++) if (W[f, j] ~ /\$/) LOOPP[f] = 1

  if (w == "git") {
    for (j = k + 1; j <= N[f] && W[f, j] ~ /^-/; j++) if (W[f, j] ~ /^-[Cc]$/) j++
    s = W[f, j]
    if (s == "add" || s == "stage") { if (anyenv(f, j + 1)) stop(); return 0 }
    if (s == "commit") {
      for (j++; j <= N[f]; j++) {
        if (W[f, j] ~ /^(-[a-z]*[mFCct]|--(message|file|author|date|template|trailer|fixup|squash))$/) { j++; continue }
        if (W[f, j] !~ /^-/ && isenv(W[f, j], 0)) stop()
      }
      return 0
    }
    if (s == "update-index") { if (!opt(f, j, "^--(no-)?(assume-unchanged|skip-worktree|force-remove|remove|refresh)$") && anyenv(f, j + 1)) stop(); return 0 }
    if (s == "diff" && opt(f, j, "^(--(stat|shortstat|numstat|name-only|name-status|quiet|summary)|-s)$")) return 0
    if (s ~ /^(show|cat-file|diff|blame|annotate)$/) return anyenv(f, j + 1)
    return s ~ /^(log|stash)$/ && opt(f, j, "^(-p|--patch|show)$") && anyenv(f, j + 1)
  }
  if (w == "diff" && opt(f, k, "^(-q|--brief)$")) return 0
  if (w ~ /^(wc|sha[0-9]*sum|md5sum|cksum)$/) return 2
  if (w == "cut") {
    p = 0; s = 0
    for (j = k + 1; j <= N[f]; j++) {
      if (raw(W[f, j]) ~ /^-d=?$/ || W[f, j] == "-d=") p = 1
      if (W[f, j] == "-f1" || (W[f, j] == "-f" && W[f, j + 1] == "1")) s = 1
    }
    return p && s ? 2 : hit || isenv(IN[f], 0)
  }
  if (w ~ /^(select-string|sls)$/) {
    p = 0; hit = isenv(IN[f], 0)
    for (j = k + 1; j <= N[f]; j++) {
      s = low(W[f, j])
      if (s ~ /^-q/) return 2
      if (s ~ /^-(pat|pattern)$/) { p = 1; j++; continue }
      if (s ~ /^-(encoding|context|exclude|include|culture)$/) { j++; continue }
      if (s ~ /^-(path|literalpath)$/) { if (isenv(W[f, ++j], 0)) hit = 1; continue }
      if (s ~ /^-/) continue
      if (!p) { p = 1; continue }
      if (isenv(W[f, j], 0)) hit = 1
    }
    return hit
  }
  if (w ~ /^([efz]?grep|rg|ugrep|ag)$/) {
    if (opt(f, k, "^(-[a-zA-Z]*[cqlL][a-zA-Z]*|--quiet|--silent|--count|--files-with-matches|--files-without-match)$")) return 2
    p = 0; hit = isenv(IN[f], 0) || x
    if (opt(f, k, "^(-[a-zA-Z]*e|--regexp|--regexp=.*)$")) p = 1
    for (j = k + 1; j <= N[f]; j++) {
      if (W[f, j] ~ /^--include=/) { s = W[f, j]; sub(/^--include=/, "", s); if (isenv(s, 1)) hit = 1; continue }
      if (W[f, j] == "-g" || W[f, j] == "--glob") { if (isenv(W[f, ++j], 1)) hit = 1; continue }
      if (W[f, j] ~ /^-/) { if (W[f, j] ~ /^-(m|A|B|C|t|f|[a-zA-Z]*e|-max-count|-regexp|-exclude|-exclude-dir|-ignore)$/) j++; continue }
      if (!p) { p = 1; s = raw(W[f, j]); if (opt(f, k, "^-[a-zA-Z]*o[a-zA-Z]*$") && s ~ /^\^(\[(\^=[^]]*|[A-Za-z0-9_-]+)\]|\\w)[*+](=|\(\?==\))?$/) return 2; continue }
      if (isenv(W[f, j], 0)) hit = 1
    }
    return hit
  }
  if (w == "sed") {
    if (opt(f, k, "^(-[nEr]*i.*|--in-place.*)$")) return 0
    for (j = k + 1; j <= N[f] && W[f, j] ~ /^-/; j++) if (W[f, j] ~ /^-[nEr]*e$/) j++
    if (names_only(W[f, j]) || names_only(W[f, j - 1])) return 2
    return hit || isenv(IN[f], 0) || x
  }
  if (w ~ /^[gmn]?awk$/) {
    p = opt(f, k, "^-F.?=.?$")
    for (j = k + 1; j < N[f]; j++) if (W[f, j] == "-F" && W[f, j + 1] == "=") p = 1
    if (p) for (j = k + 1; j <= N[f]; j++) if (raw(W[f, j]) ~ /^[^{}(]*[{] *print \$1 *;? *}$/) return 2
    return hit || isenv(IN[f], 0) || x
  }
  if (w ~ /^(cp|mv|ln|install|scp|rsync)$/) {
    s = W[f, N[f]]
    if (isenv(s, 0)) { for (j = k + 1; j < N[f]; j++) if (W[f, j] !~ /^-/ && !isenv(W[f, j], 0)) return 0; return w ~ /^(scp|rsync)$/ && s ~ /:/ }
    if (!hit || s ~ /^(\.|.*\/|.*\/?\.\.)$/ && s !~ /:/) return 0
    stop()
  }
  if (w ~ /^(python[0-9.]*|node|perl|ruby|php|bun|deno|uv)$/) {
    for (j = k + 1; j < N[f]; j++) if (W[f, j] ~ /^-[a-zA-Z]*[cepr]$/ || W[f, j] == "--eval" || W[f, j] == "--print") if (code(raw(W[f, j + 1]))) return 1
    return w == "perl" && hit && opt(f, k, "^-[a-z]*[np][a-z]*$")
  }
  if (w == "find" || w == "fd" || w == "fdfind") {
    for (j = k + 1; j <= N[f]; j++) {
      if (W[f, j] ~ /^(-E|--exclude)$/) { j++; continue }
      if (isenv(W[f, j], 1) && W[f, j - 2] !~ /^(!|-not)$/ && W[f, j + 1] != "-prune") NAMES[f] = 1
    }
    if (NAMES[f] && !opt(f, k, "^-(q|quit)$")) for (j = k + 1; j < N[f]; j++) if (W[f, j] ~ /^-(exec|execdir|ok|x|X)$/ && base(W[f, j + 1]) ~ READS) return 1
    return 0
  }
  if (w == "ls" || w == "echo" || w == "printf") { if (hit) NAMES[f] = 1; return 0 }
  if (w == "done") return isenv(IN[f], 0) && !(LOOPX[f] && !LOOPP[f])
  if (w == "dd") { for (j = k + 1; j <= N[f]; j++) { s = W[f, j]; if (sub(/^if=/, "", s) && isenv(s, 0)) return 1 } return 0 }
  if (w == "curl") {  # only what it sends or reads here, not -o .env or a web address
    for (j = k + 1; j <= N[f]; j++) {
      s = W[f, j]
      if (s ~ /^(-T|--upload-file)$/) s = "@" W[f, ++j]
      if (s ~ /^https?:/ || (s !~ /^file:/ && !sub(/.*[@<]/, "", s))) continue
      sub(/;.*/, "", s); if (isenv(s, 0)) stop()
    }
    return 0
  }
  if (w == "tee") return isenv(IN[f], 0)
  if (w == "jq" || w == "yq") {  # its first word is the filter
    p = opt(f, k, "^(-f|--from-file)$"); hit = 0
    for (j = k + 1; j <= N[f]; j++) {
      s = W[f, j]
      if (s ~ /^--(arg|argjson)$/) { j += 2; continue }
      if (s == "--indent") { j++; continue }
      if (s ~ /^--(slurpfile|rawfile)$/) { j++; continue }
      if (s ~ /^-/ || (w == "yq" && !p && s ~ /^(e|ea|eval|eval-all)$/)) continue
      if (!p) { p = 1; continue }
      if (isenv(s, 0)) hit = 1
    }
    return hit || isenv(IN[f], 0) || x
  }
  if (w == "out-null") return 2
  if (w ~ /^(set-content|add-content|out-file|sc|ac)$/) return hit ? 2 : 0
  if (w ~ READS) return hit || isenv(IN[f], 0) || x
  return 0
}
BEGIN { READS = "^(cat|tac|nl|bat|batcat|head|tail|less|more|view|sort|uniq|od|xxd|hexdump|strings|base64|base32|diff|sdiff|paste|fold|rev|column|tar|zip|gzip|openssl|yq|jq|grep|sed|awk|cut|get-content|gc|type)$" }
