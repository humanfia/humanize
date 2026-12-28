# Says each of two sides of a diff: n for nothing there, big for one too large, or y and its bytes
# in base64; and then a line of one dot. $1: the most bytes said; then the sides: =path the index,
# ours where it conflicts, @path the worktree, and any other the object it names.
most=$1
# Leaves in o the first of what the names after it name that is here. Ends it all where one is that
# a partial clone left out, said to be $1 and fetched by $2, but for a submodule's commit.
finds() {
  what=$1 how=$2; shift 2
  for one in "$@"; do
    o=$(g rev-parse -q --verify "$one" 2>/dev/null) || continue
    if g cat-file -e "$o" 2>/dev/null; then return; fi
    if is_partial && ! { g ls-files -s; g ls-tree -r HEAD; } 2>/dev/null |
      grep -q "^160000 [a-z ]*$o"; then
      echo "this partial clone is without what $what, and nothing is fetched to show it:" \
        "\`$how\`, run there, fetches it" >&2
      exit 6
    fi
  done
  o=
}
side() {
  case $1 in
  @*)
    f=$root/${1#@}
    if [ -L "$f" ]; then
      echo y; readlink "$f" | LC_ALL=C tr -d '\n' | base64
    elif [ -f "$f" ]; then
      if [ "$(wc -c <"$f" | tr -d ' ')" -gt "$most" ]; then echo big; else echo y; base64 <"$f"; fi
    else
      echo n
    fi ;;
  *)
    case $1 in
    =*) finds "${1#=} is in the index" "$diff" ":0:${1#=}" ":2:${1#=}" ;;
    *) finds "${1#HEAD:} is at HEAD" "$diff" "$1" ;;
    esac
    if [ -z "$o" ]; then
      echo n
    elif [ "$(g cat-file -s "$o")" -gt "$most" ]; then
      echo big
    else
      echo y; g cat-file blob "$o" | base64
    fi ;;
  esac
  echo .
}
case $2 in =*) diff='git diff' ;; *) diff='git diff --cached' ;; esac
side "$2"; side "$3"
