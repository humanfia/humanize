//! `coganchor internal fence` run for real on Linux: what a fenced program may write, the
//! statuses the wrapper exits with, and the socket and listen filters answered from outside.
//! Skipped where Landlock cannot hold paths, before ABI 3 (or, for the network, ABI 4 and
//! user notifications).
#![cfg(target_os = "linux")]

use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::process::{Command, Output};

use coganchor::fence::{landlock, loopback, netfilter};

#[path = "common/alone.rs"]
mod alone;
mod common;

fn fence(policy: &str, argv: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "fence", &format!("--policy={policy}"), "--"])
        .args(argv)
        .output()
        .expect("coganchor runs")
}

fn policy(write: &str) -> String {
    format!(
        r#"{{"read":["/"],"write":["{write}"],"online":true,"hosts":[],"tmp":"","drawn":[],"listen":[]}}"#
    )
}

fn stderr(done: &Output) -> String {
    String::from_utf8_lossy(&done.stderr).into_owned()
}

#[test]
fn a_fenced_program_writes_only_what_the_fence_writes() {
    if !landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (inside, outside) = (root.join("x"), root.join("y"));
    std::fs::create_dir(&inside).unwrap();
    std::fs::create_dir(&outside).unwrap();
    let script = format!(
        "touch {}/ok && echo ok; touch {}/no 2>&1; echo $TMPDIR",
        inside.display(),
        outside.display()
    );
    let done = fence(&policy(&inside.to_string_lossy()), &["sh", "-c", &script]);
    let said = String::from_utf8_lossy(&done.stdout);
    assert!(done.status.success(), "{}", stderr(&done));
    assert!(said.starts_with("ok\n"), "{said}");
    assert!(said.contains("Permission denied"), "{said}");
    assert!(inside.join("ok").exists());
    assert!(!outside.join("no").exists());
    // The scratch was made for the one run, and is gone.
    let scratch = said.lines().last().unwrap();
    assert!(scratch.contains("hmz."), "{scratch}");
    assert!(!std::path::Path::new(scratch).exists());
}

