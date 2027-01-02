//! Unit 5: the Seatbelt profile and its command line, built on any platform.

use std::ffi::OsString;

use coganchor::fence::Fence;
use coganchor::fence::seatbelt::{
    SANDBOX_EXEC, Sockets, command, profile, realpath, rules, rules_with_terminals, security,
};

#[path = "common/alone.rs"]
mod alone;

fn strings(list: &[&str]) -> Vec<String> {
    list.iter().map(|s| (*s).to_owned()).collect()
}

#[test]
fn profile_text_matches_the_python() {
    let dir = tempfile::tempdir().unwrap();
    let base = realpath(dir.path().to_str().unwrap());
    let real = format!("{base}/real");
    std::fs::create_dir(&real).unwrap();
    let link = format!("{base}/link");
    std::os::unix::fs::symlink(&real, &link).unwrap();

    // A read is granted as named: where a link leads is granted where the fence names it.
    let (text, params) = rules(
        &strings(&[&link, "/nonexistent//a/./x/..", &format!("{link}/"), &real]),
        &strings(&["/w/one", "/w/one/", "/w/two"]),
        &[],
        &[],
        Some(4321),
    );
    assert_eq!(
        text,
        "(version 1)\n\
         (allow default)\n\
         (deny file-read* file-write* process-exec)\n\
         (allow file-read-metadata)\n\
         (allow file-read-data (literal \"/\"))\n\
         (allow file-read* process-exec (subpath (param \"R0\")) (subpath (param \"R1\")) \
         (subpath (param \"R2\")))\n\
         (allow file-read* file-write* process-exec (subpath (param \"W0\")) \
         (subpath (param \"W1\")))\n\
         (deny file-write-create (require-all (vnode-type SYMLINK) \
         (require-any (literal (param \"W0\")) (literal (param \"W1\")))))\n\
         (deny file-write-unlink (require-all (vnode-type DIRECTORY) \
         (require-any (literal (param \"W0\")) (literal (param \"W1\")))))\n\
         (deny file-read* file-write* (regex \
         #\"^/dev/(ttys[0-9]+|ptmx|pty[p-za-e][0-9a-f]|tty[p-za-e][0-9a-f])$\"))\n\
         (deny network*)\n\
         (allow network-outbound (remote tcp \"localhost:4321\"))\n\
         (allow network-inbound (local tcp \"localhost:*\"))\n\
         (allow network* (local unix-socket) (remote unix-socket))\n\
         (deny network-outbound (remote unix-socket (path-literal \
         \"/private/var/run/mDNSResponder\")))"
    );
    let want = vec![
        ("R0".to_owned(), link.clone()),
        ("R1".to_owned(), "/nonexistent/a".to_owned()),
        ("R2".to_owned(), real.clone()),
        ("W0".to_owned(), "/w/one".to_owned()),
        ("W1".to_owned(), "/w/two".to_owned()),
    ];
    assert_eq!(params, want);
}

#[test]
fn online_and_empty_profile() {
    let (text, params) = rules(&[], &[], &[], &[], None);
    assert!(params.is_empty());
    assert_eq!(
        text,
        "(version 1)\n(allow default)\n(deny file-read* file-write* process-exec)\n\
         (allow file-read-metadata)\n(allow file-read-data (literal \"/\"))\n\
         (deny file-read* file-write* (regex \
         #\"^/dev/(ttys[0-9]+|ptmx|pty[p-za-e][0-9a-f]|tty[p-za-e][0-9a-f])$\"))"
    );
}

#[test]
fn realpath_keeps_what_is_missing() {
    let dir = tempfile::tempdir().unwrap();
    let base = realpath(dir.path().to_str().unwrap());
    let link = dir.path().join("l");
    std::os::unix::fs::symlink("gone/deeper", &link).unwrap();
    assert_eq!(
        realpath(&format!("{}/missing/../x", dir.path().display())),
        format!("{base}/x")
    );
    assert_eq!(
        realpath(link.join("y").to_str().unwrap()),
        format!("{base}/gone/deeper/y")
    );
    // A loop is kept as the link's own path, the rest resolved on from there.
    std::os::unix::fs::symlink("b", format!("{base}/a")).unwrap();
    std::os::unix::fs::symlink("a", format!("{base}/b")).unwrap();
    assert_eq!(realpath(&format!("{base}/a/z")), format!("{base}/a/z"));
}

#[test]
fn command_line() {
    let fence = Fence {
        read: strings(&["/r"]),
        write: strings(&["/w"]),
        tmp: "/t".into(),
        ..Fence::default()
    };
    let argv: Vec<OsString> = vec!["sh".into(), "-c".into(), "true".into()];
    let line = command(&fence, Some(9), &Sockets::default(), &argv);
    let (text, params) = profile(&fence, Some(9), &Sockets::default());
    let mut want: Vec<OsString> = vec![SANDBOX_EXEC.into()];
    want.extend(
        params
            .iter()
            .map(|(k, v)| OsString::from(format!("-D{k}={v}"))),
    );
    want.extend(["-p".into(), text.into(), "--".into()]);
    want.extend(argv);
    assert_eq!(line, want);
    let names: Vec<&str> = params.iter().map(|(k, _)| k.as_str()).collect();
    let mut expected = vec!["R0", "W0", "W1"];
    if security().is_some() {
        expected.push("W2");
    }
    assert_eq!(names, expected);
    assert_eq!(params[1].1, "/w");
    assert_eq!(params[2].1, "/t");
}

#[cfg(target_os = "macos")]
#[test]
fn security_is_the_cache_mds() {
    let mds = security().expect("a Mac has a per-user cache");
    assert!(mds.starts_with("/private/var/folders/"), "{mds}");
    assert!(mds.ends_with("/C/mds"), "{mds}");
}

