# A partial clone left things out, and names a server that git gets each from once it needs it, be
# it only to look. No one here is to reach that server, so git goes without: one that knows
# GIT_NO_LAZY_FETCH asks for nothing, and one too old to is allowed no transport to ask by.
# $shut is what is exported to git for that, and g runs git.
shut='GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='
is_partial() {
  g config --get-regexp '^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$' \
    >/dev/null 2>&1
}
# Of the objects $1 names, a line each, those that are not here. An older git gives up at the first.
absent() {
  if said=$(printf '%s\n' "$1" | g cat-file --batch-check 2>/dev/null); then
    printf '%s\n' "$said" | sed -n 's/ missing$//p'
  else
    for one in $1; do g cat-file -e "$one" 2>/dev/null || printf '%s\n' "$one"; done
  fi
}
# Of what $1, differences as `git diff-index` prints them, would have written back, the files whose
# contents are not here: "a, b, c and 2 more", or nothing.
#
# A pattern of a `case` in a `$(...)` opens with its parenthesis: the bash 3.2 that is a Mac's sh
# takes the one that closes it for the end of the `$(...)`.
lacking() {
  before=$(printf '%s\n' "$1" | while read -r was _ id _ _ name; do
    case $was in ("" | :000000 | :160000) ;; (*) printf '%s %s\n' "$id" "$name" ;; esac
  done)
  [ -n "$before" ] || return 0
  gone=$(absent "$(printf '%s\n' "$before" | cut -d ' ' -f 1 | sort -u)")
  [ -n "$gone" ] || return 0
  names=$(printf '%s\n' "$gone" "$before" |
    awk 'NF == 1 { gone[$1]; next } $1 in gone { sub(/^[^ ]* /, ""); print }')
  # What a sparse checkout leaves out is not written.
  if [ "$(g config --bool core.sparseCheckout)" = true ]; then
    kept=$(printf '%s\n' "$names" | g sparse-checkout check-rules 2>/dev/null) && names=$kept
  fi
  printf '%s\n' "$names" | awk '
    NF && NR <= 3 { said = said (NR > 1 ? ", " : "") $0 }
    END { if (said) print said (NR > 3 ? " and " NR - 3 " more" : "") }'
}
