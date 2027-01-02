//! The scripts run on whichever machine an environment is on, in POSIX sh.

/// `$git`, which starts no program that a repository names: whoever wrote that, an agent too, would
/// have it run as Humanize is, outside every fence. The filters of its files are run, as git needs
/// them to know what large file storage keeps. No index it writes is in two parts, or git would
/// forget the shared part of the user's own, by its age, for one of these that is thrown away. And
/// submodules are left to themselves, whatever the repository says of them.
macro_rules! git {
    () => {
        r#"
git='git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c core.splitIndex=false'
git="$git -c splitIndex.sharedIndexExpire=never -c submodule.recurse=false"
"#
    };
}

/// To the top of the git worktree the script is run in, refusing where it is run in none. Where it
/// was run is `$under` that, empty or with a slash after it.
macro_rules! to_top {
    () => {
        concat!(
            git!(),
            r#"
set -eu
nl='
'
# A name may end in a newline, and a `$(...)` takes every one off.
top=$($git rev-parse --show-toplevel && echo x) || exit 3
top=${top%x}; top=${top%"$nl"}
[ -n "$top" ] || { echo "$PWD is not in a git worktree" >&2; exit 3; }
under=$($git rev-parse --show-prefix && echo x)
under=${under%x}; under=${under%"$nl"}
folds=$($git config --bool core.ignorecase) || folds=
# Whether $1 is the `.hmz` at the top or that of where this is run, for an sh that is given it.
is_home='
  small() {
    if [ "$folds" = true ]; then printf %s "$1" | LC_ALL=C tr A-Z a-z; else printf %s "$1"; fi
  }
  is_home() { case $(small "$1") in .hmz | "$(small "$under.hmz")") ;; *) return 1 ;; esac; }'
hmz=.hmz
[ "$folds" != true ] || hmz='.[hH][mM][zZ]'
export folds hmz under
cd -- "$top"
"#,
            include_str!("partial.sh"),
            r#"
g() { $git "$@"; }
"#
        )
    };
}

/// What a terminal opened with no program runs: the machine's login shell, which is `$SHELL`
/// where it names one that can be run, else bash where there is one, else `sh`.
pub const LOGIN: &str = r#"
if [ -n "${SHELL:-}" ] && [ -x "$SHELL" ]; then exec "$SHELL" -l; fi
if command -v bash >/dev/null 2>&1; then exec bash -l; fi
exec /bin/sh -l
"#;

