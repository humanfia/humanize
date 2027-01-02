# Fetches the repository of a flow named by an id into the cache of the machine it runs on, or finds
# the checkout of it there, and answers where. Run by /bin/sh, with `set -eu`, as:
#   UNTOLD fetch HOST REPOSITORY DIRECTORY VERSION KNOWN
#   UNTOLD setup HOST REPOSITORY DIRECTORY COMMIT -- ARGV...
#   UNTOLD tags HOST REPOSITORY "" "" ""
#   UNTOLD look HOST REPOSITORY DIRECTORY VERSION ""
# UNTOLD names, one word each, what of the environment no git here is to have: what answers
# whatever host asks, git's settings given by variables, and GitHub's tokens where GitHub does not
# have the repository. VERSION is "" for the default branch; KNOWN the commit it is to be, or "".
# What it answers, on its last lines:
#   hmz-fetched / commit C / root DIR / at DIR / first 0|1 / before C-or-nothing
# What it refuses, on standard error, with status 3: `hmz-refused KIND`, then lines that say more.
# No git it starts runs a hook, a filter or a file watcher, fetches a submodule, or reads a setting
# of the repository's own: every repository it works in is one it made, and the checkout is none.

untold=$1 mode=$2 host=$3 repository=$4 directory=$5
shift 5
# Away from wherever it was started, as in an environment's working directory: no git here finds a
# repository of somebody else's there, or reads its settings.
cd /
# Cut short, it still takes away what it left half made.
trap 'exit 143' TERM INT HUP

refused() {
  printf 'hmz-refused %s\n' "$1" >&2
  shift
  for one in "$@"; do printf '%s\n' "$one" >&2; done
  exit 3
}

command -v git >/dev/null 2>&1 || refused git-missing
# Every git here speaks in the C locale, as what it says is read; what a setup runs keeps the
# user's own.
git() { env LC_ALL=C LANGUAGE= git "$@"; }

# Of the environment, what git is not given: what answers whatever host asks, settings by
# variables, and where to work other than where it is told.
for one in $(env | sed -n 's/^\(GIT_CONFIG_KEY_[0-9]*\)=.*/\1/p; s/^\(GIT_CONFIG_VALUE_[0-9]*\)=.*/\1/p'); do
  unset "$one" 2>/dev/null || :
done
set -f
for one in $untold; do
  unset "$one" 2>/dev/null || :
done
set +f
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE \
  GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR GIT_NAMESPACE \
  GIT_TEMPLATE_DIR GIT_NO_LAZY_FETCH GIT_ATTR_SOURCE 2>/dev/null || :
export GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0

cache="${XDG_CACHE_HOME:-$HOME/.cache}/hmz/flows"
# What is kept of a repository is under `-` in its directory, which no segment of another's is: no
# repository is in the place of a checkout of another.
base="$cache/$host/$repository/-"

# Every git here, told first what keeps a repository's own files from running anything.
hold() {
  git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c core.untrackedCache=false \
    -c core.askPass= -c credential.interactive=false -c http.extraHeader= \
    -c submodule.recurse=false -c fetch.recurseSubmodules=false -c transfer.bundleURI=false \
    -c fetch.uriProtocols= -c fetch.fsckObjects=true -c transfer.fsckObjects=true \
    -c core.autocrlf=false -c core.safecrlf=false -c core.symlinks=true -c core.protectNTFS=true \
    -c core.protectHFS=true -c core.sparseCheckout=false -c gc.auto=0 -c maintenance.auto=false \
    -c fetch.writeCommitGraph=false -c init.templateDir= -c advice.detachedHead=false \
    -c protocol.version=2 "$@"
}

# A repository of its own, in a new directory, whose files no attribute turns into anything but
# what was committed.
made() {
  hold init --quiet --bare --template= "$1" >/dev/null
  mkdir -p "$1/info"
  printf '* -text -eol -ident -filter -working-tree-encoding -diff -merge\n' >"$1/info/attributes"
}

# Whether the group of a directory holds this user alone, as a group of the user's own does.
alone() {
  gid=$(ls -ldn -- "$1/" 2>/dev/null | awk '{ print $4 }')
  [ "$gid" = "$(id -g)" ] || return 1
  group=$(getent group "$gid" 2>/dev/null) || return 1
  [ "${group%%:*}" = "$(id -un)" ] || return 1
  [ -z "${group##*:}" ] || [ "${group##*:}" = "${group%%:*}" ]
}

