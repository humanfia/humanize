//! Where `hmz-connector` looks for what is in the home of the user it runs as. Derived from
//! `protocol/connector/`.
//!
//! It runs in a system of the test's own: under another root, whose `/etc/passwd` the test writes,
//! as a user of whom nothing else there knows.
#![cfg(target_os = "linux")]

use std::ffi::CString;
use std::fs;
use std::io::{BufRead, BufReader};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::channel;
use std::time::Duration;

use hmz_connector::net::Secret;
use nix::libc;
use serde_json::json;
use tempfile::TempDir;

/// The number of the user it runs as.
const USER: u32 = 20500;

/// Killed however the test ends.
struct Running(Child);

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

/// Copies a program, or a library of one. Written by a process of its own: a child another test
/// starts while this one held it open to write would hold it too, and it could not be run
/// (`Text file busy`).
fn copies(from: &str, to: &Path) {
    let done = Command::new("cp").arg(from).arg(to).status().unwrap();
    assert!(done.success(), "{from} is not copied");
}

/// A root with this `/etc/passwd`, the connector, and a secret in one home alone.
fn system(passwd: &str, home: &str) -> TempDir {
    let root = TempDir::new().unwrap();
    let at = |name: &str| root.path().join(name.trim_start_matches('/'));
    for one in ["etc", "tmp", "usr/lib"] {
        fs::create_dir_all(at(one)).unwrap();
    }
    fs::write(at("etc/passwd"), passwd).unwrap();
    copies(env!("CARGO_BIN_EXE_hmz-connector"), &at("hmz-connector"));
    // The libraries a build has that is not a static one.
    for one in ["lib", "lib64"] {
        std::os::unix::fs::symlink("usr/lib", at(one)).unwrap();
    }
    let has = Command::new("ldd").arg(at("hmz-connector")).output();
    let has = String::from_utf8(has.unwrap().stdout).unwrap();
    for library in has.split_whitespace().filter(|one| one.starts_with('/')) {
        let named = Path::new(library).file_name().unwrap();
        copies(library, &at("usr/lib").join(named));
    }
    let data = at(home).join(".local/share/hmz");
    fs::create_dir_all(&data).unwrap();
    let secret = Secret::generate().text();
    let entry = json!({"secret": secret, "created": "2026-01-02T03:04:05Z", "used": null});
    let held = json!({ "phone": entry }).to_string();
    fs::write(data.join("secrets.json"), held).unwrap();
    root
}

/// The first line that `hmz-connector tcp 127.0.0.1:0` writes there, with `HOME` as it is said and
/// nothing else in its environment. None where it has written none for longer than it needs.
fn announces(root: &TempDir, home: Option<&str>) -> Option<String> {
    // SAFETY: plain queries.
    let (user, group) = unsafe { (libc::geteuid(), libc::getegid()) };
    let writes = [
        (c"/proc/self/setgroups", "deny".to_owned()),
        (c"/proc/self/uid_map", format!("{USER} {user} 1")),
        (c"/proc/self/gid_map", format!("{USER} {group} 1")),
    ];
    let top = CString::new(root.path().as_os_str().as_bytes()).unwrap();
    let mut command = Command::new("/hmz-connector");
    command.args(["tcp", "127.0.0.1:0"]).env_clear();
    command.envs(home.map(|home| ("HOME", home)));
    command.stdout(Stdio::piped()).stderr(Stdio::null());
    // SAFETY: async-signal-safe calls alone, on memory made before.
    unsafe {
        command.pre_exec(move || {
            let done = |said: libc::c_int| match said {
                0.. => Ok(said),
                _ => Err(std::io::Error::last_os_error()),
            };
            done(libc::unshare(libc::CLONE_NEWUSER))?;
            for (at, said) in &writes {
                let to = done(libc::open(at.as_ptr(), libc::O_WRONLY | libc::O_CLOEXEC))?;
                done(libc::write(to, said.as_ptr().cast(), said.len()) as libc::c_int)?;
            }
            done(libc::chroot(top.as_ptr()))?;
            done(libc::chdir(c"/".as_ptr()))?;
            Ok(())
        });
    }
    let mut running = Running(command.spawn().expect("a user namespace, and a root in it"));
    let said = BufReader::new(running.0.stdout.take().unwrap());
    let (tells, told) = channel();
    std::thread::spawn(move || tells.send(said.lines().next()?.ok()?).ok());
    told.recv_timeout(Duration::from_secs(10)).ok()
}

fn passwd(home: &str) -> String {
    format!(
        "root:x:0:0:root:/root:/bin/sh\n\
         # dana:x:{USER}:{USER}::/home/noted:/bin/sh\n\
         short:x:{USER}\n\
         other:x:2050:{USER}::/home/other:/bin/sh\n\
         dana:x:{USER}:{USER}:Dana:{home}:/bin/sh\n\
         again:x:{USER}:{USER}:Dana:/home/again:/bin/sh\n"
    )
}

fn binds(passwd: &str, secret_in: &str, home: Option<&str>) {
    let said = announces(&system(passwd, secret_in), home);
    let said = said.unwrap_or_else(|| panic!("{secret_in} is not read, HOME being {home:?}"));
    assert!(said.contains("127.0.0.1:"), "{said}");
}

/// REQ-CON-010: with no `HOME` the home is the one of the user's entry in `/etc/passwd`.
#[test]
fn req_con_010_a_listener_without_home() {
    binds(&passwd("/home/dana"), "/home/dana", None);
}

/// REQ-CON-010: a `HOME` that is set counts, whatever `/etc/passwd` has.
#[test]
fn req_con_010_home_set() {
    binds(&passwd("/home/dana"), "/srv/other", Some("/srv/other"));
}

/// REQ-CON-010: an empty home is `/`, in the entry as in `HOME`.
#[test]
fn req_con_010_an_empty_home() {
    binds(&passwd(""), "/", None);
    binds(&passwd("/home/dana"), "/", Some(""));
}

/// REQ-CON-010: a user of whom there is no entry has `/`, as has one where there is no such file.
#[test]
fn req_con_010_a_user_without_an_entry() {
    let others = "root:x:0:0:root:/root:/bin/sh\nother:x:2050:20500::/home/other:/bin/sh\n";
    binds(others, "/", None);
    let system = system(others, "/");
    fs::remove_file(system.path().join("etc/passwd")).unwrap();
    assert!(announces(&system, None).is_some(), "no /etc/passwd");
}
