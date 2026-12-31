//! A fence put up with bubblewrap, around a real program, by `coganchor internal fence`.
//!
//! Where this machine has a `bwrap` that starts, a program is run under `--sandbox=bwrap` and is
//! held to what the fence grants -- its network included, where the one way out is the proxy,
//! reached through the relay `coganchor` carries loopback across the namespace's edge with, and a
//! port the program listens on is reached from outside it the same way. One started by root, as in
//! a container, holds no capability. CI sets `HMZ_BUBBLEWRAP_REQUIRED` where these are to run: a
//! test that would return early then fails.
#![cfg(target_os = "linux")]

use std::fs;
use std::io::{BufRead as _, BufReader, Read as _, Write as _};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::fd::AsRawFd as _;
use std::os::unix::fs::{PermissionsExt as _, symlink};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::Duration;

use controlled::{
    BIN, GATED, GIVEN, Machine, comes, found_its_own, py, python, starts_from_the_root,
};
use fenced::{Held, TERMINALS, bubblewrapped, done, drawn, raw, stderr, stdout, well, wraps};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;
#[path = "common/fenced.rs"]
mod fenced;

/// `argv` under bubblewrap, in `work`.
fn under<S: AsRef<std::ffi::OsStr>>(
    machine: &Machine,
    policy: &str,
    work: &Path,
    argv: &[S],
) -> Command {
    let mut command = wraps(machine.command(BIN), policy, "bwrap", argv);
    command.current_dir(work);
    command
}

fn text(at: &Path) -> &str {
    at.to_str().unwrap()
}

/// Neither a recursive bind of / nor a mount descriptor may expose the machine's procfs.
#[test]
fn bubblewrap_shows_only_its_own_processes_and_closes_mount_descriptors() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let fence = raw(&["/"], &["/proc", text(&work)]);
    // The shell is looked at from ls, so that its own descriptor of the directory is not counted.
    let script = r#"
        test /proc/self -ef /proc/$$
        for process in /proc/[0-9]*; do
            test "$process/ns/pid" -ef /proc/self/ns/pid
        done
        ls -1 /proc/$$/fd
        readlink /proc/self/ns/pid
    "#;

    let mut cog = machine.command(BIN);
    cog.args(["cog", "--plain", "--sandbox=bwrap"])
        .arg(format!("--fence={fence}"))
        .args(["--", "/bin/sh", "-ec", script])
        .stdin(Stdio::null());
    let said = well(&done(&mut cog));

    let (descriptors, namespace) = said.trim_end().rsplit_once('\n').unwrap();
    assert_eq!(descriptors, "0\n1\n2");
    let own = fs::read_link("/proc/self/ns/pid").unwrap();
    assert_ne!(Path::new(namespace), own);
}

/// `bwrap` runs outside the fence, while the program inside finds its own environment and
/// directory, with `PWD` as bubblewrap set it.
#[test]
fn bwrap_starts_from_the_root_with_no_environment_and_its_program_as_before() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let (work, gate) = (machine.directory("work"), machine.directory("gate"));
    let fence = raw(&["/"], &[text(&gate)]).to_string();
    let mut command = under(&machine, &fence, &work, &py(GATED, &[text(&gate)]));
    let held = command
        .envs(GIVEN)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let pid = held.id() as i32;

    let ended = || !controlled::runs(pid);
    starts_from_the_root(pid, ("bwrap", None), &gate, ended);

    let said = well(&held.wait_with_output().unwrap());
    let said = found_its_own(&said, &work);
    assert_eq!(said["env"]["PWD"], json!(work));
}

