# Rewinds the git worktree it is run in to $1, which $2 says whether to fetch for: see REWIND.
#
# What is ignored is what is as this begins, not what is under the rules the rewind puts back. So it
# is listed first, with the `.hmz` at the top and that of the workspace, and git is kept off it by
# what it is told is there: it writes and removes by an index and a tree that name none of it, and
# cleans by an index that names all of it. The repository's own index is replaced once the files are
# done, and locked for that alone: whoever kills this then leaves no lock that stops git, but in the
# instant between the two, and that one the next rewind knows for one of these.
#
# One that ends half way may have put back rules that ignore less already. So it leaves the names of
# what it was to spare, in $part.kept, and the rewinds to come spare it too, until one is done.
ref=$1 fetches=$2
[ -n "$fetches" ] || export $shut
sha=$($git rev-parse -q --verify "$ref^{commit}") || {
  echo "git knows no commit $ref" >&2; exit 4; }
head=$sha staged=$sha
if [ -n "$($git for-each-ref --points-at "$sha" --count=1 --format=x refs/hmz/snapshots/)" ]
then
  set -- $($git rev-list --parents -n 1 "$sha")
  if [ $# -gt 2 ]; then head=$2 staged=$3; else head= staged=$2; fi
fi
branch=$($git symbolic-ref -q HEAD) || branch=
if [ -z "$head" ] && [ -z "$branch" ]; then
  echo "$ref was taken before the first commit, and a detached HEAD cannot be unborn" >&2
  exit 5
fi

index=$($git rev-parse --git-path index)
case $index in /*) ;; *) index=$PWD/$index ;; esac
part=$index.hmz-rewind.$$
locked=
# Removes what is of a rewind, but for what is told to the next.
sweeps() {
  for one in "$1".*; do
    case $one in *.kept) ;; *) rm -f -- "$one" ;; esac
  done
}
trap 'sweeps "$part"; [ -z "$locked" ] || rm -f -- "$index.lock"' EXIT
trap 'exit 143' HUP INT TERM
busy() {
  echo "${1-}$index.lock is there: another git is at work here, or was stopped at it" >&2
  exit 7
}
is_older() { [ -n "$(find "$1" -prune -mmin "+$2" 2>/dev/null)" ]; }
# Whether no git has the index locked, a lock that a killed one of these left being none.
is_free() {
  [ -e "$index.lock" ] || return 0
  by=
  { IFS= read -r by <"$index.lock"; } 2>/dev/null || :
  case $by in "hmz-rewind "*) ;; *) return 1 ;; esac
  ! kill -0 "${by#* }" 2>/dev/null || is_older "$index.lock" 1 || return 1
  rm -f -- "$index.lock"
}
locks() {
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if is_free && (set -C; : >"$index.lock") 2>/dev/null; then
      locked=1
      echo "hmz-rewind $$" >"$index.lock"
      return
    fi
    sleep 1
  done
  busy "the files are what they were at $ref, and what is checked out and staged is not: "
}
sweeps "$part"
: >"$part.raw"
# A pid may be of a process of another machine or container, or be another's by now, so what a dead
# one left is swept only once none can be at it.
for raw in "$index".hmz-rewind.*.raw; do
  left=${raw%.raw}
  by=${left##*.}
  if [ "$by" = $$ ]; then continue; fi
  if is_older "$raw" 60; then sweeps "$left"
  elif kill -0 "$by" 2>/dev/null; then
    echo "another rewind is at work here, as process $by" >&2; exit 7
  fi
done
is_free || busy
set -- "$index".hmz-rewind.*.kept
[ -e "$1" ] || set --
held=$part.held cleans=$part.cleans
# With its time, by which git knows a file changed as the index was written.
[ ! -f "$index" ] || cp -p -- "$index" "$held"

# Has $1 hold what the rest writes. What is missing from a list is lost, and some awks and
# seds do not tell that they could not write, as on a full disk; every cat does.
keeps() {
  to=$1; shift
  failed=$({ { "$@" 3>&- || echo x >&3; } | cat >"$to" || echo x >&3; } 3>&1)
  [ -z "$failed" ] || { echo "what is here could not be listed" >&2; exit 8; }
}
# Names are a line each as git quotes them, without the quotes: one spelling for each, all ASCII.
unquotes() { sed 's/^"\(.*\)"$/\1/' "$1"; }
# What git says of the index $1, asked by the rest.
lists() {
  by=$1; shift
  GIT_INDEX_FILE=$by $git -c core.quotePath=true "$@" >"$part.raw" && unquotes "$part.raw"
}
drops() {
  keeps "$part.quoted" sed 's/.*/"&"/' "$2"
  GIT_INDEX_FILE=$1 $git update-index --force-remove --stdin <"$part.quoted"
}
# The `.hmz` left alone, of which $part.there are there. One within the other is not named beside it.
spells() {
  printf '160000 %s\t%s\0' "$sha" "$1" | GIT_INDEX_FILE=$part.names $git update-index -z --index-info
}
for one in "$under.hmz" .hmz; do
  [ ! -e "$one" ] && [ ! -L "$one" ] || spells "$one"