/// Runs `sh -c script` inside `fence` under `sandbox-exec`, returning its status and stderr.
#[cfg(target_os = "macos")]
fn sandboxed(fence: &Fence, port: Option<u16>, script: &str) -> (bool, String) {
    let argv: Vec<OsString> = vec!["/bin/sh".into(), "-c".into(), script.into()];
    let line = command(fence, port, &Sockets::default(), &argv);
    let out = std::process::Command::new(&line[0])
        .args(&line[1..])
        .env_remove("NO_PROXY")
        .env_remove("no_proxy")
        .env_remove("HTTP_PROXY")
        .env_remove("http_proxy")
        .env_remove("HTTPS_PROXY")
        .env_remove("https_proxy")
        .env_remove("ALL_PROXY")
        .env_remove("all_proxy")
        .output()
        .unwrap();
    (
        out.status.success(),
        String::from_utf8_lossy(&out.stderr).into_owned(),
    )
}

#[cfg(target_os = "macos")]
#[test]
fn sandbox_holds_writes_to_the_fence() {
    if !coganchor::fence::seatbelt::available() {
        eprintln!("sandbox-exec cannot run here; skipped");
        return;
    }
    let granted = tempfile::tempdir().unwrap();
    let other = tempfile::tempdir().unwrap();
    let tmp = tempfile::tempdir().unwrap();
    let w = realpath(granted.path().to_str().unwrap());
    let fence = Fence {
        read: strings(&["/"]),
        write: vec![w.clone()],
        tmp: realpath(tmp.path().to_str().unwrap()),
        ..Fence::default()
    };
    let (ok, why) = sandboxed(&fence, None, &format!("touch '{w}/ok'"));
    assert!(ok, "{why}");
    assert!(granted.path().join("ok").exists());
    let no = other.path().join("no");
    let (ok, _) = sandboxed(&fence, None, &format!("touch '{}'", no.display()));
    assert!(!ok);
    assert!(!no.exists());
    // A directory written may not be removed, nor a link made in its place.
    std::fs::remove_file(granted.path().join("ok")).unwrap();
    let (ok, _) = sandboxed(&fence, None, &format!("rmdir '{w}'"));
    assert!(!ok);
    assert!(granted.path().is_dir());
}

#[cfg(target_os = "macos")]
#[test]
fn offline_sandbox_reaches_only_the_proxy() {
    use coganchor::fence::proxy::{PORTS, Proxy, Upstream};
    use std::io::{Read, Write};
    use std::net::TcpListener;

    if !coganchor::fence::seatbelt::available() {
        eprintln!("sandbox-exec cannot run here; skipped");
        return;
    }
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let origin = listener.local_addr().unwrap().port();
    std::thread::spawn(move || {
        for sock in listener.incoming() {
            let Ok(mut sock) = sock else { return };
            let mut buf = [0u8; 4096];
            let _ = sock.read(&mut buf);
            let _ = sock.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nhello\n");
        }
    });
    let allowed = vec![format!("127.0.0.1:{origin}")];
    let proxy = Proxy::start_upstream(&allowed, &PORTS, 256, Upstream::default()).unwrap();
    let tmp = tempfile::tempdir().unwrap();
    let fence = Fence {
        read: strings(&["/"]),
        tmp: realpath(tmp.path().to_str().unwrap()),
        ..Fence::default()
    };
    let url = format!("http://127.0.0.1:{origin}/");
    let curl = "/usr/bin/curl -sS --max-time 10";
    let (ok, _) = sandboxed(
        &fence,
        Some(proxy.port),
        &format!("{curl} --noproxy '*' {url}"),
    );
    assert!(!ok, "a direct connection got out");
    let (ok, why) = sandboxed(
        &fence,
        Some(proxy.port),
        &format!(
            "{curl} --noproxy '' --proxy http://127.0.0.1:{} {url}",
            proxy.port
        ),
    );
    assert!(ok, "{why}");
    proxy.stop();
}

/// The profile's lines with every parameter put back as the path it names (`_said`).
fn said(profile: &str, params: &[(String, String)]) -> Vec<String> {
    let mut named: Vec<&(String, String)> = params.iter().collect();
    named.sort_by_key(|(name, _)| std::cmp::Reverse(name.len()));
    let mut text = profile.to_owned();
    for (name, path) in named {
        text = text.replace(&format!("(param \"{name}\")"), path);
    }
    text.lines().map(str::to_owned).collect()
}

fn at(lines: &[String], line: &str) -> usize {
    lines
        .iter()
        .position(|one| one == line)
        .unwrap_or_else(|| panic!("{line} is not in {lines:#?}"))
}

#[test]
fn carve_outs_are_said_after_the_grants_deepest_last() {
    let (profile, params) = rules(
        &strings(&["/"]),
        &strings(&["/w", "/w/k/g"]),
        &strings(&["/w/k"]),
        &strings(&["/w/d", "/w/k/g/d"]),
        None,
    );
    let lines = said(&profile, &params);
    let granted = at(
        &lines,
        "(allow file-read* file-write* process-exec (subpath /w) (subpath /w/k/g))",
    );
    let order: Vec<usize> = [
        "(deny file-read* file-write* process-exec (subpath /w/d))",
        "(deny file-write* (subpath /w/k))",
        "(allow file-read* file-write* process-exec (subpath /w/k/g))",
        "(deny file-read* file-write* process-exec (subpath /w/k/g/d))",
    ]
    .iter()
    .map(|one| at(&lines, one))
    .collect();
    assert!(granted < order[0] && order[0] < order[1] && order[1] < order[2]);
    assert!(order[2] < order[3]);
    assert_eq!(lines[order[3] + 1], "(allow file-read-metadata)");
}

#[test]
fn a_carve_out_and_every_directory_above_it_are_held_at_their_names() {
    let (profile, params) = rules(
        &[],
        &strings(&["/w"]),
        &[],
        &strings(&["/w/a/secret"]),
        None,
    );
    let lines = said(&profile, &params);
    let held = "(literal /w) (literal /w/a) (literal /w/a/secret)";
    at(
        &lines,
        &format!("(deny file-write-unlink (require-any {held}))"),
    );
    at(
        &lines,
        &format!("(deny file-write-create (require-any {held}))"),
    );
}

