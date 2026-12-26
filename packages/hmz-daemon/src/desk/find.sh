# Lists every file under the working directory, each ended by a NUL: what git tracks and does not
# ignore inside a repository, else everything but .git and node_modules. $1: the most bytes said.
# git asks no program what changed, for the repository's own settings name it, and fetches nothing
# a partial clone left out.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  GIT_ALLOW_PROTOCOL='' GIT_NO_LAZY_FETCH=1 GIT_OPTIONAL_LOCKS=0 git --no-optional-locks -c core.quotepath=off \
    -c core.fsmonitor=false ls-files -z -co --exclude-standard
else
  find . \( -name .git -o -name node_modules \) -prune -o \( -type f -o -type l \) -print0
fi | head -c "$1"
