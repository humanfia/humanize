//! The roads to other machines, and the Unix sockets on them, by stand-ins for `ssh` and `srun`.
//!
//! A socket path has 104 bytes on macOS, its NUL included. A Mac's `TMPDIR` spends 49 of them and a
//! fenced process's more, so the sockets are looked at here under one so long that nothing beneath
//! it would fit.

use std::fs;
use std::io::{BufRead as _, BufReader, Write as _};
use std::os::unix::fs::{FileTypeExt as _, MetadataExt as _, PermissionsExt as _};
use std::os::unix::net::UnixListener;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use controlled::{BIN, Far, Machine, python};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;

/// The longest path a Unix socket is bound at on every machine: a Mac's.
const LONGEST: usize = 103;

/// `command`, with no `XDG_RUNTIME_DIR`, and a temporary directory with no room under it for any
/// socket: that directory.
fn cramped(machine: &Machine, command: &mut Command) -> PathBuf {
    let long = machine.directory(&"t".repeat(LONGEST));
    command.env_remove("XDG_RUNTIME_DIR").env("TMPDIR", &long);
    long
}

/// The machine directory in a temporary directory.
fn in_temporary(under: &Path) -> PathBuf {
    under.join(format!("hmz-{}", nix::unistd::getuid()))
}

/// Its directory is the machine directory's, never one of a temporary directory that every fenced
/// program may write in, however long that leaves its socket's path: bound through the directory,
/// and reached from inside it.
#[test]
fn a_native_turns_relay_binds_its_socket_however_long_its_path() {
    let machine = Machine::new();
    let mut command = machine.command(BIN);
    let long = cramped(&machine, &mut command);
    let mut relay = command
        .args(["internal", "relay", "--cli", "tix"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut said = String::new();
    let mut stdout = BufReader::new(relay.stdout.take().unwrap());
    stdout.read_line(&mut said).unwrap();
    let dir = PathBuf::from(said.trim());
    let socket = dir.join("s");

    assert!(socket.starts_with(in_temporary(&long)), "{said}");
    assert!(socket.as_os_str().len() > LONGEST);
    assert!(fs::metadata(&socket).unwrap().file_type().is_socket());
    assert!(dir.join("tix").is_file());
    assert_eq!(
        fs::canonicalize(dir.join("coganchor")).unwrap(),
        fs::canonicalize(BIN).unwrap()
    );
    let connects = "import socket; socket.socket(socket.AF_UNIX).connect('s')";
    let reached = Command::new(python())
        .args(["-I", "-c", connects])
        .current_dir(&dir)
        .status()
        .unwrap();
    assert!(reached.success());

    drop(relay.stdin.take());
    assert!(relay.wait().unwrap().success());
    assert!(!dir.exists(), "the directory goes with the relay");
}

#[test]
fn the_shared_anchors_socket_is_reached_however_long_its_path() {
    let machine = Machine::new();
    let mut command = machine.command(BIN);
    let kept = in_temporary(&cramped(&machine, &mut command));
    let mut attached = command
        .args(["attach", "anchor", "--idle", "30"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let hello = json!({
        "jsonrpc": "2.0", "id": 1, "method": "node.hello", "params": {"protocol": "3.0.0"},
    });
    let mut stdin = attached.stdin.take().unwrap();
    stdin.write_all(format!("{hello}\n").as_bytes()).unwrap();
    let mut said = String::new();
    let mut stdout = BufReader::new(attached.stdout.take().unwrap());
    stdout.read_line(&mut said).unwrap();
    drop(stdin);
    attached.wait().unwrap();
    // Before it is ended, which takes the socket away.
    let socket = kept.join("anchor.sock");
    assert!(socket.as_os_str().len() > LONGEST);
    assert!(fs::metadata(socket).unwrap().file_type().is_socket());
    let record: Value =
        serde_json::from_slice(&fs::read(kept.join("anchor.json")).unwrap()).unwrap();
    let pid = nix::unistd::Pid::from_raw(record["pid"].as_i64().unwrap() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();

    let said: Value = serde_json::from_str(&said).unwrap();
    assert_eq!(said["result"]["role"], "anchor", "{said}");
}

/// Every argv that a controller of `machine`'s started ssh with, to a target whose sessions the
/// stand-in refuses once it has written them down.
fn roads(machine: &mut Machine, target: &str) -> Vec<Vec<String>> {
    let far = Far::new(machine);
    machine.set("FAKE_FAIL_SSH", "session recorded");
    machine
        .controlled()
        .refused("anchors.open", json!({"target": target, "exports": []}));
    let calls = far.calls("ssh");
    assert!(!calls.is_empty());
    calls
}

/// The path of the control socket that an ssh is told of, if it is.
fn control_path(argv: &[String]) -> Option<&str> {
    let mut named = argv
        .iter()
        .filter_map(|word| word.strip_prefix("ControlPath="));
    let first = named.next();
    assert_eq!(named.next(), None, "{argv:?}");
    first
}

const WITH_OPTIONS: &str = "ssh://me@box?F=/dev/null&IdentityFile=/k";

fn controls() -> String {
    format!("hmz-ssh-{}", nix::unistd::getuid())
}

#[test]
fn an_ssh_control_socket_fits_however_long_the_temporary_directory_is() {
    let mut machine = Machine::new();
    let long = machine.directory(&"t".repeat(LONGEST));
    machine.set("XDG_RUNTIME_DIR", &long);
    machine.set("TMPDIR", &long);

    for argv in roads(&mut machine, WITH_OPTIONS) {
        let path = control_path(&argv).expect("a control socket");
        let control = Path::new(path).parent().unwrap();
        assert_eq!(control.file_name().unwrap(), &*controls());
        assert!(!control.starts_with(&long), "{path}");
        assert_eq!(fs::metadata(control).unwrap().mode() & 0o777, 0o700);
        // What ssh binds first, before it renames it to the path it was told: `%C`, 16 digits.
        let bound = path.replace("%C", &"c".repeat(40)) + "." + &"0".repeat(16);
        assert!(bound.len() <= LONGEST, "{bound}");
        drop(UnixListener::bind(&bound).unwrap());
        fs::remove_file(bound).unwrap();
    }
}

#[test]
fn an_ssh_control_directory_not_this_users_alone_is_not_shared() {
    let mut machine = Machine::new();
    // Short enough to be used rather than passed over for `/tmp`.
    let kept = tempfile::tempdir_in("/tmp").unwrap();
    let runtime = fs::canonicalize(kept.path()).unwrap();
    let control = runtime.join(controls());
    fs::create_dir(&control).unwrap();
    fs::set_permissions(&control, fs::Permissions::from_mode(0o755)).unwrap();
    machine.set("XDG_RUNTIME_DIR", &runtime);

    for argv in roads(&mut machine, WITH_OPTIONS) {
        assert_eq!(control_path(&argv), None, "{argv:?}");
        assert!(!argv.iter().any(|one| one == "ControlMaster=auto"));
    }
}

/// A private control socket is given to ssh unless its own configuration names one for the host,
/// which the ssh of this machine reads.
#[test]
fn a_road_follows_the_hosts_ssh_config() {
    for (configured, says) in [
        (true, "ControlPath /custom/%C"),
        (false, "ControlMaster auto"),
        (false, ""),
    ] {
        let mut machine = Machine::new();
        let config = machine.dir.join("ssh config");
        fs::write(&config, format!("Host box\n  {says}\n")).unwrap();
        machine.set("FAKE_SSH_CONFIG_READER", "/usr/bin/ssh");
        let config = config.to_str().unwrap().replace(' ', "%20");
        let target = format!("ssh://guest@box:2222?F={config}");

        for argv in roads(&mut machine, &target) {
            let has = |word: &str| argv.iter().any(|one| one == word);
            assert_eq!(has("ControlMaster=auto"), !configured, "{says}: {argv:?}");
            assert_eq!(has("ControlPersist=120"), !configured, "{says}: {argv:?}");
            let path = control_path(&argv);
            assert_eq!(path.is_none(), configured, "{says}: {argv:?}");
            let named = format!("/{}/%C-", controls());
            assert!(path.is_none_or(|path| path.contains(&named)), "{path:?}");
        }
    }
}

/// A job of a Slurm cluster is reached by `srun`, over the Python it is told of there.
#[cfg(target_os = "linux")]
#[test]
fn a_slurm_job_is_reached_by_srun() {
    let mut machine = Machine::new();
    let far = Far::new(&mut machine);
    let project = machine.directory("project");
    fs::write(project.join("a.txt"), "a").unwrap();
    let mut control = machine.controlled();

    let target = format!("slurm://101?python={}", python());
    let anchor = control.anchor(&target, "/project", &project);
    let ran = control.ran(
        json!({
            "anchor": anchor, "cwd": "/project", "env": {}, "tty": false,
            "argv": ["/bin/sh", "-c", "echo made > b.txt; cat a.txt"],
        }),
        b"",
    );

    assert_eq!(ran.unwrap().well(), "a");
    assert_eq!(fs::read_to_string(project.join("b.txt")).unwrap(), "made\n");
    let calls = far.calls("srun");
    assert!(!calls.is_empty());
    for argv in calls {
        assert_eq!(argv[..2], ["--jobid=101", "--overlap"], "{argv:?}");
    }
}