# Whether a directory, a link to one followed, has an access list: whom it lets write it, or passes
# on to what is made in it, is not read, and any is taken for one that may. Where `ls` marks none,
# as BusyBox's does not, whether there is one cannot be judged, and the directory is refused.
listed() {
  if [ "$(uname -s 2>/dev/null)" = Darwin ]; then
    # A mode marked `@` for other attributes is not marked `+` for a list: its entries are read.
    [ -n "$(ls -lde -- "$1/" 2>/dev/null | sed -n '/^ *[0-9][0-9]*: /p')" ]
    return
  fi
  if ls --help 2>&1 | grep -q BusyBox; then refused unjudged "$1"; fi
  case $(ls -ld -- "$1/" 2>/dev/null | awk '{ print $1 }') in *+) return 0 ;; esac
  return 1
}

# Whether another user may rename what is in a directory, a link to one followed: anybody, or its
# group where that holds another, but in a sticky directory; or one its access list names.
shared() {
  ! listed "$1" || return 0
  [ -z "$(find -H "$1" -prune -perm -002 ! -perm -1000 2>/dev/null)" ] || return 0
  [ -n "$(find -H "$1" -prune -perm -020 ! -perm -1000 2>/dev/null)" ] || return 1
  ! alone "$1"
}

# A directory, and what holds it, made where they are not there: that no other user may write,
# whatever the umask is.
dir() {
  [ -d "$1" ] && return 0
  dir "$(dirname -- "$1")"
  mkdir "$1" 2>/dev/null || [ -d "$1" ] || mkdir "$1"
  chmod go-w "$1" 2>/dev/null || :
}

# The cache is this user's alone: a directory another may write is a way to hand one a checkout.
private() {
  dir "$cache"
  chmod 700 "$cache" 2>/dev/null || :
  # Nor may another put one of its own in its place: what holds it is this user's, or the
  # system's, and no other user may rename what is in it.
  for one in "${cache%/*/*}" "${cache%/*}"; do
    [ -O "$one" ] || [ -n "$(find -H "$one" -prune -user 0 2>/dev/null)" ] || refused not-private "$one"
    ! shared "$one" || refused not-private "$one"
  done
  if [ ! -O "$cache" ] || [ -n "$(find -H "$cache" -prune \( -perm -020 -o -perm -002 \) 2>/dev/null)" ] ||
    listed "$cache"; then
    refused not-private "$cache"
  fi
  dir "$base"
  # What a fetch or a check that was cut short left, as none goes on for so long.
  for one in "$base"/-new.* "$base"/-check.* "$base"/-gone.*; do
    { [ -e "$one" ] || [ -L "$one" ]; } && [ -n "$(find "$one" -prune -mmin +30 2>/dev/null)" ] || continue
    chmod -R u+w "$one" 2>/dev/null || :
    rm -rf "$one" 2>/dev/null || :
  done
}

# The tree of every file in a directory, as git writes one; it fails where it cannot tell.
hashed() {
  checked=$(mktemp -d "$base/-check.XXXXXX") || return 1
  tree=
  if made "$checked/r" 2>/dev/null &&
    GIT_INDEX_FILE="$checked/index" hold --git-dir="$checked/r" --work-tree="$1" -C "$1" \
      add --all --force -- . >/dev/null 2>&1; then
    tree=$(GIT_INDEX_FILE="$checked/index" hold --git-dir="$checked/r" write-tree 2>/dev/null) || tree=
  fi
  rm -rf "$checked"
  [ -n "$tree" ] || return 1
  printf '%s\n' "$tree"
}

# Whether a directory holds the files that were put there, and nothing else, as the tree of them
# that was written beside it then: 1 where it does not, 2 where that cannot be told.
whole() {
  [ -d "$1" ] && [ -f "$2" ] || return 1
  tree=$(hashed "$1") || return 2
  [ "$tree" = "$(cat "$2")" ]
}

# The same, refused where it cannot be told: what cannot be read is not taken for changed and made
# again, as a worker may run in it.
is_whole() {
  if whole "$1" "$2"; then return 0; else said=$?; fi
  [ "$said" = 1 ] || refused unhashed "$1"
  return 1
}