/// Copies the tree `$1` to `$2`, taking a copy that is there as it is.
///
/// One is only ever there whole: it is made as `<place>.part.<pid>` beside its place and renamed
/// into it where nothing is there yet. What a copy or a removal left there is swept once the
/// process that made it is gone, and not before; one that does not come to be, as on a full disk,
/// takes what it copied with it. The copy is a reflink where the filesystem can
/// make one: GNU `cp --reflink=auto`, then macOS's `cp -c`, then a plain copy.
///
/// A repository copied with it is made to stand alone, since one that names the original's files
/// by absolute path shares its `HEAD` and index with it:
///
/// - A `.git` directory is a repository of its own once copied. The linked worktrees it names that
///   were copied with it are pointed at where the copy is about to be, and ones named relative to
///   each other inside it stay so. The ones outside it are the original's, and dropped.
/// - A `.git` file is a linked worktree whose repository is elsewhere. It is replaced with a clone
///   of that one which shares its objects, checked out where the original is, with its index.
///   Where that one is a partial clone, so is the clone, of the same server: it lacks the same.
///   Paths are made absolute by `cd` and `pwd -P`, since git before 2.31 has no `--path-format`.
/// - Any `.git` file below that still names a repository outside the copy is removed, which leaves
///   its directory part of the copy's own repository. A submodule's names one inside, and is kept.
pub const CLONE: &str = concat!(
    git!(),
    r#"
set -eu
src=$1 dst=$2
[ -d "$src" ] || { echo "there is no directory $src to copy" >&2; exit 2; }
[ ! -e "$dst" ] || exit 0
real=$(cd -- "$src" && pwd -P)
for stale in "$dst".part.*; do
  [ -e "$stale" ] || continue
  owner=${stale##*.}
  case $owner in ''|*[!0-9]*) continue ;; esac
  kill -0 "$owner" 2>/dev/null || rm -rf -- "$stale" 2>/dev/null || :
done
part=$dst.part.$$
trap 'rm -rf -- "$part"' EXIT
mkdir -p -- "$part"
here=$(cd -- "$part" && pwd -P)
if ! cp -a --reflink=auto -- "$src/." "$part/" 2>/dev/null; then
  rm -rf -- "$part"; mkdir -p -- "$part"
  if ! cp -ac -- "$src/." "$part/" 2>/dev/null; then
    rm -rf -- "$part"; mkdir -p -- "$part"
    cp -a -- "$src/." "$part/"
  fi
fi
if [ -d "$part/.git" ]; then
  rm -f -- "$part/.git/index.lock"
  for admin in "$part"/.git/worktrees/*; do
    [ -d "$admin" ] || continue
    was=$(cat -- "$admin/gitdir" 2>/dev/null) || was=
    rel=
    case $was in
      "$src"/*/.git) rel=${was#"$src"/} ;;
      "$real"/*/.git) rel=${was#"$real"/} ;;
      /*) ;;
      ?*)
        there=$(cd -- "$admin" 2>/dev/null && cd -- "$(dirname -- "$was")" 2>/dev/null \
          && pwd -P) || there=
        case $there in "$here"/*) continue ;; esac ;;
    esac
    rel=${rel%/.git}
    if [ -n "$rel" ] && [ -f "$part/$rel/.git" ]; then
      printf '%s\n' "$dst/$rel/.git" > "$admin/gitdir"
      printf 'gitdir: %s\n' "$dst/.git/worktrees/${admin##*/}" > "$part/$rel/.git"
      continue
    fi
    rm -rf -- "$admin"
  done
elif [ -f "$part/.git" ]; then
  common=$(cd -- "$src" && cd -- "$($git rev-parse --git-common-dir)" && pwd -P)
  gitdir=$(cd -- "$src" && cd -- "$($git rev-parse --git-dir)" && pwd -P)
  head=$($git -C "$src" symbolic-ref -q HEAD) || head=
  sha=$($git -C "$src" rev-parse -q --verify HEAD) || sha=
  rm -f -- "$part/.git"
  $git clone -q --bare --shared -- "$common" "$part/.git"
  $git --git-dir="$part/.git" config core.bare false
  if [ -n "$head" ]; then
    $git --git-dir="$part/.git" symbolic-ref HEAD "$head"
    [ -z "$sha" ] || $git --git-dir="$part/.git" update-ref "$head" "$sha"
  elif [ -n "$sha" ]; then
    $git --git-dir="$part/.git" update-ref --no-deref HEAD "$sha"
  fi
  [ ! -f "$gitdir/index" ] || cp -- "$gitdir/index" "$part/.git/index"
  if $git -C "$src" config --local --get-regexp \
    '^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$' >/dev/null
  then
    $git --git-dir="$part/.git" config --remove-section remote.origin 2>/dev/null || :
    $git -C "$src" config --local --get-regexp '^(remote\..*|extensions\.partialclone)$' |
      while read -r name value; do
        $git --git-dir="$part/.git" config --add "$name" "$value"
      done
  fi
