# The paths said back in the index as HEAD has them, or before the first commit out of it, though
# what is staged is neither in a commit nor in the file any more.
if ! g rev-parse -q --verify HEAD >/dev/null; then
  g rm --cached -r -f -q --ignore-unmatch -- "$@"
  exit
fi
why=$(g restore --staged -- "$@" 2>&1) && exit
# Told of a file that was and of what is in a directory where it stood, it knows one of them alone,
# and changes nothing. `git reset` takes both, but is silent of a path nobody knows.
for p in "$@"; do
  known=$( (g ls-files -- "$p" && g ls-tree -r HEAD -- "$p") 2>/dev/null | head -n 1)
  [ -n "$known" ] || {
    printf '%s\n' "$why" >&2
    exit 1
  }
done
g reset -q -- "$@"
