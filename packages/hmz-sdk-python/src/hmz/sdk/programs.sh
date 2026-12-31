# What finds, puts and removes the programs of Humanize on a machine reached by a command: over
# ssh, in WSL, or through a channel of a caller's. The SDK, `hmz-connector` and the desktop app all
# run this one text, as `/bin/sh -c 'eval "$1"' sh TEXT MODE ARGUMENT...`, one of:
#
#   connect VERSION [ROUTE [TOKEN]]
#                               becomes the `hmz-connector` there, or the `hmz` of an earlier release;
#                               with a TOKEN runs it, and says `TOKEN end` on standard error after it
#   probe TOKEN VERSION         says what is there, and changes nothing
#   fetch TOKEN VERSION URL     downloads an archive, and unpacks nothing of it
#   send TOKEN VERSION          the same, of the archive on standard input
#   place TOKEN VERSION SHA256  checks that archive, and puts what it holds where it belongs; where
#                               ` here` ends the hash, that is on the machine of who asks
#   remove TOKEN VERSION KEEP   removes the programs of all but so many releases
#
# TOKEN is the seconds since 1970 by the caller's clock, an `x`, and letters and digits of its own:
# every line that is meant for it begins with that, as a login shell may say anything besides. An
# archive is put in place by a second command, which a caller that is gone never sends: `fetch` and
# `send` leave none where nobody hears them end. The last line of each is `end`, `came` or `failed`:
# nothing it says comes after, though what a profile started may hold its output open for longer. `Programs("local")` of the SDK has the same rules,
# in Python. Any POSIX shell runs this.
#
# What is sent is what its mode takes, without comments and what a line begins with: there are ssh
# servers that take no command of 9000 characters, and a single quote costs seventeen. A line `#@`
# and modes says which of them take what follows, up to the next; one with none, that all do.

if [ "$1" != inside ]; then
  # Again, in the login shell of the user: only that has their PATH and XDG_DATA_HOME. All of it
  # goes by the environment, for no shell to read. The carrier is on 3 and 4 while the profile runs.
  hmz_script=$1 hmz_mode=$2 hmz_a=${3-} hmz_b=${4-} hmz_c=${5-}
  export hmz_script hmz_mode hmz_a hmz_b hmz_c
  inside='exec /bin/sh -c "$hmz_script" sh inside "$hmz_mode" "$hmz_a" "$hmz_b" "$hmz_c"'
  shell=${SHELL:-/bin/sh}
  case ${shell##*/} in
    csh | tcsh)
      # It takes `-l` alone, reads its profile with descriptors of its own, and closes the others.
      # Its standard input is a private file with one command, which adds the environment to it.
      file=$(command -p mktemp "${TMPDIR:-/tmp}/hmz-login.XXXXXXXXXX") || exit 1
      trap 'command -p rm -f "$file"' 0
      printf "%s\n" "exec /bin/sh -c 'echo ready >&0; export -p >&0'" >"$file" || exit 1
      {
        command -p rm -f "$file" || exit 1
        trap - 0
        IFS= read -r line <&5 || exit 1
        "$shell" -l <&6 >&2 || exit 1
        if ! IFS= read -r line <&5 || [ "$line" != ready ]; then
          echo "The login shell did not return its environment." >&2
          exit 1
        fi
        printf "%s\n" "$inside" >&6 || exit 1
        PATH=$(command -p getconf PATH) || exit 1
        exec env -i /bin/sh -s 3<&0 4>&1 <&5 5<&- 6<&- >&2
      } 5<"$file" 6<>"$file"
      ;;
    *) exec "$shell" -lc "$inside" 3<&0 4>&1 </dev/null >&2 ;;
  esac
  exit 1
fi

