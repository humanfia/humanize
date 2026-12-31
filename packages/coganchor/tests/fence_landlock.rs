//! A fence put up with Landlock, around a real program, by `coganchor internal fence`.
//!
//! Where this kernel's Landlock holds paths, a program is run under `--sandbox=landlock` and its
//! pseudo-terminals are its fence's own: a `devpts` of the fence's own where this machine lets an
//! ordinary user make a user and mount namespace and mount one in it, and none where it does not,
//! which coganchor then says. Both are asked of the kernel here, not of coganchor, so that a fault
//! in what coganchor makes of them fails these tests rather than skipping them; CI says which of
//! the two each of its runs is to find (`HMZ_LANDLOCK_TERMINALS`). The terminal it was started on
//! it opens again either way, and a filesystem that this machine mounts once the program has
//! started reaches it, as an automounter's does.
#![cfg(target_os = "linux")]

use std::fs::File;
use std::io::Read as _;
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::{Command, Stdio};

use coganchor::fence::Fence;
use common::{LandlockTerminals, landlock_runs, required_terminals};
use controlled::{BIN, Machine, py};
use fenced::{TERMINALS, able, done, drawn, starts, stderr, stdout};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;
#[path = "common/fenced.rs"]
mod fenced;

/// What `coganchor` is not asked: a user and mount namespace of its own, the user's own uid and
/// gid mapped, as its child makes one. What follows it is run in there.
const NAMESPACED: &str = r#"
import ctypes, os, subprocess, sys, time
libc = ctypes.CDLL(None, use_errno=True)
def mount(source, at, kind, flags, how=None):
    if libc.mount(source, at.encode(), kind, flags, how):
        raise OSError(ctypes.get_errno(), "mount " + at)
def made(mounts):
    uid, gid = os.geteuid(), os.getegid()
    try:
        os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
        for name, line in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"),
                           ("gid_map", f"{gid} {gid} 1")):
            with open(f"/proc/self/{name}", "w") as held:
                held.write(line)
        mounts()
    except OSError:
        sys.exit(77)
"#;

/// What [`NAMESPACED`] exits with where it can make no such namespace.
const UNBOUND: i32 = 77;

/// Mounts a `devpts` of its own.
const SEATED: &str = r#"
made(lambda: mount(b"devpts", "/dev/pts", b"devpts", 0, b"newinstance,ptmxmode=0666,mode=620"))
"#;

/// Binds this machine's `/dev/pts` at the path given too, as a chroot's `--rbind /dev` does, and
/// runs the rest of its command line.
const BOUND: &str = r#"
made(lambda: mount(b"/dev/pts", sys.argv[1], None, 4096 | 16384))  # MS_BIND | MS_REC
os.execv(sys.argv[2], sys.argv[2:])
"#;

/// Mounts a shared tmpfs at the path given and runs the rest of its command line; once the program
/// has made `ready` in the working directory, mounts another tmpfs holding `marker` at `auto`
/// beneath the first, as an automounter mounts a filesystem when a path is first used, and makes
/// `go`. Exits as the command did.
const MOUNTED_LATER: &str = r#"
shared, auto = sys.argv[1], os.path.join(sys.argv[1], "auto")
def mounts():
    mount(None, "/", None, 16384 | 262144)  # MS_REC | MS_PRIVATE
    mount(b"tmpfs", shared, b"tmpfs", 0)
    mount(None, shared, None, 1048576)  # MS_SHARED
made(mounts)
os.mkdir(auto)
fenced = subprocess.Popen(sys.argv[2:])
while not os.path.exists("ready") and fenced.poll() is None:
    time.sleep(0.02)
if fenced.poll() is None:
    mount(b"tmpfs", auto, b"tmpfs", 0)
    with open(os.path.join(auto, "marker"), "w") as marker:
        marker.write("mounted later")
    open("go", "w").close()
sys.exit(fenced.wait())
"#;

/// What the program inside does about a filesystem mounted after it started: makes `ready`, waits
/// for `go`, and says what `marker` in `auto` beneath the directory it is given holds, or the
/// error it met.
const LATER: &str = r#"
import errno, os, sys, time
open("ready", "w").close()
deadline = time.monotonic() + 30
while not os.path.exists("go") and time.monotonic() < deadline:
    time.sleep(0.02)
try:
    with open(os.path.join(sys.argv[1], "auto", "marker")) as marker:
        print(marker.read())
