//! Which `hmz-daemon` `hmz-connector stdio` starts where none runs, and what it says where that
//! fails. Derived from `protocol/connector/`.

use std::fs;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant};

use tempfile::TempDir;

const VERSION: &str = env!("CARGO_PKG_VERSION");

/// A machine with a connector of its own, apart from every daemon that was built.
struct Machine(TempDir);

impl Machine {
    fn new() -> Self {
        let at = TempDir::new().unwrap();
        let connector = at.path().join("own/hmz-connector");
        fs::create_dir(at.path().join("own")).unwrap();
        fs::create_dir(at.path().join("path")).unwrap();
        let built = env!("CARGO_BIN_EXE_hmz-connector");
        if fs::hard_link(built, &connector).is_err() {
            fs::copy(built, &connector).unwrap();
        }
        Self(at)
    }

    fn at(&self, name: &str) -> PathBuf {
        self.0.path().join(name)
    }

    /// The programs directory of a version.
    fn programs(&self, version: &str) -> PathBuf {
        self.at("data/hmz/programs").join(version)
    }

    /// Puts a program in a directory: it notes where it is and what it was started with, says that
    /// it is of a version where it is asked, and does what `script` says.
    fn puts(&self, directory: &Path, name: &str, version: &str, script: &str) -> PathBuf {
        fs::create_dir_all(directory).unwrap();
        let at = directory.join(name);
        let script = format!(
            "#!/bin/sh\n\
             [ \"$1\" = --version ] && echo '{name} {version} (protocol 1.2.3)' && exit\n\
             printf '%s|%s|%s' '{}' \"$1 $2\" \"${{HMZ_PYTHON-unset}}\" >> '{}'\n{script}\n",
            at.display(),
            self.at("started").display(),
        );
        fs::write(&at, script).unwrap();
        fs::set_permissions(&at, fs::Permissions::from_mode(0o755)).unwrap();
        at
    }

    fn command(&self) -> Command {
        let mut command = Command::new(self.at("own/hmz-connector"));
        command
            .arg("stdio")
            .env("HOME", self.0.path())
            .env("XDG_RUNTIME_DIR", self.0.path())
            .env("XDG_DATA_HOME", self.at("data"))
            .env(
                "PATH",
                format!("{}:/usr/bin:/bin", self.at("path").display()),
            )
            .env_remove("HMZ_PYTHON")
            .stdin(Stdio::null());
        command
    }

    /// Runs it where nothing comes up, which is known as soon as the start of it ends, and answers
    /// what it writes on standard error.
    fn refused(&self, mut command: Command) -> String {
        let began = Instant::now();
        let said: Output = command.output().unwrap();
        assert!(began.elapsed() < Duration::from_secs(8), "{said:?}");
        assert_eq!(said.status.code(), Some(1), "{said:?}");
        assert!(said.stdout.is_empty());
        String::from_utf8(said.stderr).unwrap()
    }

    /// What was started, and with what.
    fn started(&self) -> String {
        fs::read_to_string(self.at("started")).unwrap_or_default()
    }

    /// Which `hmz-daemon` it starts.
    fn starts(&self) -> PathBuf {
        let _ = fs::remove_file(self.at("started"));
        self.refused(self.command());
        self.started().split('|').next().unwrap().into()
    }
}

/// REQ-CON-009 (One beside it, One in the programs directory, One of another version on PATH).
#[test]
fn req_con_009_the_daemon_it_starts() {
    let machine = Machine::new();
    let path = machine.at("path");
    machine.puts(&path, "hmz-daemon", "9.9.9", "exit 1");
    // Of no version it can run, and so not started.
    assert_eq!(machine.starts(), PathBuf::new());

    let after = machine.puts(&machine.at("after"), "hmz-daemon", VERSION, "exit 1");
    let mut command = machine.command();
    command.env(
        "PATH",
        format!(
            "relative:{}:{}",
            path.display(),
            machine.at("after").display()
        ),
    );
    machine.refused(command);
    assert!(machine.started().starts_with(after.to_str().unwrap()));

    machine.puts(&path, "hmz-daemon", VERSION, "exit 1");
    machine.puts(&machine.programs("9.9.9"), "hmz-daemon", VERSION, "exit 1");
    assert_eq!(machine.starts(), path.join("hmz-daemon"));

    let ours = machine.puts(&machine.programs(VERSION), "hmz-daemon", VERSION, "exit 1");
    assert_eq!(machine.starts(), ours);

    let beside = machine.puts(&machine.at("own"), "hmz-daemon", VERSION, "exit 1");
    assert_eq!(machine.starts(), beside);
}

