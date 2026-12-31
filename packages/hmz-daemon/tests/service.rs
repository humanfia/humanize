//! Black-box tests of `hmz-daemon service` on Linux, with a `systemctl` that is a double: nothing
//! here asks the service manager of whoever runs them. Derived from
//! `protocol/daemon/{hmz-daemon.1.scd,behavior.md}`. What `launchctl` is asked on macOS has tests
//! beside the code.
#![cfg(target_os = "linux")]

mod common;

use std::ffi::OsStr;
use std::fs;
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::Duration;

use serde_json::{Value, json};

use common::IsolatedEnv;
use common::pythons::{script, started_as};

/// Writes down what it is asked, fails at what it is told to fail at, and has the service run what
/// its file says as it is started.
const SYSTEMCTL: &str = r#"
[ "$1" = --user ] || exit 9
shift
echo "$*" >> "$SYSTEMD/calls"
if [ -e "$SYSTEMD/fails-$1" ]; then cat "$SYSTEMD/fails-$1" >&2; exit 1; fi
case "$1" in
show-environment) cat "$SYSTEMD/environment" 2>/dev/null || :;;
show) cat "$SYSTEMD/shown";;
enable) [ -e "$SYSTEMD/runs" ] || cp "$SYSTEMD/unit" "$SYSTEMD/runs" 2>/dev/null || :;;
restart) cp "$SYSTEMD/unit" "$SYSTEMD/runs";;
disable) cp "$SYSTEMD/unit" "$SYSTEMD/ended" 2>/dev/null || :; rm -f "$SYSTEMD/runs";;
esac"#;

const UNIT: &str = "systemd/user/hmz-daemon.service";

/// A home with a service manager of its own.
struct Managed {
    env: IsolatedEnv,
    systemd: PathBuf,
    path: String,
}

impl Managed {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let systemd = env.tmp.path().join("systemd");
        script(&systemd.join("bin/systemctl"), SYSTEMCTL);
        let path = format!("{}:/usr/bin:/bin", systemd.join("bin").display());
        let managed = Self { env, systemd, path };
        // Where the service is written, for the double to read as it starts it.
        symlink(managed.at(), managed.systemd.join("unit")).unwrap();
        managed
    }

    fn at(&self) -> PathBuf {
        self.env.tmp.path().join(".config").join(UNIT)
    }

    fn cmd(&self) -> Command {
        let mut command = self.env.cmd();
        command
            .env("PATH", &self.path)
            .env("SYSTEMD", &self.systemd);
        command.env_remove("HUMANIZE_HOME");
        command
    }

    fn asks(&self, args: &[&str]) -> Output {
        self.cmd().arg("service").args(args).output().unwrap()
    }

    /// Does it, and answers what the service manager was asked for it.
    fn does(&self, args: &[&str]) -> Vec<String> {
        let _ = fs::remove_file(self.systemd.join("calls"));
        let said = self.asks(args);
        assert_eq!((said.status.code(), err(&said)), (Some(0), String::new()));
        self.calls()
    }

    fn calls(&self) -> Vec<String> {
        let calls = fs::read_to_string(self.systemd.join("calls")).unwrap_or_default();
        let asked = calls.lines().filter(|one| *one != "show-environment");
        asked.map(str::to_owned).collect()
    }

    fn runs(&self) -> String {
        fs::read_to_string(self.systemd.join("runs")).unwrap()
    }

    fn written(&self) -> String {
        fs::read_to_string(self.at()).unwrap()
    }

    fn writes(&self, text: &str) {
        fs::create_dir_all(self.at().parent().unwrap()).unwrap();
        fs::write(self.at(), text).unwrap();
    }
}

fn out(said: &Output) -> String {
    String::from_utf8(said.stdout.clone()).unwrap()
}

fn err(said: &Output) -> String {
    String::from_utf8(said.stderr.clone()).unwrap()
}