exec <&3 >&4 3<&- 4>&-
unset hmz_script hmz_mode hmz_a hmz_b hmz_c
mode=$2
case ${HOME-} in
  /*) ;;
  *)
    echo "HOME names no directory on this machine." >&2
    exit 1
    ;;
esac
PATH=$HOME/.local/bin:$PATH
export PATH
case ${XDG_DATA_HOME-} in
  /*) data=$XDG_DATA_HOME ;;
  *) data=$HOME/.local/share ;;
esac
programs=$data/hmz/programs

# The releases there, and which is newer: as https://semver.org says it.

#@ connect probe place remove
is_release() {
  case $1 in
    "" | *[!0-9A-Za-z.+-]* | *[.+-] | *..*) return 1 ;;
  esac
  [ "${#1}" -le 60 ] || return 1
  case ${1%%[-+]*}. in
    *[!0-9.]* | .* | *.*.*.*.* | 0[0-9]* | *.0[0-9]* | *[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]*) return 1 ;;
    *.*.*.) ;;
    *) return 1 ;;
  esac
}

#@ connect probe
newer() {
  x=${1%%+*} y=${2%%+*}
  p=${x%%-*}. q=${y%%-*}.
  while [ -n "$p" ]; do
    [ "${p%%.*}" -eq "${q%%.*}" ] || { [ "${p%%.*}" -gt "${q%%.*}" ]; return; }
    p=${p#*.} q=${q#*.}
  done
  case $x in *-*) x=${x#*-}. ;; *) x= ;; esac
  case $y in *-*) y=${y#*-}. ;; *) y= ;; esac
  # What is before a release is older than it.
  [ -n "$x" ] || { [ -n "$y" ]; return; }
  [ -n "$y" ] || return 1
  while [ -n "$x" ] && [ -n "$y" ]; do
    p=${x%%.*} q=${y%%.*} x=${x#*.} y=${y#*.}
    [ "$p" != "$q" ] || continue
    case $p in
      *[!0-9]*)
        case $q in *[!0-9]*) follows; return ;; esac
        return 0
        ;;
    esac
    case $q in *[!0-9]*) return 1 ;; esac
    # Of any length: the longer is the greater, as neither begins with a zero.
    [ "${#p}" -eq "${#q}" ] || { [ "${#p}" -gt "${#q}" ]; return; }
    follows
    return
  done
  [ -n "$x" ]
}

# Whether the word $p comes after another, $q, by ASCII, whatever the locale.
follows() {
  while [ -n "$p" ] && [ "${p%"${p#?}"}" = "${q%"${q#?}"}" ]; do p=${p#?} q=${q#?}; done
  [ -n "$p" ] || return 1
  [ -n "$q" ] || return 0
  letters=-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz
  p=${letters%%"${p%"${p#?}"}"*} q=${letters%%"${q%"${q#?}"}"*}
  [ "${#p}" -gt "${#q}" ]
}

#@ connect probe place remove
runs() { [ -f "$1" ] && [ -x "$1" ] && [ -s "$1" ]; }

#@ connect probe
# Whether it does so on this machine, and is not of another platform.
starts() { runs "$1" && "$1" --version >/dev/null 2>&1 </dev/null 3>&-; }

# What carries a session there. Sets `carrier`, and `kind`: `own` of this version, `other`, or none.
finds() {
  carrier=$programs/$1/hmz-connector kind=own
  ! starts "$carrier" || return 0
  first=
  IFS=:
  set -f
  for one in $PATH; do
    case $one in /*) one=${one%/}/hmz-connector ;; *) continue ;; esac
    starts "$one" || continue
    [ -n "$first" ] || first=$one
    said=$("$one" --version 2>/dev/null </dev/null 3>&-)
    case "$said " in
      "hmz-connector $1"[[:space:]]*)
        unset IFS
        set +f
        carrier=$one
        return
        ;;
    esac
  done
  unset IFS
  set +f
  kind=other newest=
  for one in "$programs"/*; do
    one=${one##*/}
    is_release "$one" && [ ! -L "$programs/$one" ] && starts "$programs/$one/hmz-connector" || continue
    if [ -z "$newest" ] || newer "$one" "$newest"; then newest=$one; fi
  done
  carrier=$first
  [ -z "$newest" ] || carrier=$programs/$newest/hmz-connector
  [ -n "$carrier" ] || kind=
}

#@ connect
if [ "$mode" = connect ]; then
  finds "$3"
  route=$4 token=$5
  set -- stdio
  [ -z "$route" ] || set -- stdio --route "$route"
  # The one minor release after the first without it, this goes: an `hmz` of 0.5 and before.
  if [ -z "$carrier" ] && command -v hmz >/dev/null 2>&1; then
    carrier=hmz
    set -- connector "$@"
  fi
  if [ -z "$carrier" ]; then
    echo "hmz is not installed on this machine: it has neither hmz-connector nor hmz." >&2
    code=1
  else
    [ -n "$token" ] || exec "$carrier" "$@"
    "$carrier" "$@"
    code=$?
  fi
  # `ssh` stays for as long as anything a profile left there may write to the session.
  [ -z "$token" ] || echo "$token end" >&2
  exit "$code"