/// The program's standard input is the program's alone: whoever writes to it hears once the program
/// closed it, though it runs on, and the wrapper, `bwrap` and the relay with it.
#[test]
fn the_input_of_a_program_under_bwrap_is_its_alone() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let fence = raw(&["/"], &[]).to_string();
    let script = "read -r line; echo \"$line\"; exec </dev/null; echo closed; exec sleep 60";
    let mut held = under(&machine, &fence, &work, &["/bin/sh", "-c", script])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut input = held.stdin.take().unwrap();
    let mut said = BufReader::new(held.stdout.take().unwrap()).lines();
    input.write_all(b"typed\n").unwrap();
    assert_eq!(said.next().unwrap().unwrap(), "typed");
    assert_eq!(said.next().unwrap().unwrap(), "closed");

    let refused = input.write_all(b"more\n").unwrap_err();

    assert_eq!(refused.kind(), std::io::ErrorKind::BrokenPipe);
    held.kill().unwrap();
    held.wait().unwrap();
}

/// What the program inside tries, and says it could: each path it reads and writes, and a tunnel
/// through the proxy it was handed to a host the fence does not name.
const TRIES: &str = r#"
import json, os, socket, sys
work, outside, secret = sys.argv[1:4]
said = {}
def tried(name, act):
    try:
        act()
        said[name] = True
    except OSError:
        said[name] = False
tried("write scratch", lambda: open(os.path.join(work, "scratch", "made"), "w").close())
tried("write work", lambda: open(os.path.join(work, "made"), "w").close())
tried("read work", lambda: os.listdir(work))
tried("write outside", lambda: open(os.path.join(outside, "made"), "w").close())
tried("read outside", lambda: open(os.path.join(outside, "kept")).read())
tried("read secret", lambda: open(os.path.join(secret, "key")).read())
tried("write secret", lambda: open(os.path.join(secret, "new"), "w").close())
proxy = os.environ.get("HTTPS_PROXY", "")
port = int(proxy.rsplit(":", 1)[1]) if proxy else 0
def ask():
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(b"CONNECT example.com:443 HTTP/1.1\r\n\r\n")
        said["proxy said"] = sock.recv(12).decode()
tried("reach proxy", ask)
def direct():
    socket.create_connection(("1.1.1.1", 443), timeout=3).close()
tried("reach internet", direct)
print(json.dumps(said))
"#;

#[test]
fn a_program_under_bwrap_is_held_to_its_fence() {
    if !bubblewrapped(true) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let (secret, outside) = (
        machine.directory("work/secret"),
        machine.directory("outside"),
    );
    machine.directory("work/scratch");
    fs::write(secret.join("key"), "k").unwrap();
    fs::write(outside.join("kept"), "x").unwrap();
    // The workdir read and not written, so that `/tmp` -- where the test's own directories are --
    // is not written either.
    let rules = [(".", "read"), ("./scratch", "write"), ("./secret", "none")];
    let fence = drawn(&rules, false, &work, &["api.example.org"]).dumps();
    let argv = py(TRIES, &[text(&work), text(&outside), text(&secret)]);
    let mut command = under(&machine, &fence, &work, &argv);
    for name in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"] {
        command.env_remove(name).env_remove(name.to_lowercase());
    }

    let said: Value = serde_json::from_str(&well(&done(&mut command))).unwrap();

    let expected = json!({
        "write scratch": true, "write work": false, "read work": true, "write outside": false,
        "read outside": false, "read secret": false, "write secret": false, "reach proxy": true,
        "proxy said": "HTTP/1.1 403", "reach internet": false,
    });
    assert_eq!(said, expected);
    assert!(work.join("scratch/made").exists());
    assert!(!outside.join("made").exists());
}

#[test]
fn a_written_root_keeps_its_devices_under_bwrap() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    machine.directory("work/secret");
    // The carve-out is what sends a fence that writes `/` to a backend at all.
    let rules = [("/", "write"), ("./secret", "none")];
    let fence = drawn(&rules, true, &work, &[]).dumps();
    // A pseudo-terminal of its own, which is one of this machine's here, a line carried across it.
    let carries = "import os; m, s = os.openpty(); os.write(s, b'carried\\n'); \
                   print(os.read(m, 64).decode().strip())";
    let script = r#"echo x >/dev/null && head -c 4 /dev/urandom | wc -c && "$0" -I -c "$1""#;

    let argv = ["sh", "-c", script, python(), carries];
    let said = well(&done(&mut under(&machine, &fence, &work, &argv)));

    let words: Vec<&str> = said.split_whitespace().collect();
    assert_eq!(words, ["4", "carried"]);
}

