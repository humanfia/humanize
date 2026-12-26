# Lists every file under the working directory, each ended by a NUL: what git tracks and does not
# ignore inside a repository, else everything but .git and node_modules. $1: the most bytes said.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  GIT_OPTIONAL_LOCKS=0 git --no-optional-locks -c core.quotepath=off \
    ls-files -z -co --exclude-standard
else
  find . \( -name .git -o -name node_modules \) -prune -o \( -type f -o -type l \) -print0
fi | head -c "$1"