fi

#@ probe fetch send place remove
umask 022
token=$3 version=$4 last=$5
uid=$(id -u)
work=$programs/.new-$token
members="hmz-daemon hmz-connector bin/linux-x86_64/coganchor bin/linux-aarch64/coganchor bin/darwin-x86_64/coganchor bin/darwin-aarch64/coganchor"

say() { printf "%s %s\n" "$token" "$*"; }
# KIND and why, on one line: what each kind is, the caller knows.
fails() {
  kind=$1
  shift
  rm -rf "$work" 2>/dev/null
  say failed "$kind" "$(printf "%s" "$*" | tail -n 1)"
  exit 1
}
#@ fetch send place
unwritten() { fails other "the programs could not be put in $programs/$version: $*"; }

#@ probe place remove
# The releases whose programs are there, the one put there last first.
releases() {
  ls -1t "$programs" 2>/dev/null | while IFS= read -r one; do
    if is_release "$one" && [ ! -L "$programs/$one" ] && [ -f "$programs/$one/hmz-daemon" ]; then
      printf "%s\n" "$one"
    fi
  done
}

#@ probe place
# Whether all the programs of a release are in $1; 2 where its `hmz-daemon` does not run here.
whole() {
  runs "$1/hmz-daemon" || return 1
  "$1/hmz-daemon" --version >/dev/null 2>&1 </dev/null || return 2
  for one in $members; do runs "$1/$one" || return 1; done
}

# By whichever there is that runs.
hashes() { { sha256sum <"$1" || shasum -a 256 <"$1"; } 2>/dev/null; }

#@ probe place remove
# Which daemons and runners there are, and what they and the login service run.

# Calls $1 with each directory that a daemon of this user's may keep its record in.
machines() {
  case ${XDG_RUNTIME_DIR-} in /*) "$1" "$XDG_RUNTIME_DIR/hmz" ;; esac
  for under in "${TMPDIR-}" "${TEMP-}" "${TMP-}" "$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)" \
    /tmp /var/tmp; do
    [ -z "$under" ] || "$1" "${under%/}/hmz-$uid"
  done
}

# Whether a directory is this user's, and no other can write in it: another says nothing of them.
ours() {
  [ -d "$1" ] && [ -O "$1" ] || return 1
  case $(ls -ld "$1") in ?????w* | ????????w*) return 1 ;; esac
}

# The process a record names, as `pid`, or "".
names() {
  pid=
  while IFS= read -r line || [ -n "$line" ]; do
    case $line in *\"pid\":*) ;; *) continue ;; esac
    line=${line#*\"pid\":}
    line=${line#"${line%%[! ]*}"}
    pid=${line%%[!0-9]*}
    return
  done <"$1"
}

#@ probe fetch send
lives() { kill -0 "$1" 2>/dev/null || ps -p "$1" >/dev/null 2>&1; }

#@ probe
# Of 0.3 too, whose directory was called otherwise.
runs_there() {
  for under in "$1" "${1%/hmz-"$uid"}/humanize-$uid"; do
    record=$under/daemon.json
    [ "$daemon" != running ] && ours "$under" && [ -f "$record" ] || continue
    names "$record" 2>/dev/null
    if [ -z "$pid" ]; then
      daemon=unknown
    elif lives "$pid"; then
      daemon=running
    fi
  done
}

#@ place remove
# Adds the release that a program is of to those in use.
marks() {
  case $1 in
    "$programs"/*) one=${1#"$programs"/} ;;
    "$real"/*) one=${1#"$real"/} ;;
    *) return 0 ;;
  esac
  used="$used${one%%/*} "
}

# Sets `at` to where a path leads, by whatever links; not where it goes round or cannot be followed.
# One that leads to nothing is as it is.
leads() {
  at=$1
  for _ in 1 2 3 4 5 6 7 8 9; do
    [ -L "$at" ] || break
    to=$(readlink "$at") || return 1
    case $to in /*) at=$to ;; *) at=${at%/*}/$to ;; esac
  done
  [ ! -L "$at" ] || return 1
  to=${at%/*}/
  [ ! -d "$to" ] || at=$(cd -P "$to" 2>/dev/null && pwd)/${at##*/}
  [ "${at%/*}" ] || [ "$to" = / ]
}

