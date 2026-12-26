# Rewinds the git worktree it is run in to $1, which $2 says whether to fetch for: see REWIND.
#
# What is ignored is what is as this begins, not what is under the rules the rewind puts back. So it
# is listed first, with every `.hmz` there is, and git is kept off it by what it is told is there: it
# writes and removes by an index and a tree that name none of it, and cleans by an index that names
# all of it. The repository's own index is locked throughout, and replaced once the files are done.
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
lists() {
  $git -c core.quotePath=true "$@" >"$part.raw"
  unquotes "$part.raw"
}
drops() { sed 's/.*/"&"/' "$2" | GIT_INDEX_FILE=$1 $git update-index --force-remove --stdin; }
own='(^|/)[.]hmz(/|$)'
lacks=
if [ -z "$fetches" ] && is_partial; then
  $git ls-tree -r "$sha" >/dev/null 2>&1 && $git ls-tree -r "$staged" >/dev/null 2>&1 ||
    lacks="some directories"
fi
if [ -z "$lacks" ]; then
  lists ls-files >"$part.now"
  lists ls-tree -r --name-only "$sha" >"$part.then"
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
  awk -v own="$own" '
    FILENAME != ARGV[1] {
      if (!/^(!!|[?][?]) /) next
      is_ignored = /^!/
      $0 = substr($0, 4); sub(/^"/, ""); sub(/"$/, "")
      if (is_ignored && $0 !~ own) print
    }
    match($0, own) { $0 = substr($0, 1, RSTART + RLENGTH - 1); sub(/\/$/, ""); print $0 "/" }
  ' "$part.now" "$part.status" >"$part.found"
  LC_ALL=C sort -ru "$part.found" >"$part.spared"

  # Of the files to be there, those that would be written over what $1 names, or below it.
  folds=$($git config --bool core.ignorecase) || folds=
  crosses() {
    awk -v own="$own" -v folds="$folds" '
      { name = folds == "true" ? tolower($0) : $0 }
      FILENAME == ARGV[1] {
        sub(/\/$/, "", name); spared[name]
        while (sub(/\/[^\/]*$/, "", name)) above[name]
        next
      }
      {
        is_crossed = $0 ~ own || name in above
        while (!is_crossed && !(is_crossed = name in spared) && sub(/\/[^\/]*$/, "", name)) ;
        if (is_crossed) print
      }
    ' "$1" "$part.then"
  }
  crosses "$part.spared" >"$part.crossed"
  if grep -qvE "$own" "$part.crossed"; then
    # One missing from an ignored directory is written there, so each file in it is asked after.
    GIT_INDEX_FILE=$seen $git -c core.quotePath=true ls-files -o -i --exclude-standard >"$part.raw"
    unquotes "$part.raw" >"$part.each"
    awk '/(^|\/)[.]hmz\/$/' "$part.spared" >>"$part.each"
    crosses "$part.each" >"$part.crossed"
  fi

  if is_partial; then unheld=--missing-ok; else unheld=; fi
  tree=$sha
  GIT_INDEX_FILE=$cleans $git read-tree "$sha"
  if [ -s "$part.crossed" ]; then
    drops "$cleans" "$part.crossed"
    tree=$(GIT_INDEX_FILE=$cleans $git write-tree $unheld)
  fi
  awk -v own="$own" '$0 ~ own' "$part.now" >"$part.theirs"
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
GIT_INDEX_FILE=$cleans $git clean -ffdq -e .hmz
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
