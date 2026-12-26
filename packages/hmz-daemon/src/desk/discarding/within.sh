# What is in these directories, as looks.sh lists it: the repositories; what git does not track, be
# it ignored or not; and what it ignores.
(cd "$root" && find "$@" -name .git -print0) && printf '//\0' &&
  g ls-files -o -z -- "$@" && printf '//\0' &&
  g ls-files -o -i --exclude-standard -z -- "$@" && printf '//\0'