except OSError as e:
    print(errno.errorcode[e.errno])
"#;

/// What the program inside does with the terminal it was started on: opens it again, through its
/// descriptor and through `/dev/stderr`, as `tee /dev/stderr` does, and writes down what came of
/// each.
const SEAT: &str = r#"
import errno, os
def tried(path, flags):
    try:
        os.close(os.open(path, flags | os.O_NOCTTY))
        return "opened"
    except OSError as e:
        return errno.errorcode[e.errno]
with open("seat", "w") as said:
    said.write(tried("/proc/self/fd/0", os.O_RDWR) + " " + tried("/dev/stderr", os.O_WRONLY))
"#;

/// What runs `rest` of [`NAMESPACED`] with these arguments, and then `line`.
fn namespaced(rest: &str, args: &[&str], line: Vec<String>) -> Vec<String> {
    let mut whole = py(&format!("{NAMESPACED}{rest}"), args);
    whole.extend(line);
    whole
}

fn command(line: &[String]) -> Command {
    let mut command = Command::new(&line[0]);
    command.args(&line[1..]);
    command
}

/// Whether a Landlock fence here holds pseudo-terminals of its own, as the kernel says; None where
/// this kernel's Landlock holds no paths at all, which CI's do.
fn seated() -> Option<bool> {
    // `landlock_create_ruleset`, asked for its ABI: below 3 a file that may only be read can still
    // be emptied.
    // SAFETY: a plain system call, given no memory.
    let abi = unsafe {
        libc::syscall(
            libc::SYS_landlock_create_ruleset,
            std::ptr::null::<u8>(),
            0usize,
            1u32,
        )
    };
    if !landlock_runs(abi >= 3) {
        return None;
    }
    let seated = starts(&mut command(&namespaced(SEATED, &[], Vec::new())));
    if let Some(required) = required_terminals() {
        assert_eq!(seated, required == LandlockTerminals::Own);
    }
    Some(seated)
}

/// A fence drawn from rules, which writes the pseudo-terminal devices, and reads `coganchor`.
fn fence(work: &Path, access: &str) -> Fence {
    drawn(&[(".", access)], true, work, &[]).granting(&[BIN.to_owned()], &[], &[], &[])
}

/// `line` inside `fence` under Landlock.
fn walled(fence: &Fence, line: Vec<String>) -> Vec<String> {
    let mut whole = vec![
        BIN.to_owned(),
        "internal".to_owned(),
        "fence".to_owned(),
        format!("--policy={}", fence.dumps()),
        "--sandbox=landlock".to_owned(),
        "--".to_owned(),
    ];
    whole.extend(line);
    whole
}

/// `line`, run on `machine` in `work` and in a session of its own.
fn there(machine: &Machine, work: &Path, line: &[String]) -> Command {
    let mut command = machine.command(&line[0]);
    command
        .args(&line[1..])
        .current_dir(work)
        .stdin(Stdio::null());
    // SAFETY: setsid is async-signal-safe.
    unsafe {
        command.pre_exec(|| {
            nix::unistd::setsid()?;
            Ok(())
        });
    }
    command
}

/// What a program says of a pseudo-terminal made here and of its own, where `wraps` makes the line
/// it is run by of its own. The one made here is named in `/dev/pts`, or in `bound` where that is
/// bound there. None where no namespace can be made.
fn terminals(
    machine: &Machine,
    work: &Path,
    bound: Option<&Path>,
    wraps: impl Fn(Vec<String>) -> Vec<String>,
) -> Option<(String, String)> {
    let theirs = nix::pty::openpty(None, None).unwrap();
    let mut named = nix::unistd::ttyname(&theirs.slave).unwrap();
    if let Some(bound) = bound {
        named = bound.join(named.file_name().unwrap());
    }
    let line = wraps(py(TERMINALS, &[named.to_str().unwrap()]));
    let said = done(&mut there(machine, work, &line));
    if said.status.code() == Some(UNBOUND) {
        unbound();
        return None;
    }
    let said = fenced::well(&said);
    let (opened, own) = said.trim().split_once(' ').unwrap();
    Some((opened.to_owned(), own.to_owned()))
}

/// No namespace can be made, which CI holds back in one of its runs alone.
fn unbound() {
    assert_ne!(required_terminals(), Some(LandlockTerminals::Own));
    eprintln!("skipped: no user and mount namespace an ordinary user may make here");
}

