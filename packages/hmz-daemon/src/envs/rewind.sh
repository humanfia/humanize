# Rewinds the git worktree it is run in to $1, which $2 says whether to fetch for: see REWIND.
#
# What is ignored is what is as this begins, not what is under the rules the rewind puts back. So it
# is listed first, with the `.hmz` at the top and that of the workspace, and git is kept off it by
# what it is told is there: it writes and removes by an index and a tree that name none of it, and
# cleans by an index that names all of it. The repository's own index is locked throughout, and
# replaced once the files are done.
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
trap 'rm -f -- "$part".* ${locked:+"$index.lock"}' EXIT
trap 'exit 143' HUP INT TERM
(set -C; : >"$index.lock") || exit 7
locked=1
held=$part.held cleans=$part.cleans
# With its time, by which git knows a file changed as the index was written.
[ ! -f "$index" ] || cp -p -- "$index" "$held"

# Names are a line each as git quotes them, without the quotes: one spelling for each, all ASCII.
unquotes() { sed 's/^"\(.*\)"$/\1/' "$1"; }
# What git says of the index $1, asked by the rest.
lists() {
  by=$1; shift
  GIT_INDEX_FILE=$by $git -c core.quotePath=true "$@" >"$part.raw"
  unquotes "$part.raw"
}
drops() { sed 's/.*/"&"/' "$2" | GIT_INDEX_FILE=$1 $git update-index --force-remove --stdin; }
# The `.hmz` left alone, of which $part.there are there. One within the other is not named beside it.
spells() {
  printf '160000 %s\t%s\0' "$sha" "$1" | GIT_INDEX_FILE=$part.names $git update-index -z --index-info
}
for one in "$under.hmz" .hmz; do
  [ ! -e "$one" ] && [ ! -L "$one" ] || spells "$one"
done
lists "$part.names" ls-files >"$part.there"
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
  lists "$held" ls-files >"$part.now"
  lists "$held" ls-tree -r --name-only "$sha" >"$part.then"
  # Git tells nothing of a directory where the index has a file, so it is asked by one that has not.
  seen=$held
  $git -c core.quotePath=true diff-files --ignore-submodules=all >"$part.changed"
  awk '$1 != ":160000" && ($5 == "D" || $2 == "160000") {
    sub(/^[^\t]*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); print }' "$part.changed" >"$part.gone"
  if [ -s "$part.gone" ]; then
    seen=$part.seen; cp -p -- "$held" "$seen"; drops "$seen" "$part.gone"
  fi
  GIT_INDEX_FILE=$seen $git -c core.quotePath=true -c status.renames=false -c diff.renames=false \
    status --porcelain --ignored=matching -uall --ignore-submodules=all >"$part.status"
  # What is spared, a directory with a slash after it.
  sorts '
    FILENAME == ARGV[1] { print $0 "/"; next }
    /^!! / { $0 = substr($0, 4); sub(/^"/, ""); sub(/"$/, ""); if (!is_own($0)) print }
  ' "$part.there" "$part.status" >"$part.found"
  LC_ALL=C sort -ru "$part.found" >"$part.spared"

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
  crosses "$part.spared" >"$part.crossed"
  if [ -s "$part.crossed" ]; then
    # One missing from an ignored directory is written there, so each file in it is asked after.
    lists "$seen" ls-files -o -i --exclude-standard >"$part.each"
    cat "$part.there" >>"$part.each"
    crosses "$part.each" >"$part.crossed"
  fi
  sorts 'is_own($0)' "$part.then" >>"$part.crossed"

  if is_partial; then unheld=--missing-ok; else unheld=; fi
  tree=$sha
  GIT_INDEX_FILE=$cleans $git read-tree "$sha"
  if [ -s "$part.crossed" ]; then
    drops "$cleans" "$part.crossed"
    tree=$(GIT_INDEX_FILE=$cleans $git write-tree $unheld)
  fi
  sorts 'is_own($0)' "$part.now" >"$part.theirs"
  [ ! -s "$part.theirs" ] || drops "$held" "$part.theirs"
  # Any object will do for what is named to be left alone, and a directory is as a submodule is.
  awk -v id="$sha" '{ mode = sub(/\/$/, "") ? 160000 : 100644; print mode " " id "\t\"" $0 "\"" }' \
    "$part.spared" >"$part.named"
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

GIT_INDEX_FILE=$held $git read-tree --reset -u "$tree"
GIT_INDEX_FILE=$cleans $git clean -ffdq
[ "$staged" = "$tree" ] || GIT_INDEX_FILE=$held $git read-tree --reset "$staged"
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
$git update-index -q --refresh >/dev/null 2>&1 || :