# Where a path leads, its links followed, or nothing where it leads nowhere.
leads() {
  at=$1 hops=0
  while [ -L "$at" ]; do
    hops=$((hops + 1))
    [ "$hops" -le 40 ] || return 1
    to=$(readlink "$at") || return 1
    case $to in
      /*) at=$to ;;
      *) at="$(dirname -- "$at")/$to" ;;
    esac
  done
  above=$(cd -P -- "$(dirname -- "$at")" 2>/dev/null && pwd -P) || return 1
  printf '%s/%s\n' "$above" "${at##*/}"
}

# Refuses a flow's directory, or its hmz.toml, that is not there or leads out of its checkout.
within() {
  top=$(cd -P -- "$1" && pwd -P)
  flow=$1${directory:+/$directory}
  [ -d "$flow" ] || refused no-flow "$directory"
  there=$(cd -P -- "$flow" 2>/dev/null && pwd -P) || refused no-flow "$directory"
  case "$there/" in "$top"/*) ;; *) refused leads-out "$directory" ;; esac
  # Nor into what a file system that folds case takes for a git directory.
  case "/$directory/${there#"$top"}/" in */[.][gG][iI][tT]/*) refused leads-out "$directory" ;; esac
  [ -e "$flow/hmz.toml" ] || [ -L "$flow/hmz.toml" ] || refused no-flow "$directory"
  manifest=$(leads "$flow/hmz.toml") || refused leads-out "$directory${directory:+/}hmz.toml"
  case "$manifest" in "$top"/*) ;; *) refused leads-out "$directory${directory:+/}hmz.toml" ;; esac
  case "${manifest#"$top"}" in */[.][gG][iI][tT]/*) refused leads-out "$directory${directory:+/}hmz.toml" ;; esac
  [ -f "$manifest" ] || refused no-flow "$directory"
  at=$there
}

# What git said, said as which of these it is: no git, no host, a sign-in, no repository.
unasked() {
  said=$(cat "$1")
  case $said in
    *"could not read Username"* | *"could not read Password"* | *"Authentication failed"* | \
      *"terminal prompts disabled"* | *"Permission denied (publickey"* | *"returned error: 401"* | \
      *"returned error: 403"* | *"unable to get password"* | *"unable to get username"*)
      refused sign-in "$said" ;;
    *"not found"* | *"does not appear to be a git repository"* | *"does not exist"* | \
      *"returned error: 404"*)
      refused no-repository "$said" ;;
    *) refused unreachable "$said" ;;
  esac
}

if [ "$mode" = setup ]; then
  commit=$1
  shift 2
  private
  is_whole "$base/$commit" "$base/-tree-$commit" || refused unplaced "$base/$commit"
  within "$base/$commit"
  key=$(printf '%s' "$directory" | git hash-object --stdin)
  copy="$base/-setup-$commit-$key"
  # Held until the setup is done or has failed, as another would take away the copy it runs in: a
  # link, made at once with what it holds, to a name of this setup's own.
  token=$(mktemp -u "$base/-held.XXXXXXXXXX")
  token=held.${token##*/-held.}
  holds() { [ "$(readlink "$copy.new" 2>/dev/null)" = "$token" ]; }
  # A copy is as its setup left it, or it is made again, by the setup that holds it alone.
  if ! is_whole "$copy" "$copy.done"; then
    if ! ln -s -- "$token" "$copy.new" 2>/dev/null; then
      # What a setup cut short held, as none goes on for 15 minutes, is taken over by the one
      # setup that first claims it by its name: none moves what is held now.
      was=$(readlink "$copy.new" 2>/dev/null) || refused being-set-up "$copy"
      [ -n "$(find "$copy.new" -prune -mmin +16 2>/dev/null)" ] || refused being-set-up "$copy"
      ln -s -- "$token" "$base/-gone.$was" 2>/dev/null || refused being-set-up "$copy"
      made=$(mktemp -u "$base/-new.XXXXXX")
      ln -s -- "$token" "$made"
      mv -f -- "$made" "$copy.new"
    fi
    # What another holds is left to it.
    trap '! holds || rm -f "$copy.new"' EXIT
    # Done by another meanwhile, it is not done again.
    if ! is_whole "$copy" "$copy.done"; then
      rm -f "$copy.done"
      if [ -e "$copy" ]; then
        chmod -R u+w "$copy" 2>/dev/null || :
        rm -rf "$copy"
      fi
      cp -R -P "$base/$commit" "$copy"
      chmod -R u+w "$copy"
      ran=0
      # A program of the flow's own is the one beside it, where there is one; else one on PATH.
      (
        cd "$copy${directory:+/$directory}"
        case $1 in
          */*) ;;
          *) if [ -f "$1" ]; then own="./$1" && shift && set -- "$own" "$@"; fi ;;
        esac
        exec "$@"
      ) </dev/null >"$copy.said" 2>&1 || ran=$?
      if [ "$ran" != 0 ]; then
        said=$(tail -n 3 "$copy.said")
        chmod -R u+w "$copy" 2>/dev/null || :
        rm -rf "$copy" "$copy.said"
        refused setup "$ran" "$said"
      fi
      rm -f "$copy.said"
      chmod -R a-w "$copy"
      tree=$(hashed "$copy") || refused unhashed "$copy"
      # Held no more, as another took it for one cut short: what was made is not taken for done.
      holds || refused being-set-up "$copy"
      done=$(mktemp "$base/-new.XXXXXX")
      printf '%s\n' "$tree" >"$done"
      mv "$done" "$copy.done"
    fi
  fi
  within "$copy"
  printf 'hmz-fetched\ncommit %s\nroot %s\nat %s\nfirst 0\nbefore \n' "$commit" "$copy" "$at"
  exit 0
fi

version=$1 known=$2
url="https://$host/$repository"
private

first=1
for one in "$base"/*; do
  case ${one##*/} in ????????????????????????????????????????) [ -d "$one" ] && first=0 ;; esac