/// What a program inside `fence` says of opening again the terminal it was started on. One made
/// here stands for the one a person starts a program on: the program's three standard streams.
fn reopened(machine: &Machine, work: &Path, fence: &Fence) -> String {
    let theirs = nix::pty::openpty(None, None).unwrap();
    let line = walled(fence, py(SEAT, &[]));
    let mut command = there(machine, work, &line);
    let slave = || Stdio::from(theirs.slave.try_clone().unwrap());
    let status = command
        .stdin(slave())
        .stdout(slave())
        .stderr(slave())
        .status()
        .unwrap();
    if !status.success() {
        drop(command);
        drop(theirs.slave);
        let mut shown = Vec::new();
        // An end that everybody has closed fails rather than ends.
        let _ = File::from(theirs.master).read_to_end(&mut shown);
        panic!("{status}: {}", String::from_utf8_lossy(&shown));
    }
    std::fs::read_to_string(work.join("seat")).unwrap()
}

#[test]
fn the_pseudo_terminals_under_landlock_are_the_fences_own() {
    let Some(seated) = seated() else { return };
    let machine = Machine::apart();
    let work = machine.directory("work");
    let fence = fence(&work, "write");
    let policy = fence.dumps();
    let said = able(machine.command(BIN), "landlock", Some(&policy));
    assert_eq!(said["backend"], "landlock", "{said}");
    // Said where, and only where, the fence's program gets none.
    assert_eq!(said.get("terminals").is_some(), !seated, "{said}");
    // Left to choose: Landlock where it gives the fence its own; else bubblewrap where it puts the
    // fence up; else Landlock without them.
    let chose = able(machine.command(BIN), "auto", Some(&policy));
    let mut bwrap = Command::new("bwrap");
    bwrap.args(["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]);
    bwrap.args(["--unshare-pid", "--cap-drop", "ALL", "--", "true"]);
    let landlocked = seated || !starts(&mut bwrap);
    let backend = if landlocked { "landlock" } else { "bwrap" };
    assert_eq!(chose["backend"], backend, "{chose}");
    let without = landlocked && !seated;
    assert_eq!(chose.get("terminals").is_some(), without, "{chose}");

    let found = terminals(&machine, &work, None, |line| walled(&fence, line));

    let (named, own) = found.unwrap();
    assert_ne!(named, "opened");
    assert_eq!(own == "carried", seated, "{own}");
    // The terminal it was started on it opens again, whatever this machine lends.
    assert_eq!(reopened(&machine, &work, &fence), "opened opened");
}

#[test]
fn a_fence_inside_a_landlock_fence_keeps_its_pseudo_terminals() {
    let Some(seated) = seated() else { return };
    let machine = Machine::new();
    let work = machine.directory("work");
    // The workdir only read, so that neither fence carves anything out: the inner one could not
    // list what the outer one took apart to hold it.
    let fence = fence(&work, "read");

    let twice = |line| walled(&fence, walled(&fence, line));
    let (named, own) = terminals(&machine, &work, None, twice).unwrap();

    assert_ne!(named, "opened");
    assert_eq!(own == "carried", seated, "{own}");
}

#[test]
fn a_devpts_mounted_elsewhere_is_carved_out_of_a_landlock_fence() {
    if seated().is_none() {
        return;
    }
    let machine = Machine::apart();
    let (work, bound) = (machine.directory("work"), machine.directory("work/chroot"));
    let fence = fence(&work, "write");

    let within = |line| namespaced(BOUND, &[bound.to_str().unwrap()], walled(&fence, line));
    if let Some((named, _)) = terminals(&machine, &work, Some(&bound), within) {
        assert_ne!(named, "opened");
    }
}

#[test]
fn a_filesystem_mounted_after_launch_reaches_a_landlock_fence() {
    if seated().is_none() {
        return;
    }
    let machine = Machine::apart();
    let (work, shared) = (machine.directory("work"), machine.directory("work/shared"));
    let shared = shared.to_str().unwrap();
    let reader = walled(&fence(&work, "write"), py(LATER, &[shared]));

    let line = namespaced(MOUNTED_LATER, &[shared], reader);
    let said = done(&mut there(&machine, &work, &line));

    if said.status.code() == Some(UNBOUND) {
        return unbound();
    }
    assert!(said.status.success(), "{}", stderr(&said));
    assert_eq!(stdout(&said).trim(), "mounted later");
}
