//! The virtual home as POSIX shell, for a target where nothing of Humanize runs: what a native
//! turn's driver sends there to build the home and write back replaced links.

use super::Virtual;

/// The same as [`super::build`], as a POSIX shell script for a target where nothing of
/// Humanize runs (`homes.SCRIPT`). Run as `sh -c SCRIPT Humanize AT VARIABLE DEFAULT LODGES
/// [WORD...]`, after anything projected into `AT` has landed there, which this leaves as it
/// is. Each word is one of `copy=PATH=OUTSIDE` (a rewrite, and where it is under `~` while the
/// variable is unset, or nothing), `keep=GLOB` (private), `make=NAME` (made) and `skill=NAME`
/// (a flow's own skill, which the caller writes into `AT/LODGES/NAME` afterwards). It prints
/// the user's own value of the variable, which is what `secures` is set to, and a NUL; then
/// what it links directly in `AT`, a target per line, for the caller to tell [`BACK`]: no
/// file holds them, so nothing the CLI runs can add to them.
/// If preserving metadata fails, copy the bytes privately and retain executability and mtime.
pub const SCRIPT: &str = r#"
set -e
at=$1 var=$2 default=$3 lodges=$4
case $at in -*) at=./$at ;; esac
shift 4
eval "moved=\${$var:-}"
real=${moved:-$HOME/$default}
umask 077
mkdir -p "$at"
printf '%s\0' "$moved"
nl='
'
link() {
  if [ -e "$at/$1" ] || [ -h "$at/$1" ]; then return 0; fi
  ln -s -- "$real/$1" "$at/$1"
  case $real/$1 in *"$nl"*) ;; *) printf '%s\n' "$real/$1" ;; esac
}
skipped() {
  for word in "$@"; do
    case $word in
    copy=*) spec=${word#copy=}; rel=${spec%%=*}; [ "$name" = "${rel%%/*}" ] && return 0 ;;
    keep=*) case $name in ${word#keep=}) return 0 ;; esac ;;
    esac
  done
  [ "$name" = "$lodges" ]
}
for word in "$@"; do
  case $word in
  copy=*)
    spec=${word#copy=}; rel=${spec%%=*}; alt=${spec#*=}; src=$real/$rel
    if [ -z "$moved" ] && [ -n "$alt" ]; then src=$HOME/$alt; fi
    case $src in -*) src=./$src ;; esac
    if [ -d "$src" ]; then mkdir -p "$at/$rel"
    elif [ ! -e "$at/$rel" ] && [ ! -h "$at/$rel" ] && [ -e "$src" ]; then
      mkdir -p -- "$(dirname -- "$at/$rel")"
      cp -p -- "$src" "$at/$rel" 2>/dev/null || {
        rm -f -- "$at/$rel" && : > "$at/$rel" && chmod -- 600 "$at/$rel" &&
          cat < "$src" > "$at/$rel" && { [ ! -x "$src" ] || chmod -- u+x "$at/$rel"; } &&
          touch -r "$src" -- "$at/$rel"
      } || exit "$?"
    fi ;;
  esac
done
for word in "$@"; do
  case $word in
  make=*)
    name=${word#make=}
    skipped "$@" && continue
    case $name in *.*) mkdir -p "$real" ;; *) mkdir -p "$real/$name" ;; esac
    link "$name" ;;
  esac
done
for f in "$real"/* "$real"/.[!.]* "$real"/..?*; do
  [ -e "$f" ] || [ -h "$f" ] || continue
  name=${f##*/}
  skipped "$@" && continue
  link "$name"
done
if [ -n "$lodges" ]; then
  mkdir -p "$at/$lodges"
  for f in "$real/$lodges"/* "$real/$lodges"/.[!.]* "$real/$lodges"/..?*; do
    [ -e "$f" ] || [ -h "$f" ] || continue
    name=${f##*/}
    ours=
    for word in "$@"; do [ "$word" = "skill=$name" ] && ours=1; done
    [ -n "$ours" ] || [ -e "$at/$lodges/$name" ] || ln -s -- "$f" "$at/$lodges/$name"
  done
fi
"#;

/// [`super::Home::drop_home`]'s writing back, for a home [`SCRIPT`] built (`homes.BACK`): run
/// as `sh -c BACK Humanize AT [WORD...]` once the CLI is done, before `AT` is taken away, told
/// on its standard input the links `SCRIPT` said it made, and held to the CLI's own fence (less
/// the ports it may listen on). Each
/// of them that the CLI replaced is written back to the file it pointed at -- a directory a
/// file at a time -- by a copy renamed over it, with the mode the one there had. Skip an
/// existing file if staging fails. If a new file's metadata cannot be copied, stage its bytes
/// in a file created with mode 0600, retaining owner executability and mtime. It prints each
/// file it could not write back, a line apiece: one where the fence keeps it from writing,
/// among them.
pub const BACK: &str = r#"
at=$1
case $at in -*) at=./$at ;; esac
shift
nl='
'
links=
while IFS= read -r f || [ -n "$f" ]; do
  [ -z "$f" ] || links=$links$f$nl
