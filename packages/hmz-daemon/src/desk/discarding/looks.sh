# What a discard of the paths after `//` meets, each name ended by a NUL and each list by `//`, which
# is said only of one git gave whole: of the names before `//`, those that are no directory; of the
# files of the index, those where a directory is now, each after a `d`, and those git is told to
# take for unchanged, each after an `h`; what is changed, as `git diff --name-status` says it; what
# is ignored; and what is new. Nothing is changed here.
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
{ g ls-files -v -s -z -- "$@" && printf '//\0'; } | xargs -0 sh -c '
  cd "$0" || exit
  tab=$(printf "\t")
  for one do
    [ "$one" != // ] || { printf "//\0"; continue; }
    said=$one one=${one#*"$tab"}
    case $said in ("h "*) printf "h\0%s\0" "$one" ;; esac
    case $said in (?" 160000"*) continue ;; esac
    [ ! -d "./$one" ] || [ -L "./$one" ] || printf "d\0%s\0" "$one"
  done' "$root" || exit
# `git diff-files` would name what was only written anew as it was, too.
g diff --no-ext-diff --no-color --no-renames --ignore-submodules=dirty -O/dev/null -z \
  --name-status -- "$@" && printf '//\0' &&
  g ls-files -o -i --exclude-standard --directory -z -- "$@" && printf '//\0' &&
  g ls-files -o --exclude-standard -z -- "$@" && printf '//\0'