/// What a refusal says, on standard error or as JSON.
fn refused(managed: &Managed, args: &[&str]) -> String {
    let said = managed.asks(args);
    assert_eq!((said.status.code(), out(&said)), (Some(1), String::new()));
    let said = err(&said);
    let said = said
        .strip_prefix("hmz-daemon service: ")
        .unwrap()
        .trim_end();
    let json = managed.asks(&[args, &["--json"]].concat());
    assert_eq!((json.status.code(), err(&json)), (Some(1), String::new()));
    let json: Value = serde_json::from_slice(&json.stdout).unwrap();
    assert_eq!(json, json!({"error": {"code": 0, "message": said}}));
    said.to_owned()
}

const ENABLE: &str = "enable --now hmz-daemon.service";
const RESTART: &str = "restart hmz-daemon.service";
const DISABLE: &str = "disable --now hmz-daemon.service";

/// REQ-DAEMON-083 (Installing on Linux): it is written with the locations and the `PATH` of its
/// caller, the unset among them, enabled and started; and doing it again starts nothing anew.
#[test]
fn req_daemon_083_installing_it() {
    let managed = Managed::new();
    let (tmp, bin) = (managed.env.tmp.path().display(), &managed.path);
    let mut command = managed.cmd();
    command
        .args(["service", "install"])
        .env("XDG_STATE_HOME", "/of 100% \"$x\"\\");
    command
        .env("PATH", format!("bin:{bin}::."))
        .env_remove("XDG_CACHE_HOME");
    let said = command.output().unwrap();
    assert_eq!((said.status.code(), err(&said)), (Some(0), String::new()));
    let at = managed.at();
    let line = format!("hmz-daemon service: installed {}\n", at.display());
    assert_eq!(out(&said), line);
    let written = managed.written();
    let program = common::daemon_bin();
    for one in [
        "UnsetEnvironment=HUMANIZE_HOME".to_owned(),
        "UnsetEnvironment=XDG_CACHE_HOME".to_owned(),
        format!("Environment=\"XDG_CONFIG_HOME={tmp}/config\""),
        format!("Environment=\"XDG_DATA_HOME={tmp}/data\""),
        format!("Environment=\"XDG_RUNTIME_DIR={tmp}/runtime\""),
        r#"Environment="XDG_STATE_HOME=/of 100%% \"$x\"\\""#.to_owned(),
        format!("Environment=\"PATH={bin}\""),
        format!(r#"ExecStart="/bin/sh" "-c" "exec \"$$0\" \"$$@\"" "{program}" "serve""#),
        "KillMode=process".to_owned(),
        "OOMPolicy=continue".to_owned(),
        "Restart=always".to_owned(),
        "WantedBy=default.target".to_owned(),
    ] {
        assert!(written.lines().any(|line| line == one), "{one}: {written}");
    }
    // The machine directory is not in the temporary one.
    assert!(!written.contains("TMPDIR"));
    assert_eq!(at.metadata().unwrap().permissions().mode() & 0o777, 0o600);
    assert_eq!(managed.calls(), ["daemon-reload", ENABLE]);
    assert_eq!(managed.runs(), written);

    let calls = managed.does(&["install", "--json"]);
    assert_eq!(
        calls.last().unwrap(),
        "daemon-reload",
        "its settings differ"
    );
    assert!(calls.contains(&RESTART.to_owned()));
    let calls = managed.does(&["install"]);
    assert_eq!(calls, ["daemon-reload", ENABLE]);
    let said = managed.asks(&["install", "--json"]);
    let said: Value = serde_json::from_slice(&said.stdout).unwrap();
    assert_eq!(said, json!({"action": "installed", "path": at}));
}

/// hmz-daemon(1), *service*: the temporary directory is written down where the machine directory is
/// in it.
#[test]
fn req_daemon_083_the_temporary_directory() {
    let managed = Managed::new();
    let mut command = managed.cmd();
    command
        .args(["service", "install"])
        .env_remove("XDG_RUNTIME_DIR");
    assert!(command.status().unwrap().success());
    let tmp = managed.env.tmp.path().display();
    let written = managed.written();
    assert!(written.contains("UnsetEnvironment=XDG_RUNTIME_DIR\n"));
    assert!(
        written.contains(&format!("Environment=\"TMPDIR={tmp}\"\n")),
        "{written}"
    );
}

/// REQ-DAEMON-083 (Another service is there): one that runs otherwise is started anew by what is
/// written now. One it was not started anew by is the next time, and none is left half told.
#[test]
fn req_daemon_083_another_service_is_there() {
    let managed = Managed::new();
    let theirs = "[Service]\nExecStart=\"/bin/sh\" \"-c\" \"x\" \"/opt/hmz\" \"serve\"\n";
    managed.writes(theirs);
    let mode = fs::Permissions::from_mode(0o640);
    fs::set_permissions(managed.at(), mode).unwrap();
    fs::write(managed.systemd.join("runs"), theirs).unwrap();

    let fails = managed.systemd.join("fails-restart");
    fs::write(&fails, "Job failed.\n").unwrap();
    assert_eq!(refused(&managed, &["install"]), "Job failed.");
    assert_eq!(managed.runs(), theirs);
    fs::remove_file(&fails).unwrap();
    let calls = managed.does(&["install"]);
    assert_eq!(calls, ["daemon-reload", ENABLE, RESTART, "daemon-reload"]);
    let program = common::daemon_bin();
    assert!(managed.runs().contains(program), "{}", managed.runs());
    let mode = managed.at().metadata().unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o640, "whose mode is left");
    let written = managed.written();
    assert_eq!(managed.does(&["install"]), ["daemon-reload", ENABLE]);
    assert_eq!(managed.written(), written);
}