done
[ -n "$links" ] || exit 0
put='
src=$1 dst=$2
shift 2
missed() { printf "%s\n" "$t"; }
for g in "$@"; do
  [ -f "$g" ] && [ ! -h "$g" ] || continue
  t=$dst${g#"$src"} n=0
  while [ -h "$t" ] && [ $n -lt 8 ]; do
    l=$(readlink -- "$t") || break
    case $l in /*) t=$l ;; *) t=$(dirname -- "$t")/$l ;; esac
    n=$((n + 1))
  done
  if [ -e "$t" ]; then
    [ -f "$t" ] || continue
    # Where times are only to the second, the same second and other bytes is newer.
    [ "$g" -nt "$t" ] || { ! [ "$t" -nt "$g" ] && ! cmp -s -- "$g" "$t"; } || continue
  fi
  d=$(dirname -- "$t")
  mkdir -p -- "$d" 2>/dev/null || { missed; continue; }
  tmp=$d/.hmz-back.$$
  rm -f -- "$tmp" || { missed; continue; }
  if [ -e "$t" ]; then
    cp -p -- "$t" "$tmp" 2>/dev/null && cat -- "$g" > "$tmp" 2>/dev/null &&
      touch -r "$g" -- "$tmp"
  else
    cp -p -- "$g" "$tmp" 2>/dev/null || {
      rm -f -- "$tmp" || { missed; continue; }
      tmp=$(umask 077; mktemp -- "$d/.hmz-back.XXXXXXXX" 2>/dev/null) || { missed; continue; }
      cat < "$g" > "$tmp" && { [ ! -x "$g" ] || chmod -- u+x "$tmp"; } &&
        touch -r "$g" -- "$tmp"
    }
  fi || { rm -f -- "$tmp"; missed; continue; }
  mv -f -- "$tmp" "$t" 2>/dev/null || { rm -f -- "$tmp"; missed; }
done
'
printf '%s' "$links" | while IFS= read -r f; do
  p=$at/${f##*/}
  if [ -h "$p" ]; then continue; fi
  if [ -d "$p" ]; then find "$p" -type f -exec sh -c "$put" sh "$p" "$f" {} +
  elif [ -f "$p" ]; then sh -c "$put" sh "$p" "$f" "$p"
  fi
done
command -v sqlite3 >/dev/null 2>&1 || exit 0
q() { printf '%s' "$1" | sed "s/'/''/g"; }
for word in "$@"; do
  case $word in record=*) ;; *) continue ;; esac
  spec=${word#record=}; glob=${spec%%=*}; rest=${spec#*=}
  table=${rest%%=*}; column=${rest#*=}
  for db in "$at"/$glob; do
    [ -h "$db" ] || continue
    printf '%s' "$links" | while IFS= read -r f; do
      from=$(q "$at/${f##*/}/"); to=$(q "$f/")
      sqlite3 -init /dev/null -cmd '.timeout 10000' "$db" "UPDATE \"$table\" SET \"$column\" = '$to' ||
        substr(\"$column\", length('$from') + 1)
        WHERE substr(\"$column\", 1, length('$from')) = '$from';" >/dev/null 2>&1 || :
    done
  done
done
exit 0
"#;

/// What [`SCRIPT`] is told after its first four arguments, for one virtual home
/// (`homes.words`). And [`BACK`] after its first: the paths its databases hold of the home
/// (`Virtual::records`), said again with the home's links followed where the target has
/// `sqlite3` to say them with, which `SCRIPT` passes over.
pub fn words(spec: &Virtual) -> Vec<String> {
    let outside = |one: &str| {
        // `dict(spec.outside)`: the last pair of a name is the one said.
        spec.outside
            .iter()
            .rev()
            .find(|(name, _)| name == one)
            .map_or("", |(_, there)| there.as_str())
    };
    let mut said = Vec::new();
    said.extend(
        spec.rewrites
            .iter()
            .map(|one| format!("copy={one}={}", outside(one))),
    );
    said.extend(spec.private.iter().map(|one| format!("keep={one}")));
    said.extend(spec.made.iter().map(|one| format!("make={one}")));
    said.extend(spec.skills.iter().map(|(name, _)| format!("skill={name}")));
    said.extend(
        spec.records
            .iter()
            .map(|(one, table, column)| format!("record={one}={table}={column}")),
    );
    said
}