started() {
  ours "$1" || return 0
  for record in "$1/daemon.json" "$1"/hosts/*.json; do
    [ -f "$record" ] || continue
    names "$record" 2>/dev/null
    if [ -z "$pid" ]; then
      unknown="$record names no process"
      continue
    fi
    # One that is another user's by now was started from nothing of this one's.
    kill -0 "$pid" 2>/dev/null || continue
    unsaid="what process $pid runs is not known"
    if [ -L /proc/self/exe ]; then
      at=$(readlink "/proc/$pid/exe" 2>/dev/null)
      [ -n "$at" ] || ! kill -0 "$pid" 2>/dev/null || unknown=$unsaid
      marks "${at% (deleted)}"
      continue
    fi
    at=$(ps -ww -o comm= -p "$pid" 2>/dev/null)
    case $at in
      /*/hmz-daemon) ;;
      hmz-daemon | */hmz-daemon) at= ;;
      *) continue ;;
    esac
    if [ -z "$at" ] || [ -L "$at" ] || ! leads "$at"; then unknown=$unsaid; fi
    marks "$at"
  done
}

# A link that `hmz` makes, or the user.
links() {
  leads "$HOME/.local/bin/$1" || unknown="where ~/.local/bin/$1 leads cannot be told"
  marks "$at"
}

serviced() {
  # Those of another machine stay as they are, and so does what they lead to.
  case $last in
    *" here") ;;
    *) links hmz-daemon; links hmz-connector ;;
  esac
  for unit in "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/hmz-daemon.service" \
    "$HOME/.config/systemd/user/hmz-daemon.service" \
    "$HOME/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"; do
    [ -e "$unit" ] || continue
    told= named=
    [ -r "$unit" ] || unknown="$unit cannot be read"
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in bplist*) named=yes ;; esac
      for one in hmz-daemon hmz-connector; do
        case $line in
          *"/.local/bin/$one"*)
            told=yes
            links "$one"
            ;;
          *Exec*"$one"* | *string*"$one"*) named=yes ;;
        esac
      done
      while :; do
        case $line in */programs/*) ;; *) break ;; esac
        line=${line#*/programs/}
        told=yes used="$used${line%%/*} "
      done
    done 2>/dev/null <"$unit"
    # By a path that leads who knows where.
    [ -z "$named" ] || [ -n "$told" ] || unknown="what $unit runs cannot be made out"
  done
}

# Sets `used` to the releases in use, each between two spaces; `unknown` says why some may not be
# known, and nothing is removed then.
uses() {
  used=" " unknown= real=$(cd "$programs" 2>/dev/null && pwd -P)
  real=${real:-$programs}
  # As of cron, or of `su`: the daemon of a login keeps its record where the login has its own.
  under=${XDG_RUNTIME_DIR:-/run/user/$uid}
  case $(uname -s):$under in
    Linux:/*) [ -d "$under" ] && [ -O "$under" ] ;;
    Linux:*) false ;;
  esac || unknown="XDG_RUNTIME_DIR names no directory of this user, where a daemon may be"
  [ "${XDG_RUNTIME_DIR-}" ] || started "$under/hmz"
  machines started
}

# Removes a release: by another name first, as one half removed is not to be taken for whole.
takes_away() {
  gone=$programs/.new-$token-$1
  if why=$(mv "$programs/$1" "$gone" 2>&1); then
    if why=$(rm -rf "$gone" 2>&1); then say removed "$1"; else say left "$gone: $why"; fi
  elif [ -e "$programs/$1" ]; then
    say left "$programs/$1: $why"
  fi
}

#@ fetch send place
node=$(uname -n)

#@ fetch send
# What commands that were killed left: that of a process that is gone, and, a day later, whatever
# waits for its `place`, is of another machine with this home, or was being removed.
clears() {
  for one in "$programs"/.new-*; do
    [ -d "$one" ] && [ ! -L "$one" ] && [ "$one" != "$work" ] || continue
    on=
    [ ! -f "$one/owner" ] || IFS=' ' read -r on pid <"$one/owner"
    if [ "$on" = "$node" ]; then
      ! lives "$pid" || continue
      [ -e "$one/ready" ] || { rm -rf "$one"; continue; }
    fi
    made=${one##*/.new-}
    made=${made%%x*} now=${token%%x*}
    case $made in '' | 0* | *[!0-9]* | ????????????*) continue ;; esac
    [ "$((now - made))" -le 86400 ] || rm -rf "$one"
  done 2>/dev/null
}