#[test]
fn statuses_are_the_programs_or_the_wrappers_own() {
    if !landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let open = policy("/");
    assert_eq!(fence(&open, &["sh", "-c", "exit 7"]).status.code(), Some(7));
    assert_eq!(
        fence(&open, &["sh", "-c", "kill -TERM $$"]).status.code(),
        Some(128 + 15)
    );
    let missing = fence(&open, &["/no/such/program"]);
    assert_eq!(missing.status.code(), Some(127));
    assert!(
        stderr(&missing).starts_with("hmz internal fence: cannot run /no/such/program: "),
        "{}",
        stderr(&missing)
    );
    let bad = fence(r#"{"nope":1}"#, &["true"]);
    assert_eq!(bad.status.code(), Some(126));
    assert_eq!(stderr(&bad), "hmz internal fence: not a fence's: nope\n");
}

/// What `--fenced-fd` says, and how the program ran: the program run as `internal fence --policy`
/// put up by `sandbox`, with `--fenced-fd=3`, its descriptor 3 a pipe read here to its end, and
/// the variables `env` set; `coganchor` itself run by `command`.
fn reported_by(
    mut command: Command,
    policy: &str,
    sandbox: &str,
    env: &[(&str, &str)],
    argv: &[&str],
) -> (String, Output) {
    use std::io::Read as _;
    use std::os::unix::process::CommandExt as _;

    // Close-on-exec at both ends, so that no program another test starts meanwhile holds one;
    // the child takes its own copy of the writing end as its descriptor 3.
    let (read, write) = nix::unistd::pipe2(nix::fcntl::OFlag::O_CLOEXEC).unwrap();
    let writing = write.as_raw_fd();
    command
        .args([
            "internal",
            "fence",
            &format!("--policy={policy}"),
            &format!("--sandbox={sandbox}"),
            "--fenced-fd=3",
            "--",
        ])
        .args(argv);
    command.envs(env.iter().copied());
    // SAFETY: only dup2, which is async-signal-safe, runs between the fork and the exec.
    unsafe {
        command.pre_exec(move || {
            if libc::dup2(writing, 3) == -1 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let child = command
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .expect("coganchor runs");
    drop(write);
    let mut said = String::new();
    std::fs::File::from(read).read_to_string(&mut said).unwrap();
    (said, child.wait_with_output().unwrap())
}

/// [`reported_by`] `coganchor` run as it is.
fn reported(policy: &str, sandbox: &str, env: &[(&str, &str)], argv: &[&str]) -> (String, Output) {
    let command = Command::new(env!("CARGO_BIN_EXE_coganchor"));
    reported_by(command, policy, sandbox, env, argv)
}

/// The backend that can hold paths here, Landlock first: what `internal able` says of each.
fn holding() -> Option<&'static str> {
    if landlock::able().fs {
        return Some("landlock");
    }
    let able = Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "able", "--sandbox=bwrap"])
        .output()
        .ok()?;
    let able: serde_json::Value = serde_json::from_slice(&able.stdout).ok()?;
    (able["fs"] == true).then_some("bwrap")
}

#[test]
fn what_put_the_fence_up_is_said_before_the_program_runs_and_never_by_it() {
    let Some(sandbox) = holding() else {
        eprintln!("skipped: neither Landlock nor bubblewrap can hold paths here");
        return;
    };
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let inside = std::fs::canonicalize(dir.path()).unwrap();
    // The program writes to the descriptor it would hold, were it handed down.
    let program = ["sh", "-c", "echo leaked >&3; echo ran"];
    let walled = policy(&inside.to_string_lossy());
    let (said, done) = reported(&walled, sandbox, &[], &program);
    assert_eq!(said, format!("{sandbox}\n"), "{}", stderr(&done));
    assert_eq!(String::from_utf8_lossy(&done.stdout), "ran\n");
    // A fence that holds nothing: the program as it is, said so.
    let (said, done) = reported(&policy("/"), sandbox, &[], &program);
    assert_eq!(said, "open\n", "{}", stderr(&done));
    assert_eq!(String::from_utf8_lossy(&done.stdout), "ran\n");
    // No fence put up, nothing said, its backend chosen or not: the status says why.
    let (said, done) = reported(r#"{"nope":1}"#, sandbox, &[], &program);
    assert_eq!(said, "");
    assert_eq!(done.status.code(), Some(126));
    assert!(done.stdout.is_empty());
    let (said, done) = reported(&walled, sandbox, &[("TMPDIR", "/dev/null")], &program);
    assert_eq!(said, "", "{}", stderr(&done));
    assert_eq!(done.status.code(), Some(126));
    assert!(done.stdout.is_empty());
}

/// A bubblewrap that fails inside, once it has said it started what runs there -- a mount it
/// cannot make -- puts no fence up: nothing is said, and the program never runs.
#[cfg(target_os = "linux")]
#[test]
fn a_bubblewrap_failing_inside_says_nothing_of_its_fence() {
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let inside = std::fs::canonicalize(dir.path()).unwrap();
    // A mount it cannot make, for the program's fence alone: the one it is told to say what it
    // started on.
    let failing = "case \" $* \" in *\" --info-fd \"*) exec \"$REAL\" --ro-bind \
                   /nonexistent-hmz-fenced /mnt \"$@\";; esac\nexec \"$REAL\" \"$@\"\n";
    let coganchor = std::path::Path::new(env!("CARGO_BIN_EXE_coganchor"));
    let Some(mut wrapper) = coganchor::fence::bubblewrap::program()
        .ok()
        .and_then(|real| common::bwrap_stood_in(&inside, failing, &real, coganchor))
    else {
        eprintln!("skipped: bubblewrap cannot hold paths here");
        return;
    };
    wrapper.arg(coganchor);
    let (said, done) = reported_by(
        wrapper,
        &policy(&inside.to_string_lossy()),
        "bwrap",
        &[],
        &["sh", "-c", "echo ran"],
    );
    assert_eq!(said, "", "{}", stderr(&done));
    assert!(
        done.stdout.is_empty(),
        "{}",
        String::from_utf8_lossy(&done.stdout)
    );
    assert_ne!(done.status.code(), Some(0));
}

#[test]
fn a_scratch_left_a_link_out_is_refused_before_anything_runs() {
    if !landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (state, home) = (root.join("state"), root.join("home"));
    std::fs::create_dir(&state).unwrap();
    std::fs::create_dir(&home).unwrap();
    std::os::unix::fs::symlink(&home, state.join("scratch")).unwrap();
    let said = format!(
        r#"{{"read":["/"],"write":["{}"],"tmp":"{}"}}"#,
        state.display(),
        state.join("scratch").display()
    );
    let done = fence(&said, &["sh", "-c", "touch $TMPDIR/x"]);
    assert_eq!(done.status.code(), Some(126));
    assert!(
        stderr(&done).contains("a link where a fenced program could have made one"),
        "{}",
        stderr(&done)
    );
    assert!(!home.join("x").exists());
}

#[test]
fn a_ruleset_keeps_signals_inside_it() {
    if landlock::abi() < 6 {
        eprintln!("skipped: needs Landlock scopes (ABI 6)");
        return;
    }
    // The wrapper is outside the ruleset: a signal to it does not reach. A fence that holds
    // something, since an open one is no ruleset at all: one writing a directory of its own,
    // never a temporary directory that may hold a machine directory, which Landlock refuses.
    let written = tempfile::tempdir().unwrap();
    let done = fence(
        &policy(&written.path().to_string_lossy()),
        &["sh", "-c", "kill -0 $PPID 2>/dev/null || echo kept"],
    );
    assert_eq!(String::from_utf8_lossy(&done.stdout), "kept\n");
}

/// The socket and listen filters in a forked child, answered by the supervisor here.
#[test]
fn only_loopback_listens_and_only_tcp_sockets_are_made() {
    if !(landlock::able().net) {
        eprintln!("skipped: this machine cannot cut the network");
        return;
    }
    let mut pair = [0; 2];
    // SAFETY: `pair` is two ints for the kernel to fill.
    assert_eq!(
        unsafe { libc::socketpair(libc::AF_UNIX, libc::SOCK_STREAM, 0, pair.as_mut_ptr()) },
        0
    );
    // SAFETY: the child makes syscalls only, and leaves with `_exit`.
    let pid = unsafe { libc::fork() };
    if pid == 0 {
        // SAFETY: as above.
        unsafe { libc::_exit(child(pair[1])) };
    }
    // SAFETY: the descriptor was just made, and nothing else owns it.
    let ours = unsafe { OwnedFd::from_raw_fd(pair[0]) };
    // SAFETY: as above.
    drop(unsafe { OwnedFd::from_raw_fd(pair[1]) });
    let listener = receive_fd(&ours);
    let _supervisor = loopback::supervise(listener);
    let mut status = 0;
    // SAFETY: `status` is a valid out-pointer.
    unsafe { libc::waitpid(pid, &mut status, 0) };
    assert!(libc::WIFEXITED(status));
    assert_eq!(
        libc::WEXITSTATUS(status),
        0,
        "step {} failed",
        libc::WEXITSTATUS(status)
    );
}

fn receive_fd(socket: &OwnedFd) -> OwnedFd {
    let mut byte = [0u8; 1];
    let mut space = [0u64; 8]; // aligned as a cmsghdr must be
    let mut iov = libc::iovec {
        iov_base: byte.as_mut_ptr().cast(),
        iov_len: 1,
    };
    // SAFETY: an all-zero msghdr is valid to fill in.
    let mut message: libc::msghdr = unsafe { std::mem::zeroed() };
    message.msg_iov = &mut iov;
    message.msg_iovlen = 1;
    message.msg_control = space.as_mut_ptr().cast();
    message.msg_controllen = std::mem::size_of_val(&space) as _;
    // SAFETY: `message` points at buffers alive for the call.
    assert_eq!(
        unsafe { libc::recvmsg(socket.as_raw_fd(), &mut message, 0) },
        1
    );
    // SAFETY: the kernel filled one control message carrying one descriptor.
    unsafe {
        let header = libc::CMSG_FIRSTHDR(&message);
        assert!(!header.is_null());
        let fd = std::ptr::read_unaligned(libc::CMSG_DATA(header) as *const i32);
        OwnedFd::from_raw_fd(fd)
    }
}

/// The child's half: 0 where everything was refused or allowed as it should be, else the
/// number of the step that was not.
fn child(handoff: i32) -> i32 {
    if netfilter::install_socket_filter().is_err() {
        return 1;
    }
    let Ok(listener) = netfilter::install_listener() else {
        return 2;
    };
    let fds = listener.as_raw_fd();
    let mut space = [0u64; 8]; // aligned as a cmsghdr must be
    let mut byte = *b"!";
    let mut iov = libc::iovec {
        iov_base: byte.as_mut_ptr().cast(),
        iov_len: 1,
    };
    // SAFETY: building one SCM_RIGHTS message in `space`, as cmsg(3) does.
    unsafe {
        let mut message: libc::msghdr = std::mem::zeroed();
        message.msg_iov = &mut iov;
        message.msg_iovlen = 1;
        message.msg_control = space.as_mut_ptr().cast();
        message.msg_controllen = libc::CMSG_SPACE(4) as _;
        let header = libc::CMSG_FIRSTHDR(&message);
        (*header).cmsg_level = libc::SOL_SOCKET;
        (*header).cmsg_type = libc::SCM_RIGHTS;
        (*header).cmsg_len = libc::CMSG_LEN(4) as _;
        std::ptr::write_unaligned(libc::CMSG_DATA(header) as *mut i32, fds);
        if libc::sendmsg(handoff, &message, 0) != 1 {
            return 3;
        }
    }
    drop(listener);
    let errno = || std::io::Error::last_os_error().raw_os_error().unwrap_or(0);
    // SAFETY: plain socket syscalls on descriptors this child owns.
    unsafe {
        if libc::socket(libc::AF_INET, libc::SOCK_DGRAM, 0) >= 0 || errno() != libc::EACCES {
            return 4;
        }
        let tcp = libc::socket(libc::AF_INET, libc::SOCK_STREAM, 0);
        if tcp < 0 {
            return 5;
        }
        let mut address: libc::sockaddr_in = std::mem::zeroed();
        address.sin_family = libc::AF_INET as _;
        let size = std::mem::size_of::<libc::sockaddr_in>() as libc::socklen_t;
        // Every address: refused.
        if libc::bind(tcp, (&address as *const libc::sockaddr_in).cast(), size) == 0
            || errno() != libc::EACCES
        {
            return 6;
        }
        // Unbound, listen would bind every address: refused.
        if libc::listen(tcp, 1) == 0 || errno() != libc::EACCES {
            return 7;
        }
        address.sin_addr.s_addr = u32::from_be_bytes([127, 0, 0, 1]).to_be();
        if libc::bind(tcp, (&address as *const libc::sockaddr_in).cast(), size) != 0 {
            return 8;
        }
        if libc::listen(tcp, 1) != 0 {
            return 9;
        }
    }
    0
}

#[test]
fn landlock_holds_what_a_fence_carves_out_of_a_grant() {
    if !landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    // Not on the checkout, which Docker Desktop mounts where Landlock's rules on a file fail.
    let dir = tempfile::tempdir().unwrap();
    let w = std::fs::canonicalize(dir.path()).unwrap();
    std::fs::create_dir_all(w.join("secret")).unwrap();
    std::fs::create_dir_all(w.join("ro")).unwrap();
    std::fs::write(w.join("secret/key"), "key\n").unwrap();
    std::fs::write(w.join("ro/notes"), "notes\n").unwrap();
    std::fs::write(w.join("ok"), "ok\n").unwrap();
    let said = format!(
        r#"{{"read":["/"],"write":["{w}"],"keep":["{w}/ro"],"deny":["{w}/secret"]}}"#,
        w = w.display()
    );
    let script = format!(
        "echo changed > {w}/ok && echo wrote; cat {w}/secret/key 2>/dev/null || echo hidden; \
         (echo x > {w}/ro/notes) 2>/dev/null || echo kept; cat {w}/ro/notes; \
         touch {w}/new 2>/dev/null || echo closed",
        w = w.display()
    );
    let done = fence(&said, &["sh", "-c", &script]);
    let out = String::from_utf8_lossy(&done.stdout);
    assert!(done.status.success(), "{}", stderr(&done));
    assert_eq!(out, "wrote\nhidden\nkept\nnotes\nclosed\n");
    assert_eq!(std::fs::read_to_string(w.join("ok")).unwrap(), "changed\n");
}

#[test]
fn a_carve_out_that_cannot_be_held_is_refused_before_anything_runs() {
    if !landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let w = std::fs::canonicalize(dir.path()).unwrap();
    std::fs::write(w.join("file"), "").unwrap();
    let said = format!(
        r#"{{"read":["/"],"write":["{w}/file"],"deny":["{w}/file/x"]}}"#,
        w = w.display()
    );
    let done = fence(&said, &["true"]);
    assert_eq!(done.status.code(), Some(126));
    assert_eq!(
        stderr(&done),
        format!(
            "hmz internal fence: [Errno 20] a path carved out beneath it cannot be held, it \
             not being a directory: '{}/file'\n",
            w.display()
        )
    );
}

/// What a Landlock fence's program changes of processes, as the errno of each call: another
/// process's resource limits, and the priority of a process group or of a user's processes,
/// refused (EPERM, 1); a limit read, which names a process that is not there (ESRCH, 3); its
/// own limits, changed (0). Each refused call names a process, group or user that is not there
/// either, so unfenced it would have failed with ESRCH.
const OTHERS: &str = "\
import os, resource
def errno(call):
    try:
        call()
        return 0
    except OSError as why:
        return why.errno
nobody, nofile = 2147483646, resource.RLIMIT_NOFILE
limits = resource.getrlimit(nofile)
print(errno(lambda: resource.prlimit(nobody, nofile, limits)),
      errno(lambda: resource.prlimit(nobody, nofile)),
      errno(lambda: os.setpriority(os.PRIO_PGRP, nobody, 0)),
      errno(lambda: os.setpriority(os.PRIO_USER, nobody, 0)),
      errno(lambda: resource.setrlimit(nofile, limits)))
";

#[test]
fn a_landlock_fences_program_changes_no_other_process() {
    if !common::landlock_runs(landlock::able().fs) {
        return;
    }
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let root = root.to_string_lossy();
    // Without pseudo-terminals, and with the fence's own: where this machine lets an ordinary
    // user make a user and mount namespace, the program runs in the one its devpts is mounted in,
    // which the device it finds at `/dev/pts` tells (`common::check_terminals`).
    let terminals = format!(
        r#"{{"read":["/"],"write":["{root}","/dev/pts","/dev/ptmx"],"online":true,"hosts":[],"tmp":"","drawn":[],"listen":[]}}"#
    );
    let found = format!("{OTHERS}print(os.stat('/dev/pts').st_dev)\n");
    for (policy, script) in [(policy(&root), OTHERS), (terminals, found.as_str())] {
        let done = Command::new(env!("CARGO_BIN_EXE_coganchor"))
            .args(["internal", "fence", "--sandbox=landlock"])
            .arg(format!("--policy={policy}"))
            .args(["--", "python3", "-I", "-c", script])
            .output()
            .expect("coganchor runs");
        let said = String::from_utf8_lossy(&done.stdout);
        let (changed, devpts) = said.split_once('\n').unwrap_or_default();
        assert_eq!(changed, "1 3 1 1 0", "{policy}: {said}{}", stderr(&done));
        if script == OTHERS {
            assert_eq!(devpts, "", "{said}");
        } else {
            common::check_terminals(devpts.trim_end().parse().expect("the device of /dev/pts"));
        }
    }
}

/// Every program run has a core size limit of one byte, soft and hard, which it cannot raise;
/// zero where the limit this process was given is zero.
#[test]
fn a_program_run_has_a_core_limit_of_one_byte() {
    use nix::sys::resource::{Resource, getrlimit};

    let (_, given) = getrlimit(Resource::RLIMIT_CORE).unwrap();
    let byte = given.min(1).to_string();
    let done = fence(
        &policy("/"),
        &["grep", "Max core file size", "/proc/self/limits"],
    );
    let said = String::from_utf8_lossy(&done.stdout);
    let limits: Vec<&str> = said.split_whitespace().skip(4).take(2).collect();
    assert_eq!(limits, [byte.as_str(), byte.as_str()], "{said}");
}
