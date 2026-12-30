# breeds.sh FIFO OTHERS PROGRAM...: runs PROGRAM beside four lines of others of its process group,
# in each of which one starts the next and ends, OTHERS times, so that some are being started at
# any time. The last of a line goes on. Each holds this one's output open, and FIFO where that is
# not empty, on which `up` is written first.
fifo=$1 others=$2
shift 2
[ -z "$fifo" ] || exec 9>"$fifo"
next() {
  [ "$1" -gt 0 ] || exec sleep 60
  next $(($1 - 1)) &
}
for line in 1 2 3 4; do next "$others" & done
if [ -n "$fifo" ]; then echo up >&9; else echo up; fi
exec "$@"