#[test]
fn the_pseudo_terminals_under_bwrap_are_the_ones_its_program_opens() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let fence = drawn(&[(".", "write")], true, &work, &[]).dumps();
    let theirs = nix::pty::openpty(None, None).unwrap();
    let named = nix::unistd::ttyname(&theirs.slave).unwrap();

    let argv = py(TERMINALS, &[text(&named)]);
    let said = well(&done(&mut under(&machine, &fence, &work, &argv)));

    let (named, own) = said.trim().split_once(' ').unwrap();
    assert_ne!(named, "opened");
    assert_eq!(own, "carried");
}

#[test]
fn a_carve_out_that_is_not_there_is_refused_under_bwrap() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let rules = [("/", "read"), (".", "write"), ("./missing", "none")];
    let fence = drawn(&rules, true, &work, &[]).dumps();

    let said = done(&mut under(&machine, &fence, &work, &["true"]));

    assert_eq!(said.status.code(), Some(126), "{}", stderr(&said));
    assert!(stderr(&said).contains("not there"), "{}", stderr(&said));
}

// --- Humanize's own stores ------------------------------------------------------------------

#[test]
fn an_uncreatable_store_only_stops_a_fence_that_could_create_it() {
    if !bubblewrapped(false) {
        return;
    }
    let mut machine = Machine::new();
    let locked = machine.directory("locked");
    fs::set_permissions(&locked, fs::Permissions::from_mode(0o555)).unwrap();
    if fs::write(locked.join("made"), "").is_ok() {
        eprintln!("skipped: this user can write a directory of mode 0555");
        return;
    }
    machine.set("XDG_CACHE_HOME", locked.join("missing"));
    let work = machine.directory("work");
    let mut fence = raw(&["/"], &[]);

    // A read-only mount keeps the program from changing the parent's mode.
    let read = done(&mut under(&machine, &fence.to_string(), &work, &["true"]));
    assert!(read.status.success(), "{}", stderr(&read));
    // Whether the write is named outright or through a link: bubblewrap mounts it there.
    let linked = machine.dir.join("linked");
    symlink(&locked, &linked).unwrap();
    for granted in [&locked, &linked] {
        fence["write"] = json!([granted]);
        let refused = done(&mut under(&machine, &fence.to_string(), &work, &["true"]));
        let why = stderr(&refused);
        assert_eq!(
            refused.status.code(),
            Some(126),
            "{}: {why}",
            granted.display()
        );
        assert!(why.contains(text(&locked.join("missing/hmz"))), "{why}");
        assert!(!locked.join("missing").exists());
    }
}

/// A link that a grant names leads where bubblewrap mounts it: into a store, the fence refuses.
/// One a fenced program could have made, as one in a temporary directory is, is not granted at
/// all: the fence comes up, and the store stays out of reach.
#[test]
fn a_read_through_a_link_into_a_store_is_refused_or_not_granted() {
    if !bubblewrapped(false) {
        return;
    }
    let machine = Machine::new();
    let store = machine.directory("home/.local/share/hmz");
    let other = machine.directory("home/.local/share/hmz/providers/other");
    let secret = other.join("auth.json");
    fs::write(&secret, "other").unwrap();
    let work = machine.directory("work");
    for into in [&store, &other] {
        let reads = |held: &tempfile::TempDir, argv: &[&str]| {
            let report = held.path().join("report");
            symlink(into, &report).unwrap();
            let fence = raw(&["/", text(&report)], &[]).to_string();
            done(&mut under(&machine, &fence, &work, argv))
        };
        // Where no fenced program could have made it: in no directory the fence writes, nor in a
        // temporary one.
        let elsewhere = tempfile::tempdir_in("/dev/shm").unwrap();
        let refused = reads(&elsewhere, &["true"]);
        let why = stderr(&refused);
        assert_eq!(refused.status.code(), Some(126), "{why}");
        assert!(
            why.contains("cannot grant a private Humanize store"),
            "{why}"
        );

        let planted = tempfile::tempdir().unwrap();
        let hidden = reads(&planted, &["cat", text(&secret)]);
        let why = stderr(&hidden);
        assert_eq!(hidden.status.code(), Some(1), "{why}");
        assert!(why.contains(text(&secret)), "{why}");
        assert_eq!(stdout(&hidden), "");
    }
}

