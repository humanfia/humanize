//! A second launch on macOS, where an instance runs already.
#![cfg(target_os = "macos")]

use std::{
    io::Read,
    os::unix::net::UnixListener,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

/// Where the instance that runs listens, whoever started it.
const RUNNING: &str = "/tmp/ai_humanfia_hmz_si.sock";

/// The socket of an instance this test stands in for, gone with it.
struct Instance(UnixListener);

impl Drop for Instance {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(RUNNING);
    }
}

/// REQ-DESKTOP-001.
#[test]
fn a_second_launch_hands_its_arguments_over_and_ends_with_0() {
    // Refused where an app of this machine's user runs: that one is not this test's to take.
    let instance = Instance(UnixListener::bind(RUNNING).expect("no instance runs here"));
    let home = tempfile::tempdir().unwrap();
    let mut second = Command::new(env!("CARGO_BIN_EXE_hmz-desktop"))
        .arg("./run-001.hmzepic")
        .current_dir(home.path())
        .env("HOME", home.path())
        .stdin(Stdio::null())
        .spawn()
        .unwrap();

    instance.0.set_nonblocking(true).unwrap();
    let began = Instant::now();
    let mut stream = loop {
        match instance.0.accept() {
            Ok((stream, _)) => break stream,
            Err(_) if began.elapsed() < Duration::from_secs(60) => {
                if let Some(status) = second.try_wait().unwrap() {
                    panic!("it ended with {status} and said nothing");
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(why) => {
                let _ = second.kill();
                panic!("it said nothing: {why}");
            }
        }
    };
    stream.set_nonblocking(false).unwrap();
    let mut said = String::new();
    stream.read_to_string(&mut said).unwrap();
    assert!(
        said.split('\0').any(|one| one == "./run-001.hmzepic"),
        "{said:?}"
    );
    // Where it was typed, which the path is read from.
    let typed = home.path().canonicalize().unwrap();
    assert!(said.contains(typed.to_str().unwrap()), "{said:?}");
    assert_eq!(second.wait().unwrap().code(), Some(0));
}
