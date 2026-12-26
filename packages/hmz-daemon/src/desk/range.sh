# Says a chunk of a file too large to hold: its SHA-256 first where asked for, then a line of one
# dot, then the chunk in base64. $1: the path; $2: where from; $3: how long; $4: 1 for the hash.
case $1 in "~/"*) f=$HOME/${1#"~/"} ;; *) f=$1 ;; esac
if [ "$4" = 1 ]; then
  { sha256sum <"$f" 2>/dev/null || shasum -a 256 <"$f"; } | cut -c1-64
fi
echo .
tail -c +"$(($2 + 1))" "$f" | head -c "$3" | base64