/// Bubblewrap pins the directory that a link the fence writes leads to. A link in a temporary
/// directory is refused before that: a fenced program could have made it.
#[test]
fn a_write_through_a_link_cannot_move_a_store_aside() {
    if !bubblewrapped(false) {
        return;
    }
    // In a temporary directory, and in none.
    for mut machine in [Machine::new(), Machine::apart()] {
        let parent = machine.directory("parent");
        let flow = parent.join(".cache/hmz/archives/digest/flow.py");
        fs::create_dir_all(flow.parent().unwrap()).unwrap();
        fs::write(&flow, "original").unwrap();
        machine.set("XDG_CACHE_HOME", parent.join(".cache"));
        let scratch = machine.dir.join("scratch");
        symlink(&parent, &scratch).unwrap();
        let fence = raw(&["/"], &[text(&scratch)]).to_string();
        let planted = r#"mv "$1/.cache" "$1/aside" && mkdir -p "${2%/*}" && echo x >"$2""#;

        let argv = ["sh", "-c", planted, "sh", text(&parent), text(&flow)];
        let said = done(&mut under(&machine, &fence, &machine.dir, &argv));

        // Started and `mv` refused, the directory being a mount point; or refused outright.
        let why = stderr(&said);
        if said.status.code() != Some(1) {
            assert_eq!(said.status.code(), Some(126), "{why}");
            let link = "a link where a fenced program could have made one";
            assert!(why.contains(link), "{why}");
        }
        assert_eq!(fs::read_to_string(&flow).unwrap(), "original");
        assert!(!parent.join("aside").exists());
    }
}

/// A temporary directory beneath what the fence writes stays at its name, as a store does.
#[test]
fn what_holds_the_shared_ssh_connections_cannot_be_moved_aside() {
    if !bubblewrapped(false) {
        return;
    }
    let mut machine = Machine::new();
    let (parent, temporary) = (
        machine.directory("parent"),
        machine.directory("parent/temporary"),
    );
    machine.set("TMPDIR", &temporary);
    let fence = raw(&["/"], &[text(&parent)]).to_string();

    let aside = parent.join("aside");
    let argv = ["mv", text(&temporary), text(&aside)];
    let said = done(&mut under(&machine, &fence, &machine.dir, &argv));

    assert_eq!(said.status.code(), Some(1), "{}", stderr(&said));
    assert!(!aside.exists());
    let masters = format!("hmz-ssh-{}", nix::unistd::getuid());
    assert!(temporary.join(masters).is_dir());
}

// --- a cut network --------------------------------------------------------------------------

/// A port nothing listens on, a moment ago.
fn free() -> u16 {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.local_addr().unwrap().port()
}

/// What `caller` is answered `ping` with, to its end.
fn echoed(mut caller: TcpStream) -> std::io::Result<Vec<u8>> {
    caller.set_read_timeout(Some(Duration::from_secs(10)))?;
    caller.write_all(b"ping")?;
    caller.shutdown(Shutdown::Write)?;
    let mut said = Vec::new();
    caller.read_to_end(&mut said)?;
    Ok(said)
}

/// A program that echoes one connection of the listener `s`.
const ECHO: &str = "c, _ = s.accept(); c.sendall(c.recv(4)); c.close()\n";

