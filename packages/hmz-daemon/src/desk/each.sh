# Prints the first $most lines of what a program finds, and ends it then: one that finds no more
# would not learn from its closed output that nobody waits for it.
some() {
  sh -c 'echo "$$"; exec "$@"' sh "$@" 2>/dev/null | {
    read -r pid
    head -n "$most"
    kill "$pid" 2>/dev/null
    :
  }
}

# Searches each file that find finds where $3 and what comes after it say, with grep's options $1
# for the query $2: for a grep that knows no long option, as BusyBox's. Such a one searches what a
# link leads to and what is no text, and ends a file's name with a colon alone, so it is given one
# file at a time, no link, that begins with no NUL byte in 32 KB, by which GNU's judges one too,
# and what it says is said as `--null` has it, of the file by its name or by $as.
#
# What find runs looks whether find still is there, and ends with it. find takes no command that
# has {} in a word of its own, so each { of the query is told with a colon after it, and $as in the
# environment.
as=
export as
each() {
  opts=$1 said=$(printf %s. "$2" | sed 's/{/{:/g'); shift 2
  some find "$@" -exec sh -c '
    opts=$1; q=$(printf %s "$2" | sed "s/{:/{/g"); q=${q%.}; shift 2
    kill -0 "$PPID" 2>/dev/null || exit
    nl="
"
    # Names of more lines than one are gone through one by one, after the others.
    found=$(
      some=$(for f do case $f in (*"$nl"*) ;; (*) printf "%s\n" "$f" ;; esac; done)
      IFS=$nl; set -f; set -- $some; unset IFS
      [ "$#" -eq 0 ] || grep -l "$opts" -e "$q" -- "$@"
    )
    # The last line of a name, after a slash that no number of a line begins with, and then the
    # lines found. No shell reads those: it would a byte at a time. An older BusyBox has an awk
    # that prints no NUL: a byte that is in no UTF-8 ends the name until it is one, and where the
    # text has that byte, another such stands for it, which is read as the same.
    says() {
      kill -0 "$PPID" 2>/dev/null || exit
      [ -z "$(head -c 32768 "$1" | LC_ALL=C tr -dc "\000" | LC_ALL=C tr "\000" x)" ] || return 0
      name=${as:-$1}
      printf "/%s\n" "${name##*"$nl"}"
      grep "$opts" -e "$q" -- "$1"
    }
    {
      IFS=$nl; set -f; for f in $found; do says "$f"; done
      for f do case $f in (*"$nl"*) says "$f" ;; esac; done
    } | {
      export LC_ALL=C
      tr -d "\000" | tr "\377" "\376" | awk "
        /^\// { name = substr(\$0, 2); next }
        { printf \"%s\377\", name; print }" | tr "\377" "\000"
    }' sh "$opts" "$said" {} +
}
