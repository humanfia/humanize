# What a discard of the paths after `//` meets, each name ended by a NUL and each list by `//`, which
# is said only of one git gave whole: of the names before `//`, those that are no directory; of the
# entries of the index, the files where a directory is now, each after a `d`, those git is told to
# take for unchanged, each after an `h`, and the repositories, each after an `s`, or an `a` too where
# one is there and git is told to take it for unchanged, or to leave it out of the worktree; what is
# changed, as `git status --porcelain` says it; what is ignored; and what is new. Nothing is changed
# here.
#
# Git removes a file it cannot put back, so whether a partial clone is without any is looked at
# first.
count=0
for one in "$@"; do
  count=$((count + 1))
  [ "$one" != // ] || break
  if [ -L "$root/$one" ] || { [ -e "$root/$one" ] && [ ! -d "$root/$one" ]; }; then
    printf '%s\0' "$one"
  fi
done
shift "$count"
printf '//\0'
if is_partial; then
  tab=$(printf '\t')
  changed=$(g diff-files --no-abbrev --ignore-submodules=all -- "$@" && g ls-files -v -s -- "$@" |
    LC_ALL=C sed -n "s/^h \([0-7]*\) \([0-9a-f]*\) 0$tab/:\1 0 \2 0 M$tab/p") || exit
  lacks=$(lacking "$changed")
  [ -z "$lacks" ] || {
    printf '%s\n' "this partial clone is without what $lacks were in the index, and nothing is\
 fetched to put them back: \`git diff\`, run there, fetches it" >&2
    exit 6
  }
fi
# A repository that is tracked as one is let be. No name of git's begins with a slash.
entries='
  for one do
    [ "$one" != // ] || { printf "//\0"; continue; }
    said=$one one=${one#*"$tab"}
    is_there=
    [ ! -d "./$one" ] || [ -L "./$one" ] || is_there=d
    case $said in (?" 160000"*) printf "s\0%s\0" "$one"; is_there=${is_there:+a} ;; esac
    case $is_there$said in
      ("ah "* | "aS "* | "as "*) printf "a\0%s\0" "$one" ;;
      ("h "* | "dh "*) printf "h\0%s\0" "$one" ;;
    esac
    [ "$is_there" != d ] || printf "d\0%s\0" "$one"
  done'
if command -v xargs >/dev/null 2>&1; then
  { g ls-files -v -s -z -- "$@" && printf '//\0'; } | xargs -0 sh -c 'cd "$0" && tab=$(printf "\t") || exit
'"$entries" "$root" || exit
else
  # A shell reads slowly: just what git shows as gone or of another kind, where alone a directory
  # may be in place of a file, what it is told to take for unchanged, of which it shows nothing, and
  # the repositories.
  # The end of a line within a name is \001 on its way, which so can be in none itself.
  [ -z "$(g ls-files -z -- "$@" | LC_ALL=C tr -dc '\001')" ] || {
    echo 'there is no xargs here, without which a name with the byte 1 in it cannot be looked at' >&2
    exit 6
  }
  mark=$(printf '\001') tab=$(printf '\t')
  entry() { eval "$entries"; }
  { changes "$@" && g ls-files -v -s -z -- "$@" && printf '//\0'; } |
    LC_ALL=C tr '\n\000' '\001\n' |
    LC_ALL=C sed -n "s/^.[DT] /H 100644 0 0$tab/p; /^h /p; /^[^h] 160000 /p; /^\/\/\$/p" | (
    cd "$root" || exit
    while IFS= read -r name; do
      case $name in (*"$mark"*)
        name=$(printf '%s.' "$name" | LC_ALL=C tr '\001' '\n'); name=${name%.} ;;
      esac
      entry "$name"
    done
  ) || exit
fi
# Git fails where all it is told of is deep within a directory it ignores, so it is told of `.git` too,
# of which it says nothing.
changes "$@" && printf '//\0' &&
  g ls-files -o -i --exclude-standard --directory -z -- "$@" .git && printf '//\0' &&
  g ls-files -o --exclude-standard -z -- "$@" && printf '//\0'
