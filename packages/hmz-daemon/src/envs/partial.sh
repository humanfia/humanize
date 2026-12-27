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
# Of the files $1 names, a line each as git prints them, those that a sparse checkout does not leave
# out: all where there is none. They are of the index, or of the tree $2.
#
# A git before 2.41 does not say which names it keeps, but says the directories of one that is of
# whole ones: all in those is kept, and the files beside each on the way there. It knows the patterns
# of any other for those of files to ignore.
inside() {
  names=$1
  if [ "$(g config --bool core.sparseCheckout)" = true ]; then
    if kept=$(printf '%s\n' "$names" | g sparse-checkout check-rules 2>/dev/null); then
      names=$kept
    elif [ "$(g config --bool core.sparseCheckoutCone)" = true ] &&
      kept=$(g sparse-checkout list 2>/dev/null) && [ "${kept#[/!]}" = "$kept" ]; then
      names=$(printf '%s\n' "$kept" '' "$names" | awk '
        { name = $0; sub(/^"/, "", name); sub(/"$/, "", name) }
        !named && $0 == "" { named = 1; next }
        !named { whole[name]; while (sub("/[^/]*$", "", name)) way[name]; next }
        {
          is_kept = !sub("/[^/]*$", "", name) || name in way
          while (!is_kept && !(is_kept = name in whole) && sub("/[^/]*$", "", name)) ;
          if (is_kept) print
        }')
    elif kept=$(g ls-files -c -i ${2:+"--with-tree=$2"} \
      --exclude-from="$(g rev-parse --git-path info/sparse-checkout)" 2>/dev/null); then
      names=$(printf '%s\n' "$kept" '' "$names" |
        awk 'named { if ($0 in kept) print; next } $0 == "" { named = 1; next } { kept[$0] }')
    fi
  fi
  printf '%s\n' "$names"
}
# Of what $1, differences as `git diff-index` prints them, would have written back, the files whose
# contents are not here: "a, b, c and 2 more", or nothing. They are of the index, or of the tree $2.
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
  names=$(inside "$names" "${2:-}")
  printf '%s\n' "$names" | awk '
    NF && NR <= 3 { said = said (NR > 1 ? ", " : "") $0 }
    END { if (said) print said (NR > 3 ? " and " NR - 3 " more" : "") }'
}