#@ fetch send place
# A signal, or a caller that hears no more, ends it, and what it was at is taken away.
cleans() {
  trap 'rm -rf "$work" 2>/dev/null' 0
  trap "exit 1" HUP INT TERM PIPE
}

#@ fetch send
begins() {
  command -v tar >/dev/null 2>&1 || fails lacks tar
  made=$data/hmz
  why=$(mkdir -p "$data" 2>&1) || unwritten "$why"
  [ -d "$made" ] || why=$(mkdir -m 700 "$made" 2>&1) || [ -d "$made" ] || unwritten "$why"
  [ -d "$programs" ] || why=$(mkdir -m 755 "$programs" 2>&1) || [ -d "$programs" ] ||
    unwritten "$why"
  clears
  cleans
  why=$(mkdir -m 700 "$work" 2>&1) || unwritten "$why"
  why=$( (echo "$node $$" >"$work/owner") 2>&1) || unwritten "$why"
}

# Kept for `place` where the caller heard so, and taken away where it did not. One that did ends
# this with that, which is no reason to take it away.
came() {
  : >"$work/ready" || exit 1
  trap '' HUP INT TERM
  say came || exit 1
  trap - 0
  exit 0
}

#@ fetch
unfetched() { fails unfetched "$url could not be fetched: $*"; }

# By GNU wget alone: another may follow what leads away from https. This does so itself.
wgets() {
  at=$url
  for _ in 1 2 3 4 5; do
    # In a home of its own: it writes `.wget-hsts` in one, and reads `.netrc`.
    said=$(HOME=$work wget --no-config -nv -S --max-redirect=0 --tries=1 --connect-timeout=20 \
      --read-timeout=30 -O "$work/archive" "$at" 2>&1 </dev/null) && return
    code=$?
    at=$(printf "%s\n" "$said" | sed -n 's/^ *[Ll]ocation: *\([^ ]*\).*$/\1/p' | tail -n 1)
    case $at in
      '') unfetched "wget ended with $code" ;;
      https://*) ;;
      *) unfetched "it leads to ${at%%:*}, and not to https" ;;
    esac
  done
  unfetched "it leads on and on"
}

#@ place
# Returns where nothing uses what is there in the place of the programs.
is_free() {
  if [ ! -d "$dest" ] || [ -z "$(ls -A "$dest" 2>/dev/null)" ]; then return; fi
  uses
  missing="some of the programs in $dest are missing, and"
  case $used in
    *" $version "*)
      fails other "$missing a daemon or a flow runner that runs was started from the others: stop it, and try again"
      ;;
  esac
  [ -z "$unknown" ] ||
    fails other "$missing whether a daemon or a flow runner runs from the others cannot be told: $unknown; remove $dest if none does, and try again"
}

puts() {
  for tried in 1 2 3 4 5; do
    if [ -e "$dest" ] || [ -L "$dest" ]; then
      whole "$dest"
      case $? in
        0) return ;;
        2) fails platform "$dest holds the programs of another platform: its hmz-daemon does not run on this machine" ;;
      esac
      is_free
      # Something that is not them: it goes with the directory this works in. Unless another put
      # them there in the same breath.
      was=$work/was-$tried
      mv "$dest" "$was" 2>/dev/null
      if whole "$was" && [ ! -e "$dest" ]; then mv "$was" "$dest"; fi
    fi
    # One rename, which is into what another put there in the same breath: it is taken back.
    why=$(mv "$new" "$dest" 2>&1) || continue
    [ -e "$dest/$token" ] || return 0
    mv "$dest/$token" "$work/" 2>/dev/null
  done
  unwritten "$why"
}