/// REQ-CON-009: beside it is beside the file, and not beside a link to it.
#[test]
fn req_con_009_links_to_it_are_followed() {
    let machine = Machine::new();
    let links = machine.at("links");
    machine.puts(&links, "hmz-daemon", VERSION, "exit 1");
    let beside = machine.puts(&machine.at("own"), "hmz-daemon", VERSION, "exit 1");
    let link = links.join("hmz-connector");
    symlink(machine.at("own/hmz-connector"), &link).unwrap();
    let mut command = Command::new(link);
    command
        .arg("stdio")
        .env("HOME", machine.0.path())
        .env("XDG_RUNTIME_DIR", machine.0.path())
        .stdin(Stdio::null());
    machine.refused(command);
    assert!(machine.started().starts_with(beside.to_str().unwrap()));
}

/// REQ-CON-009 (None).
#[test]
fn req_con_009_no_daemon_and_an_hmz() {
    let machine = Machine::new();
    machine.puts(&machine.at("path"), "hmz", VERSION, "exit 1");
    let mut command = machine.command();
    command.env("HMZ_PYTHON", machine.at("path/hmz"));
    let why = machine.refused(command);
    assert!(
        why.starts_with("hmz: the daemon cannot be reached: "),
        "{why}"
    );
    assert!(why.contains("hmz-daemon"), "{why}");
    assert_eq!(machine.started(), "");
}

/// REQ-CON-009 (A Python the user named), and hmz-daemon(1): `daemon --ready-fd`.
#[test]
fn req_con_009_the_python_the_user_named() {
    let machine = Machine::new();
    let own = machine.at("own");
    let daemon = machine.puts(&own, "hmz-daemon", VERSION, "exit 1");
    let mut command = machine.command();
    command.env("HMZ_PYTHON", "/opt/its own/python3");
    machine.refused(command);
    let expected = format!(
        "{}|daemon --ready-fd|/opt/its own/python3",
        daemon.display()
    );
    assert_eq!(machine.started(), expected);
}

/// REQ-CON-002: a daemon that does not come up is said to, and why, as soon as it is known.
#[test]
fn req_con_002_a_daemon_that_does_not_come_up_says_why() {
    let machine = Machine::new();
    let own = machine.at("own");
    let begins = "hmz: the daemon cannot be reached: ";

    machine.puts(
        &own,
        "hmz-daemon",
        VERSION,
        "echo 'no room' > /dev/fd/$3; exit 1",
    );
    assert_eq!(
        machine.refused(machine.command()),
        format!("{begins}no room\n")
    );

    machine.puts(&own, "hmz-daemon", VERSION, "echo gone >&2; exit 3");
    let why = machine.refused(machine.command());
    assert_eq!(
        why,
        format!("{begins}starting it ended with exit status: 3\n")
    );
    // What it writes besides goes to its log, which nobody else can read.
    let log = machine.at("hmz/daemon.log");
    assert_eq!(fs::read_to_string(&log).unwrap(), "gone\n");
    assert_eq!(
        fs::metadata(&log).unwrap().permissions().mode() & 0o777,
        0o600
    );
    let directory = fs::metadata(machine.at("hmz")).unwrap();
    assert_eq!(directory.permissions().mode() & 0o777, 0o700);

    machine.puts(&own, "hmz-daemon", VERSION, "exit 0");
    let why = machine.refused(machine.command());
    assert!(
        why.starts_with(begins) && why.contains(log.to_str().unwrap()),
        "{why}"
    );

    fs::write(own.join("hmz-daemon"), "#!/none/such\n").unwrap();
    let why = machine.refused(machine.command());
    assert!(
        why.starts_with(&format!("{begins}starting it with ")),
        "{why}"
    );
}

/// REQ-CON-002: nothing is started in a directory that somebody else could write.
#[test]
fn req_con_002_a_directory_others_can_write_is_not_used() {
    let machine = Machine::new();
    machine.puts(&machine.at("own"), "hmz-daemon", VERSION, "exit 0");
    fs::create_dir(machine.at("hmz")).unwrap();
    fs::set_permissions(machine.at("hmz"), fs::Permissions::from_mode(0o777)).unwrap();
    let why = machine.refused(machine.command());
    assert!(
        why.contains("is not a directory only this user can write"),
        "{why}"
    );
    assert_eq!(machine.started(), "");
}

/// REQ-CON-002, effects.yaml: a daemon is started where no `--route` is given, and for none that
/// is.
#[test]
fn req_con_002_a_route_starts_no_daemon() {
    let machine = Machine::new();
    machine.puts(&machine.at("own"), "hmz-daemon", VERSION, "exit 0");
    let mut command = machine.command();
    command.args(["--route", "unix:"]);
    let why = machine.refused(command);
    assert!(
        why.starts_with("hmz: the daemon cannot be reached: "),
        "{why}"
    );
    assert_eq!(machine.started(), "");
}
