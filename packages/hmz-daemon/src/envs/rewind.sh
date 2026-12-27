# Rewinds the git worktree it is run in to $1, which $2 says whether to fetch for, asked for as $3:
# see REWIND.
#
# What is ignored is what is as this begins, not what is under the rules the rewind puts back. So it
# is listed first, with every `.hmz` there is, and git is kept off it by what it is told is there: it
# writes and removes by an index and a tree that name none of it, and cleans by an index that names
# all of it. The index is locked throughout, so that no other git and no other rewind comes in
# between, and replaced as the last thing of all.
#
# One that ends half way may have put back rules that ignore less already, or files that are ignored.
# So it leaves the tree it was to write and the names of the files it was to spare, in $part.kept, and
# the rewinds to come spare those too, and nothing that is of that tree alone, until one is whole. Who
# sees it end says when that was, by the time of that list; else the next one says that it has by now.
# What may be of its making by then, or somebody's, is not guessed at: nothing is rewound.
ref=$1 fetches=$2 asked_as=${3:-}
[ -n "$fetches" ] || export $shut
# Runs $1 in a shell that has the names in $2, some at a time.
each_of() { xargs -0 -n 1000 sh -c "$1" sh <"$2"; }
# Names the directories in "$@", and in those, that this user cannot read, for where a find failed: a
# Mac's has no word of such a one but that. So each directory it does tell of is looked through for
# them. One may be named twice, and a `.git` is not.
closed='
  for in do
    for one in "$in" "$in"/* "$in"/.[!.]* "$in"/..?*; do
      [ "${one##*/}" != .git ] && [ -d "$one" ] && [ ! -L "$one" ] && [ ! -r "$one" ] || continue
      printf "%s\0" "$one"
    done
  done'
closes='
  sh -c "$closed" sh "$@"
  find "$@" -name .git -prune -o -type d -exec sh -c "$closed" sh {} + 2>/dev/null || :'
export closed closes
# Gives back their mode to the directories $1 names, which were read-only. One that cannot have it
# holds up nothing.
shuts() {
  [ ! -f "$1" ] || each_of 'for one do [ ! -d "$one" ] || chmod u-w "$one"; done' "$1" || :
}
part= mark=
ends() {
  [ -n "$part" ] || return 0
  ended "$part" "$asked_as"
  shuts "$part.opened"
  sweeps "$part."
  if is_ours; then rm -f -- "$index.lock"; fi
  # Whoever took it for one that is gone may have swept it.
  rm -f -- "$part" 2>/dev/null || :
  [ -z "$is_told" ] || passes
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
for one in "$index".hmz-rewind.*.opened; do shuts "$one"; done
sweeps "$index.hmz-rewind."
for one in "$index".hmz-rewind.*.kept; do
  case $one in *.ended.kept | *.seen.kept) continue ;; esac
  [ ! -f "$one" ] || { touch -- "$one" && mv -f -- "$one" "${one%.kept}.seen.kept"; }
done
# Git takes an index that is not there for one of nothing, and would remove everything by it.
goes_on() {
  is_ours && [ -f "$held" ] && [ -f "$cleans" ] || {
    echo "the lock on the index was taken from this rewind" >&2; exit 7; }
}

sha=$($git rev-parse -q --verify "$ref^{commit}") || {
  echo "git knows no commit $ref" >&2; exit 4; }
