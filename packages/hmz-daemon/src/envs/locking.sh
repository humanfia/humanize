# Whose the lock on the index is. A rewind has `<index>.lock` from its start to its end, as any git at
# work there does, and says so in it: `hmz-rewind`, its pid, what it calls its files, and where that
# pid is one.
index=$($git rev-parse --git-path index)
case $index in /*) ;; *) index=$PWD/$index ;; esac
# Where it is a link git locks and replaces what that leads to.
for _ in 1 2 3 4 5; do
  [ -L "$index" ] || break
  to=$(readlink "$index")
  case $to in /*) index=$to ;; *) index=${index%/*}/$to ;; esac
done
place="$(uname -n) $(readlink "/proc/$$/ns/pid" 2>/dev/null || :)"
# What it says is in the link itself where the file system has no other kind.
marked() {
  if [ -L "$index.lock" ]; then said=$(readlink "$index.lock" 2>/dev/null) || said=; return 0; fi
  said=
  { IFS= read -r said <"$index.lock"; } 2>/dev/null || [ -n "$said" ]
}
is_ours() { [ -n "$mark" ] && marked && [ "$said" = "$mark" ]; }
# Whether the process $1 is a rewind, which has this text to run.
is_rewind() {
  case $1 in "" | $$ | *[!0-9]*) return 1 ;; esac
  if [ -r /proc/self/cmdline ]; then grep -q hmz-rewind "/proc/$1/cmdline" 2>/dev/null
  else ps -ww -p "$1" -o command= 2>/dev/null | grep -q hmz-rewind; fi
}
# Whether anything is left of the rewind $1: a git it started writes files however its shell ended.
# One is the first of its process group, where whoever started it has given it one, and its pid is no
# other's while that has anybody in it. What was killed takes a moment to be gone, and is where
# nobody has waited for it.
is_running() {
  is_rewind "$1" && return
  case $1 in "" | $$ | *[!0-9]*) return 1 ;; esac
  has_group "$1" && sleep 1 && has_group "$1"
}
has_group() {
  if [ -r /proc/self/stat ]; then
    cat /proc/[0-9]*/stat 2>/dev/null | sed 's/^\([0-9]*\) .*) /\1 /'
  else ps -ax -o pid= -o stat= -o ppid= -o pgid= 2>/dev/null; fi | awk -v group="$1" '
    $2 ~ /^[ZX]/ { next }
    $1 == group { is_other = 1 }
    $4 == group { has = 1 }
    END { exit is_other || !has }'
}
# Has git move the refs $1, by the rest, with it said in $part.moving which locks are its own
# meanwhile, as a git that is killed leaves them: those not there yet.
moves() {
  refs=$1; shift
  for one in $refs reftable/tables.list; do
    one=$($git rev-parse --git-path "$one").lock
    case $one in /*) ;; *) one=$PWD/$one ;; esac
    [ -e "$one" ] || printf '%s\0' "$one"
  done >"$part.moving"
  how=0; "$@" || how=$?
  [ "$how" -le 128 ] || unlocks "$part.moving"
  rm -f -- "$part.moving"
  return "$how"
}
# Takes away the locks $1 names, and what git was writing under that of the packed refs. A git that
# was killed had made them within moments of $1. One that another git has by now is of a later time,
# or is not there for a second; and one whose time nothing here tells is left.
unlocks() {
  xargs -0 sh -c '
    has() { ls -di -- "$1" 2>/dev/null; }
    made() { stat -c %Y -- "$1" 2>/dev/null || stat -f %m -- "$1" 2>/dev/null; }
    since=$(made "$1") was=
    shift
    for one do
      at=$(made "$one") || continue
      case $since:$at in :* | *: | *[!0-9:]*) continue ;; esac
      [ "$at" -ge "$since" ] && [ "$at" -le $((since + 5)) ] || continue
      was="$was$(has "$one")
"
    done
    [ -n "$(echo $was)" ] || exit 0
    sleep 1
    for one do
      now=$(has "$one") || continue
      case $was in *"$now
"*) ;; *) continue ;; esac
      case $one in */packed-refs.lock) rm -f -- "${one%.lock}.new" ;; esac
      rm -f -- "$one"
    done' sh "$1" <"$1"
  rm -f -- "$1"
}
# Takes away what a git that was killed as it moved refs for a rewind has left of its locks.
unmoves() {
  for one in "$index".hmz-rewind.*.moving; do
    [ ! -f "$one" ] || unlocks "$one"
  done
}
# Says of the rewind whose files begin as $1, if it was asked for as $2, that it ended half way just
# now: what is newer than its list of what to spare is not of its making.
ended() {
  [ -f "$1.kept" ] || return 0
  asked=
  read -r _ _ asked <"$1.kept" || :
  [ "$asked" = "$2" ] || return 0
  touch -- "$1.kept" && mv -f -- "$1.kept" "$1.ended.kept" || return 0
  is_told=1
}
# Has all that is done from here on be of a later time than what was written down as this began, be
# it that times are told in whole seconds.
passes() { sleep 1; }
is_told=
# Takes away the lock of a rewind that is gone, and no other, told by $1 as what the one was asked for
# that ended just now. Of one elsewhere, as in a container that has the repository too, nothing tells
# but its age.
frees() {
  marked || return 0
  case $said in "hmz-rewind "*) ;; *) return 0 ;; esac
  left=$said at=${said#* }
  by=${at%% *} at=${at#* }
  named=${at%% *} at=${at#* }
  case $named in "" | *[!A-Za-z0-9]*) named=none at= ;; esac
  is_old=$(find "$index.lock" -prune -mmin +60 2>/dev/null) || is_old=
  if [ "$at" = "$place" ]; then
    if is_running "$by"; then return 0; fi
  elif [ -z "$is_old" ]; then return 0; fi
  # Only who has the first of its files does so, and no two can: another git may have the lock as
  # soon as one of them has. One that is gone too leaves it to the next.
  first=$index.hmz-rewind.$named claimed=$index.hmz-rewind.$named.by$$
  is_there=
  for one in "$first" "$first".by*; do
    [ -f "$one" ] || continue
    is_there=1
    case $one in *.by*) if is_rewind "${one##*.by}"; then return 0; fi ;; esac
    if [ "$one" = "$claimed" ] || mv -- "$one" "$claimed" 2>/dev/null; then break; fi
  done
  [ -f "$claimed" ] || { [ -z "$is_there" ] && [ -n "$is_old" ]; } || return 0
  [ $# = 0 ] || ended "$first" "$1"
  unmoves
  if marked && [ "$said" = "$left" ]; then rm -f -- "$index.lock"; fi
  rm -f -- "$claimed" 2>/dev/null || :
  [ -z "$is_told" ] || passes
}