/// REQ-DAEMON-083 (The service of 0.5): `hmz` has no `serve` any more, and that service fails each
/// time it is started; it is enabled, and by what is written now started.
#[test]
fn req_daemon_083_the_service_of_0_5() {
    let managed = Managed::new();
    let bin = &managed.path;
    for is_beta in [true, false] {
        // 0.5.0-beta.1 had all it started end with it.
        let ends = if is_beta {
            ""
        } else {
            "KillMode=process\nOOMPolicy=continue\n"
        };
        let theirs = format!(
            "[Unit]\nDescription=hmz service\n\n[Service]\nEnvironment=\"PATH={bin}\"\n\
             ExecStart=\"/bin/sh\" \"-c\" \"exec \\\"$$0\\\" \\\"$$@\\\"\" \"/opt/hmz\" \"serve\"\n\
             Restart=always\nRestartSec=5\n{ends}\n[Install]\nWantedBy=default.target\n"
        );
        managed.writes(&theirs);
        fs::write(managed.systemd.join("runs"), &theirs).unwrap();
        let calls = managed.does(&["install"]);
        assert_eq!(calls, ["daemon-reload", ENABLE, RESTART, "daemon-reload"]);
        let program = common::daemon_bin();
        for unit in [managed.runs(), managed.written()] {
            assert!(
                unit.contains(&format!("\"{program}\" \"serve\"\n")),
                "{unit}"
            );
            assert!(!unit.contains("/opt/hmz"), "{unit}");
            // By which it is stopped, so that its runners go on.
            assert!(unit.contains("\nKillMode=process\n"), "{unit}");
        }
        // Which it is to run from now on: once more, there is nothing to do.
        assert_eq!(managed.does(&["install"]), ["daemon-reload", ENABLE]);
    }
}

/// hmz-daemon(1), FILES: it is where the service manager looks, not where the caller's
/// configuration is.
#[test]
fn req_daemon_083_where_the_manager_looks() {
    let managed = Managed::new();
    let theirs = managed.env.tmp.path().join("of the manager");
    // As systemctl(1) writes one with a space.
    let said = format!("LANG=C\nXDG_CONFIG_HOME=$'{}'\n", theirs.display());
    fs::write(managed.systemd.join("environment"), said).unwrap();
    managed.does(&["install"]);
    assert!(theirs.join(UNIT).is_file() && !managed.at().exists());
    assert!(!managed.env.config.join("systemd").exists());
    managed.does(&["uninstall"]);
    assert!(!theirs.join(UNIT).exists());
    // Which is to be named in full.
    fs::write(
        managed.systemd.join("environment"),
        "XDG_CONFIG_HOME=here\n",
    )
    .unwrap();
    managed.does(&["install"]);
    assert!(managed.at().is_file());
}