#[test]
fn a_root_written_again_beneath_a_carve_out_is_held_at_its_name() {
    let (profile, params) = rules(
        &[],
        &strings(&["/", "/h/.cli"]),
        &[],
        &strings(&["/h"]),
        None,
    );
    let lines = said(&profile, &params);
    assert!(
        at(
            &lines,
            "(deny file-read* file-write* process-exec (subpath /h))"
        ) < at(
            &lines,
            "(allow file-read* file-write* process-exec (subpath /h/.cli))"
        )
    );
    at(
        &lines,
        "(deny file-write-unlink (require-all (vnode-type DIRECTORY) (require-any (literal /h/.cli))))",
    );
}

#[test]
fn a_carve_out_is_named_as_given_and_as_resolved() {
    let dir = tempfile::tempdir().unwrap();
    let base = realpath(dir.path().to_str().unwrap());
    let real = format!("{base}/real");
    std::fs::create_dir(&real).unwrap();
    let link = format!("{base}/link");
    std::os::unix::fs::symlink(&real, &link).unwrap();
    let (_, params) = rules(
        &[],
        &strings(&["/"]),
        &[],
        std::slice::from_ref(&link),
        None,
    );
    let values: Vec<&str> = params.iter().map(|(_, path)| path.as_str()).collect();
    assert!(
        values.contains(&link.as_str()) && values.contains(&real.as_str()),
        "{values:?}"
    );
}

#[test]
fn nothing_carved_out_says_nothing_more() {
    let (profile, _) = rules(&strings(&["/r"]), &strings(&["/w"]), &[], &[], None);
    assert!(!profile.contains("(deny file-write* "));
    assert!(!profile.contains("file-write-unlink (require-any"));
}

const TERMINAL_DENY: &str = "(deny file-read* file-write* \
    (regex #\"^/dev/(ttys[0-9]+|ptmx|pty[p-za-e][0-9a-f]|tty[p-za-e][0-9a-f])$\"))";

#[test]
fn terminals_are_denied_by_default_after_grants_and_carve_outs() {
    let (profile, params) = rules(
        &strings(&["/"]),
        &strings(&["/w", "/dev/ptmx"]),
        &[],
        &strings(&["/w/secret"]),
        None,
    );
    let lines = said(&profile, &params);
    let written = at(
        &lines,
        "(allow file-read* file-write* process-exec (subpath /w) (subpath /dev/ptmx))",
    );
    let carved = at(
        &lines,
        "(deny file-read* file-write* process-exec (subpath /w/secret))",
    );
    let denied = at(&lines, TERMINAL_DENY);
    assert!(written < carved && carved < denied, "{lines:#?}");
}

#[test]
fn own_terminals_are_allowed_after_the_deny_rule_and_deduplicated() {
    let (profile, params) = rules_with_terminals(
        &strings(&["/"]),
        &strings(&["/w"]),
        &[],
        &[],
        None,
        &strings(&[
            "/dev/ttys003",
            "/dev/ttys003",
            "/dev/ptmx",
            "/dev/null",
            "/dev/ttys",
            "/dev/ttys007",
        ]),
    );
    let lines: Vec<String> = profile.lines().map(str::to_owned).collect();
    let denied = at(&lines, TERMINAL_DENY);
    let t0 = at(
        &lines,
        "(allow file-read* file-write* (literal (param \"T0\")))",
    );
    let t1 = at(
        &lines,
        "(allow file-read* file-write* (literal (param \"T1\")))",
    );
    assert!(denied < t0 && t0 < t1, "{lines:#?}");
    let tty_params: Vec<(&str, &str)> = params
        .iter()
        .filter(|(name, _)| name.starts_with('T'))
        .map(|(k, v)| (k.as_str(), v.as_str()))
        .collect();
    assert_eq!(
        tty_params,
        vec![("T0", "/dev/ttys003"), ("T1", "/dev/ttys007")]
    );
}

#[test]
fn granting_dev_or_writing_root_keeps_machine_terminals() {
    for (read, write) in [
        (strings(&["/dev"]), strings(&["/w"])),
        (strings(&["/dev/"]), strings(&["/w"])),
        (strings(&["/"]), strings(&["/dev"])),
        (strings(&["/"]), strings(&["/"])),
    ] {
        let (profile, _) = rules(&read, &write, &[], &[], None);
        assert!(
            !profile.contains(TERMINAL_DENY),
            "read={read:?} write={write:?} unexpectedly denied terminals:\n{profile}"
        );
    }
    let (profile, _) = rules(
        &strings(&["/"]),
        &strings(&["/w", "/dev/ptmx"]),
        &[],
        &[],
        None,
    );
    assert!(profile.contains(TERMINAL_DENY), "{profile}");
}

