set -o pipefail
[ -x target/debug/coganchor ] || cargo build --locked -q -p coganchor || { echo "try: coganchor was not built"; exit 1; }
sudo sysctl -qw kernel.apparmor_restrict_unprivileged_userns=0; sudo apt-get install -y -qq ripgrep >/dev/null
cargo build --locked -q -p hmz-daemon -p coganchor -p hmz-connector || exit 1
cargo test --locked -q -p hmz-daemon --no-run || exit 1
left() { ps -eo pid=,ppid=,etimes=,comm=,args= | grep -E "hmz-daemon|coganchor|hmz-connector|python3|sleep|flock| sh | bash " | grep -vE "grep|ps -eo|try.sh|provisioner|hosted-compute|networkd|unattended|waagent|WALinux|rustc|cargo" ; }
left | awk "{print \$1}" | sort > /tmp/base
new() { left | awk "NR==FNR{b[\$1]=1;next} !(\$1 in b)" /tmp/base - ; }
ends() { for p in $(new | awk "{print \$1}"); do kill -9 $p 2>/dev/null; done; }
for b in lib $(ls packages/hmz-daemon/tests/*.rs | xargs -n1 basename -s .rs); do
  how="--test $b"; [ $b = lib ] && how=--lib
  cargo test --locked -q -p hmz-daemon $how > /tmp/one.txt 2>&1; sleep 4
  n=$(new | wc -l); echo "== $b: $n left; $(grep "^test result" /tmp/one.txt | tail -1 | cut -c1-70)"
  [ $n = 0 ] && continue
  new | cut -c1-260; ends; sleep 1
  [ $b = golden ] && continue
  cargo test --locked -q -p hmz-daemon $how -- --list 2>/dev/null | sed -n "s/: test$//p" > /tmp/names
  x=$(cargo test --locked -p hmz-daemon $how --no-run 2>&1 | sed -n "s/.*Executable.*(\(.*\))$/\1/p" | tail -1)
  [ $(wc -l < /tmp/names) -gt 300 ] && continue
  while read -r t; do (cd packages/hmz-daemon; CARGO_MANIFEST_DIR=$PWD timeout 60 ../../$x --exact "$t" >/dev/null 2>&1); sleep 1; if [ $(new | wc -l) != 0 ]; then echo "-- $b $t"; for p in $(new | awk "{print \$1}"); do echo "   $(ps -o pid=,ppid=,args= -p $p | cut -c1-200) HOME=$(tr "\0" "\n" < /proc/$p/environ 2>/dev/null | sed -n s/^HOME=//p)"; done; ends; fi; done < /tmp/names
done