done
keeps "$part.there" lists "$part.names" ls-files
for one in "$under.hmz" .hmz; do spells "$one"; done
own=$(lists "$part.names" ls-files)
folds=$($git config --bool core.ignorecase) || folds=
# Runs awk, by which a name is_own where it is in one of those.
sorts() {
  does=$1; shift
  OWN=$own FOLDS=$folds awk "$is_own$does" "$@"
}
is_own='
  BEGIN { many = split(ENVIRON["OWN"], own, "\n"); folds = ENVIRON["FOLDS"] == "true" }
  function is_own(name, n) {
    for (n = 1; n <= many; n++) if (index(name "/", own[n] "/") == 1) return 1
    return 0
  }'
lacks=
if [ -z "$fetches" ] && is_partial; then
  $git ls-tree -r "$sha" >/dev/null 2>&1 && $git ls-tree -r "$staged" >/dev/null 2>&1 ||
    lacks="some directories"
fi
if [ -z "$lacks" ]; then
  keeps "$part.now" lists "$held" ls-files
  keeps "$part.then" lists "$held" ls-tree -r --name-only "$sha"
  # Git tells nothing of a directory where the index has a file, so it is asked by one that has not.
  seen=$held
  $git -c core.quotePath=true diff-files --ignore-submodules=all >"$part.changed"
  keeps "$part.gone" awk '$1 != ":160000" && ($5 == "D" || $2 == "160000") {
    sub(/^[^\t]*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); print }' "$part.changed"
  if [ -s "$part.gone" ]; then
    seen=$part.seen; cp -p -- "$held" "$seen"; drops "$seen" "$part.gone"
  fi
  GIT_INDEX_FILE=$seen $git -c core.quotePath=true -c status.renames=false -c diff.renames=false \
    status --porcelain --ignored=matching -uall --ignore-submodules=all >"$part.status"
  # What is spared, a directory with a slash after it.
  keeps "$part.found" sorts '
    FILENAME == ARGV[1] { print $0 "/"; next }
    /^!! / { $0 = substr($0, 4); sub(/^"/, ""); sub(/"$/, ""); if (!is_own($0)) print }
  ' "$part.there" "$part.status"
  : >"$part.again"
  if [ $# -gt 0 ]; then
    cat -- "$@" >"$part.before"
    keeps "$part.others" lists "$seen" ls-files -o
    keeps "$part.again" sorts '
      { name = $0; sub(/\/$/, "", name) }
      FILENAME == ARGV[1] { spared[name]; next }
      FILENAME == ARGV[2] { before[name]; next }
      {
        was_spared = 0
        do {
          if (name in spared) next
          if (name in before) was_spared = 1
        } while (sub(/\/[^\/]*$/, "", name))
        if (was_spared) print
      }
    ' "$part.found" "$part.before" "$part.others"
    cat "$part.again" >>"$part.found"
  fi
  LC_ALL=C sort -ru "$part.found" >"$part.spared"
  each=$part.spared

  # Of the other files to be there, those that would be written over what $1 names, or below it.
  crosses() {
    sorts '
      { name = folds ? tolower($0) : $0 }
      FILENAME == ARGV[1] {
        sub(/\/$/, "", name); spared[name]
        while (sub(/\/[^\/]*$/, "", name)) above[name]
        next
      }
      !is_own($0) {
        is_crossed = name in above
        while (!is_crossed && !(is_crossed = name in spared) && sub(/\/[^\/]*$/, "", name)) ;
        if (is_crossed) print
      }
    ' "$1" "$part.then"
  }
  keeps "$part.crossed" crosses "$part.spared"
  if [ -s "$part.crossed" ]; then
    # One missing from an ignored directory is written there, so each file in it is asked after.
    each=$part.each
    keeps "$each" lists "$seen" ls-files -o -i --exclude-standard
    cat "$part.there" "$part.again" >>"$each"
    keeps "$part.crossed" crosses "$each"
  fi
  keeps "$part.ignored" sorts '!is_own($0)' "$each"
  keeps "$part.own" sorts 'is_own($0)' "$part.then"
  cat "$part.own" >>"$part.crossed"

  if is_partial; then unheld=--missing-ok; else unheld=; fi
  tree=$sha
  GIT_INDEX_FILE=$cleans $git read-tree "$sha"
  if [ -s "$part.crossed" ]; then
    drops "$cleans" "$part.crossed"
    tree=$(GIT_INDEX_FILE=$cleans $git write-tree $unheld)
  fi
  keeps "$part.theirs" sorts 'is_own($0)' "$part.now"
  [ ! -s "$part.theirs" ] || drops "$held" "$part.theirs"
  # Any object will do for what is named to be left alone, and a directory is as a submodule is. An
  # empty one a file takes the place of is named no more, or the file would not be.
  keeps "$part.named" awk -v id="$sha" '
    FILENAME == ARGV[1] { crossed[$0]; next }
    FILENAME == ARGV[2] { if (!($0 in crossed)) files[$0]; next }
    {
      mode = sub(/\/$/, "") ? 160000 : 100644
      name = $0
      while (sub(/\/[^\/]*$/, "", name)) if (name in files) next
      print mode " " id "\t\"" $0 "\""
    }
  ' "$part.crossed" "$part.then" "$part.spared"
  GIT_INDEX_FILE=$cleans $git update-index --index-info <"$part.named"

  if [ -z "$fetches" ] && is_partial; then
    changed=$(GIT_INDEX_FILE=$held $git diff-index --no-abbrev --ignore-submodules=all "$tree" \
      2>/dev/null) && lacks=$(lacking "$changed") || lacks="some directories"
  fi
fi
[ -z "$lacks" ] || {
  echo "this partial clone is without what $lacks were at $ref, and nothing is fetched for a" \
    "rewind: \`git diff $ref\`, run there, fetches it" >&2
  exit 6
}

is_free || busy
[ ! -s "$part.ignored" ] || mv -f -- "$part.ignored" "$part.kept"
GIT_INDEX_FILE=$held $git read-tree --reset -u "$tree"
GIT_INDEX_FILE=$cleans $git clean -ffdq
[ "$staged" = "$tree" ] || GIT_INDEX_FILE=$held $git read-tree --reset "$staged"
locks
mv -f -- "$held" "$index"
rm -f -- "$index.lock"
locked=
if [ -n "$head" ]; then
  $git update-ref -m "hmz: rewind to $ref" HEAD "$head"
else
  $git update-ref -d "$branch" 2>/dev/null || :
fi
for state in MERGE_HEAD MERGE_MSG MERGE_MODE MERGE_RR AUTO_MERGE SQUASH_MSG \
  CHERRY_PICK_HEAD REVERT_HEAD; do
  rm -f -- "$($git rev-parse --git-path "$state")"
done
rm -f -- "$part.kept" "$@"
$git update-index -q --refresh >/dev/null 2>&1 || :
