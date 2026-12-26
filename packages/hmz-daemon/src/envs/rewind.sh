# Rewinds the git worktree it is run in to $1, which $2 says whether to fetch for: see REWIND.
#
# What is ignored is what is as this begins, not what is under the rules the rewind puts back. So it
# is listed first, with the `.hmz` at the top and that of the workspace, and git is kept off it by
# what it is told is there: it writes and removes by an index and a tree that name none of it, and
# cleans by an index that names all of it. The index is locked throughout, so that no other git and
# no other rewind comes in between, and replaced as the last thing of all.
#
# One that ends half way may have put back rules that ignore less already, or files that are ignored.
# So it leaves the tree it was to write and the names of the files it was to spare, in $part.kept, and
# the rewinds to come spare those too, and nothing that is of that tree alone, until one is whole.
ref=$1 fetches=$2
[ -n "$fetches" ] || export $shut
part= mark=
ends() {
  [ -n "$part" ] || return 0
  ended "$part"
  sweeps "$part."
  if is_ours; then rm -f -- "$index.lock"; fi
  # Whoever took it for one that is gone may have swept it.
  rm -f -- "$part" 2>/dev/null || :
}
# Removes the files whose names begin as $1, but for what is told to the next.
sweeps() {
  of=$1; set --
  for one in "$of"*; do
    case $one in "$part" | *.kept) ;; *) set -- "$@" "$one" ;; esac
  done
  # One that looks for whose the lock is may be removing its own.
  [ $# = 0 ] || rm -f -- "$@" 2>/dev/null || :
}
busy() {
  if marked && [ "$said" != "${said#hmz-rewind }" ]; then who="another rewind is at work here"
  else who="another git is at work here, or was stopped at it"; fi
  echo "$who: $index.lock is there" >&2
  exit 7
}
trap ends EXIT
trap 'exit 143' HUP INT TERM
# Not every mktemp takes a path that is not UTF-8, so it is given none.
made=$(cd -- "${index%/*}" && mktemp "${index##*/}.hmz-rewind.XXXXXX")
part=${index%/*}/$made
mark="hmz-rewind $$ ${part##*.} $place"
echo "$mark" >"$part"
frees
# There with what it says from the first. Only a file system with links of neither kind has it be
# empty for an instant, and a rewind killed in that leaves it so: it is as another git's own then,
# and stays.
takes() {
  ln -- "$part" "$index.lock" 2>/dev/null && return
  [ ! -e "$index.lock" ] && [ ! -L "$index.lock" ] || return 1
  ln -s -- "$mark" "$index.lock" 2>/dev/null && return
  cp -- "$part" "$part.lock" 2>/dev/null || return 1
  trap '' HUP INT TERM
  has=
  if (set -C; : >"$index.lock") 2>/dev/null; then
    if mv -f -- "$part.lock" "$index.lock"; then has=1; else rm -f -- "$index.lock"; fi
  fi
  trap 'exit 143' HUP INT TERM
  [ -n "$has" ]
}
takes || busy
# Of those that had it before, all are gone.
unmoves
sweeps "$index.hmz-rewind."
# Git takes an index that is not there for one of nothing, and would remove everything by it.
goes_on() {
  is_ours && [ -f "$held" ] && [ -f "$cleans" ] || {
    echo "the lock on the index was taken from this rewind" >&2; exit 7; }
}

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

was=$($git rev-parse -q --verify HEAD) || was=
set -- "$index".hmz-rewind.*.kept
[ -e "$1" ] || set --
held=$part.held cleans=$part.cleans
# With its time, by which git knows a file changed as the index was written.
if [ -f "$index" ]; then cp -p -- "$index" "$held"
else GIT_INDEX_FILE=$held $git read-tree --empty; fi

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
# Runs $1 in a shell that has the names in $2, some at a time.
each_of() { xargs -0 -n 1000 sh -c "$1" sh <"$2"; }
# Has both indexes have what the rewind that left $1 wrote of its tree, where git ignores it now: it
# is nobody's, and may be written half way. It is told by what it holds, which is all the tree has
# there or the beginning of that, and by being no newer than the end of that rewind. Anything else
# somebody has put there. Of a tree git has thrown away since nothing is told.
disowns() {
  read -r _ wrote <"$1"
  $git -c core.quotePath=true ls-tree -r "$wrote" >"$part.wrote" 2>/dev/null || return 0
  GIT_INDEX_FILE=$seen $git -c core.quotePath=true ls-files -o -i --exclude-standard >"$part.loose"
  keeps "$part.ours" awk '
    FILENAME == ARGV[1] { loose[$0]; next }
    { name = $0; sub(/^[^\t]*\t/, "", name); if (name in loose) print }
  ' "$part.loose" "$part.wrote"
  [ -s "$part.ours" ] || return 0
  GIT_INDEX_FILE=$part.whose $git read-tree --empty
  GIT_INDEX_FILE=$part.whose $git update-index --index-info <"$part.ours"
  GIT_INDEX_FILE=$part.whose $git update-index -q --refresh >/dev/null 2>&1 || :
  GIT_INDEX_FILE=$part.whose $git diff-files -z --name-only >"$part.differ"
  GIT_INDEX_FILE=$part.whose $git ls-files -z >"$part.same"
  export git wrote
  keeps "$part.theirs" each_of '
    for one do
      if [ -f "$one" ] && [ ! -L "$one" ]; then
        many=$(($(wc -c <"$one")))
        ! $git cat-file --filters "$wrote:$one" 2>/dev/null | head -c "$many" | cmp -s - "$one" ||
          continue
      fi
      printf "%s\0" "$one"
    done' "$part.differ"
  ended=$1; export ended
  keeps "$part.newer" each_of '
    for one do
      [ ! "./$one" -nt "$ended" ] || printf "%s\0" "$one"
    done' "$part.same"
  cat "$part.newer" >>"$part.theirs"
  GIT_INDEX_FILE=$part.whose $git update-index -z --force-remove --stdin <"$part.theirs"
  GIT_INDEX_FILE=$part.whose $git -c core.quotePath=true ls-files -s >"$part.ours"
  GIT_INDEX_FILE=$held $git update-index --index-info <"$part.ours"
  [ "$seen" = "$held" ] || GIT_INDEX_FILE=$seen $git update-index --index-info <"$part.ours"
}
# Adds to $part.again what $1 names of what is there still. Its first line begins with the commit
# whose index that rewind was to put in place. If it did, what it names may be in that index, and is
# as it left it where nobody has staged another since.
adopts() {
  read -r put _ <"$1"
  keeps "$part.before" sed 1d "$1"
  if GIT_INDEX_FILE=$held $git -c core.quotePath=true diff-index --cached --name-only \
    --no-renames "$put" >"$part.raw" 2>/dev/null
  then keeps "$part.staged" unquotes "$part.raw"
  else cp -- "$part.now" "$part.staged"; fi
  cat "$part.gone" >>"$part.staged"
  keeps "$part.more" sorts '
    { name = $0; sub(/\/$/, "", name) }
    FILENAME == ARGV[1] { spared[name]; next }
    FILENAME == ARGV[2] { before[name]; next }
    FILENAME == ARGV[3] { staged[name]; next }
    FILENAME == ARGV[4] && name in staged { next }
    {
      was_spared = 0
      do {
        if (name in spared) next
        if (name in before) was_spared = 1
      } while (sub("/[^/]*$", "", name))
      if (was_spared && !is_own($0)) print
    }
  ' "$part.found" "$part.before" "$part.staged" "$part.now" "$part.others"
  cat "$part.more" >>"$part.again"
}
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
  for one in "$@"; do disowns "$one"; done
  [ $# = 0 ] || keeps "$part.now" lists "$held" ls-files
  GIT_INDEX_FILE=$seen $git -c core.quotePath=true -c status.renames=false -c diff.renames=false \
    status --porcelain --ignored=matching -uall --ignore-submodules=all >"$part.status"
  # What is spared, a directory with a slash after it.
  keeps "$part.found" sorts '
    FILENAME == ARGV[1] { print $0 "/"; next }
    /^!! / { $0 = substr($0, 4); sub(/^"/, ""); sub(/"$/, ""); if (!is_own($0)) print }
  ' "$part.there" "$part.status"
  : >"$part.again"
  if [ $# -gt 0 ]; then
    keeps "$part.others" lists "$seen" ls-files -o
    for one in "$@"; do adopts "$one"; done
    cat "$part.again" >>"$part.found"
  fi
  LC_ALL=C sort -ru "$part.found" >"$part.spared"

  # Of the other files to be there, those that would be written over what $1 names, or below it.
  crosses() {
    sorts '
      { name = folds ? tolower($0) : $0 }
      FILENAME == ARGV[1] {
        sub(/\/$/, "", name); spared[name]
        while (sub("/[^/]*$", "", name)) above[name]
        next
      }
      !is_own($0) {
        is_crossed = name in above
        while (!is_crossed && !(is_crossed = name in spared) && sub("/[^/]*$", "", name)) ;
        if (is_crossed) print
      }
    ' "$1" "$part.then"
  }
  # One missing from an ignored directory is written there, and one made there later is not to be
  # spared for that, so each file in it is asked after.
  keeps "$part.each" lists "$seen" ls-files -o -i --exclude-standard
  cat "$part.there" "$part.again" >>"$part.each"
  keeps "$part.crossed" crosses "$part.each"
  keeps "$part.ignored" sorts '!is_own($0)' "$part.each"
  keeps "$part.own" sorts 'is_own($0)' "$part.then"
  cat "$part.own" >>"$part.crossed"

  if is_partial; then unheld=--missing-ok; else unheld=; fi
  tree=$sha
  GIT_INDEX_FILE=$cleans $git read-tree "$sha"
  if [ -s "$part.crossed" ]; then
    drops "$cleans" "$part.crossed"
    tree=$(GIT_INDEX_FILE=$cleans $git write-tree $unheld)
  fi
  # Nor is any of it to be in the index gone by, or git removes what $1 is without.
  keeps "$part.theirs" sorts 'FILENAME == ARGV[1] ? is_own($0) : !/\/$/' \
    "$part.now" "$part.crossed" "$part.again"
  [ ! -s "$part.theirs" ] || drops "$held" "$part.theirs"
  # Any object will do for what is named to be left alone, and a directory is as a submodule is. An
  # empty one a file takes the place of is named no more, or the file would not be.
  keeps "$part.named" awk -v id="$sha" '
    FILENAME == ARGV[1] { crossed[$0]; next }
    FILENAME == ARGV[2] { if (!($0 in crossed)) files[$0]; next }
    {
      mode = sub(/\/$/, "") ? 160000 : 100644
      name = $0
      while (sub("/[^/]*$", "", name)) if (name in files) next
      print mode " " id "\t\"" $0 "\""
    }
  ' "$part.crossed" "$part.then" "$part.spared"
  GIT_INDEX_FILE=$cleans $git update-index --index-info <"$part.named"

  if [ -z "$fetches" ] && is_partial; then
    changed=$(GIT_INDEX_FILE=$held $git diff-index --no-abbrev --ignore-submodules=all "$tree" \
      2>/dev/null) && lacks=$(lacking "$changed" "$tree") || lacks="some directories"
  fi
fi
[ -z "$lacks" ] || {
  echo "this partial clone is without what $lacks were at $ref, and nothing is fetched for a" \
    "rewind: \`git diff $ref\`, run there, fetches it" >&2
  exit 6
}

# There is nothing to tell the next where nothing is ignored, nor will be: what is written would be by
# the rules there are, or by a file of them that comes or goes.
GIT_INDEX_FILE=$cleans $git ls-files -c -i --exclude-standard >"$part.raw"
if [ -s "$part.ignored" ] || [ -s "$part.raw" ] ||
  cat "$part.then" "$part.now" "$part.status" | grep -qiE '(^|[/ "])\.gitignore"?$'
then
  { echo "$staged $tree"; cat "$part.ignored"; } >"$part.telling"
  mv -f -- "$part.telling" "$part.kept"
fi
goes_on
GIT_INDEX_FILE=$held $git read-tree --reset -u "$tree"
goes_on
GIT_INDEX_FILE=$cleans $git clean -ffdq
goes_on
[ "$staged" = "$tree" ] || GIT_INDEX_FILE=$held $git read-tree --reset "$staged"
GIT_INDEX_FILE=$held $git update-index -q --refresh >/dev/null 2>&1 || :
if [ -n "$head" ]; then
  moves "HEAD ${branch:-HEAD}" $git update-ref -m "hmz: rewind to $ref" HEAD "$head" "$was"
elif [ -n "$was" ]; then
  moves "HEAD $branch packed-refs" $git update-ref -d "$branch" "$was"
fi
for state in MERGE_HEAD MERGE_MSG MERGE_MODE MERGE_RR AUTO_MERGE SQUASH_MSG \
  CHERRY_PICK_HEAD REVERT_HEAD; do
  rm -f -- "$($git rev-parse --git-path "$state")"
done
goes_on
mv -f -- "$held" "$index"
# It is whole once the last of these is gone, and nothing is run after it.
sweeps "$part."
trap '' HUP INT TERM
rm -f -- "$index.lock" "$part" "$part.kept" "$@"
trap - EXIT
