//! The scripts run on whichever machine an environment is on, in POSIX sh.

/// `$git`, which starts no program that a repository names: whoever wrote that, an agent too, would
/// have it run as Humanize is, outside every fence. The filters of its files are run, as git needs
/// them to know what large file storage keeps.
macro_rules! git {
    () => {
        r#"
git='git -c core.hooksPath=/dev/null -c core.fsmonitor=false'
"#
    };
}

/// To the top of the git worktree the script is run in, refusing where it is run in none.
macro_rules! to_top {
    () => {
        concat!(
            git!(),
            r#"
set -eu
top=$($git rev-parse --show-toplevel) || exit 3
[ -n "$top" ] || { echo "$PWD is not in a git worktree" >&2; exit 3; }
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
/// process that made it is gone, and not before. The copy is a reflink where the filesystem can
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

/// Snapshots the git worktree it is run in as `$1`, and prints the ref.
///
/// Two commits, as `git stash` makes them, which touch neither what is checked out nor the index nor
/// a file: one of the index, and one of every file git does not ignore, untracked ones too, whose
/// parents are what was checked out, where anything was, and the first. The files are added to a
/// copy of the index, whose stat cache saves reading what did not change, kept beside the real one
/// so that a split index finds what it shares. The commits are Humanize's, whoever the repository
/// says commits, and never signed. A workspace's own `.hmz/` is left out. What the index names and a
/// partial clone left out is named all the same, as the clone itself names it.
pub const SNAPSHOT: &str = concat!(
    to_top!(),
    r#"
export $shut
ref=refs/hmz/snapshots/$1
$git check-ref-format "$ref" || { echo "$1 is not a name git keeps a ref under" >&2; exit 2; }
export GIT_AUTHOR_NAME=humanize GIT_AUTHOR_EMAIL=humanize@localhost \
  GIT_COMMITTER_NAME=humanize GIT_COMMITTER_EMAIL=humanize@localhost
index=$($git rev-parse --git-path index)
case $index in /*) ;; *) index=$PWD/$index ;; esac
held=$index.hmz-snapshot.$$
trap 'rm -f -- "$held" "$held.lock"' EXIT
rm -f -- "$held"
[ ! -f "$index" ] || cp -- "$index" "$held"
head=$($git rev-parse -q --verify 'HEAD^{commit}') || head=
on=${head:+-p $head}
if is_partial; then unheld=--missing-ok; else unheld=; fi
staged=$(GIT_INDEX_FILE=$held $git write-tree $unheld)
kept=$($git commit-tree --no-gpg-sign $on -m "hmz: the index at snapshot $1" "$staged")
GIT_INDEX_FILE=$held $git -c advice.addEmbeddedRepo=false add -A -- . ':(exclude).hmz'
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
/// every other that git does not ignore, untracked repositories too and a workspace's own `.hmz/`
/// not, and the index put back, so that a rewind git refuses halfway leaves what is checked out
/// where it was. Only then is the branch, or a detached `HEAD`, moved as `git reset` moves it, or
/// made unborn again for a snapshot taken before the first commit, which a detached `HEAD` cannot
/// be and is refused before anything is done. A merge, cherry-pick or revert under way is
/// forgotten.
///
/// Where `$2` is empty nothing is fetched, and nothing at all done where a partial clone left out
/// what would be written.
pub const REWIND: &str = concat!(
    to_top!(),
    r#"
ref=$1 fetches=$2
[ -n "$fetches" ] || export $shut
sha=$($git rev-parse -q --verify "$ref^{commit}") || {
  echo "git knows no commit $ref" >&2; exit 4; }
head=$sha index=$sha
if [ -n "$($git for-each-ref --points-at "$sha" --count=1 --format=x refs/hmz/snapshots/)" ]
then
  set -- $($git rev-list --parents -n 1 "$sha")
  if [ $# -gt 2 ]; then head=$2 index=$3; else head= index=$2; fi
fi
branch=$($git symbolic-ref -q HEAD) || branch=
if [ -z "$head" ] && [ -z "$branch" ]; then
  echo "$ref was taken before the first commit, and a detached HEAD cannot be unborn" >&2
  exit 5
fi
if [ -z "$fetches" ] && is_partial; then
  lacks=
  $git ls-tree -r "$index" >/dev/null 2>&1 &&
    changed=$($git diff-index --no-abbrev --ignore-submodules=all "$sha" 2>/dev/null) &&
    lacks=$(lacking "$changed" "$sha") || lacks="some directories"
  [ -z "$lacks" ] || {
    echo "this partial clone is without what $lacks were at $ref, and nothing is fetched for a" \
      "rewind: \`git diff $ref\`, run there, fetches it" >&2
    exit 6
  }
fi
$git read-tree --reset -u "$sha"
$git clean -ffdq -e /.hmz
[ "$index" = "$sha" ] || $git read-tree "$index"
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
"#
);

/// Lists the snapshots of the repository it is run in, the oldest first.
pub const SNAPSHOTS: &str = concat!(
    to_top!(),
    r#"
export $shut
$git for-each-ref --sort=committerdate --format='%(refname)' refs/hmz/snapshots/
"#
);