done

tagged() { printf '%s' "tag:$1" | git hash-object --stdin; }

if [ "$mode" = look ]; then
  # The checkout this machine has of the version, as it was fetched last: no host is asked.
  commit=
  if [ -n "$version" ] && [ "${#version}" = 40 ] && [ -z "$(printf '%s' "$version" | tr -d 0-9a-f)" ]; then
    commit=$version
  elif [ -n "$version" ] && [ -f "$base/-tag-$(tagged "$version")" ]; then
    commit=$(cat "$base/-tag-$(tagged "$version")")
  elif [ -f "$base/-used-$(printf '%s' "version:$version" | git hash-object --stdin)" ]; then
    commit=$(cat "$base/-used-$(printf '%s' "version:$version" | git hash-object --stdin)")
  fi
  [ -n "$commit" ] && is_whole "$base/$commit" "$base/-tree-$commit" || refused unkept
  within "$base/$commit"
  printf 'hmz-fetched\ncommit %s\nroot %s\nat %s\nfirst 0\nbefore \n' "$commit" "$base/$commit" "$at"
  exit 0
fi
commit= kind= is_tag=
if [ -n "$known" ]; then
  commit=$known kind=commit
elif [ -n "$version" ] && [ "${#version}" = 40 ] && [ -z "$(printf '%s' "$version" | tr -d 0-9a-f)" ]; then
  commit=$version kind=commit
elif [ -n "$version" ] && [ -f "$base/-tag-$(tagged "$version")" ]; then
  # A tag fetched before is not asked for again where its checkout is there.
  commit=$(cat "$base/-tag-$(tagged "$version")")
  if is_whole "$base/$commit" "$base/-tree-$commit"; then kind=kept; else commit=; fi
fi

scratch=$(mktemp -d "$base/-new.XXXXXX")
trap 'chmod -R u+w "$scratch" 2>/dev/null; rm -rf "$scratch"' EXIT

