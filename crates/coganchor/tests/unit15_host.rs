//! `coganchor host`: detaching, the record and its lock, handing connections to the worker,
//! stopping it, and the settle run after a worker that did not end well.

use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::time::{Duration, Instant};

const COGANCHOR: &str = env!("CARGO_BIN_EXE_coganchor");

/// A private directory for one host's socket and record.
fn place() -> (tempfile::TempDir, PathBuf, PathBuf) {
    let dir = tempfile::tempdir().unwrap();
    std::fs::set_permissions(dir.path(), std::fs::Permissions::from_mode(0o700)).unwrap();
    let socket = dir.path().join("h.sock");
    let record = dir.path().join("h.json");
    (dir, socket, record)
}

fn host(socket: &Path, record: &Path, extra: &[&str], program: &[&str]) -> Output {
    Command::new(COGANCHOR)
        .arg("host")
        .arg("--socket")
        .arg(socket)
        .arg("--record")
        .arg(record)
        .args(extra)
        .arg("--")
        .args(program)
        // The host keeps standard error, so a pipe there would never close while it runs.
        .stderr(errors(socket))
        .output()
        .map(|mut out| {
            out.stderr = std::fs::read(socket.with_extension("err")).unwrap_or_default();
            out
        })
        .unwrap()
}

fn errors(socket: &Path) -> std::fs::File {
    std::fs::File::create(socket.with_extension("err")).unwrap()
}

fn read(record: &Path) -> serde_json::Value {
    serde_json::from_slice(&std::fs::read(record).unwrap()).unwrap()
}

/// Waits until the record reads `state`, and returns it.
fn until(record: &Path, state: &str) -> serde_json::Value {
    let began = Instant::now();
    loop {
        if let Ok(raw) = std::fs::read(record)
            && let Ok(said) = serde_json::from_slice::<serde_json::Value>(&raw)
            && said["state"] == state
        {
            return said;
        }
        assert!(
            began.elapsed() < Duration::from_secs(30),
            "the record never read {state}"
        );
        std::thread::sleep(Duration::from_millis(50));
    }
}

fn pid_of(out: &Output) -> i32 {
    let said = String::from_utf8_lossy(&out.stdout);
    said.trim()
        .strip_prefix("listening ")
        .unwrap_or_else(|| panic!("not listening: {said:?} {:?}", out.stderr))
        .parse()
        .unwrap()
}

#[test]
fn a_host_detaches_says_its_pid_and_ends_with_its_worker() {
    let (_dir, socket, record) = place();
    let out = host(&socket, &record, &[], &["/bin/sh", "-c", "sleep 0.3"]);
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    let pid = pid_of(&out);
    let running = read(&record);
    assert_eq!(running["pid"], pid);
    assert_eq!(running["state"], "running");
    assert!(running["worker"].is_i64());
    assert!(socket.exists());
    let mode = std::fs::metadata(&record).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600);

    let ended = until(&record, "ended");
    assert_eq!(ended["status"], 0);
    assert!(ended["worker"].is_null());
    assert!(!socket.exists(), "the socket outlived its worker");
}

#[test]
fn a_second_host_on_one_record_is_refused_while_the_first_runs() {
    let (_dir, socket, record) = place();
    let first = host(&socket, &record, &[], &["/bin/sh", "-c", "sleep 3"]);
    let pid = pid_of(&first);
    let second = host(&socket, &record, &[], &["/bin/sh", "-c", "true"]);
    assert_eq!(second.status.code(), Some(1));
    let said = String::from_utf8_lossy(&second.stderr);
    assert!(said.contains(&format!("is held by pid {pid}")), "{said}");
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(pid),
        nix::sys::signal::Signal::SIGTERM,
    );
    until(&record, "ended");
}

#[test]
fn every_connection_is_handed_to_the_worker_on_descriptor_three() {
    let (dir, socket, record) = place();
    // The worker answers two connections, then ends.
    let worker = r#"
import os, socket
assert os.environ["COGANCHOR_HOST_FD"] == "3"
pair = socket.socket(fileno=3)
for n in range(2):
    byte, fds, _, _ = socket.recv_fds(pair, 1, 1)
    assert byte == b"c", byte
    with socket.socket(fileno=fds[0]) as one:
        one.sendall(f"hello {n}".encode())
"#;
    let script = dir.path().join("worker.py");
    std::fs::write(&script, worker).unwrap();
    let out = host(
        &socket,
        &record,
        &[],
        &["python3", script.to_str().unwrap()],
    );
    pid_of(&out);
    for n in 0..2 {
        let mut stream = UnixStream::connect(&socket).unwrap();
        let mut said = String::new();
        stream.read_to_string(&mut said).unwrap();
        assert_eq!(said, format!("hello {n}"));
    }
    assert_eq!(until(&record, "ended")["status"], 0);
}

#[test]
fn a_worker_that_ignores_a_stop_is_killed_and_then_settled() {
    let (dir, socket, record) = place();
    let settled = dir.path().join("settled");
    let worker = format!(
        "if [ -n \"$COGANCHOR_SETTLE\" ]; then \
         [ -z \"$COGANCHOR_HOST_FD\" ] && echo \"$COGANCHOR_SETTLE\" > {}; exit 0; fi; \
         trap '' TERM; while :; do sleep 0.1; done",
        settled.display()
    );
    let out = host(
        &socket,
        &record,
        &["--stop-wait", "0.5"],
        &["/bin/sh", "-c", &worker],
    );
    let pid = pid_of(&out);
    std::thread::sleep(Duration::from_millis(200));
    nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(pid),
        nix::sys::signal::Signal::SIGTERM,
    )
    .unwrap();
    let ended = until(&record, "ended");
    assert_eq!(ended["status"], 128 + 9);
    assert_eq!(std::fs::read_to_string(&settled).unwrap().trim(), "137");
    assert!(!socket.exists());
}

#[test]
fn a_worker_that_ends_well_is_not_settled() {
    let (dir, socket, record) = place();
    let settled = dir.path().join("settled");
    let worker = format!(
        "if [ -n \"$COGANCHOR_SETTLE\" ]; then touch {}; fi; exit 0",
        settled.display()
    );
    pid_of(&host(&socket, &record, &[], &["/bin/sh", "-c", &worker]));
    assert_eq!(until(&record, "ended")["status"], 0);
    assert!(!settled.exists());
}

#[test]
fn a_socket_in_a_directory_others_can_write_is_refused() {
    let (dir, socket, record) = place();
    std::fs::set_permissions(dir.path(), std::fs::Permissions::from_mode(0o777)).unwrap();
    let out = host(&socket, &record, &[], &["/bin/sh", "-c", "true"]);
    assert_eq!(out.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out.stderr).contains("nobody else can write"));
    assert!(!socket.exists());
}

#[test]
fn no_program_and_a_bad_stop_wait_are_usage_errors() {
    let (_dir, socket, record) = place();
    assert_eq!(host(&socket, &record, &[], &[]).status.code(), Some(2));
    let out = host(&socket, &record, &["--stop-wait", "-1"], &["true"]);
    assert_eq!(out.status.code(), Some(2));
}