/// A program fenced by bubblewrap with its network cut, which listens at a port with `s` and then
/// does what `serve` says; that port; and the first connection to it, made as soon as anything
/// listens there. The bridge outside is up as soon as the wrapper is, and waits for the inside.
fn listening(machine: &Machine, serve: &str) -> (Held, u16, TcpStream) {
    let work = machine.directory("work");
    // The port was free a moment ago: where another process takes it before the wrapper binds it
    // outside, the wrapper says so and ends, and another is tried.
    for _ in 0..20 {
        let port = free();
        let program = format!(
            "import socket\n\
             s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n\
             s.bind(('127.0.0.1', {port})); s.listen()\n{serve}"
        );
        let mut command = under(machine, &listens(&work, port), &work, &py(&program, &[]));
        let mut held = Held(command.stderr(Stdio::piped()).spawn().unwrap());
        let caller = (0..300).find_map(|_| {
            let wait = Duration::from_millis(100);
            match TcpStream::connect(("127.0.0.1", port)) {
                Ok(caller) => Some(Some(caller)),
                Err(_) => held.ends(wait).map(|_| None),
            }
        });
        let caller = caller.expect("nothing listened at the port outside");
        let Some(ended) = held.ends(Duration::from_secs(1)) else {
            return (held, port, caller.unwrap());
        };
        let why = held.why();
        assert_eq!(ended.code(), Some(126), "{why}");
        assert!(why.contains("Address already in use"), "{why}");
    }
    panic!("every port was taken before the wrapper bound it");
}

/// The fence of a program that reads `work`, with its network cut, and listens at `port`.
fn listens(work: &Path, port: u16) -> String {
    drawn(&[(".", "read")], false, work, &[])
        .granting(&[], &[], &[], &[port])
        .dumps()
}

/// As a CLI that serves itself to its driver (kimi's daemon) is, under bubblewrap.
#[test]
fn a_port_the_program_listens_on_is_reached_past_a_cut_network() {
    if !bubblewrapped(true) {
        return;
    }
    let machine = Machine::new();
    let (mut held, _, caller) = listening(&machine, ECHO);

    let answered = echoed(caller);

    let ended = held.ends(Duration::from_secs(30));
    drop(held.0.kill());
    let why = held.why();
    assert_eq!(answered.unwrap(), b"ping", "{why}");
    assert_eq!(ended.and_then(|one| one.code()), Some(0), "{why}");
}

/// A stop that comes while the program's last words wait for a slow caller: the wrapper ends with
/// the program's own status, and takes along the directories it made.
#[test]
fn a_wrapper_told_to_stop_after_its_program_keeps_the_status_and_leaves_nothing() {
    if !bubblewrapped(true) {
        return;
    }
    // Says as much as every buffer on the way holds, to a caller that reads none of it.
    let serve = r#"
import time
c, _ = s.accept(); c.recv(4); c.setblocking(False); quiet = 0
while quiet < 10:
    try: c.send(b"x" * 65536); quiet = 0
    except BlockingIOError: quiet += 1; time.sleep(0.05)
raise SystemExit(3)
"#;
    for told in [libc::SIGTERM, libc::SIGINT] {
        let mut machine = Machine::new();
        // Short enough for a socket's name.
        let made = machine.directory("d");
        machine.set("TMPDIR", &made);
        let (mut held, _, mut caller) = listening(&machine, serve);
        caller
            .set_read_timeout(Some(Duration::from_secs(60)))
            .unwrap();
        caller.write_all(b"ping").unwrap();
        let mut first = [0];
        assert_eq!(caller.peek(&mut first).unwrap(), 1);
        assert_eq!(&first, b"x");
        // Once `bwrap` has gone, the wrapper still has the last words to pass on.
        let pid = held.0.id();
        let children = PathBuf::from(format!("/proc/{pid}/task/{pid}/children"));
        let gone = || fs::read_to_string(&children).unwrap_or_default().is_empty();
        assert!(comes(gone), "bwrap goes on");

        // SAFETY: a plain system call, of a child that is not collected yet.
        unsafe { libc::kill(pid as i32, told) };

        let ended = held.ends(Duration::from_secs(30));
        drop(held.0.kill());
        let code = ended.and_then(|one| one.code());
        assert_eq!(code, Some(3), "{told}: {}", held.why());
        let left: Vec<_> = fs::read_dir(&made)
            .unwrap()
            .map(|one| one.unwrap().file_name().into_string().unwrap())
            .filter(|one| one.starts_with("hmz."))
            .collect();
        assert!(left.is_empty(), "{left:?}");
    }
}