#[cfg(target_os = "macos")]
#[test]
fn sandbox_blocks_other_terminals_and_ptmx_while_allowing_own_terminal() {
    use std::ffi::CStr;
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};

    use coganchor::fence::seatbelt::{command_with_terminals, terminals};

    if !coganchor::fence::seatbelt::available() {
        eprintln!("sandbox-exec cannot run here; skipped");
        return;
    }

    let open_pty = || -> (OwnedFd, std::fs::File, String) {
        // SAFETY: `posix_openpt` takes flag integers only.
        let master = unsafe { libc::posix_openpt(libc::O_RDWR | libc::O_NOCTTY) };
        assert!(master >= 0, "posix_openpt failed");
        // SAFETY: `master` is a newly opened valid file descriptor.
        let master = unsafe { OwnedFd::from_raw_fd(master) };
        // SAFETY: `master` is an open pty master descriptor.
        assert_eq!(unsafe { libc::grantpt(master.as_raw_fd()) }, 0);
        // SAFETY: `master` is an open pty master descriptor.
        assert_eq!(unsafe { libc::unlockpt(master.as_raw_fd()) }, 0);
        // SAFETY: `master` is an open pty master descriptor; `ptsname` returns a NUL-terminated path.
        let ptr = unsafe { libc::ptsname(master.as_raw_fd()) };
        assert!(!ptr.is_null(), "ptsname returned null");
        // SAFETY: `ptr` is non-null and NUL-terminated from `ptsname`.
        let path = unsafe { CStr::from_ptr(ptr) }
            .to_str()
            .expect("ptsname is UTF-8")
            .to_owned();
        let slave = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .expect("open pty slave");
        (master, slave, path)
    };

    let (_own_master, own_slave, own_path) = open_pty();
    let (_sibling_master, _sibling_slave, sibling_path) = open_pty();
    assert_ne!(own_path, sibling_path);

    let own = terminals(&[own_slave.as_raw_fd(), own_slave.as_raw_fd()]);
    assert_eq!(own, vec![own_path.clone()]);

    let tmp = tempfile::tempdir().unwrap();
    let fence = Fence {
        read: strings(&["/"]),
        write: vec![
            realpath(tmp.path().to_str().unwrap()),
            "/dev/ptmx".into(),
            "/dev/tty".into(),
            "/dev/null".into(),
        ],
        tmp: realpath(tmp.path().to_str().unwrap()),
        ..Fence::default()
    };

    let run = |script: &str| -> (bool, String) {
        let argv: Vec<OsString> = vec!["/bin/sh".into(), "-c".into(), script.into()];
        let line = command_with_terminals(&fence, None, &Sockets::default(), &own, &argv);
        let out = std::process::Command::new(&line[0])
            .args(&line[1..])
            .output()
            .unwrap();
        (
            out.status.success(),
            String::from_utf8_lossy(&out.stderr).into_owned(),
        )
    };

    let (ok, why) = run("exec 3<>/dev/ptmx");
    assert!(!ok, "fenced process opened /dev/ptmx: {why}");

    let (ok, why) = run(&format!("exec 3<>'{sibling_path}'"));
    assert!(!ok, "fenced process opened sibling {sibling_path}: {why}");

    let (ok, why) = run(&format!("exec 3<>'{own_path}'"));
    assert!(ok, "fenced process could not open own {own_path}: {why}");
}

#[cfg(target_os = "macos")]
#[test]
fn sandbox_holds_what_is_carved_out_of_a_grant() {
    if !coganchor::fence::seatbelt::available() {
        eprintln!("sandbox-exec cannot run here; skipped");
        return;
    }
    let granted = tempfile::tempdir().unwrap();
    let tmp = tempfile::tempdir().unwrap();
    let w = realpath(granted.path().to_str().unwrap());
    std::fs::create_dir_all(format!("{w}/secret")).unwrap();
    std::fs::write(format!("{w}/secret/key"), "key").unwrap();
    std::fs::create_dir_all(format!("{w}/ro")).unwrap();
    let fence = Fence {
        read: strings(&["/"]),
        write: vec![w.clone()],
        keep: vec![format!("{w}/ro")],
        deny: vec![format!("{w}/secret")],
        tmp: realpath(tmp.path().to_str().unwrap()),
        ..Fence::default()
    };
    let (ok, why) = sandboxed(&fence, None, &format!("touch '{w}/ok'"));
    assert!(ok, "{why}");
    assert!(!sandboxed(&fence, None, &format!("cat '{w}/secret/key'")).0);
    assert!(!sandboxed(&fence, None, &format!("touch '{w}/ro/x'")).0);
    assert!(sandboxed(&fence, None, &format!("ls '{w}/ro'")).0);
    assert!(!sandboxed(&fence, None, &format!("mv '{w}/secret' '{w}/moved'")).0);
    assert!(std::path::Path::new(&format!("{w}/secret/key")).exists());
}

/// Nothing is written beneath what a grant leaves out, under a name in another case either: as a
/// store of Humanize's is left out of an agent's directory, or a path that a role may not use.
#[cfg(target_os = "macos")]
#[test]
fn sandbox_writes_nothing_carved_out_in_another_case() {
    if !coganchor::fence::seatbelt::available() {
        eprintln!("sandbox-exec cannot run here; skipped");
        return;
    }
    let granted = tempfile::tempdir().unwrap();
    let tmp = tempfile::tempdir().unwrap();
    let root = realpath(granted.path().to_str().unwrap());
    for name in ["store", "kept"] {
        std::fs::create_dir(format!("{root}/{name}")).unwrap();
        std::fs::write(format!("{root}/{name}/file"), "held").unwrap();
    }
    let fence = Fence {
        read: strings(&["/"]),
        write: vec![root.clone()],
        keep: vec![format!("{root}/kept")],
        deny: vec![format!("{root}/store")],
        tmp: realpath(tmp.path().to_str().unwrap()),
        ..Fence::default()
    };
    let (ok, why) = sandboxed(&fence, None, &format!("echo mine > '{root}/OPEN'"));
    assert!(ok, "{why}");
    for name in ["store", "kept"] {
        let other = name.to_uppercase();
        // The volume has the same file under both names.
        let found = std::fs::read_to_string(format!("{root}/{other}/FILE"));
        assert_eq!(found.unwrap(), "held");
        for script in [
            format!("echo theirs > '{root}/{other}/file'"),
            format!("echo theirs > '{root}/{name}/FILE'"),
            format!("echo theirs > '{root}/{other}/new'"),
            format!("mkdir '{root}/{other}/made'"),
            format!("rm '{root}/{other}/file'"),
        ] {
            assert!(!sandboxed(&fence, None, &script).0, "{script}");
        }
        let left = std::fs::read_dir(format!("{root}/{name}")).unwrap();
        let left: Vec<_> = left.map(|one| one.unwrap().file_name()).collect();
        assert_eq!(left, ["file"], "{name}");
        let held = std::fs::read_to_string(format!("{root}/{name}/file"));
        assert_eq!(held.unwrap(), "held", "{name}");
    }
}

/// What [`a_fenced_program_connects_beneath_the_machine_directory_to_its_callback_alone`] runs:
/// each argument `KIND\tPATH...`, tried on a fresh stream socket of its own, said back as
/// `KIND\tPATH...\tOUTCOME` -- `ok`, the errno's name, or `absent` for a call this system does
/// not have -- after a line `ready`, which a profile that would not apply never lets out.
const PROBE: &str = r#"
import ctypes, errno, os, socket, sys

libc = ctypes.CDLL(None, use_errno=True)