/// REQ-DAEMON-083 (A location that cannot be written down).
#[test]
fn req_daemon_083_a_location_that_cannot_be_written_down() {
    let managed = Managed::new();
    for (name, value) in [
        ("XDG_DATA_HOME", &b"/srv/\x01data"[..]),
        ("XDG_CACHE_HOME", b"/srv/\x7f"),
        ("PATH", b"/usr/bin:/b\x1bin"),
        ("XDG_STATE_HOME", b"/srv/\xff"),
    ] {
        let mut command = managed.cmd();
        command
            .args(["service", "install"])
            .env(name, OsStr::from_bytes(value));
        let said = command.output().unwrap();
        assert_eq!((said.status.code(), out(&said)), (Some(1), String::new()));
        assert!(err(&said).contains(name), "{}", err(&said));
        assert!(!managed.env.tmp.path().join(".config").exists());
    }
}

/// hmz-daemon(1), *service*: it runs this very program, by the path it was started by: a link to it
/// is what whoever updates it changes.
#[test]
fn req_daemon_083_it_runs_this_very_program() {
    let managed = Managed::new();
    let bin = managed.env.tmp.path().join("own bin");
    fs::create_dir(&bin).unwrap();
    let link = bin.join("hmz-daemon");
    symlink(common::daemon_bin(), &link).unwrap();
    let path = format!("{}:{}", bin.display(), managed.path);
    let said = format!("\"{}\" \"serve\"\n", link.display());

    let mut by_path = managed.cmd();
    by_path.env("PATH", &path);
    let mut by_name = Command::new("/bin/sh");
    by_name.args(["-c", "exec hmz-daemon service install"]);
    let mut relative = started_as(Path::new("./hmz-daemon"), &managed.cmd());
    relative.args(["service", "install"]).current_dir(&bin);
    for (name, value) in by_path.get_envs() {
        by_name.env(name, value.unwrap_or_default());
    }
    by_name.env_remove("HUMANIZE_HOME");
    for mut command in [by_name, relative] {
        assert!(command.status().unwrap().success());
        assert!(managed.written().contains(&said), "{}", managed.written());
        fs::remove_file(managed.at()).unwrap();
    }
}

/// effects.yaml, hmz-daemon(1), EXIT STATUS: what the service manager says of why it fails is said.
#[test]
fn req_daemon_083_a_manager_that_fails() {
    let managed = Managed::new();
    let fails = |verb: &str| managed.systemd.join(format!("fails-{verb}"));
    fs::write(fails("enable"), "Failed to connect to bus\n").unwrap();
    assert_eq!(refused(&managed, &["install"]), "Failed to connect to bus");
    fs::write(fails("enable"), "").unwrap();
    assert!(refused(&managed, &["install"]).contains("systemctl"));
    fs::remove_file(fails("enable")).unwrap();
    managed.does(&["install"]);
    for (verb, does) in [("disable", "uninstall"), ("show", "status")] {
        fs::write(fails(verb), "Not now\n").unwrap();
        assert_eq!(refused(&managed, &[does]), "Not now");
        assert!(managed.at().is_file(), "it is installed still");
    }
    // And where there is no such program.
    let none = managed.env.tmp.path().join("none");
    fs::create_dir(&none).unwrap();
    let mut command = managed.cmd();
    let said = command.args(["service", "uninstall"]).env("PATH", none);
    let said = said.output().unwrap();
    assert_eq!(said.status.code(), Some(1));
    assert!(err(&said).contains("systemctl"), "{}", err(&said));
}