#@ probe fetch send place remove
case $mode in
  #@ probe
  probe)
    # After whatever a profile left without an end of line.
    echo
    say system "$(uname -s)"
    say machine "$(uname -m)"
    say programs "$programs"
    releases | while IFS= read -r one; do
      ! runs "$programs/$one/hmz-daemon" || say has "$one"
    done
    whole "$programs/$version"
    case $? in
      0) say whole yes ;;
      2) say whole broken ;;
    esac
    finds "$version"
    [ -z "$kind" ] || say connector "$kind" "$("$carrier" --version 2>/dev/null </dev/null | head -n 1)"
    if command -v hmz >/dev/null 2>&1; then
      say hmz "$(hmz --version 2>/dev/null </dev/null | sed -n 's/^hmz //p' | tail -n 1)"
      if [ -z "$kind" ] && hmz connector stdio --help >/dev/null 2>&1 </dev/null; then
        say connector earlier
      fi
    fi
    daemon=none
    machines runs_there
    say daemon "$daemon"
    for one in tar curl wget; do
      ! command -v "$one" >/dev/null 2>&1 || say tool "$one"
    done
    ! hashes /dev/null >/dev/null || say tool sha256sum
    say end
    ;;
  #@ fetch
  fetch)
    echo
    url=$last
    begins
    if command -v curl >/dev/null 2>&1; then
      # `-q` first, or `~/.curlrc` is read. A stall ends it: there is the other way then.
      curl -q --proto '=https' --proto-redir '=https' -fsSL --connect-timeout 20 --max-time 900 \
        --speed-limit 1000 --speed-time 30 --max-filesize 536870912 -o "$work/archive" "$url" \
        >/dev/null 2>&1 </dev/null || unfetched "curl ended with $?"
    elif command -v wget >/dev/null 2>&1; then
      wgets
    else
      fails lacks "curl or wget"
    fi
    came
    ;;
  #@ send
  send)
    echo
    begins
    why=$(cat 2>&1 >"$work/archive") || unwritten "$why"
    : >"$work/sent"
    came
    ;;
  #@ place
  place)
    echo
    dest=$programs/$version new=$work/$token
    [ -f "$work/ready" ] || fails other "the archive for $programs/$version is no longer there: try again"
    cleans
    echo "$node $$" >"$work/owner" || unwritten "no space is left"
    if is=$(hashes "$work/archive"); then
      [ "${is%% *}" = "${last%% *}" ] || fails untrusted "${is%% *}"
    elif [ ! -e "$work/sent" ]; then
      # One the caller sent was checked by the caller.
      fails lacks "sha256sum or shasum"
    fi
    say unpacking
    why=$(mkdir "$new" 2>&1) || unwritten "$why"
    # The programs and nothing else it holds, as this user's, and by none of the options that a
    # profile may have set for it.
    if ! why=$(cd "$new" && env -i PATH="$PATH" tar -xzof ../archive $members 2>&1 </dev/null); then
      command -v gzip >/dev/null 2>&1 || fails lacks gzip
      unwritten "$why"
    fi
    for one in $members; do
      if [ -L "$new/$one" ] || [ ! -f "$new/$one" ]; then
        unwritten "the archive does not hold $one"
      fi
      why=$(chmod 755 "$new/$one" 2>&1) || unwritten "$why"
    done
    "$new/hmz-daemon" --version >/dev/null 2>&1 </dev/null ||
      fails platform "the hmz-daemon of $version does not run on this machine"
    puts
    say placed "$dest"
    uses
    serviced
    kept=
    [ -n "$unknown" ] || releases | while IFS= read -r one; do
      [ "$one" != "$version" ] || continue
      case $used in *" $one "*) in_use=yes ;; *) in_use= ;; esac
      # The one put there last of the others stays as well.
      [ -z "$kept" ] || [ -n "$in_use" ] || takes_away "$one"
      kept=yes
    done
    rm -rf "$work" 2>/dev/null
    say end
    ;;
  #@ remove
  remove)
    echo
    uses
    serviced
    [ -z "$unknown" ] ||
      fails other "which programs are in use cannot be told, and none are removed: $unknown"
    kept=0
    # This version's own is kept first, wherever it is among them.
    ! runs "$programs/$version/hmz-daemon" || kept=1
    releases | while IFS= read -r one; do
      [ "$one" != "$version" ] || continue
      case $used in *" $one "*) continue ;; esac
      kept=$((kept + 1))
      [ "$kept" -le "$last" ] || takes_away "$one"
    done
    say end
    ;;
  #@ probe fetch send place remove
esac
