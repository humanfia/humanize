# Which of these directories are repositories of their own to git: first those that are tracked as
# one, then those it does not track, which it lists by their name alone, and all that is in any other.
# Each name is ended by a NUL, and each list by `//`. The end of a line within a name is \001 on its
# way.
tab=$(printf '\t')
{ g ls-files -s -z -- "$@" && printf '//\0'; } | LC_ALL=C tr '\n\000' '\001\n' |
  LC_ALL=C sed -n "s/^160000 [0-9a-f]* 0$tab//p; /^\/\/\$/p" | LC_ALL=C tr '\n\001' '\000\n'
for one do
  [ ! -e "$root/$one/.git" ] || set -- "$@" "$one"
  shift
done
[ "$#" -gt 0 ] || { printf '//\0'; exit; }
{ g ls-files -o -z -- "$@" && printf '//\0'; } | LC_ALL=C tr '\n\000' '\001\n' |
  LC_ALL=C sed -n '/^\/\/$/{p;d;}; s/\/$//p' | LC_ALL=C tr '\n\001' '\000\n'
