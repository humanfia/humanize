# What every script here runs git with: g, in the repository $1 names. Looking takes no lock an
# agent working there would trip on, nothing is paged or prompted for, and a path is a file's name,
# never a pattern, and said as it is. No program is asked what changed: the repository's own
# settings name it, and an agent may have written them. Nothing is fetched: see partial.sh.
export GIT_OPTIONAL_LOCKS=0 GIT_PAGER=cat GIT_TERMINAL_PROMPT=0 GIT_EDITOR=:
root=$1; shift
g() (
  [ -z "$shut" ] || export $shut
  git --no-optional-locks --literal-pathspecs -c core.quotepath=off \
    -c core.fsmonitor=false -C "$root" "$@"
)