/// The program can change every name in the directory that the relay carries loopback through.
/// None that it points at a socket its fence keeps from it -- among them the name each connection
/// to its port was once dialled through outside -- is followed by the wrapper outside the wall;
/// and the program holds no descriptor but its standard streams.
#[test]
fn a_name_the_program_changes_beside_the_relay_sends_the_wrapper_nowhere() {
    if !bubblewrapped(true) {
        return;
    }
    const PLANTS: &str = r#"
import os, socket, sys
beyond, port = sys.argv[1], int(sys.argv[2])
said = open("/proc/1/cmdline", "rb").read().split(b"\0")
through = said[said.index(b"--relay") + 1].decode()
for name in {*os.listdir(through), f"in-{port}.sock"}:
    at = os.path.join(through, name)
    if os.path.lexists(at): os.unlink(at)
    os.symlink(beyond, at)
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port)); s.listen()
print("planted", flush=True)
c, _ = s.accept(); c.sendall(c.recv(4)); c.close()
"#;
    let machine = Machine::new();
    let work = machine.directory("work");
    // A socket outside the fence, which holds on to whatever reaches it.
    let beyond = machine.directory("d").join("s");
    let decoy = UnixListener::bind(&beyond).unwrap();
    decoy.set_nonblocking(true).unwrap();
    let port = free();
    let mut argv = ["/bin/sh", "-ec", r#"ls -1 /proc/$$/fd; exec "$@""#, "sh"]
        .map(str::to_owned)
        .to_vec();
    argv.extend(py(PLANTS, &[text(&beyond), &port.to_string()]));
    let mut command = under(&machine, &listens(&work, port), &work, &argv);
    command.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut held = Held(command.spawn().unwrap());

    let out = BufReader::new(held.0.stdout.take().unwrap());
    let mut lines: Vec<String> = Vec::new();
    for line in out.lines().map(Result::unwrap) {
        lines.push(line);
        if lines.last().is_some_and(|one| one == "planted") {
            break;
        }
    }
    if lines.last().is_none_or(|one| one != "planted") {
        drop(held.0.kill());
        panic!("it never planted: {}", held.why());
    }
    assert_eq!(lines, ["0", "1", "2", "planted"]);
    let answered = TcpStream::connect(("127.0.0.1", port)).and_then(echoed);
    let ended = held.ends(Duration::from_secs(30));

    let reached: std::io::Result<(UnixStream, _)> = decoy.accept();
    let nobody = std::io::ErrorKind::WouldBlock;
    assert_eq!(reached.unwrap_err().kind(), nobody);
    assert_eq!(answered.unwrap(), b"ping");
    drop(held.0.kill());
    let code = ended.and_then(|one| one.code());
    assert_eq!(code, Some(0), "{}", held.why());
}

/// The relay the program is started beneath is no place for it to outlive the wrapper.
#[test]
fn a_program_past_a_cut_network_goes_when_its_wrapper_is_killed() {
    if !bubblewrapped(true) {
        return;
    }
    let machine = Machine::new();
    let work = machine.directory("work");
    let fence = drawn(&[(".", "read")], false, &work, &[]).dumps();
    let stays = "import time\nprint('ready', flush=True)\ntime.sleep(120)\n";
    let mut command = under(&machine, &fence, &work, &py(stays, &[]));
    let mut held = Held(command.stdout(Stdio::piped()).spawn().unwrap());
    // A process's number inside the fence says nothing here. Its open output tells that it lives.
    let mut out = BufReader::new(held.0.stdout.take().unwrap());
    let mut line = String::new();
    out.read_line(&mut line).unwrap();
    assert_eq!(line, "ready\n");

    held.0.kill().unwrap();
    held.0.wait().unwrap();

    // The output ends once nothing that held it is left: the program among them.
    let ready = nix::poll::PollFd::new(
        std::os::fd::AsFd::as_fd(out.get_ref()),
        nix::poll::PollFlags::POLLIN,
    );
    let told = nix::poll::poll(&mut [ready], nix::poll::PollTimeout::from(30_000u16)).unwrap();
    assert_eq!(told, 1, "the program outlived its wrapper");
    line.clear();
    assert_eq!(out.read_to_string(&mut line).unwrap(), 0, "{line}");
}

