//! What `hmz-connector stdio --route` makes of a route, by the grammar of
//! `protocol/daemon/asyncapi.yaml` and the refusals of `protocol/connector/`.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::process::{Command, Output, Stdio};

use tempfile::TempDir;

/// A `PATH` whose `ssh` says what it was run with, an argument a line.
struct Doubles(TempDir);

impl Doubles {
    fn new() -> Self {
        let at = TempDir::new().unwrap();
        let program = at.path().join("ssh");
        let said = at.path().join("said");
        let script = format!("#!/bin/sh\nprintf '%s\\n' \"$@\" > '{}'\n", said.display());
        fs::write(&program, script).unwrap();
        fs::set_permissions(&program, fs::Permissions::from_mode(0o755)).unwrap();
        Self(at)
    }

    fn reaches(&self, route: &str) -> Output {
        let path = format!("{}:/usr/bin:/bin", self.0.path().display());
        Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
            .args(["stdio", "--route", route])
            .env("PATH", path)
            .env("HOME", self.0.path())
            .env("XDG_RUNTIME_DIR", self.0.path())
            .stdin(Stdio::null())
            .output()
            .unwrap()
    }

    /// What was run for the route last reached, if anything was.
    fn run(&self) -> Option<Vec<String>> {
        let at = self.0.path().join("said");
        let said = fs::read_to_string(&at).ok()?;
        fs::remove_file(at).unwrap();
        Some(said.lines().map(str::to_owned).collect())
    }
}

fn refused(said: &Output, code: i32, why: &str) {
    let told = String::from_utf8_lossy(&said.stderr);
    assert_eq!(said.status.code(), Some(code), "{told}");
    assert!(told.contains(why), "{told:?} says no {why:?}");
    assert!(said.stdout.is_empty());
}

/// REQ-CON-002, INV-CON-001: ssh is never run for a destination it would read as an option, or as
/// more than one word, however the route spells it.
#[test]
fn req_con_002_a_destination_ssh_would_misread_is_refused_before_ssh_is_run() {
    let doubles = Doubles::new();
    for route in [
        "ssh://-oProxyCommand=x",
        "ssh://%2DoProxyCommand=x",
        "ssh://%2doProxyCommand%3Dx:22",
        "ssh://@-oProxyCommand=x",
        "ssh://-l@box",
        "ssh://%2Dl@box?identity=id",
        "ssh://a%20b",
        "ssh://a%09b",
        "ssh://me%0A@box",
        "ssh://me%0D@box",
        "ssh://box%00",
        "ssh://box%C2%A0",
    ] {
        let said = doubles.reaches(route);
        refused(&said, 1, &format!("{route} cannot be reached from here."));
        assert_eq!(doubles.run(), None, "{route}");
    }
    assert!(doubles.reaches("ssh://me@-box").status.success());
    assert_eq!(
        doubles.run().unwrap()[7..],
        ["me@-box", "hmz connector stdio"]
    );
}
