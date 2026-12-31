//! Which program `hmz-connector stdio` runs on the host of an `ssh` route or in a WSL distribution.
//! Derived from `protocol/connector/`. The host is a home of its own, which stand-ins for `ssh` and
//! `wsl.exe` run the command in as a login does.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

use tempfile::TempDir;

const VERSION: &str = env!("CARGO_PKG_VERSION");

struct Host(TempDir);

impl Host {
    fn new() -> Self {
        let host = Self(TempDir::new().unwrap());
        for one in ["bin", "path", "home"] {
            fs::create_dir(host.at(one)).unwrap();
        }
        let there = format!(
            "exec env -i HOME='{home}' PATH='{path}:/usr/bin:/bin' SHELL=/bin/sh",
            home = host.at("home").display(),
            path = host.at("path").display(),
        );
        // `ssh` hands the login shell its last argument; `wsl.exe` runs what follows `--exec`.
        host.puts(
            "bin/ssh",
            &format!("for one; do :; done\n{there} /bin/sh -c \"$one\""),
        );
        host.puts(
            "bin/wsl.exe",
            &format!("while [ \"$1\" != --exec ]; do shift; done\nshift\n{there} \"$@\""),
        );
        host
    }

    fn at(&self, name: &str) -> PathBuf {
        self.0.path().join(name)
    }

    fn puts(&self, name: &str, script: &str) -> PathBuf {
        let at = self.at(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(&at, format!("#!/bin/sh\n{script}\n")).unwrap();
        fs::set_permissions(&at, fs::Permissions::from_mode(0o755)).unwrap();
        at
    }

    /// Puts an `hmz-connector` of a version there, which says where it is and what it is run with.
    fn connector(&self, directory: &str, version: &str) {
        let script = format!(
            "[ \"$1\" = --version ] && echo 'hmz-connector {version} (protocol 1.2.3)' && exit\n\
             echo \"{directory} $*\"; cat"
        );
        self.puts(&format!("{directory}/hmz-connector"), &script);
    }

    fn reaches(&self, route: &str) -> Output {
        let sent = self.at("sent");
        fs::write(&sent, "over the wire\n").unwrap();
        Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
            .args(["stdio", "--route", route])
            .env(
                "PATH",
                format!("{}:/usr/bin:/bin", self.at("bin").display()),
            )
            .env("HOME", self.at("here"))
            .env("XDG_RUNTIME_DIR", self.at("here"))
            .env("XDG_DATA_HOME", "/of/this/machine")
            .stdin(Stdio::from(fs::File::open(&sent).unwrap()))
            .output()
            .unwrap()
    }

    /// What runs there, over either kind of route: it has the wire, whole, and nothing else is on it.
    fn runs(&self, expected: &str) {
        for route in ["ssh://box", "wsl", "wsl:Ubuntu"] {
            let said = self.reaches(route);
            assert!(said.status.success(), "{route}: {said:?}");
            assert_eq!(
                String::from_utf8_lossy(&said.stdout),
                format!("{expected}\nover the wire\n"),
                "{route}: {}",
                String::from_utf8_lossy(&said.stderr),
            );
        }
    }
}

const PROGRAMS: &str = "home/.local/share/hmz/programs";

/// REQ-CON-011 (A host with programs alone, Another version first on PATH, A host provisioned by
/// another release): each choice before the next, and none of an `hmz`.
#[test]
fn req_con_011_the_first_there_is_of() {
    let host = Host::new();
    host.puts("path/hmz", "echo \"hmz $*\"; cat");
    host.connector("path", "9.9.9");
    host.runs("path stdio");
    for version in ["0.5.9", "0.5.10", "0.5.10-rc.1"] {
        host.connector(&format!("{PROGRAMS}/{version}"), version);
    }
    // None of a release.
    host.connector(&format!("{PROGRAMS}/.new-9.9.9"), "9.9.9");
    host.runs(&format!("{PROGRAMS}/0.5.10 stdio"));
    host.connector("home/.local/bin", VERSION);
    host.runs("home/.local/bin stdio");
    host.connector(&format!("{PROGRAMS}/{VERSION}"), VERSION);
    host.runs(&format!("{PROGRAMS}/{VERSION} stdio"));
}

/// REQ-CON-011 (A data directory set in the login profile).
#[test]
fn req_con_011_as_the_login_shell_has_them() {
    let host = Host::new();
    let data = host.at("the data");
    let profile = format!(
        "export XDG_DATA_HOME='{}'; echo Welcome; echo Hello >&2; read line\n",
        data.display()
    );
    fs::write(host.at("home/.profile"), profile).unwrap();
    host.connector(&format!("the data/hmz/programs/{VERSION}"), VERSION);
    host.runs(&format!("the data/hmz/programs/{VERSION} stdio"));
}

/// REQ-CON-011 (A host with none): with nothing of Humanize, and with an `hmz` alone, which is not
/// run at all.
#[test]
fn req_con_011_a_host_with_none() {
    let host = Host::new();
    let ran = host.at("ran");
    let before = every(&host.at("home"));
    for has_hmz in [false, true] {
        if has_hmz {
            host.puts("path/hmz", &format!(": >'{}'; cat", ran.display()));
        }
        for route in ["ssh://box", "wsl"] {
            let said = host.reaches(route);
            assert_eq!(said.status.code(), Some(1), "{said:?}");
            assert!(said.stdout.is_empty(), "{said:?}");
            let why = String::from_utf8_lossy(&said.stderr);
            assert!(why.contains("hmz-connector is not installed"), "{why}");
        }
    }
    assert_eq!(every(&host.at("home")), before);
    assert!(!ran.exists());
}

fn every(at: &Path) -> Vec<PathBuf> {
    let read = fs::read_dir(at).unwrap();
    read.map(|one| one.unwrap().path()).collect()
}