# Where the user's own settings send the repository, and by what it may then be asked: that alone
# beside https. No server sends git on: an address another answers for is another flow. It is
# asked in a repository of its own, for what the user says of one by where it is to hold as well.
made "$scratch/r"
hold --git-dir="$scratch/r" config remote.origin.url "$url"
led=$(hold --git-dir="$scratch/r" ls-remote --get-url -- "$url" 2>/dev/null) || led=$url
allowed=https
if [ "$led" != "$url" ]; then
  helper=${led%%::*}
  scheme=${led%%://*}
  if [ "$helper" != "$led" ] && [ "${helper#*[/:]}" = "$helper" ]; then
    allowed="https:$helper"
    # And what the helper asks by, at that address alone.
    inner=${led#*::}
    case $inner in http://* | git://*) allowed="$allowed:${inner%%://*}" ;; esac
  elif [ "$scheme" != "$led" ] && [ "${scheme#*/}" = "$scheme" ]; then
    allowed="https:$scheme"
  else
    case $led in
      /* | ./* | ../* | file:*) allowed=https:file ;;
      *:*) allowed=https:ssh ;;
      *) allowed=https:file ;;
    esac
  fi
fi
# But for what the user's own settings never let git ask by.
refuses() {
  said=$(hold --git-dir="$scratch/r" config --get "protocol.$1.allow" 2>/dev/null) ||
    said=$(hold --git-dir="$scratch/r" config --get protocol.allow 2>/dev/null) || said=
  [ "$(printf '%s' "$said" | tr '[:upper:]' '[:lower:]')" = never ]
}
kept=https
for one in $(printf '%s' "${allowed#https}" | tr ':' ' '); do
  refuses "$one" || kept="$kept:$one"
done
export GIT_ALLOW_PROTOCOL=$kept
asks() { hold -c http.followRedirects=false "$@"; }

# Where the mirror the user's settings lead to is asked over plain http by a URL that signs in by a
# password, and refuses it: an older libcurl, as that of Ubuntu 22.04, takes its own second request,
# the one with what the URL signs in by, for one that a server sent it on to, which git is told to
# refuse. So it is asked once more, by http wherever that is, and sent on from that address to
# nowhere: what is said of a whole address goes before what the user says of a part. Git heeds
# neither where it cannot read the URL, so it is told the same of every address. By a URL without a
# password a helper signs in, which libcurl does not ask again for.
failed= stays=
inner=$led
case ${led%%::*} in */*) ;; *) [ "${led%%::*}" = "$led" ] || inner=${led#*::} ;; esac
case $inner in
  http://*@*)
    rest=${inner#http://}
    at=${rest%%/*} path=
    [ "$at" = "$rest" ] || path=${rest#*/}
    signs=${at%@*}
    case $at in *@*) ;; *) signs= ;; esac
    case $signs in
      *:*)
        user=${signs%%:*}
        at="${at##*@}/$path"
        while [ "${at%/}" != "$at" ]; do at=${at%/}; done
        [ -z "$user" ] || user="$user@"
        case "$user$at" in
          *=*) ;;
          *) failed="fatal: Authentication failed for 'http://$at" stays="http.http://$user$at/.followRedirects=false" ;;
        esac
        ;;
    esac
    ;;
esac
# What asks a host: once more, as said above, where that is so; else why it was not asked.
tries() {
  asks "$@" 2>"$scratch/said" && return 0
  if [ -n "$stays" ] && grep -Fqx -e "$failed'" -e "$failed/'" "$scratch/said"; then
    asks -c protocol.http.allow=always -c http.followRedirects=false -c "$stays" "$@" \
      2>"$scratch/said" && return 0
  fi
  unasked "$scratch/said"
}

if [ "$mode" = tags ]; then
  # The names of the tags of the repository, as its host lists them: nothing is fetched.
  tries --git-dir="$scratch/r" ls-remote --tags --refs -- "$url" >"$scratch/refs"
  printf 'hmz-tags\n'
  awk 'BEGIN { FS = "\t" } index($2, "refs/tags/") == 1 { print substr($2, 11) }' "$scratch/refs"
  exit 0
fi

