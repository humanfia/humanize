# Searches the files find.sh lists, the tool that does it said first: rg, git grep or grep.
# $1: the query; $2: F for text or E for a pattern; $3: i for any case or s; $4: the glob, or
# nothing; $5: how many lines to print.
#
# rg is told to search hidden files, and to heed no .ignore file, which git knows nothing of, nor
# any ignore file outside a repository. A glob of its own brings back what is ignored, so in a
# repository rg is told after it to leave out each name git ignores, the last glob that fits a file
# being the one it heeds. There may be more names than a command line takes: they are its
# configuration, a line each. A grep with no long options, as BusyBox's, is given the files that
# hold no NUL byte, one at a time, for it ends a file's name with a colon, which may be in one too:
# here each ends with a NUL. The tool is first asked of no file at all: a query or a glob it cannot
# read ends the search there, with its error.
q=$1; how=$2; case_=$3; glob=$4; most=$5; set --

# Prints the first lines of what a program finds, and ends it then: one that finds no more would
# not learn from its closed output that nobody waits for it.
some() {
  sh -c 'echo "$$"; exec "$@"' sh "$@" 2>/dev/null | {
    read -r pid
    head -n "$most"
    kill "$pid" 2>/dev/null
    :
  }
}

if command -v rg >/dev/null 2>&1; then
  echo rg
  set -- --max-columns 1000 --max-columns-preview --hidden --no-ignore-dot -e "$q"
  [ "$how" = F ] && set -- "$@" --fixed-strings
  if [ "$case_" = i ]; then set -- "$@" --ignore-case; else set -- "$@" --case-sensitive; fi
  named=
  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    [ -n "$glob" ] && set -- "$@" --glob "$glob"
    set -- "$@" --no-ignore --glob '!node_modules'
  else
    named=$glob
  fi
  rg "$@" ${named:+--glob "$named"} -- /dev/null >/dev/null; [ "$?" -lt 2 ] || exit 2
  set -- "$@" --json --glob '!.git' --
  if [ -n "$named" ]; then
    # Each name is a glob of itself alone, from the working directory. rg trims its lines, so a
    # space that ends one is a class, and characters that are not ASCII, which may be spaces too,
    # are held in braces. The end of a line within one is \001 here, and a class that has it there.
    export LC_ALL=C GIT_OPTIONAL_LOCKS=0
    mark=$(printf '\001') broken=$(printf '[\t-\v]') high=$(printf '[\200-\377]')
    # As rg reads a glob, the ends of lines at its end are none of it.
    named=$(printf '%s' "$named")
    named=$(printf '%s\n' "$named" | tr '\n' '\001' | sed "s/$mark\$//; s/$mark/$broken/g; s/\\\\ \$/[ ]/")
    # A line for each name that is ignored in a repository. Its settings may be anybody's, an
    # agent's too: no program they name is run, and nothing is fetched as they say.
    leaves() {
      GIT_ALLOW_PROTOCOL='' GIT_NO_LAZY_FETCH=1 git --no-optional-locks \
        -c core.fsmonitor=false -c core.hooksPath=/dev/null -C "$1" \
        ls-files -z -oi --exclude-standard --directory |
        tr '\n\000' '\001\n'
    }
    # What a repository within, $1, ignores, by its names from here. It has the next asked too,
    # up to $2 of them, and their names said before its own, which wait in its pipe: were two to
    # say theirs at once, a line longer than a pipe takes whole would have another's inside.
    within() {
      case $1 in
      *"$mark"*) leaves "$(printf '%s' "$1" | tr '\001' '\n')" ;;
      *) leaves "$1" ;;
      esac </dev/null | {
        [ "$2" -eq 0 ] || ! IFS= read -r at <&3 || within "$at" $(($2 - 1))
        while IFS= read -r name; do printf '%s\n' "${1#./}/$name"; done
      }
    }
    ignored=$(
      {
        leaves .
        # Git says nothing of what is in the repositories within: they are asked themselves, eight
        # at a time.
        rg --no-config --files --null --hidden --no-ignore-dot --glob '**/.git' \
          --glob '**/.git/HEAD' --glob '!**/.git/*/' -- . | tr '\n\000' '\001\n' |
          sed 's|/HEAD$||; s|/\.git$||; /^\.$/d' | {
          while IFS= read -r at <&3; do within "$at" 7; done
        } 3<&0
      } | sed -e 's/[][\\*?{} ]/\\&/g; s/\\ $/[ ]/' -e "s/$mark/$broken/g" \
        -e 's/[[:cntrl:]]$/?/' -e "s/$high$high*\$/{&}/" -e 's|^|--glob=!/|'
    )
    # rg takes no glob that is not UTF-8. It tells such names itself, as those that are not
    # characters from end to end: in them any byte stands for each that is not ASCII.
    lines() { printf '%s\n' "$ignored" | rg --no-config --text --line-regexp "$@" '.*' -; }
    {
      printf '%s\n' "--glob=$named"
      lines
      lines --invert-match | tr '\200-\377' '?'
    } | (
      export RIPGREP_CONFIG_PATH=/dev/stdin
      some rg "$@" .
    )
  else
    some rg "$@" .
  fi
