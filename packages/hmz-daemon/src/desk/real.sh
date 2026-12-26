# Says the working directory with every link followed, then the deepest of $1 and the directories
# it lies in that is there, likewise; and fails where it is a link this machine cannot follow.
pwd -P || exit
p=$1
while [ "$p" != . ] && [ ! -e "$p" ] && [ ! -L "$p" ]; do p=$(dirname -- "$p"); done
readlink -f -- "$p" 2>/dev/null && exit
# As on a Mac of before `readlink -f`.
[ ! -L "$p" ] || exit
if [ -d "$p" ]; then
  cd "./$p" && pwd -P
else
  at=$(cd "./$(dirname -- "$p")" && pwd -P) && printf '%s/%s\n' "$at" "${p##*/}"
fi
