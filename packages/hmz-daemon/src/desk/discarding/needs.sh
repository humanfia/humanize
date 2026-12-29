# Refuses where this partial clone is without what is to be put back of $1, which are differences as
# `git diff-files` prints them, and says by what git command to fetch it.
needs() {
  lacks=$(lacking "$1")
  [ -z "$lacks" ] || {
    printf '%s\n' "this partial clone is without what $lacks were in the index, and nothing is\
 fetched to put them back: \`git $2\`, run there, fetches it" >&2
    exit 6
  }
}