elif git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo grep
  # The repository's settings may name a program that is asked what changed, and a server that has
  # what a partial clone left out: neither is asked.
  export GIT_ALLOW_PROTOCOL='' GIT_NO_LAZY_FETCH=1
  git -c core.fsmonitor=false grep "-$how" -e "$q" -- . ':!.' >/dev/null
  [ "$?" -lt 2 ] || exit 2
  set -- -nIz --no-color --untracked --exclude-standard "-$how"
  [ "$case_" = i ] && set -- "$@" -i
  set -- "$@" -e "$q" --; [ -n "$glob" ] && set -- "$@" "$glob"
  export GIT_OPTIONAL_LOCKS=0 GIT_PAGER=cat
  some git --no-optional-locks -c core.quotepath=off -c core.fsmonitor=false grep "$@"
else
  echo grep
  # Of one line: BusyBox's reads no query before it has one.
  echo | grep "-$how" -e "$q" >/dev/null; [ "$?" -lt 2 ] || exit 2
  if grep --null --include=x --exclude-dir=x -q x /dev/null 2>/dev/null; [ "$?" -lt 2 ]; then
    set -- -rnI --null --exclude-dir=.git --exclude-dir=node_modules "-$how"
    [ "$case_" = i ] && set -- "$@" -i
    [ -n "$glob" ] && set -- "$@" "--include=$glob"
    some grep "$@" -e "$q" -- .
  else
    [ "$case_" = i ] && how=${how}i
    # What find runs looks whether find still is there, and ends with it. find takes no command
    # that has {} in a word of its own, so each { of the query is told with a colon after it.
    said=$(printf %s. "$q" | sed 's/{/{:/g')
    some find . \( -name .git -o -name node_modules \) -prune -o \
      -type f -name "${glob:-*}" -exec sh -c '
        how=$1; q=$(printf %s "$2" | sed "s/{:/{/g"); q=${q%.}; shift 2
        kill -0 "$PPID" 2>/dev/null || exit
        nl="
"
        case $* in
        *"$nl"*) ;; # Names of more lines than one are gone through one by one.
        *)
          found=$(grep "-l$how" -e "$q" -- "$@")
          IFS=$nl; set -f; set -- $found; unset IFS ;;
        esac
        # The last line of a name, after a slash that no number of a line begins with, and then the
        # lines found. No shell reads those: it would a byte at a time. An older BusyBox has an awk
        # that prints no NUL: a byte that is in no UTF-8 ends the name until it is one, and where
        # the text has that byte, another such stands for it, which is read as the same.
        for f do
          kill -0 "$PPID" 2>/dev/null || exit
          LC_ALL=C tr -d "\000" <"$f" | cmp -s - "$f" || continue
          printf "/%s\n" "${f##*"$nl"}"
          grep "-n$how" -e "$q" -- "$f"
        done | {
          export LC_ALL=C
          tr "\377" "\376" | awk "
            /^\// { name = substr(\$0, 2); next }
            { printf \"%s\377\", name; print }" | tr "\377" "\000"
        }' sh "$how" "$said" {} +
  fi
fi
