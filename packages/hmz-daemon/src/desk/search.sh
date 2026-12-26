# Searches the files find.sh lists, the tool that does it said first: rg, git grep or grep.
# $1: the query; $2: F for text or E for a pattern; $3: i for any case or s; $4: the glob, or
# nothing; $5: how many lines to print.
#
# rg is told to search hidden files, and to heed no .ignore file, which git knows nothing of, nor
# any ignore file outside a repository. A glob of its own brings back what is ignored, so in a
# repository rg says which files match, git which of those it does not ignore, and rg what is in
# them: the first, a walk, passes over binaries, as rg does not for a file it is given by name. A
# grep with no long options, as BusyBox's, is given the files that hold no NUL byte. A file's name
# ends with a NUL where the grep can end it so, and else with a colon. The tool is first asked of
# no file at all: a query or a glob it cannot read ends the search there, with its error.
q=$1; how=$2; case_=$3; glob=$4; most=$5; set --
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
  if [ -n "$named" ]; then
    rg "$@" --files-with-matches --null --glob "$named" --glob '!.git' -- . |
      GIT_OPTIONAL_LOCKS=0 xargs -0 -n 500 sh -c '
        [ "$#" -eq 0 ] || git --no-optional-locks --literal-pathspecs \
          ls-files -z -co --exclude-standard -- "$@"' sh |
      xargs -0 -n 500 sh -c '
        # A file in conflict is listed once for each of its sides.
        told=$1; shift; was=
        for one do
          shift
          if [ "$told" -gt 0 ]; then
            told=$((told - 1))
          elif [ "$one" = "$was" ]; then
            continue
          else
            was=$one
          fi
          set -- "$@" "$one"
        done
        rg "$@" /dev/null' sh "$(($# + 2))" "$@" --json --
  else
    rg "$@" --json --glob '!.git' -- .
  fi 2>/dev/null | head -n "$most"
elif git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo grep
  git grep "-$how" -e "$q" -- . ':!.' >/dev/null; [ "$?" -lt 2 ] || exit 2
  set -- -nIz --no-color --untracked --exclude-standard "-$how"
  [ "$case_" = i ] && set -- "$@" -i
  set -- "$@" -e "$q" --; [ -n "$glob" ] && set -- "$@" "$glob"
  GIT_OPTIONAL_LOCKS=0 GIT_PAGER=cat git --no-optional-locks -c core.quotepath=off \
    grep "$@" 2>/dev/null | head -n "$most"
else
  echo grep
  grep "-$how" -e "$q" /dev/null; [ "$?" -lt 2 ] || exit 2
  if grep --null --include=x --exclude-dir=x -q x /dev/null 2>/dev/null; [ "$?" -lt 2 ]; then
    set -- -rnI --null --exclude-dir=.git --exclude-dir=node_modules "-$how"
    [ "$case_" = i ] && set -- "$@" -i
    [ -n "$glob" ] && set -- "$@" "--include=$glob"
    grep "$@" -e "$q" -- . 2>/dev/null | head -n "$most"
  else
    [ "$case_" = i ] && how=${how}i
    how=$how q=$q find . \( -name .git -o -name node_modules \) -prune -o \
      -type f -name "${glob:-*}" -exec sh -c '
        for f do
          tr -d "\000" <"$f" | cmp -s - "$f" && set -- "$@" "$f"; shift
        done
        [ "$#" -eq 0 ] || grep "-Hn$how" -e "$q" -- "$@"' sh {} + \
      2>/dev/null | head -n "$most"
  fi
fi
