# Reads `git diff -U0 <pin> <new> -- Makefile` on stdin, then a `=== new Makefile ===` line and the new
# Makefile, and prints `t3-only` when every changed line belongs to a t3.* target (its header, recipe or
# .PHONY name), else `other` (L52). Fails closed: an empty, garbled or unlocatable diff is `other`. The
# target of a recipe line comes from the hunk header's function context (restored when the hunk's added
# lines start, as they sit in the new file), the last unindented line above the hunk that starts with a
# letter, `_` or `$` (git's default funcname rule).
# A t3.* header added or removed without a counterpart in a hunk whose context is a host target is
# `other` when the next line of the new Makefile after the hunk (blank and `#` lines skipped, a blank
# line does not end a recipe) is a recipe line: the header was cut into the host recipe. `git diff -U0`
# does not show that line, hence the new Makefile. Without it the hunk is `other`.
# make expands prerequisites and immediate assignments while it reads the Makefile, so a host `make` runs
# them: an added or removed line outside an indented recipe, before any `#` comment (`\#` is no comment),
# that holds `$` or an `!=`, `:=` or `::=` assignment is `other`, whatever its target.
# Only a leading tab makes a recipe line; any other indented line is ordinary makefile text, so it is `other`.
# make joins a line ending in an odd number of backslashes with the next one: a changed line outside a recipe
# that ends so is `other`, and so is an added recipe line that the new Makefile shows joined to a header.
function is_t3_header(text) {
  return text ~ /^t3\.[A-Za-z0-9_-]+:/
}

function code_part(text,    i, previous) {
  previous = ""
  for (i = 1; i <= length(text); i++) {
    if (substr(text, i, 1) == "#" && previous != "\\") return substr(text, 1, i - 1)
    previous = substr(text, i, 1)
  }
  return text
}

function is_expanded_at_parse_time(text,    code) {
  code = code_part(text)
  return code ~ /\$/ || code ~ /!=|:=/
}

function ends_with_continuation(line) {
  return match(line, /\\+$/) && RLENGTH % 2 == 1
}

function is_continuation_of_non_recipe_line(line_number,    first) {
  first = line_number
  while (first > 1 && ends_with_continuation(new_lines[first - 1])) first--
  return first != line_number && new_lines[first] !~ /^\t/
}

function close_hunk() {
  if (is_in_hunk && !ctx_t3 && header_balance != 0) pending[++pending_count] = hunk_next
  header_balance = 0
}

function is_recipe_line_after(line_number,    i) {
  for (i = line_number; i <= new_count; i++) {
    if (new_lines[i] ~ /^[ \t]*$/ || new_lines[i] ~ /^#/) continue
    return new_lines[i] ~ /^\t/
  }
  return 0
}

BEGIN {
  is_other = 0
  is_in_hunk = 0
  changed = 0
  in_t3 = 0
  ctx_t3 = 0
  last_sign = ""
  header_balance = 0
  pending_count = 0
  recipe_check_count = 0
  new_line = 0
  has_new_makefile = 0
  new_count = 0
}

/^=== new Makefile ===$/ {
  close_hunk()
  has_new_makefile = 1
  next
}

has_new_makefile { new_lines[++new_count] = $0; next }

!is_in_hunk && /^(diff --git |index |--- |\+\+\+ )/ { next }

/^@@ -[0-9][0-9,]* \+[0-9][0-9,]* @@/ {
  close_hunk()
  is_in_hunk = 1
  match($0, /\+[0-9]+(,[0-9]+)?/)
  split(substr($0, RSTART + 1, RLENGTH - 1), new_span, ",")
  span_length = (new_span[2] == "" ? 1 : new_span[2] + 0)
  new_line = new_span[1] + 0
  hunk_next = new_span[1] + (span_length == 0 ? 1 : span_length)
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
  if (sign == "+") added_line = new_line++
  if (text ~ /^[ \t]*$/) {
    next
  }
  if (text ~ /^\t/) {
    if (!in_t3) is_other = 1
    if (sign == "+") recipe_checks[++recipe_check_count] = added_line
    next
  }
  if (ends_with_continuation(text)) {
    is_other = 1
    next
  }
  if (is_expanded_at_parse_time(text)) {
    is_other = 1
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
    header_balance += (sign == "+" ? 1 : -1)
    in_t3 = 1
    next
  }
  is_other = 1
  next
}

{ is_other = 1 }

END {
  close_hunk()
  for (i = 1; i <= pending_count; i++) {
    if (!has_new_makefile || is_recipe_line_after(pending[i])) {
      print "makefile_scope: t3 header cut into a host target recipe; other" > "/dev/stderr"
      is_other = 1
    }
  }
  for (i = 1; i <= recipe_check_count; i++) {
    if (!has_new_makefile || is_continuation_of_non_recipe_line(recipe_checks[i])) {
      print "makefile_scope: recipe line joined to a non-recipe line; other" > "/dev/stderr"
      is_other = 1
    }
  }
  for (name in phony) {
    if (phony[name] != 0 && name !~ /^t3\./) is_other = 1
  }
  if (!is_in_hunk || changed == 0) is_other = 1
  print (is_other ? "other" : "t3-only")
}