if [ -z "$kind" ]; then
  tries --git-dir="$scratch/r" ls-remote -- "$url" >"$scratch/refs"
  # Exactly the ref of that name, peeled where it is an annotated tag.
  ref() {
    want=$1 awk 'BEGIN { FS = "\t"; want = ENVIRON["want"] }
      $2 == want "^{}" { peeled = $1 } $2 == want { plain = $1 }
      END { if (peeled != "") print peeled; else if (plain != "") print plain }' "$scratch/refs"
  }
  if [ -z "$version" ]; then
    commit=$(ref HEAD) kind=default
    [ -n "$commit" ] || refused no-version ""
  elif commit=$(ref "refs/tags/$version") && [ -n "$commit" ]; then
    kind=tag is_tag=1
  elif commit=$(ref "refs/heads/$version") && [ -n "$commit" ]; then
    kind=branch
  else
    # The tags whose names end in what was written.
    tags=$(want=$version awk 'BEGIN { FS = "\t"; want = ENVIRON["want"] }
      index($2, "refs/tags/") == 1 && $2 !~ /\^\{\}$/ {
        name = substr($2, 11)
        if (length(name) >= length(want) && substr(name, length(name) - length(want) + 1) == want) print name
      }' "$scratch/refs")
    refused no-version "$tags"
  fi
fi

if [ "$kind" != kept ] && is_whole "$base/$commit" "$base/-tree-$commit"; then
  kind=kept
fi

if [ "$kind" != kept ]; then
  case $kind in
    tag) wanted="+refs/tags/$version:refs/hmz/got" ;;
    branch) wanted="+refs/heads/$version:refs/hmz/got" ;;
    default) wanted="+HEAD:refs/hmz/got" ;;
  esac
  if [ "$kind" = commit ]; then
    # A commit is of this repository only where a branch or a tag of it reaches it: one that a
    # fork alone has may be answered too. All are fetched, without their files where the host
    # lets them be, and the files of that commit alone after.
    hold --git-dir="$scratch/r" config core.repositoryformatversion 1
    hold --git-dir="$scratch/r" config extensions.partialClone origin
    hold --git-dir="$scratch/r" config remote.origin.promisor true
    hold --git-dir="$scratch/r" config remote.origin.partialclonefilter blob:none
    tries --git-dir="$scratch/r" fetch --quiet --no-tags --filter=blob:none origin \
      '+refs/heads/*:refs/hmz/heads/*' '+refs/tags/*:refs/hmz/tags/*'
    if ! GIT_NO_LAZY_FETCH=1 hold --git-dir="$scratch/r" cat-file -e "$commit^{commit}" 2>/dev/null ||
      [ -z "$(GIT_NO_LAZY_FETCH=1 hold --git-dir="$scratch/r" for-each-ref --contains "$commit" refs/hmz 2>/dev/null | head -n 1)" ]; then
      if [ -n "$known" ]; then refused gone "$commit"; else refused stranger "$commit"; fi
    fi
  else
    tries --git-dir="$scratch/r" fetch --quiet --no-tags --depth=1 origin "$wanted"
    # What was fetched is the commit, had the ref moved since it was asked for.
    commit=$(hold --git-dir="$scratch/r" rev-parse --verify --quiet 'refs/hmz/got^{commit}')
  fi
  mkdir "$scratch/files"
  GIT_INDEX_FILE="$scratch/index" asks --git-dir="$scratch/r" --work-tree="$scratch/files" \
    read-tree --reset -u "$commit" 2>"$scratch/said" || unasked "$scratch/said"
  # What was put there, a submodule's empty directory as it is.
  tree=$(hashed "$scratch/files") || refused unhashed "$base/$commit"
  printf '%s\n' "$tree" >"$scratch/tree"
  # Nothing in it may be written, but for itself until it is moved: a directory is moved only by
  # one who may write it.
  chmod -R a-w "$scratch/files"
  chmod u+w "$scratch/files"
  mv "$scratch/tree" "$base/-tree-$commit"
  if [ -e "$base/$commit" ] && ! is_whole "$base/$commit" "$base/-tree-$commit"; then
    # A checkout that is not as it was put there: nothing of it runs, and it is made again.
    gone=$(mktemp -d "$base/-gone.XXXXXX")
    chmod -R u+w "$base/$commit" 2>/dev/null || :
    mv "$base/$commit" "$gone/" && rm -rf "$gone" || :
  fi
  # A checkout another made meanwhile takes nothing in: moved by the name it is to have, this is
  # never moved into that one, which no rename replaces, as one who may write anything could.
  mv "$scratch/files" "$scratch/$commit"
  if mv "$scratch/$commit" "$base/" 2>/dev/null; then
    chmod a-w "$base/$commit"
  fi
  is_whole "$base/$commit" "$base/-tree-$commit" || refused unplaced "$base/$commit"
fi

if [ -n "$is_tag" ]; then
  printf '%s\n' "$commit" >"$scratch/tag" && mv "$scratch/tag" "$base/-tag-$(tagged "$version")"
fi
within "$base/$commit"
used="$base/-used-$(printf '%s' "version:$version" | git hash-object --stdin)"
before=
if [ -f "$used" ]; then
  before=$(cat "$used")
  [ "$before" != "$commit" ] || before=
fi
printf '%s\n' "$commit" >"$scratch/used" && mv "$scratch/used" "$used"
printf 'hmz-fetched\ncommit %s\nroot %s\nat %s\nfirst %s\nbefore %s\n' \
  "$commit" "$base/$commit" "$at" "$first" "$before"
