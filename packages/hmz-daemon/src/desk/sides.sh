# Says each of two sides of a diff: n for nothing there, big for one too large, or y and its bytes
# in base64; and then a line of one dot. $1: the most bytes said; then the sides: =path the index,
# ours where it conflicts, @path the worktree, and any other the object it names.
most=$1
side() {
  case $1 in
  @*)
    f=$root/${1#@}
    if [ -L "$f" ]; then
      echo y; readlink "$f" | tr -d '\n' | base64
    elif [ -f "$f" ]; then
      if [ "$(wc -c <"$f" | tr -d ' ')" -gt "$most" ]; then echo big; else echo y; base64 <"$f"; fi
    else
      echo n
    fi ;;
  *)
    o=
    case $1 in
    =*)
      for one in ":0:${1#=}" ":2:${1#=}"; do
        if g cat-file -e "$one" 2>/dev/null; then o=$one; break; fi
      done ;;
    *) if g cat-file -e "$1" 2>/dev/null; then o=$1; fi ;;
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
side "$2"; side "$3"