/// REQ-DAEMON-084 (One that runs, None installed), whichever release installed it.
#[test]
fn req_daemon_084_removing_it() {
    let managed = Managed::new();
    let at = managed.at();
    let none = format!("no service is installed at {}", at.display());
    assert_eq!(refused(&managed, &["uninstall"]), none);
    for as_json in [false, true] {
        match as_json {
            false => managed.writes("[Service]\nExecStart=/opt/hmz serve\n"),
            true => drop(managed.does(&["install"])),
        }
        let _ = fs::remove_file(managed.systemd.join("calls"));
        let args: &[&str] = if as_json {
            &["uninstall", "--json"]
        } else {
            &["uninstall"]
        };
        let said = managed.asks(args);
        assert_eq!((said.status.code(), err(&said)), (Some(0), String::new()));
        match as_json {
            false => {
                let line = format!("hmz-daemon service: uninstalled {}\n", at.display());
                assert_eq!(out(&said), line);
            }
            true => {
                let said: Value = serde_json::from_slice(&said.stdout).unwrap();
                assert_eq!(said, json!({"action": "uninstalled", "path": at}));
            }
        }
        assert!(!at.exists());
        // One of a release that had all it started end with it is told not to first.
        let calls: &[&str] = match as_json {
            false => &["daemon-reload", DISABLE, "daemon-reload"],
            true => &[DISABLE, "daemon-reload"],
        };
        assert_eq!(managed.calls(), calls);
        let ended = fs::read_to_string(managed.systemd.join("ended")).unwrap();
        assert!(
            ended.lines().any(|line| line == "KillMode=process"),
            "{ended}"
        );
    }
    // One masked is not one, and stays masked.
    symlink("/dev/null", &at).unwrap();
    assert_eq!(refused(&managed, &["uninstall"]), none);
    assert!(at.is_symlink());
}

/// hmz-daemon(1), *service*: *status* says whether it is installed, enabled and active, its file
/// and its pid.
#[test]
fn req_daemon_083_what_is_told_of_it() {
    let managed = Managed::new();
    let at = managed.at();
    let told = |said: &str| {
        fs::write(managed.systemd.join("shown"), said).unwrap();
        let (text, json) = (
            managed.asks(&["status"]),
            managed.asks(&["status", "--json"]),
        );
        assert_eq!((text.status.code(), json.status.code()), (Some(0), Some(0)));
        assert_eq!(err(&text) + &err(&json), "");
        (
            out(&text),
            serde_json::from_slice::<Value>(&json.stdout).unwrap(),
        )
    };
    let whole = |installed: bool, enabled: bool, active: bool, pid: Option<i32>| {
        json!({
            "manager": "systemd", "installed": installed, "enabled": enabled, "active": active,
            "pid": pid, "path": at,
        })
    };
    let (text, json) = told("");
    assert_eq!(json, whole(false, false, false, None));
    assert_eq!(
        text,
        format!("systemd service not installed ({})\n", at.display())
    );
    assert!(
        managed.calls().is_empty(),
        "it was asked of a service that is not there"
    );

    managed.does(&["install"]);
    let (text, json) = told("MainPID=41\nActiveState=active\nUnitFileState=enabled\n");
    assert_eq!(json, whole(true, true, true, Some(41)));
    let line = format!(
        "systemd service active, enabled, pid 41 ({})\n",
        at.display()
    );
    assert_eq!(text, line);
    let (text, json) = told("MainPID=0\nActiveState=activating\nUnitFileState=disabled\n");
    assert_eq!(json, whole(true, false, false, None));
    let line = format!("systemd service inactive, disabled ({})\n", at.display());
    assert_eq!(text, line);
}

/// REQ-DAEMON-083, REQ-DAEMON-084: one that installs waits for whoever installs or removes it, by
/// whichever program, and writes it where that one removed it.
#[test]
fn req_daemon_084_one_at_a_time() {
    let managed = Managed::new();
    managed.writes("[Service]\n");
    let held = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(managed.at());
    let held = held.unwrap();
    // SAFETY: a plain system call on a descriptor open here.
    assert_eq!(unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX) }, 0);
    let mut waits = managed.cmd();
    let waits = waits.args(["service", "install"]).stdout(Stdio::null());
    let mut waits = waits.spawn().unwrap();
    std::thread::sleep(Duration::from_millis(700));
    assert!(waits.try_wait().unwrap().is_none(), "it did not wait");
    assert_eq!(managed.written(), "[Service]\n");
    fs::remove_file(managed.at()).unwrap();
    drop(held);
    assert!(waits.wait().unwrap().success());
    assert!(managed.written().contains("ExecStart="));
    assert_eq!(
        managed.calls(),
        ["daemon-reload", ENABLE],
        "none was there to restart"
    );
}