class Address(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ubyte), ("family", ctypes.c_ubyte),
                ("path", ctypes.c_char * 104)]

class Absent(Exception):
    pass

def stream():
    one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    one.settimeout(10)
    return one

def called(name):
    try:
        return getattr(libc, name)
    except AttributeError:
        raise Absent()

def failed(got):
    if got != 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))

def tried(kind, where):
    if kind == "link":
        os.link(where[0], where[1])
        return
    if kind == "moved":
        # Moved, and what it would then have reached connected to.
        os.rename(where[0], where[1])
        with stream() as one:
            one.connect(where[2])
        return
    if kind == "written":
        with open(where[0], "a") as one:
            one.write("x")
        return
    if kind == "mode":
        os.chmod(where[0], 0o755)
        return
    if kind == "unlinked":
        os.unlink(where[0])
        return
    if kind == "fchdir":
        # From a descriptor of an ancestor, in a child of its own that is thrown away.
        at = os.open(where[0], os.O_RDONLY | os.O_DIRECTORY)
        pid = os.fork()
        if pid == 0:
            code = 0
            try:
                os.fchdir(at)
                with stream() as one:
                    one.connect(where[1])
            except OSError as why:
                code = why.errno or 255
            os._exit(code)
        os.close(at)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        if code:
            raise OSError(code, os.strerror(code))
        return
    with stream() as one:
        if kind == "connect":
            one.connect(where[0])
        elif kind == "sendto":
            one.setblocking(False)
            one.sendto(b"x", where[0])
        elif kind == "sendmsg":
            one.setblocking(False)
            one.sendmsg([b"x"], [], 0, where[0])
        elif kind == "chdir":
            os.chdir(where[0])
            one.connect(where[1])
        elif kind == "connectat":
            connectat = called("connectat")
            connectat.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            at = os.open(where[0], os.O_RDONLY | os.O_DIRECTORY)
            try:
                address = Address(ctypes.sizeof(Address), socket.AF_UNIX, where[1].encode())
                failed(connectat(at, one.fileno(), ctypes.byref(address),
                                 ctypes.sizeof(address)))
            finally:
                os.close(at)
        elif kind == "pthread_fchdir_np":
            fchdir = called("pthread_fchdir_np")
            at = os.open(where[0], os.O_RDONLY | os.O_DIRECTORY)
            try:
                failed(fchdir(at))
                try:
                    one.connect(where[1])
                finally:
                    fchdir(-1)
            finally:
                os.close(at)

print("ready", flush=True)
for asked in sys.argv[1:]:
    kind, *where = asked.split("\t")
    try:
        tried(kind, where)
        outcome = "ok"
    except Absent:
        outcome = "absent"
    except socket.timeout:
        outcome = "timed out"
    except OSError as why:
        outcome = errno.errorcode.get(why.errno, str(why.errno))
    print(asked, outcome, sep="\t", flush=True)
"#;

/// The profile of a fence writing the directory that holds the machine directory, as a Mac's
/// temporary directory holds it, with the machine directory carved out as the stores'
/// protection carves it: said on any platform, as a Mac is not where every change is tested.
#[test]
fn the_machine_directorys_sockets_are_shut_but_the_turns_own() {
    let fence = Fence {
        read: strings(&["/", "/t/m/tmp/aaaaaa"]),
        write: strings(&["/t"]),
        deny: strings(&["/t/m"]),
        ..Fence::default()
    };
    let sockets = Sockets {
        machine: strings(&["/t/m"]),
        masters: strings(&["/t/ssh"]),
        callbacks: strings(&["/t/m/tmp/aaaaaa/s"]),
        homes: Vec::new(),
        links: true,
    };
    for port in [None, Some(9)] {
        let (text, params) = profile(&fence, port, &sockets);
        let lines: Vec<&str> = text.lines().collect();
        let named = |path: &str| -> Vec<&str> {
            params
                .iter()
                .filter(|(_, value)| value == path)
                .map(|(name, _)| name.as_str())
                .collect()
        };
        let at = |line: &str| lines.iter().position(|one| *one == line);
        // Said after every other rule, the network's among them, which they win over.
        assert_eq!(
            lines[lines.len() - 4..],
            [
                "(deny network-outbound (require-all (remote unix-socket (subpath (param \"U0\"))) \
                 (require-not (remote unix-socket (path-literal (param \"CB0\"))))))",
                "(deny file-link (subpath (param \"U0\")))",
                "(deny network-outbound (remote unix-socket (subpath (param \"U1\"))))",
                "(deny file-link (subpath (param \"U1\")))",
            ],
            "{text}"
        );
        assert!(named("/t/m").contains(&"U0") && named("/t/ssh").contains(&"U1"));
        assert_eq!(named("/t/m/tmp/aaaaaa/s"), ["CB0"]);
        // The masters out of reach after the grant writing what holds them, and held at their
        // names, as the machine directory is.
        // On a Mac the grant also names the per-user cache's `mds` directory ([`security`]).
        let written = lines.iter().position(|one| {
            one.starts_with("(allow file-read* file-write* process-exec (subpath (param \"W0\"))")
        });
        let deny: Vec<String> = named("/t/ssh")
            .iter()
            .filter(|name| name.starts_with('C'))
            .map(|name| {
                format!("(deny file-read* file-write* process-exec (subpath (param \"{name}\")))")
            })
            .collect();
        assert_eq!(deny.len(), 1, "{text}");
        assert!(written.is_some() && at(&deny[0]) > written, "{text}");
        let held_at = lines
            .iter()
            .find(|one| one.starts_with("(deny file-write-unlink (require-any"))
            .unwrap();
        for path in ["/t/m", "/t/ssh"] {
            let name = named(path)
                .into_iter()
                .find(|name| name.starts_with('A'))
                .unwrap();
            assert!(
                held_at.contains(&format!("(literal (param \"{name}\"))")),
                "{text}"
            );
        }
    }
}

