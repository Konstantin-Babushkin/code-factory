# Reads `git diff -U0 <pin> <new> -- Makefile` on stdin and prints `t3-only` when every changed line
# belongs to a t3.* target (its header, recipe or .PHONY name), else `other` (L52). Fails closed:
# an empty, garbled or unlocatable diff is `other`. The target of a recipe line comes from the
# hunk header's function context (restored when the hunk's added lines start, as they sit in the new file), the last unindented line above the hunk that starts with a
# letter, `_` or `$` (git's default funcname rule).
function is_t3_header(text) {
  return text ~ /^t3\.[A-Za-z0-9_-]+:/
}

BEGIN {
  is_other = 0
  is_in_hunk = 0
  changed = 0
  in_t3 = 0
  ctx_t3 = 0
  last_sign = ""
}

!is_in_hunk && /^(diff --git |index |--- |\+\+\+ )/ { next }

/^@@ -[0-9][0-9,]* \+[0-9][0-9,]* @@/ {
  is_in_hunk = 1
  sub(/^@@ [^@]* @@ ?/, "")
  ctx_t3 = is_t3_header($0)
  in_t3 = ctx_t3
  last_sign = ""
  next
}

is_in_hunk && /^[-+]/ {
  changed++
  sign = substr($0, 1, 1)
  if (sign == "+" && last_sign == "-") in_t3 = ctx_t3
  last_sign = sign
  text = substr($0, 2)
  if (text ~ /^[ \t]*$/) {
    next
  }
  if (text ~ /^[ \t]/) {
    if (!in_t3) is_other = 1
    next
  }
  if (text ~ /^\.PHONY:/) {
    n = split(substr(text, 8), tokens, /[ \t]+/)
    for (i = 1; i <= n; i++) {
      if (tokens[i] != "") phony[tokens[i]] += (sign == "+" ? 1 : -1)
    }
    next
  }
  if (is_t3_header(text)) {
    in_t3 = 1
    next
  }
  is_other = 1
  next
}

{ is_other = 1 }

END {
  for (name in phony) {
    if (phony[name] != 0 && name !~ /^t3\./) is_other = 1
  }
  if (!is_in_hunk || changed == 0) is_other = 1
  print (is_other ? "other" : "t3-only")
}