fi
find "$part" -mindepth 2 -name .git -type f 2>/dev/null | while IFS= read -r file; do
  at=$(sed -n 's/^gitdir: //p' "$file")
  case $at in
    '' | "$dst"/*) continue ;;
    /*) ;;
    *)
      there=$(cd -- "$(dirname -- "$file")" 2>/dev/null && cd -- "$at" 2>/dev/null \
        && pwd -P) || there=
      case $there in "$here"/*) continue ;; esac ;;
  esac
  rm -f -- "$file"
done
if mv -T -- "$part" "$dst" 2>/dev/null; then :
elif [ -e "$dst" ]; then rm -rf -- "$part"
else mv -- "$part" "$dst"
fi
"#
);

/// Removes the tree `$1`.
///
/// Renamed out of its place first, so that the name is either the whole tree or nothing however the
/// removal ends, and under a name the next copy made beside it sweeps. Made writable where
/// `rm -rf` alone cannot empty it, as a read-only module cache is not.
pub const REMOVE: &str = r#"
if [ -L "$1" ]; then rm -f -- "$1"; exit; fi
[ -e "$1" ] || exit 0
gone=$1.part.gone.$$
mv -- "$1" "$gone" || exit 1
rm -rf -- "$gone" 2>/dev/null && exit 0
chmod -R u+rwX -- "$gone" 2>/dev/null
rm -rf -- "$gone"
"#;

/// Prints where the repository the directory `$1` is in keeps what all its worktrees share, by no
/// link on the way there.
pub const REPOSITORY: &str = concat!(
    "set -e",
    git!(),
    r#"
common=$(cd -- "$1" && $git rev-parse --git-common-dir)
cd -- "$1"; cd -- "$common"; pwd -P
"#
);

/// Snapshots the git worktree it is run in as `$1`, and prints the ref.
///
/// Two commits, as `git stash` makes them, which touch neither what is checked out nor the index nor
/// a file: one of the index, and one of every file git does not ignore, untracked ones too, whose
/// parents are what was checked out, where anything was, and the first. The files are added to a
/// copy of the index, whose stat cache saves reading what did not change, kept beside the real one
/// so that a split index finds what it shares, and with its time, by which git knows a file that
/// changed as the index was written. The commits are Humanize's, whoever the repository
/// says commits, and never signed. A file git was told not to look at, or that is there though a
/// sparse checkout leaves it out, is recorded as any other is. Of a directory `.hmz`, wherever it is,
/// and of a file that has that name at the top or where this is run, no more is recorded than the
/// index has; a link of that name is recorded as any other, wherever it leads, or it would be gone
/// once a rewind took away what it leads to. What the index names and a partial clone left out is
/// named all the same, as the clone itself names it.
pub const SNAPSHOT: &str = concat!(
    to_top!(),
    include_str!("looking.sh"),
    r#"
export $shut
ref=refs/hmz/snapshots/$1
$git check-ref-format "$ref" || { echo "$1 is not a name git keeps a ref under" >&2; exit 2; }
export GIT_AUTHOR_NAME=humanize GIT_AUTHOR_EMAIL=humanize@localhost \
  GIT_COMMITTER_NAME=humanize GIT_COMMITTER_EMAIL=humanize@localhost
index=$($git rev-parse --git-path index)
case $index in /*) ;; *) index=$PWD/$index ;; esac
held=$index.hmz-snapshot.$$
trap 'rm -f -- "$held" "$held".*' EXIT
trap 'exit 143' HUP INT TERM
rm -f -- "$held"
[ ! -f "$index" ] || cp -p -- "$index" "$held"
head=$($git rev-parse -q --verify 'HEAD^{commit}') || head=
on=${head:+-p $head}
if is_partial; then unheld=--missing-ok; else unheld=; fi
staged=$(GIT_INDEX_FILE=$held $git write-tree $unheld)
kept=$($git commit-tree --no-gpg-sign $on -m "hmz: the index at snapshot $1" "$staged")
# In whichever case, where names are the same in each.
as=glob
[ "$folds" != true ] || as=$as,icase
looks "$held" "$held"
# As a pattern from its first byte on: git refuses to leave out by its name what it ignores.
GIT_INDEX_FILE=$held $sees -c advice.addEmbeddedRepo=false add -A -- . ":(exclude,$as)**/[.]hmz/**"
# What is in one goes from an index that is given a file or a link of the name.
GIT_INDEX_FILE=$held $git -c core.quotePath=true diff-index --cached --no-abbrev --no-renames \
  --ignore-submodules=none "$staged" -- ":($as)**/[.]hmz" ":($as)**/[.]hmz/**" >"$held.changed"
# Of what changed, the entries on one side, each before a NUL.
side() {
  awk -v side="$1" '
    side == "was" ? $5 != "A" : $5 != "D" {
      name = $0
      sub(/^[^\t]*/, "", name)
      print (side == "was" ? substr($1, 2) " " $3 name : $2 " " $4 name)
    }' "$held.changed" >"$held.raw"
  GIT_INDEX_FILE=$held.side $git read-tree --empty
  GIT_INDEX_FILE=$held.side $git update-index --index-info <"$held.raw"
  GIT_INDEX_FILE=$held.side $git ls-files -s -z >"$held.$1"
}
side was
side is
# The name itself is of a file that is as others are, or of what is left out: as the index had it then.
# A link is as others are wherever it leads, and what is behind one is elsewhere.
back() {
  xargs -0 -n 1000 sh -c "$is_home"'
    tab=$(printf "\t") mode=$1; shift
    for one do
      name=${one#*"$tab"}; rest=$name/ at=
      while case ${rest%%/*} in $hmz) false ;; esac; do at=$at${rest%%/*}/ rest=${rest#*/}; done
      at=$at${rest%%/*}
      in=./$at
      while [ "$in" != . ]; do [ ! -L "$in" ] || continue 2; in=${in%/*}; done
      [ -d "./$at" ] || is_home "$at" || continue
      if [ -n "$mode" ]; then one=${one#* }; one="$mode ${one%% *}$tab$name"; fi
      printf "%s\0" "$one"
    done' sh "$1" <"$2"
}
{ back 0 "$held.is"; back "" "$held.was"; } >"$held.back"
GIT_INDEX_FILE=$held $git update-index -z --index-info <"$held.back"
tree=$(GIT_INDEX_FILE=$held $git write-tree $unheld)
snap=$($git commit-tree --no-gpg-sign $on -p "$kept" -m "hmz: snapshot $1" "$tree")
$git update-ref -m "hmz: snapshot $1" "$ref" "$snap"
printf '%s\n' "$ref"
"#
);

/// Rewinds the git worktree it is run in to `$1`.
///
/// A commit a snapshot ref points at is a snapshot, whose parents say what was checked out and what
/// was in the index; any other commit is all three. The files are made the commit's first, removing
/// every other, untracked repositories too, so that a rewind git refuses halfway leaves what is
/// checked out and what is staged where it was. Only then is the branch, or a detached `HEAD`, moved
/// as `git reset` moves it, or made unborn again for a snapshot taken before the first commit, which
/// a detached `HEAD` cannot be and is refused before anything is done; and the index put back. A
/// merge, cherry-pick or revert under way is forgotten.
///
/// What git ignores as this is called, every directory `.hmz` or link to one, wherever it is, and
/// whatever has that name at the top or where this is run are neither written nor removed, be it that
/// the commit has a file there: the index then says that it differs.
///
/// Where `$2` is empty nothing is fetched, and nothing at all done where a partial clone left out
/// what would be written.
///
/// The index is locked from its start to its end, by a lock that says whose it is. Killed, it leaves
/// that for [`FREES`] or the next to take away; and the names of what it was to leave alone, where
/// it ended half way, for the next to leave alone too.
pub const REWIND: &str = concat!(
    to_top!(),
    include_str!("locking.sh"),
    include_str!("looking.sh"),
    include_str!("rewind.sh")
);

/// Takes away the lock on the index of the git worktree it is run in where a rewind that is gone
/// left it, and nothing else. Run as soon as that has ended, so the next can go by when it did.
pub const FREES: &str = concat!(to_top!(), include_str!("locking.sh"), "frees \"${1:-}\"\n");

/// Lists the snapshots of the repository it is run in, the oldest first.
pub const SNAPSHOTS: &str = concat!(
    to_top!(),
    r#"
export $shut
$git for-each-ref --sort=committerdate --format='%(refname)' refs/hmz/snapshots/
"#
);

#[cfg(test)]
mod anywhere;