// --- started by root ------------------------------------------------------------------------

/// What runs a program as uid 0 in a user namespace of its own: root, as a container's is.
fn as_root(program: &str) -> Command {
    let mut command = Command::new("unshare");
    command.args(["--map-root-user", program]);
    command
}

/// Whether anything here can be root in a user namespace of its own: only where an ordinary user
/// may make one, as where a Landlock fence gets a devpts of its own.
fn rooted() -> bool {
    let able = fenced::starts(&mut as_root("true"));
    let required = common::required_terminals() == Some(common::LandlockTerminals::Own);
    assert!(able || !required, "no user namespace to be root in");
    if !able {
        eprintln!("skipped: this machine lends no user namespace to be root in");
    }
    able
}

/// Bubblewrap makes no user namespace for a caller of uid 0, and keeps it every capability it is
/// not told to drop.
#[test]
fn a_program_fenced_by_root_holds_no_capabilities() {
    if !rooted() || !bubblewrapped(false) {
        return;
    }
    // Bubblewrap run by root may leave a program its capabilities, as where a seccomp profile
    // refuses `capset`. It is asked itself; where it leaves none, coganchor has to say it can.
    let capless = "import sys; sys.exit(any(line.startswith('CapEff:') and int(line.split()[1], 16)\
                    for line in open('/proc/self/status')))";
    let mut asked = as_root("bwrap");
    asked.args(fenced::probed(false)).args(py(capless, &[]));
    if !fenced::starts(&mut asked) {
        return fenced::unfenced("bwrap", "bubblewrap run by root leaves its capabilities");
    }
    let able = fenced::able(as_root(BIN), "bwrap", None);
    assert_eq!(able["fs"], true, "{able}");

    // `/` read and no device granted: bubblewrap before 0.5 cannot mount one over the root's.
    let fence = raw(&["/"], &[]).to_string();
    let says = "import os; print(os.getuid()); print(open('/proc/self/status').read())";
    let said = well(&done(&mut wraps(
        as_root(BIN),
        &fence,
        "bwrap",
        &py(says, &[]),
    )));

    assert!(said.starts_with("0\n"), "{said}");
    for one in ["CapEff", "CapPrm", "CapInh", "CapAmb"] {
        let held = said
            .lines()
            .find_map(|line| line.strip_prefix(one)?.strip_prefix(':'));
        let held = u64::from_str_radix(held.unwrap().trim(), 16).unwrap();
        assert_eq!(held, 0, "{one}");
    }
}

/// Bubblewrap goes on with root's capabilities where dropping them is refused: the relay then
/// starts nothing, and says why on its report. Root in a user namespace, which holds every
/// capability there, stands in for it.
#[test]
fn the_relay_starts_nothing_while_it_holds_a_capability() {
    use std::os::unix::process::CommandExt as _;

    if !rooted() {
        return;
    }
    let (mut heard, report) = std::io::pipe().unwrap();
    let writing = report.as_raw_fd();
    let mut command = as_root(BIN);
    command
        .args(["internal", "fence", "--report", "100", "--relay", "--"])
        .args(["sh", "-c", "echo started"]);
    // SAFETY: only dup2, which is async-signal-safe, runs between the fork and the exec.
    unsafe {
        command.pre_exec(move || match libc::dup2(writing, 100) {
            -1 => Err(std::io::Error::last_os_error()),
            _ => Ok(()),
        });
    }
    let said: Output = done(&mut command);
    drop(report);
    let mut why = String::new();
    heard.read_to_string(&mut why).unwrap();

    assert_eq!(said.status.code(), Some(126), "{}", stderr(&said));
    assert_eq!(stdout(&said), "");
    assert!(why.contains("the fence's capabilities"), "{why}");
}