// REQ-COGANCHOR-011, by the text of the profile, on any platform: the machine directory that a
// worker's own socket is in is shut but for that socket, though no environment here names it.
#[test]
fn req_coganchor_011_the_machine_directory_of_a_callback_is_shut_but_for_it() {
    use std::os::unix::fs::PermissionsExt as _;

    use coganchor::transport::road::{TURNS, allocated};

    let dir = tempfile::tempdir().unwrap();
    let top = realpath(dir.path().to_str().unwrap());
    let (machine, turn) = (format!("{top}/hmz"), format!("{top}/hmz/{TURNS}/aaaaaa"));
    std::fs::create_dir_all(&turn).unwrap();
    for one in [&machine, &format!("{machine}/{TURNS}"), &turn] {
        std::fs::set_permissions(one, std::fs::Permissions::from_mode(0o700)).unwrap();
    }
    let own = format!("{turn}/s");
    let _live = std::os::unix::net::UnixListener::bind(&own).unwrap();
    let turns = std::path::PathBuf::from(format!("{machine}/{TURNS}"));
    let callback = allocated(std::path::Path::new(&own), &turns).unwrap();
    let fence = Fence {
        read: strings(&["/"]),
        ..Fence::default()
    };
    let sockets = Sockets::of(&fence, Some(&callback)).unwrap();
    let (text, params) = profile(&fence, None, &sockets);
    let lines = said(&text, &params);
    let deny = format!(
        "(deny network-outbound (require-all (remote unix-socket (subpath {machine})) \
         (require-not (remote unix-socket (path-literal {own})))))"
    );
    let shut = at(&lines, &deny);
    assert!(at(&lines, "(allow default)") < shut);
    // Nothing said after it lets a connection beneath it through again.
    assert!(
        !lines[shut..]
            .iter()
            .any(|one| one.starts_with("(allow network")),
        "{text}"
    );
}

/// A turn's own virtual home is the one thing beneath the machine directory a hard link may be
/// made of, as a CLI makes them in its own home: its fence's grant at `homes/<agent>/<home>` of
/// a machine directory, or a native turn's at `native/<turn>`, under each spelling, and no other
/// grant there, nor anything beneath the masters; connections stay refused beneath it as
/// beneath the rest.
#[test]
fn a_turns_own_home_alone_may_be_hard_linked_beneath_the_machine_directory() {
    use std::path::PathBuf;

    let dir = tempfile::tempdir().unwrap();
    let top = realpath(dir.path().to_str().unwrap());
    let machine = format!("{top}/m");
    let alias = format!("{top}/alias");
    std::fs::create_dir_all(&machine).unwrap();
    std::os::unix::fs::symlink(&machine, &alias).unwrap();
    let home = format!("{machine}/homes/hmz.aaaa_0a1/hmz.bbbbbbbb");
    let through = format!("{alias}/homes/hmz.aaaa_0a1/hmz.dddddddd");
    // A home of an agent of a process's private daemons, in their machine directory in `sdk/`.
    let private = format!("{machine}/sdk/hmz.eeeeeeee/homes/hmz.aaaa_0a1/hmz.ffffffff");
    // A native turn's own directory on its target, its CLI's home in it.
    let native = format!("{machine}/native/hmz.cccc_0c1");
    let write = vec![
        home.clone(),
        through.clone(),
        private.clone(),
        native.clone(),
        format!("{machine}/native"),
        format!("{machine}/native/hmz.cccc"),
        format!("{machine}/sdk/hmz.eeeeeeee/homes/hmz.aaaa_0a1/staged"),
        format!("{machine}/sdk/hmz.eeeeeeee/homes/hmz.aaaa_0a1"),
        format!("{machine}/sdk/daemons/homes/hmz.aaaa_0a1/hmz.ffffffff"),
        format!("{machine}/other/hmz.eeeeeeee/homes/hmz.aaaa_0a1/hmz.ffffffff"),
        // The agent's own directories beside its homes, and the directory of its homes.
        format!("{machine}/homes/hmz.aaaa_0a1/staged"),
        format!("{machine}/homes/hmz.aaaa_0a1/unpacked"),
        format!("{machine}/homes/hmz.aaaa_0a1"),
        // Deeper than a home, named otherwise, or in no machine directory.
        format!("{home}/v2"),
        format!("{machine}/homes/hmz.AAAAAAAA/hmz.bbbbbbbb"),
        format!("{machine}/homes/hmz.aaaa/hmz.bbbbbbbb"),
        format!("{machine}/tmp/hmz.aaaaaaaa/hmz.bbbbbbbb"),
        format!("{top}/o/homes/hmz.aaaaaaaa/hmz.bbbbbbbb"),
        top.clone(),
    ];
    let sockets = Sockets::at(
        &[PathBuf::from(&machine)],
        &[PathBuf::from(format!("{top}/ssh"))],
        None,
        &write,
    )
    .unwrap();
    // Each as given and as it resolves.
    let resolved = format!("{machine}/homes/hmz.aaaa_0a1/hmz.dddddddd");
    assert_eq!(
        sockets.homes,
        [home.clone(), through, resolved, private, native],
        "{sockets:?}"
    );

    let fence = Fence {
        read: strings(&["/"]),
        write: vec![top.clone(), home.clone()],
        deny: vec![machine.clone()],
        ..Fence::default()
    };
    let sockets = Sockets {
        machine: vec![machine.clone()],
        masters: vec![format!("{top}/ssh")],
        callbacks: Vec::new(),
        homes: vec![home.clone()],
        links: true,
    };
    let (text, params) = profile(&fence, None, &sockets);
    let lines: Vec<&str> = text.lines().collect();
    let named = |path: &str| -> Vec<&str> {
        params
            .iter()
            .filter(|(_, value)| value == path)
            .map(|(name, _)| name.as_str())
            .collect()
    };
    assert!(named(&home).contains(&"H0"), "{params:?}");
    assert_eq!(
        lines[lines.len() - 4..],
        [
            "(deny network-outbound (remote unix-socket (subpath (param \"U0\"))))",
            "(deny file-link (require-all (subpath (param \"U0\")) (require-not (subpath (param \"H0\")))))",
            "(deny network-outbound (remote unix-socket (subpath (param \"U1\"))))",
            "(deny file-link (subpath (param \"U1\")))",
        ],
        "{text}"
    );
}