head=$sha staged=$sha is_snapshot=
if [ -n "$($git for-each-ref --points-at "$sha" --count=1 --format=x refs/hmz/snapshots/)" ]
then
  is_snapshot=1
  set -- $($git rev-list --parents -n 1 "$sha")
  if [ $# -gt 2 ]; then head=$2 staged=$3; else head= staged=$2; fi
fi
branch=$($git symbolic-ref -q HEAD) || branch=
if [ -z "$head" ] && [ -z "$branch" ]; then
  echo "$ref was taken before the first commit, and a detached HEAD cannot be unborn" >&2
  exit 5
fi

was=$($git rev-parse -q --verify HEAD) || was=
# Before anything is changed. No echo, as some take a backslash in a name for more than that.
refuses() {
  printf '%s\n' "$*: nothing was rewound" >&2
  exit 8
}
set -- "$index".hmz-rewind.*.kept
[ -e "$1" ] || set --
# Of a list the disk may have only the beginning, or nothing, where the machine went down soon after.
# It names two objects in its first line and has // for its last, which is no edit.
for one in "$@"; do
  awk '
    NR == 1 { is_list = $1 $2 ~ /^[0-9a-f]+$/ && length($1) >= 40 && length($1) == length($2) }
    { last = $0 }
    END { exit !(is_list && last == "//") }
  ' "$one" || refuses "$one is cut short, and was to say what a rewind that ended half way had to" \
    "leave alone here: copy what is yours and in no commit to elsewhere, and remove that list"
done
held=$part.held cleans=$part.cleans
# With its time, by which git knows a file changed as the index was written.
if [ -f "$index" ]; then cp -p -- "$index" "$held"
else GIT_INDEX_FILE=$held $git read-tree --empty; fi
looks "$held" "$part"
# A sparse checkout says itself, by its patterns, what is skipped. Of any other, a rewind that was cut
# off as it wrote may have taken away what is not there.
is_sparse=
if [ "$($git config --bool core.sparseCheckout)" = true ]; then
  is_sparse=1
  : >"$part.skipped"
elif [ $# -gt 0 ] && [ -s "$part.skipped" ]; then
  GIT_INDEX_FILE=$held $sees update-index --no-skip-worktree --stdin <"$part.absent"
fi

# Names are a line each as git quotes them, without the quotes: one spelling for each, all ASCII.
unquotes() { sed 's/^"\(.*\)"$/\1/' "$1"; }
# What git says of the index $1, asked by the rest.
lists() {
  by=$1; shift
  GIT_INDEX_FILE=$by $git -c core.quotePath=true "$@" >"$part.raw" && unquotes "$part.raw"
}
# As an index names files to be left alone, whatever another system would take their names for.
any='-c core.protectNTFS=false -c core.protectHFS=false'
drops() {
  keeps "$part.quoted" sed 's/.*/"&"/' "$2"
  GIT_INDEX_FILE=$1 $git $any update-index --force-remove --stdin <"$part.quoted"
}
# Runs awk, by which a name is_own where it is in a `.hmz`, in whichever directory, or is one the file
# $own names, and in whichever case where that is one: those are left alone.
own=
sorts() {
  does=$1; shift
  own=$own awk -v folds="$folds" "$is_own$does" "$@"
}
is_own='
  function spells(name) { return folds == "true" ? tolower(name) : name }
  BEGIN { if (ENVIRON["own"] != "") while ((getline line <ENVIRON["own"]) > 0) own[spells(line)] }
  function is_own(name) {
    name = spells(name)
    return index("/" name, "/.hmz/") || name in own
  }'
# Has $part.ours be what the rewind that left $1 wrote of its tree by the names in $2, as an index
# lists files: it is nobody's, and may be written half way. It is told by what it holds, which is all
# the tree has there or the beginning of that, and by being no newer than $1. Anything else somebody
# has put there. Of a tree git has thrown away since nothing is told.
#
# Where nobody saw that rewind end, somebody may have put there just that as well. Those of it that are
# in $3, to be spared if they are somebody's, are named in $part.doubts then, each after its mode, but
# for what is to be there as it is.
wrote() {
  : >"$part.ours"
  wrote=
  read -r _ wrote _ <"$1" || :
  $git -c core.quotePath=true ls-tree -r "$wrote" >"$part.wrote" 2>/dev/null || return 0
  keeps "$part.ours" awk '
    FILENAME == ARGV[1] { asked[$0]; next }
    { name = $0; sub(/^[^\t]*\t/, "", name); sub(/^"/, "", name); sub(/"$/, "", name) }
    name in asked
  ' "$2" "$part.wrote"
  [ -s "$part.ours" ] || return 0
  GIT_INDEX_FILE=$part.whose $git read-tree --empty
  GIT_INDEX_FILE=$part.whose $git update-index --index-info <"$part.ours"
  GIT_INDEX_FILE=$part.whose $git update-index -q --refresh >/dev/null 2>&1 || :
  GIT_INDEX_FILE=$part.whose $git diff-files -z --name-only >"$part.differ"
  GIT_INDEX_FILE=$part.whose $git ls-files -z >"$part.named"
  export git wrote
  keeps "$part.theirs" each_of '
    for one do
      if [ -f "$one" ] && [ ! -L "$one" ]; then
        many=$(($(wc -c <"$one")))
        ! $git cat-file --filters "$wrote:$one" 2>/dev/null | head -c "$many" | cmp -s - "./$one" ||
          continue
      fi
      printf "%s\0" "$one"
    done' "$part.differ"
  # One may be put there with the time it had elsewhere, but not without its status changed. Where
  # nothing tells when that was, nobody knows. A link is asked after itself, not what it leads to.
  ended=$1 untold=$part.untold
  rm -f -- "$untold"
  export ended untold
  keeps "$part.newer" each_of '
    changed() { stat -c %Z -- "$@" 2>/dev/null || stat -f %c -- "$@" 2>/dev/null; }
    end=$(changed "$ended") && all=$(changed "$@") || end= all=
    case $end in "" | *[!0-9]*) end=; : >"$untold" ;; esac
    is_newer() {
      if [ -L "$1" ]; then [ -n "$(find "$1" -prune -newer "$ended")" ]; else [ "$1" -nt "$ended" ]; fi
    }
    for one do
      at=${all%%"
"*} all=${all#*"
"}
      [ -n "$end" ] && [ "$at" -gt "$end" ] || is_newer "./$one" || continue
      printf "%s\0" "$one"
    done' "$part.named"
  cat "$part.newer" >>"$part.theirs"
  GIT_INDEX_FILE=$part.whose $git update-index -z --force-remove --stdin <"$part.theirs"
  GIT_INDEX_FILE=$part.whose $git -c core.quotePath=true ls-files -s >"$part.ours"
  case $1 in *.ended.kept) [ -e "$untold" ] || return 0 ;; esac
  keeps "$part.cut" lists "$part.whose" diff-files --name-only
  $git -c core.quotePath=true ls-tree -r "$sha" >"$part.will"
  keeps "$part.unsure" awk '
    { name = $0; sub(/^[^\t]*\t/, "", name); sub(/^"/, "", name); sub(/"$/, "", name) }
    FILENAME == ARGV[1] { spared[name]; next }
    FILENAME == ARGV[2] { cut[name]; next }
    FILENAME == ARGV[3] { if (!(name in cut)) will[$1, $3, name]; next }
    name in spared && !(($1, $2, name) in will) { print $1 " " name }
  ' "$3" "$part.cut" "$part.will" "$part.ours"
  cat "$part.unsure" >>"$part.doubts"
}
# Has both indexes have what the rewind that left $1 wrote and they are without, or it would stay where
# git ignores it, now or by the rules this one puts back, or where a submodule was.
disowns() {
  for by in "$held" "$seen"; do
    lists "$by" ls-files -o
    [ "$seen" != "$held" ] || break
  done >"$part.loose"
  for by in "$held" "$seen"; do
    lists "$by" ls-files -o -i --exclude-standard
    [ "$seen" != "$held" ] || break
  done >"$part.hidden"
  keeps "$part.within" awk '
    { name = $0 }
    FILENAME == ARGV[1] { unmade[name]; next }
    { while (sub("/[^/]*$", "", name)) if (name in unmade) { print; next } }
  ' "$part.unmade" "$part.loose"
  cat "$part.within" >>"$part.hidden"
  wrote "$1" "$part.loose" "$part.hidden"
  [ -s "$part.ours" ] || return 0
  GIT_INDEX_FILE=$held $git update-index --index-info <"$part.ours"
  [ "$seen" = "$held" ] || GIT_INDEX_FILE=$seen $git update-index --index-info <"$part.ours"
}
# Adds to $part.again what $1 names of what is there still, and to $part.mine what it names, after a
# slash, as an edit to a file git was told not to look at, where no index has that file any more. Its
# first line begins with the commit whose index that rewind was to put in place. If it did, what it
# names may be in that index, and is as it left it where nobody has staged another since.
adopts() {
  put=
  read -r put _ <"$1" || :
  keeps "$part.before" sed '1d; /^\//d' "$1"
  if GIT_INDEX_FILE=$held $git -c core.quotePath=true diff-index --cached --name-only \
    --no-renames "$put" >"$part.raw" 2>/dev/null
  then keeps "$part.staged" unquotes "$part.raw"
  else cp -- "$part.now" "$part.staged"; fi
  cat "$part.gone" >>"$part.staged"
  keeps "$part.more" sorts '
    { name = spells($0); sub(/\/$/, "", name) }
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
  [ -z "$is_snapshot" ] || return 0
  keeps "$part.before" sed -n '1d; s/^\/\([^/]\)/\1/p' "$1"
  keeps "$part.more" sorts '
    FILENAME == ARGV[1] { before[spells($0)]; next }
    spells($0) in before && !is_own($0)
  ' "$part.before" "$part.others"
  cat "$part.more" >>"$part.mine"
  cat "$part.more" >>"$part.found"
}
# Adds to $part.others what is there of the names in the lists $1 and on, in the repositories among
# those: git names such a one alone, and nothing in it, where the index has no file in it any more.
enters() {
  for one in "$@"; do sed '1d; /^\//d' "$one"; done >"$part.before"
  keeps "$part.inside" awk '
    FILENAME == ARGV[1] { if (sub(/\/$/, "")) repositories[$0]; next }
    {
      name = $0
      sub(/\/$/, "", name)
      while (sub("/[^/]*$", "", name)) if (name in repositories) { print; next }
    }
  ' "$part.others" "$part.before"
  [ -s "$part.inside" ] || return 0
  GIT_INDEX_FILE=$part.entered $git read-tree --empty
  keeps "$part.entries" awk -v id="$sha" "$as_entries"'{ entry($0) }' "$part.inside"
  GIT_INDEX_FILE=$part.entered $git $any update-index --index-info <"$part.entries"
  keeps "$part.lost" lists "$part.entered" ls-files -d
  keeps "$part.still" awk '
    { name = $0; sub(/\/$/, "", name) }
    FILENAME == ARGV[1] { missing[name]; next }
    !(name in missing)
  ' "$part.lost" "$part.inside"
  cat "$part.still" >>"$part.others"
}
# The submodules that were never made and whose directories have something in them all the same.
# Git says nothing of that, whether it is ignored or not, so no snapshot has it, and all is spared:
# the directory as one, whatever is in it.
unmade() {
  GIT_INDEX_FILE=$held $git ls-files -s >"$part.raw"
  grep -q '^160000 ' "$part.raw" || return 0
  GIT_INDEX_FILE=$held $git ls-files -s -z >"$part.raw"
  keeps "$part.links" each_of '
    tab=$(printf "\t")
    for one do
      case $one in "160000 "*) ;; *) continue ;; esac
      at=./${one#*"$tab"}
      [ -d "$at" ] && [ ! -L "$at" ] && [ ! -e "$at/.git" ] && [ -n "$(ls -A "$at" 2>&1)" ] ||
        continue
      printf "%s\0" "$one"
    done' "$part.raw"
  GIT_INDEX_FILE=$part.linked $git read-tree --empty
  GIT_INDEX_FILE=$part.linked $git $any update-index -z --index-info <"$part.links"
  lists "$part.linked" ls-files
}
# Names what is in the directories in the list $1, or only those in there that are closed to this user
# where $2 says so: files of any kind, and directories that have nothing in them, or do not say what.
# Such a one is a submodule to $part.leaves, an index, which has nothing that another is within.
leaves() {
  only=$2 id=$sha
  export only id
  each_of '
    for one do shift; set -- "$@" "./$one"; done
    find "$@" -name .git -prune -o -print0 2>/dev/null || eval "$closes"' "$1" >"$part.inside"
  keeps "$part.raw" each_of '
    for one do
      mode=100644
      if [ -d "$one" ] && [ ! -L "$one" ]; then mode=160000; fi
      [ -z "$only" ] || { [ "$mode" = 160000 ] && { [ ! -r "$one" ] || [ ! -x "$one" ]; }; } || continue
      printf "%s %s\t%s\0" "$mode" "$id" "${one#./}"
    done' "$part.inside"
  GIT_INDEX_FILE=$part.leaves $git read-tree --empty
  GIT_INDEX_FILE=$part.leaves $git $any update-index -z --index-info <"$part.raw" 2>/dev/null
  GIT_INDEX_FILE=$part.leaves $git -c core.quotePath=true ls-files -s
}
# What there is by the index $1, but for what it tells nothing of.
tells() {
  GIT_INDEX_FILE=$1 $git -c core.quotePath=true -c status.renames=false -c diff.renames=false \
    status --porcelain --ignored=matching -uall --ignore-submodules=all
}
# Of the names in $part.going, what is in the directories and git tells nothing of: the pipes and
# sockets, and the directories that are not this user's or not open to it.
finds() {
  each_of '
    for one do shift; case $one in */) set -- "$@" "./${one%/}" ;; esac; done
    [ $# = 0 ] || find "$@" \( -type s -o -type p -o \
      -type d \( ! -user "$user" -o ! -perm -700 \) \) -print0 || {
      eval "$closes"
      exit 1
    }' "$part.going"
}
# Says which of the names in $1 this user cannot look into, or cannot remove: git would end half
# way at it, each time.
stops() {
  each_of '
    is_closed() {
      [ ! -w "$1" ] && [ -n "$(find "$1" -prune ! -user "$user")" ] && [ -n "$(ls -A "$1")" ]
    }
    for one do
      one=./${one#./}; one=${one%/}
      if is_closed "${one%/*}"; then
        printf "%s\n" "${one#./} is not to be removed by this user"; exit 255
      fi
      [ -d "$one" ] && [ ! -L "$one" ] || continue
      if [ ! -r "$one" ] || [ ! -x "$one" ]; then
        printf "%s\n" "${one#./} is not to be looked into by this user"; exit 255
      elif is_closed "$one"; then
        printf "%s\n" "${one#./} is not to be emptied by this user"; exit 255
      fi
    done' "$1" 2>/dev/null
}
# Of the pipes and sockets in $part.odd, those git ignores, or all where told -v -n. A repository
# within goes with all it has.
pipes() {
  export git
  options=$* each_of '
    for one do
      shift; in=$one
      [ ! -d "$one" ] || continue
      while in=${in%/*} && [ "$in" != . ]; do [ ! -e "$in/.git" ] || continue 2; done
      set -- "$@" "$one"
    done
    [ $# = 0 ] || $git -c core.quotePath=true check-ignore $options -- "$@" || [ $? = 1 ]
    ' "$part.odd" >"$part.raw" &&
    awk '{ sub(/^.*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); sub(/^\.\//, ""); print }' "$part.raw"
}
sorted() { LC_ALL=C sort -ru "$1"; }
# The names in the list $1 for a person, who is to use them: "a, b and 2 more", each as it is. But one
# with a line end or the like in it, or a double quote, or that is not UTF-8, is as git shows it, in
# double quotes. What sed makes of them is a format, which is what every printf reads \ooo in.
shows() {
  said=$(LC_ALL=C sort -u "$1" | sed '
    s/%/%%/g
    h
    s/\\\\/x/g
    s/\\3[0-3][0-7]\\2[0-7][0-7]/x/g
    s/\\3[45][0-7]\(\\2[0-7][0-7]\)\{2\}/x/g
    s/\\36[0-7]\(\\2[0-7][0-7]\)\{3\}/x/g
    /\\/{
      g
      s/\\/\\\\/g
      s/.*/"&"/
      b
    }
    g
    s/^-/.\/-/' | awk '
    NR <= 5 { said = said (NR > 1 ? ", " : "") $0 }
    END { print said (NR > 5 ? " and " NR - 5 " more" : "") }')
  printf "$said"
}
# As an index has $1, any object will do for what is named to be left alone, and a directory is as
# a submodule is.
as_entries='
  function entry(name, mode) {
    mode = sub(/\/$/, "", name) ? 160000 : 100644
    print mode " " id "\t\"" name "\""
  }'
# Has $part.there name the outermost directories `.hmz` that are there, and links to one: those the
# index has, those git tells of in $part.status, and those it tells nothing of, as there is no file in
# them. What is in a repository within goes with it. Whatever has that name at the top or in the
# workspace is one of them, unless it is_free, and else a file is as others are.
#
# $part.leads names the links among those that $part.there alone would tell the next rewind of, as they
# may lead nowhere once this one was killed.
flows() {
  icase=
  [ "$folds" != true ] || icase=,icase
  # Whether that at $1 is as other files are: the commit has a link there, and now nothing is there or
  # a link that leads to no directory.
  is_free='
  is_free() {
    [ ! -d "./$1" ] && { [ -L "./$1" ] || [ ! -e "./$1" ]; } || return 1
    [ -f "$commit" ] || GIT_INDEX_FILE=$commit $git read-tree "$id"
    GIT_INDEX_FILE=$commit $git ls-files -s -- ":(literal$icase)$1" ":(exclude,literal$icase)$1/" |
      grep -q "^120000 "
  }'
  id=$sha commit=$part.commit
  # Not every sh has what a variable is for a function alone be so for what that runs.
  export commit git icase id spelled="$part.names"
  eval "$is_free"
  keeps "$part.flows" sorts '
    { name = $0 }
    FILENAME == ARGV[2] { name = substr(name, 4); sub(/^"/, "", name); sub(/"$/, "", name) }
    (at = index("/" spells(name) "/", "/.hmz/")) && !((name = substr(name, 1, at + 3)) in all) {
      all[name]
      print name
    }
  ' "$part.now" "$part.status"
  keeps "$part.entries" awk -v id="$sha" "$as_entries"'{ entry($0 "/") }' "$part.flows"
  GIT_INDEX_FILE=$part.names $git read-tree --empty
  GIT_INDEX_FILE=$part.names $git $any update-index --index-info <"$part.entries" 2>/dev/null
  keeps "$part.known" lists "$part.names" ls-files
  keeps "$part.unnamed" awk 'FILENAME == ARGV[1] { known[$0]; next } !($0 in known)' \
    "$part.known" "$part.flows"
  [ ! -s "$part.unnamed" ] || refuses "$(shows "$part.unnamed") $unnamed"
  GIT_INDEX_FILE=$part.names $git ls-files -z >"$part.named"
  for by in "$seen" ${within:+"$held"}; do
    GIT_INDEX_FILE=$by $git ls-files -z -o --directory --exclude-standard
  done >"$part.going"
  keeps "$part.inside" each_of '
    for one do shift; case $one in */) set -- "$@" "./${one%/}" ;; esac; done
    [ $# = 0 ] || find "$@" -name .git -prune -o -name "$hmz" -prune -print0 2>/dev/null || eval "$closes"
    ' "$part.going"
  keeps "$part.hidden" each_of '
    for one do
      one=${one#./}; in=$one
      case ${one##*/} in $hmz) ;; *) continue ;; esac
      [ -d "./$one" ] || continue
      while case $in in */*) in=${in%/*} ;; *) false ;; esac; do
        case ${in##*/} in $hmz) continue 2 ;; esac
        [ ! -e "./$in/.git" ] || continue 2
      done
      printf "%s\0" "$one"
    done' "$part.inside"
  GIT_INDEX_FILE=$part.home $git read-tree --empty
  for one in "$under.hmz" .hmz; do is_free "$one" || printf '160000 %s\t%s\0' "$sha" "$one"; done |
    GIT_INDEX_FILE=$part.home $git $any update-index -z --index-info 2>/dev/null
  GIT_INDEX_FILE=$part.home $git ls-files -z >"$part.homes"
  cat "$part.homes" "$part.hidden" >>"$part.named"
  # What is behind a link is elsewhere.
  keeps "$part.raw" each_of "$is_home$is_free"'
    for one do
      in=./$one mode=160000
      [ -e "$in" ] || [ -L "$in" ] || continue
      [ -d "$in" ] || is_home "$one" || continue
      ! is_free "$one" || continue
      [ ! -L "$in" ] || mode=120000
      while in=${in%/*} && [ "$in" != . ]; do
        case ${in##*/} in $hmz) continue 2 ;; esac
        [ ! -L "$in" ] || continue 2
      done
      printf "%s %s\t%s\0" "$mode" "$id" "$one"
    done' "$part.named"
  GIT_INDEX_FILE=$part.names $git read-tree --empty
  GIT_INDEX_FILE=$part.names $git $any update-index -z --index-info <"$part.raw" 2>/dev/null
  why=$(each_of '
    for one do
      GIT_INDEX_FILE=$spelled $git --literal-pathspecs ls-files --error-unmatch -- "$one" >/dev/null 2>&1 ||
        { printf "%s\n" "$one"; exit 255; }
    done' "$part.hidden" 2>/dev/null) || refuses "$why $unnamed"
  keeps "$part.there" lists "$part.names" ls-files
  keeps "$part.known" lists "$part.home" ls-files
  keeps "$part.owned" sorts '
    FILENAME == ARGV[1] { print; next }
    FILENAME == ARGV[2] { there[spells($0)]; next }
    spells($0) in there
  ' "$part.known" "$part.there" "$part.now" "$part.then"
  own=$part.owned
  GIT_INDEX_FILE=$part.names $git -c core.quotePath=true ls-files -s >"$part.modes"
  keeps "$part.leads" sorts '
    sub(/^120000 [^\t]*\t/, "") { sub(/^"/, ""); sub(/"$/, ""); if (is_own($0)) print }
  ' "$part.modes"
}
unnamed='has a name git takes for none, and could not be left alone'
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
  GIT_INDEX_FILE=$held $git -c core.quotePath=true diff-files --ignore-submodules=all \
    >"$part.changed"
  keeps "$part.gone" awk '$1 != ":160000" && ($5 == "D" || $2 == "160000") {
    sub(/^[^\t]*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); print }' "$part.changed"
  keeps "$part.unmade" unmade
  cat "$part.unmade" >>"$part.gone"
  if [ -s "$part.gone" ]; then
    seen=$part.seen; cp -p -- "$held" "$seen"; drops "$seen" "$part.gone"
  fi
  : >"$part.doubts"
  : >"$part.trees"
  for one in "$@"; do
    disowns "$one"
    # What it wrote there may be a directory with nothing in it yet.
    $git -c core.quotePath=true ls-tree -r "$wrote" >>"$part.trees" 2>/dev/null || :
  done
  [ $# = 0 ] || keeps "$part.now" lists "$held" ls-files
  tells "$seen" >"$part.status"
  # Nor of one that is a repository now, but where the index has a file in it.
  within=
  if [ "$seen" != "$held" ] && grep -q '^?? .*/"\{0,1\}$' "$part.status"; then
    within=1
    tells "$held" >>"$part.status"
  fi
  flows
  # What is spared, a directory with a slash after it.
  keeps "$part.found" sorts '
    FILENAME == ARGV[1] { print $0 "/"; next }
    /^!! / { $0 = substr($0, 4); sub(/^"/, ""); sub(/"$/, ""); if (!is_own($0)) print }
  ' "$part.there" "$part.status"
  : >"$part.apart"
  if [ -s "$part.unmade" ]; then
    GIT_INDEX_FILE=$part.linked $git ls-files -z >"$part.named"
    keeps "$part.leaved" leaves "$part.named" ""
    keeps "$part.apart" awk '
      { name = $0; sub(/^[^\t]*\t/, "", name); sub(/^"/, "", name); sub(/"$/, "", name) }
      FILENAME == ARGV[1] { while (sub("/[^/]*$", "", name)) above[name]; next }
      FILENAME == ARGV[2] { now[name]; next }
      !(name in now) && !($1 == "160000" && name in above) { print name }
    ' "$part.trees" "$part.now" "$part.leaved"
    keeps "$part.homes" sorts '!is_own($0) { print $0 "/" }' "$part.unmade"
    cat "$part.homes" >>"$part.found"
  fi
  # An edit to a file git was told not to look at is in no commit but a snapshot.
  : >"$part.mine"
  if [ -z "$is_snapshot" ] && [ -s "$part.assumed" -o -s "$part.skipped" ]; then
    GIT_INDEX_FILE=$held $git update-index -q --refresh >/dev/null 2>&1 || :
    GIT_INDEX_FILE=$held $git -c core.quotePath=true diff-files --ignore-submodules=all \
      --name-only --diff-filter=MT >"$part.edited"
    keeps "$part.mine" sorts '
      { sub(/^"/, ""); sub(/"$/, "") }
      FILENAME != ARGV[ARGC - 1] { marked[$0]; next }
      $0 in marked && !is_own($0)
    ' "$part.assumed" "$part.skipped" "$part.edited"
    # What a killed rewind wrote there is no edit.
    for one in "$@"; do
      [ -s "$part.mine" ] || break
      wrote "$one" "$part.mine" "$part.mine"
      keeps "$part.edits" awk '
        { name = $0 }
        FILENAME == ARGV[1] {
          sub(/^[^\t]*\t/, "", name); sub(/^"/, "", name); sub(/"$/, "", name); ours[name]; next
        }
        !(name in ours)
      ' "$part.ours" "$part.mine"
      mv -f -- "$part.edits" "$part.mine"
    done
    cat "$part.mine" >>"$part.found"
  fi
  if [ -s "$part.doubts" ]; then
    keep='`touch` what is'
    # Not every touch has a -h.
    ! grep -q '^120000 ' "$part.doubts" || keep='`touch -h` what is, or make it anew'
    keeps "$part.unsure" sed 's/^[^ ]* //' "$part.doubts"
    doubts=$(shows "$part.unsure")
    passes
    refuses "$doubts may be yours, or what a rewind wrote that nobody saw end: remove what is not" \
      "yours, and $keep"
  fi

  # By an index of what is here and stays, all that git would remove. It has the directories as few
  # as they can be, so what is ignored is not gone through; and of two names of which one is within
  # the other, that other, as it comes last.
  keeps "$part.spared" sorted "$part.found"
  keeps "$part.stays" awk -v id="$sha" "$as_entries"'
    FILENAME == ARGV[1] { gone[$0]; next }
    FILENAME == ARGV[2] { if (!($0 in gone)) now[$0]; next }
    FILENAME == ARGV[4] || $0 in now { entry($0) }
  ' "$part.gone" "$part.now" "$part.then" "$part.spared"
  GIT_INDEX_FILE=$part.stay $git $any update-index --index-info <"$part.stays" 2>/dev/null
  keeps "$part.stayed" lists "$part.stay" ls-files
  keeps "$part.unnamed" awk '
    { name = $0; sub(/\/$/, "", name) }
    FILENAME == ARGV[1] { stays[name]; next }
    { do if (name in stays) next; while (sub("/[^/]*$", "", name)); print; exit }
  ' "$part.stayed" "$part.found"
  [ ! -s "$part.unnamed" ] ||
    refuses "$(shows "$part.unnamed") $unnamed"
  GIT_INDEX_FILE=$part.stay $git ls-files -z -o --directory >"$part.going"
  user=$(id -u) failed=
  export user
  (keeps "$part.odd" finds) 2>/dev/null || failed=1
  for one in "$part.going" "$part.odd"; do
    why=$(stops "$one") || refuses "${why:-what is here could not be listed}"
  done
  [ -z "$failed" ] || refuses "what is here could not be listed"
  : >"$part.again"
  if [ -s "$part.odd" ]; then keeps "$part.again" pipes; fi
  cat "$part.again" >>"$part.found"
  if [ $# -gt 0 ]; then
    keeps "$part.others" lists "$seen" ls-files -o
    if [ -n "$within" ]; then
      keeps "$part.within" lists "$held" ls-files -o
      cat "$part.within" >>"$part.others"
    fi
    if [ -s "$part.odd" ]; then
      keeps "$part.odds" pipes -v -n
      cat "$part.odds" >>"$part.others"
    fi
    enters "$@"
    for one in "$@"; do adopts "$one"; done
    cat "$part.again" >>"$part.found"
  fi
  keeps "$part.spared" sorted "$part.found"

  # Of the other files to be there, those that would be written over what $1 names, or below it.
  crosses() {
    sorts '
      { name = spells($0) }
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
  if [ -n "$within" ]; then
    keeps "$part.within" lists "$held" ls-files -o -i --exclude-standard
    cat "$part.within" >>"$part.each"
  fi
  cat "$part.there" "$part.again" "$part.apart" >>"$part.each"
  # Nor does git look into a directory that is closed, and it would end half way at it.
  keeps "$part.raw" crosses "$part.found"
  : >"$part.closed"
  if [ -s "$part.raw" ]; then
    keeps "$part.wholes" awk -v id="$sha" "$as_entries"'/\/$/ { entry($0) }' "$part.found"
    GIT_INDEX_FILE=$part.whole $git read-tree --empty
    GIT_INDEX_FILE=$part.whole $git $any update-index --index-info <"$part.wholes"
    GIT_INDEX_FILE=$part.whole $git ls-files -z >"$part.named"
    keeps "$part.leaved" leaves "$part.named" closed
    keeps "$part.closed" awk '{ sub(/^[^\t]*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); print }' \
      "$part.leaved"
  fi
  cat "$part.each" "$part.closed" "$part.mine" >"$part.ways"
  keeps "$part.crossed" crosses "$part.ways"
  keeps "$part.ignored" sorts '!is_own($0)' "$part.each"
  keeps "$part.own" sorts 'is_own($0)' "$part.then"
  cat "$part.own" "$part.mine" >>"$part.crossed"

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
  # An empty directory a file takes the place of is named no more, or the file would not be.
  keeps "$part.named" awk -v id="$sha" "$as_entries"'
    FILENAME == ARGV[1] { crossed[$0]; next }
    FILENAME == ARGV[2] { if (!($0 in crossed)) files[$0]; next }
    {
      name = $0
      sub(/\/$/, "", name)
      while (sub("/[^/]*$", "", name)) if (name in files) next
      entry($0)
    }
  ' "$part.crossed" "$part.then" "$part.spared"
  GIT_INDEX_FILE=$cleans $git $any update-index --index-info <"$part.named"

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
# the rules there are, or by a file of them that comes or goes. But git, whose index is the one there was
# until the end, says nothing of what is written where that has a submodule, or a file it was told not
# to look at.
GIT_INDEX_FILE=$cleans $git ls-files -c -i --exclude-standard >"$part.raw"
$git ls-files -s >"$part.linked"
if [ -s "$part.ignored" ] || [ -s "$part.leads" ] || [ -s "$part.raw" ] || [ -s "$part.assumed" ] ||
  [ -s "$part.skipped" ] || [ -s "$part.mine" ] || grep -q '^160000 ' "$part.linked" ||
  cat "$part.then" "$part.now" "$part.status" | grep -qiE '(^|[/ "])\.gitignore"?$'
then
  keeps "$part.edits" sed 's/^/\//' "$part.mine"
  # Its last line is for the next to know that it has all of it.
  { echo "$staged $tree $asked_as"; cat "$part.ignored" "$part.leads" "$part.edits"; echo //; } >"$part.telling"
  mv -f -- "$part.telling" "$part.kept"
fi
# Of a merge or the like under way, each a file, but for some a ref where refs are kept in no files.
forgets() {
  for state; do
    rm -rf -- "$($git rev-parse --git-path "$state")"
    case $state in AUTO_MERGE | MERGE_AUTOSTASH | CHERRY_PICK_HEAD | REVERT_HEAD)
      ! $git rev-parse -q --verify "$state" >/dev/null ||
        moves "$state packed-refs" $git update-ref --no-deref -d "$state" ;;
    esac
  done
}
goes_on
# What an autostash took aside is nowhere else: it is where `git reset` puts it.
if aside=$($git rev-parse -q --verify MERGE_AUTOSTASH); then
  moves refs/stash $git stash store -q -m autostash "$aside"
  forgets MERGE_AUTOSTASH
fi
# A file whose directory was moved, with a link to it left there, is as the index has it to git, which
# looks through that link, and is gone once that goes. So the index has none that is not there.
keeps "$part.away" awk '$1 != ":160000" && $5 == "D" {
  sub(/^[^\t]*\t/, ""); sub(/^"/, ""); sub(/"$/, ""); print }' "$part.changed"
[ ! -s "$part.away" ] || drops "$held" "$part.away"
GIT_INDEX_FILE=$held $git read-tree --reset -u "$tree"
goes_on
cleans() { GIT_INDEX_FILE=$cleans $git clean -ffdq; }
cleans 2>/dev/null || {
  # As of a read-only module cache. A directory that stays is given back its mode.
  GIT_INDEX_FILE=$cleans $git ls-files -z -o --directory --exclude-standard >"$part.going"
  each_of '
    for one do
      one=./${one%/}; in=${one%/*}
      [ -w "$in" ] || { printf "%s\\0" "$in"; chmod u+w "$in"; }
      [ ! -d "$one" ] || [ -L "$one" ] || chmod -R u+rwX "$one"
    done' "$part.going" >"$part.opened"
  goes_on
  cleans
  shuts "$part.opened"
}
goes_on
if [ -n "$is_sparse" ] && [ "$staged" != "$tree" ]; then
  # What a snapshot has of the files outside is there too.
  $git -c core.quotePath=true diff-tree -r --no-renames --name-only --diff-filter=d \
    "$staged" "$tree" >"$part.outside"
  GIT_INDEX_FILE=$part.whole $sees read-tree "$tree"
  GIT_INDEX_FILE=$part.whole $sees checkout-index -f --stdin <"$part.outside"
fi
# Has git look no more for the files of a `.hmz` that a sparse checkout leaves out, where they are not
# there: it was kept off those, so they are new to the index.
leaves_out() {
  GIT_INDEX_FILE=$held $sees ls-files -d >"$part.missing"
  keeps "$part.outer" sorts '
    { name = $0; sub(/^"/, "", name); sub(/"$/, "", name) }
    is_own(name)
  ' "$part.missing"
  [ -s "$part.outer" ] || return 0
  (
    git="$git -c core.quotePath=true"
    export GIT_INDEX_FILE="$held"
    inside "$(cat "$part.outer")"
  ) >"$part.inner"
  keeps "$part.missing" awk '
    { name = $0; sub(/^"/, "", name); sub(/"$/, "", name) }
    FILENAME == ARGV[1] { inner[name]; next }
    !(name in inner)
  ' "$part.inner" "$part.outer"
  GIT_INDEX_FILE=$held $sees update-index --skip-worktree --stdin <"$part.missing"
}
# Whatever is there: a git before 2.34 looks at the files outside of a sparse checkout otherwise.
if [ "$staged" != "$tree" ]; then
  GIT_INDEX_FILE=$held $git read-tree --reset -i "$staged"
  [ -z "$is_sparse" ] || leaves_out
fi
GIT_INDEX_FILE=$held $git update-index -q --refresh >/dev/null 2>&1 || :
# Tells git again not to look at what it was told of in $1, as far as that is there.
marks() {
  [ -s "$1" ] || return 0
  GIT_INDEX_FILE=$held $sees ls-files >"$part.raw"
  keeps "$part.marked" awk 'FILENAME == ARGV[1] { here[$0]; next } $0 in here' "$part.raw" "$1"
  GIT_INDEX_FILE=$held $sees update-index "$2" --stdin <"$part.marked"
}
marks "$part.assumed" --assume-unchanged
marks "$part.skipped" --skip-worktree
if [ -n "$head" ]; then
  moves "HEAD ${branch:-HEAD}" $git update-ref -m "hmz: rewind to $ref" HEAD "$head" "$was"
elif [ -n "$was" ]; then
  moves "HEAD $branch packed-refs" $git update-ref -d "$branch" "$was"
fi
forgets MERGE_HEAD MERGE_MSG MERGE_MODE MERGE_RR AUTO_MERGE SQUASH_MSG CHERRY_PICK_HEAD REVERT_HEAD \
  sequencer
goes_on
mv -f -- "$held" "$index"
# It is whole once the last of these is gone, and nothing is run after it.
sweeps "$part."
trap '' HUP INT TERM
rm -f -- "$index.lock" "$part" "$part.kept" "$@"
trap - EXIT
