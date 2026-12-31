//! What is asked of the other machine: which logs there are, and what is in them.
//!
//! The CLI there may change its home as it likes, and these run outside its fence: a file is
//! listed and read only where neither it nor a directory on the way to it from the home is a link.
//! Its directory is entered and held, as the kernel says where that is, and the file opened there
//! is told by its device and inode from what its name is then.

/// Into the CLI's home: `$1`, which may begin with the `~` of whoever signs in there, or `$2` below
/// it. One a turn moved into a directory of its own (`$3` says `moved`), which its CLI may write, is
/// entered only where neither it nor what is under it on the way is a link. Where each directory is
/// comes from the kernel, through the `pwd` utility: a shell's own `pwd -P` may only resolve again
/// the name it entered by. A home that is not there is one with no logs.
///
/// Then `into`, run in a subshell as it changes directory: into the directory of the file `$1`
/// names under the home, held where no name on the way from the home is a link, with that file's
/// name in `n`, a regular file and no link. And `same`, on standard input open to it: whether that
/// is the very file `n` names, by its device and inode in `i`, with its length in `s`. Standard
/// input, since a shell may keep a descriptor above 2 from what it starts: GNU's and BusyBox's
/// `stat` read it as `/dev/fd/0`, BSD's with no operand. And a PATH where the command was given
/// none: a program started with none is looked for where the C library says, which in older ones
/// begins at the current directory, here one the CLI may write.
macro_rules! home {
    () => {
        r#"
: "${PATH:=/usr/bin:/bin}"; export PATH
h=$1 w=$2 m=$3; shift 3
case $h in "~") h=$HOME ;; "~/"*) h=$HOME/${h#"~/"} ;; esac
cd -P -- "$h${w:+/$w}" 2>/dev/null && top=$(env pwd -P) || exit 0
if [ -n "$m" ]; then
  p=$(cd -P -- "$(dirname -- "$h")" 2>/dev/null && env pwd -P) || exit 0
  [ "$top" = "${p%/}/${h##*/}${w:+/$w}" ] || exit 0
fi
into() {
  case $1 in */*) w=${1%/*} ;; *) w=. ;; esac
  w=${w#./}
  case $w in .) e=$top ;; *) e=${top%/}/$w ;; esac
  cd -P -- "./$w" 2>/dev/null && [ "$(env pwd -P)" = "$e" ] || return 1
  n=./${1##*/}
  [ -f "$n" ] && [ ! -h "$n" ]
}
same() {
  a=$(stat -L -c %d:%i:%s /dev/fd/0 2>/dev/null || stat -f %d:%i:%z 2>/dev/null) &&
    i=$(stat -c %d:%i "$n" 2>/dev/null || stat -f %d:%i "$n" 2>/dev/null) &&
    [ -n "$i" ] && [ "${a%:*}" = "$i" ] && s=${a##*:}
}
"#
    };
}

/// Every regular file the arguments find, a line apiece: its length, which file it is, and its path.
pub const LIST: &str = concat!(
    home!(),
    r#"
find "$@" 2>/dev/null | while IFS= read -r f; do
  ( into "$f" && { same && printf '%s %s %s\n' "$s" "$i" "$f"; } < "$n" ) 2>/dev/null
done
exit 0
"#
);

/// Of each file named, by its path, which file it is, and from the first offset to the second: a
/// line `+` and those bytes, or a line `-` where it is not that file any more or not so long. A
/// BSD's `head` takes no count of 0.
pub const READ: &str = concat!(
    home!(),
    r#"
while [ $# -ge 4 ]; do
  (
    into "$1" && {
      same && [ "$i" = "$2" ] && [ "$s" -ge "$4" ] && echo + &&
        { [ "$3" -eq "$4" ] || tail -c "+$(($3 + 1))" | head -c "$(($4 - $3))"; }
    } < "$n"
  ) 2>/dev/null || echo -
  shift 4
done
exit 0
"#
);
