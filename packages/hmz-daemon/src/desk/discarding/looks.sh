# What a discard of the paths after `//` meets, each name ended by a NUL and each list by `//`, which
# is said only of one git gave whole: of the names before `//`, those that are no directory; the
# files of the index where a directory is now; and what is changed, as `git diff --name-status` says
# it. Nothing is changed here.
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
  changed=$(g diff-files --no-abbrev --ignore-submodules=all -- "$@") || exit
  lacks=$(lacking "$changed")
  [ -z "$lacks" ] || {
    printf '%s\n' "this partial clone is without what $lacks were in the index, and nothing is\
 fetched to put them back: \`git diff\`, run there, fetches it" >&2
    exit 6
  }
fi
# A repository that is tracked as one is let be. No name of git's begins with a slash.
{ g ls-files -s -z -- "$@" && printf '//\0'; } | xargs -0 sh -c '
  cd "$0" || exit
  tab=$(printf "\t")
  for one do
    case $one in
      (//) printf "//\0"; continue ;;
      (160000*) continue ;;
    esac
    one=${one#*"$tab"}
    [ ! -d "./$one" ] || [ -L "./$one" ] || printf "%s\0" "$one"
  done' "$root" || exit
g diff-files -z --name-status --ignore-submodules=dirty -- "$@" && printf '//\0'