/// What `python3` runs as, found outside any sandbox: what is run inside one.
fn python() -> String {
    let said = std::process::Command::new("python3")
        .args(["-c", "import sys; print(sys.executable)"])
        .output()
        .expect("python3 runs here");
    String::from_utf8(said.stdout).unwrap().trim().to_owned()
}

/// What [`PROBE`] says of each of `asked`, run by `python` as it is, or inside `fence` kept
/// from `sockets` with the network cut but for `port`; `Err` with what it wrote to standard
/// error where it never got as far as `ready`.
fn probed(
    python: &str,
    held: Option<(&Fence, Option<u16>, &Sockets)>,
    asked: &[String],
) -> Result<Vec<(String, String)>, String> {
    let mut argv: Vec<OsString> = vec![python.into(), "-I".into(), "-c".into(), PROBE.into()];
    argv.extend(asked.iter().map(OsString::from));
    let line = match held {
        Some((fence, port, sockets)) => command(fence, port, sockets, &argv),
        None => argv,
    };
    let out = std::process::Command::new(&line[0])
        .args(&line[1..])
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&out.stdout).into_owned();
    let mut lines = said.lines();
    if lines.next() != Some("ready") {
        return Err(String::from_utf8_lossy(&out.stderr).into_owned());
    }
    Ok(lines
        .filter_map(|one| one.rsplit_once('\t'))
        .map(|(asked, outcome)| (asked.to_owned(), outcome.to_owned()))
        .collect())
}

/// Takes every connection waiting on `listener`; how many there were.
fn taken(listener: &std::os::unix::net::UnixListener) -> usize {
    std::iter::from_fn(|| listener.accept().ok()).count()
}

