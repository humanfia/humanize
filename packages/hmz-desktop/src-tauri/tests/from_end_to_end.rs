//! The app itself on macOS, started as somebody starts it, with a stand-in for the
//! `hmz-connector` of its version among the programs of this machine.
#![cfg(target_os = "macos")]

use std::{
    os::unix::{fs::PermissionsExt, net::UnixStream},
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

/// Where the instance that runs listens, whoever started it.
const RUNNING: &str = "/tmp/ai_humanfia_hmz_si.sock";

/// Says that it is there, keeps the first line the page says, and answers what it is given to. One
/// started later says nothing. Each ends with its input, or as it is interrupted.
const CONNECTOR: &str = r#"#!/bin/sh
if [ "$*" = --version ]; then echo "hmz-connector 0.0.0"; exit; fi
echo '{"hmz":"stdio/1"}'
if [ "$*" = stdio ] && mkdir "$HOME/first"; then
  read -r line
  printf '%s' "$line" > "$HOME/first/line"
  echo $$ > "$HOME/first/pid"
  until [ -e "$HOME/answer" ]; do sleep 0.05; done
  cat "$HOME/answer"
fi
exec cat > /dev/null
"#;

/// The app, ended with the test.
struct App(Child);

impl Drop for App {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
        let _ = std::fs::remove_file(RUNNING);
    }
}

/// Waits until something is there, which is said where it never is.
fn eventually<T>(what: &str, seconds: u64, looks: impl Fn() -> Option<T>) -> T {
    let began = Instant::now();
    loop {
        if let Some(one) = looks() {
            return one;
        }
        assert!(began.elapsed() < Duration::from_secs(seconds), "{what}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// REQ-DESKTOP-002, INV-DESKTOP-001: the page it opens is carried to `hmz-connector stdio` and back,
/// which is ended once the page is done with it, and a log that is too long is begun afresh.
#[test]
fn it_carries_its_page_to_the_connector_and_keeps_its_log_short() {
    // An app of this machine's user would be told of this one, and is not this test's to end.
    assert!(UnixStream::connect(RUNNING).is_err(), "an instance runs");
    let home = tempfile::tempdir().unwrap();
    let writes = |at: &str, text: &str| {
        let at = home.path().join(at);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(&at, text).unwrap();
        at
    };
    let connector = writes(".local/share/hmz/programs/0.0.0/hmz-connector", CONNECTOR);
    std::fs::set_permissions(&connector, PermissionsExt::from_mode(0o755)).unwrap();
    let log = writes(
        "Library/Logs/ai.humanfia.hmz/Humanize Desktop.log",
        &"x".repeat(40_001),
    );
    let app = Command::new(env!("CARGO_BIN_EXE_hmz-desktop"))
        .current_dir(home.path())
        .env("HOME", home.path())
        .env_remove("XDG_DATA_HOME")
        .stdin(Stdio::null())
        .spawn()
        .unwrap();
    let _app = App(app);

    let read = |at: &Path| std::fs::read_to_string(at).ok();
    let pid = eventually("the page never said anything to hmz-connector", 90, || {
        read(&home.path().join("first/pid"))?.trim().parse().ok()
    });
    let asked = read(&home.path().join("first/line")).unwrap();
    let asked: serde_json::Value = serde_json::from_str(&asked).unwrap();
    assert_eq!(asked["method"], "session.hello", "{asked}");
    // SAFETY: with no signal, `kill` only says whether the process is there.
    let runs = || unsafe { libc::kill(pid, 0) } == 0;
    assert!(runs());

    // Refused, the page closes the pipe: by itself it would give up after 30 seconds and no sooner.
    let refused = serde_json::json!({
        "jsonrpc": "2.0", "id": asked["id"], "error": {"code": -32600, "message": "not today"}
    });
    let answer = writes("answer.new", &format!("{refused}\n"));
    std::fs::rename(answer, home.path().join("answer")).unwrap();
    eventually("hmz-connector goes on", 20, || (!runs()).then_some(()));

    let said = read(&log).unwrap();
    assert!(said.len() < 40_001, "{} bytes", said.len());
    assert!(said.contains("the window shows"), "{said}");
    let logs = std::fs::read_dir(log.parent().unwrap()).unwrap();
    assert_eq!(logs.count(), 1);
}
