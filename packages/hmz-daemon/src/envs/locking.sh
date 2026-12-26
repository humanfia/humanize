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
# Takes away the lock of a rewind that is gone, and no other. Of one elsewhere, as in a container
# that has the repository too, nothing tells but its age.
frees() {
  marked || return 0
  case $said in "hmz-rewind "*) ;; *) return 0 ;; esac
  left=$said at=${said#* }
  by=${at%% *} at=${at#* }
  named=${at%% *} at=${at#* }
  case $named in "" | *[!A-Za-z0-9]*) named=none at= ;; esac
  is_old=$(find "$index.lock" -prune -mmin +60 2>/dev/null) || is_old=
  if [ "$at" = "$place" ]; then
    if is_rewind "$by"; then return 0; fi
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
  if marked && [ "$said" = "$left" ]; then rm -f -- "$index.lock"; fi
  rm -f -- "$claimed" 2>/dev/null || :
}