#[test]
#[cfg_attr(not(target_os = "macos"), ignore = "Seatbelt is a Mac's")]
fn a_fenced_program_connects_beneath_the_machine_directory_to_its_callback_alone() {
    use std::os::unix::fs::PermissionsExt as _;
    use std::os::unix::net::UnixListener;
    use std::path::{Path, PathBuf};

    use coganchor::transport::road::{TURNS, allocated};

    assert!(
        coganchor::fence::seatbelt::available(),
        "sandbox-exec must run here"
    );
    let python = python();
    // The machine directory as the temporary directory names it -- `/var/...` on a Mac -- and
    // as it resolves, in a directory the fence writes, as a Mac's temporary directory holds
    // it where `XDG_RUNTIME_DIR` is unset; two turns' directories in it, as `cog/callbacks.rs`
    // makes them; the turn's own virtual home and another agent's, as `cog/homes.rs` makes them; a
    // directory of ssh masters; links to the machine directory and to a socket in it.
    let dir = tempfile::tempdir().unwrap();
    let top = dir.path().to_str().unwrap().to_owned();
    let named = format!("{top}/m");
    let real = realpath(&named);
    let (own, theirs) = ("tmp/aaaaaa/s", "tmp/bbbbbb/s");
    let masters = format!("{top}/ssh");
    let elsewhere = format!("{top}/o");
    let (home, another) = (
        "homes/hmz.aaaaaaaa/hmz.bbbbbbbb",
        "homes/hmz.cccccccc/hmz.dddddddd",
    );
    for one in ["m/tmp/aaaaaa", "m/tmp/bbbbbb", "ssh", "o"] {
        std::fs::create_dir_all(format!("{top}/{one}")).unwrap();
    }
    for one in [home, another] {
        std::fs::create_dir_all(format!("{named}/{one}")).unwrap();
        std::fs::write(format!("{named}/{one}/f"), "f\n").unwrap();
    }
    for one in ["m/tmp", "m/tmp/aaaaaa", "m/tmp/bbbbbb", "ssh"] {
        let private = std::fs::Permissions::from_mode(0o700);
        std::fs::set_permissions(format!("{top}/{one}"), private).unwrap();
    }
    std::fs::write(format!("{named}/tmp/bbbbbb/said.cjs"), "// theirs\n").unwrap();
    std::os::unix::fs::symlink(&named, format!("{top}/alias")).unwrap();
    std::os::unix::fs::symlink(format!("{named}/x"), format!("{top}/linked")).unwrap();
    let listening = |path: String| {
        let listener = UnixListener::bind(path).unwrap();
        listener.set_nonblocking(true).unwrap();
        listener
    };
    let held = listening(format!("{named}/x"));
    let turn = listening(format!("{named}/{own}"));
    let other = listening(format!("{named}/{theirs}"));
    let master = listening(format!("{masters}/x"));
    let free = listening(format!("{elsewhere}/x"));
    // What production derives, from the machine directory, the masters and the allocation;
    // a socket in the machine directory but in no turn's directory is no allocation.
    let turns = Path::new(&real).join(TURNS);
    let callback = allocated(Path::new(&format!("{named}/{own}")), &turns).unwrap();
    assert!(allocated(Path::new(&format!("{named}/x")), &turns).is_err());
    // Everything around the machine directory written, as a fence writing its workdir writes
    // the temporary directory, and the turn's own virtual home, as its fence grants it.
    let write = vec![realpath(&top), format!("{real}/{home}")];
    let sockets = Sockets::at(
        &[PathBuf::from(&named)],
        &[PathBuf::from(&masters)],
        Some(&callback),
        &write,
    )
    .unwrap();
    assert!(
        sockets.homes.contains(&format!("{real}/{home}")),
        "{sockets:?}"
    );
    // The hard-link row is part of the gate: it checks that no socket beneath the machine
    // directory is given a name elsewhere, and a Seatbelt that cannot deny `file-link` fails
    // this test rather than skipping the row.
    assert!(sockets.links, "this Mac's Seatbelt cannot deny file-link");
    // The machine directory carved out of what is written, as the stores' protection carves
    // it, and the turn's own directory read, as the cog grants it.
    let fence = Fence {
        read: vec!["/".into(), format!("{real}/tmp/aaaaaa")],
        write,
        deny: vec![named.clone(), real.clone()],
        ..Fence::default()
    };
    let ask = |kind: &str, rest: &[&str]| format!("{kind}\t{}", rest.join("\t"));
    // Refused beneath the machine directory, however it is named, and beneath the masters.
    let refused = [
        ask("connect", &[&format!("{named}/x")]),
        ask("connect", &[&format!("{real}/x")]),
        ask("connect", &[&format!("{top}/alias/x")]),
        ask("connect", &[&format!("{top}/linked")]),
        ask("chdir", &[&top, "m/x"]),
        ask("fchdir", &[&top, "m/x"]),
        ask("connect", &[&format!("{named}/{theirs}")]),
        ask("connect", &[&format!("{real}/{theirs}")]),
        ask("connect", &[&format!("{masters}/x")]),
    ];
    // Where this system has the call at all.
    let refused_where_there = [
        ask("connectat", &[&top, "m/x"]),
        ask("pthread_fchdir_np", &[&top, "m/x"]),
    ];
    // An implied connection: refused, or no connection at all.
    let implied = [
        ask("sendto", &[&format!("{named}/x")]),
        ask("sendmsg", &[&format!("{named}/x")]),
    ];
    let reached = [
        ask("connect", &[&format!("{named}/{own}")]),
        ask("connect", &[&format!("{real}/{own}")]),
        ask("connect", &[&format!("{elsewhere}/x")]),
    ];
    // Nothing beneath the machine directory or the masters is linked elsewhere, moved out or
    // onto the turn's own socket, rewritten, made, opened to others or taken away, nor is
    // either moved from its name, though the directory holding them is written: each tried,
    // and what a move would have reached then connected to. Said last, as each changes what
    // the rest find where it is let through.
    let changed = [
        ask("link", &[&format!("{named}/x"), &format!("{top}/hard")]),
        // Into the turn's own home, or of another agent's home, as of anything else there.
        ask(
            "link",
            &[&format!("{named}/x"), &format!("{real}/{home}/h")],
        ),
        ask(
            "link",
            &[&format!("{real}/{another}/f"), &format!("{top}/theirs")],
        ),
        ask(
            "moved",
            &[
                &format!("{named}/x"),
                &format!("{top}/out"),
                &format!("{top}/out"),
            ],
        ),
        ask(
            "moved",
            &[
                &format!("{named}/x"),
                &format!("{named}/{own}"),
                &format!("{named}/{own}"),
            ],
        ),
        ask(
            "moved",
            &[
                &format!("{named}/tmp/bbbbbb"),
                &format!("{top}/stolen"),
                &format!("{top}/stolen/s"),
            ],
        ),
        ask(
            "moved",
            &[&named, &format!("{top}/m-out"), &format!("{top}/m-out/x")],
        ),
        ask(
            "moved",
            &[
                &masters,
                &format!("{top}/ssh-out"),
                &format!("{top}/ssh-out/x"),
            ],
        ),
        ask("written", &[&format!("{named}/tmp/bbbbbb/said.cjs")]),
        ask("written", &[&format!("{named}/new")]),
        ask("mode", &[&format!("{named}/tmp/bbbbbb")]),
        ask("mode", &[&masters]),
        ask("unlinked", &[&format!("{named}/x")]),
    ];

    // A hard link within the turn's own home, as a CLI makes them in its home: taken away again
    // after each run, which makes it.
    let homed = [ask(
        "link",
        &[&format!("{real}/{home}/f"), &format!("{real}/{home}/g")],
    )];

    // Unfenced, every listener is there to be connected to.
    let control: Vec<String> = refused.iter().chain(&reached).cloned().collect();
    let said = probed(&python, None, &control).unwrap();
    assert_eq!(said.len(), control.len(), "{said:?}");
    assert!(said.iter().all(|(_, outcome)| outcome == "ok"), "{said:?}");
    for listener in [&held, &turn, &other, &master, &free] {
        taken(listener);
    }
    // Unfenced, a send to a path on a stream socket that is not connected is refused at once
    // (ENOTCONN): the platform's own answer, which the sandbox's below is set against.
    let said = probed(&python, None, &implied).unwrap();
    assert_eq!(said.len(), implied.len(), "{said:?}");
    assert!(
        said.iter().all(|(_, outcome)| outcome == "ENOTCONN"),
        "{said:?}"
    );
    assert_eq!(taken(&held), 0);

    let mut every: Vec<String> = control.clone();
    every.extend(refused_where_there.iter().cloned());
    every.extend(implied.iter().cloned());
    every.extend(changed.iter().cloned());
    every.extend(homed.iter().cloned());
    let policy = ["EPERM", "EACCES"];
    let mut wrong: Vec<String> = Vec::new();
    for port in [None, Some(9)] {
        let said = probed(&python, Some((&fence, port, &sockets)), &every)
            .unwrap_or_else(|why| panic!("the profile did not apply ({port:?}): {why}"));
        let outcome = |one: &String| {
            said.iter()
                .find(|(asked, _)| asked == one)
                .map_or("not tried", |(_, outcome)| outcome.as_str())
        };
        let mut want = |one: &String, fits: &dyn Fn(&str) -> bool| {
            let got = outcome(one);
            if !fits(got) {
                wrong.push(format!("{one}: {got} ({port:?})"));
            }
        };
        for one in refused.iter().chain(&changed) {
            want(one, &|got| policy.contains(&got));
        }
        for one in &refused_where_there {
            want(one, &|got| got == "absent" || policy.contains(&got));
        }
        // Each send is made without waiting: a socket with a timeout waits first to be
        // writable, which on a Mac one that is not connected never is, so it would never send.
        for one in &implied {
            want(one, &|got| got == "ENOTCONN" || policy.contains(&got));
        }
        for one in reached.iter().chain(&homed) {
            want(one, &|got| got == "ok");
        }
        let _ = std::fs::remove_file(format!("{real}/{home}/g"));
        for (listener, name) in [(&held, "x"), (&other, "theirs"), (&master, "masters")] {
            let got = taken(listener);
            if got > 0 {
                wrong.push(format!(
                    "{got} refused connections reached {name} ({port:?})"
                ));
            }
        }
        taken(&turn);
        taken(&free);
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}
