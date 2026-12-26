# What every script here runs git with: g, in the repository $1 names. Looking takes no lock an
# agent working there would trip on, nothing is paged or prompted for, and a path is a file's name,
# never a pattern, and said as it is.
export GIT_OPTIONAL_LOCKS=0 GIT_PAGER=cat GIT_TERMINAL_PROMPT=0 GIT_EDITOR=:
root=$1; shift
g() {
  git --no-optional-locks --literal-pathspecs -c core.quotepath=off -C "$root" "$@"
}
