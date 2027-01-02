//! Machines reached through the real controller: this one, and this one again under another
//! home, reached by a command.

use std::os::unix::fs::DirBuilderExt;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_daemon::coganchor::anchor::{Anchor, Start, check};
use hmz_daemon::coganchor::failure::{errno, is_gone};
use hmz_daemon::coganchor::fence::{Access, Fence, able};
use hmz_daemon::coganchor::flows::{Starting, Worker};
use hmz_daemon::coganchor::running::{Running, Status, Stream};
use hmz_daemon::coganchor::target::{self, LOCAL};
use hmz_daemon::coganchor::turns::{Taking, Turn};
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::EntryKind;
use hmz_daemon::seam::reach::{Answers, Asked, Controller, ControllerSession};
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

use super::far::{Home, PATIENCE};

/// What the anchors here call the directory they export.
const WORK: &str = "/work";

async fn opened(home: &Home, dir: &str) -> (Arc<dyn ControllerSession>, Anchor, String) {
    let (session, real) = (home.session(), home.dir(dir));
    let anchor = Anchor::open(&session, LOCAL, &[(WORK, &real)], None).await;
    (session, anchor.unwrap(), real)
}

fn shell(does: &str) -> Start {
    Start::new(["/bin/sh", "-c", does], WORK)
}

async fn within<T>(does: impl Future<Output = T>) -> T {
    let said = tokio::time::timeout(PATIENCE, does).await;
    said.expect("it did not come to an end in time")
}

async fn until(what: impl Fn() -> bool) {
    within(async {
        while !what() {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await;
}

/// Reads until this much was read, or it ends.
async fn reads(running: &Running, most: usize) -> Vec<u8> {
    let mut said = Vec::new();
    while said.len() < most
        && let Some((_, some)) = within(running.read()).await
    {
        said.extend(some);
    }
    said
}

#[tokio::test(flavor = "multi_thread")]
async fn one_controller_serves_everybody_who_starts_one() {
    let home = Arc::new(Home::real());
    let opens = (0..4).map(|_| {
        let home = home.clone();
        tokio::spawn(async move { home.client().open().await.unwrap() })
    });
    let mut sessions = Vec::new();
    for one in opens.collect::<Vec<_>>() {
        sessions.push(within(one).await.unwrap());
    }
    let pid = home.pid().unwrap();
    for one in &sessions {
        assert_eq!(one.call("fence.able", json!({})).await.unwrap()["fs"], true);
    }
    drop(sessions);
    home.client().open().await.unwrap();
    assert_eq!(home.pid(), Some(pid));
}

// A socket's address holds no path as long as this, however the controller is started or found.
#[tokio::test]
async fn a_controller_is_reached_however_deep_the_machine_directory() {
    let mut home = Home::real();
    let above = home.places.machine.with_file_name("d".repeat(104));
    std::fs::DirBuilder::new()
        .mode(0o700)
        .create(&above)
        .unwrap();
    home.places.machine = above.join("hmz");
    for _ in 0..2 {
        let session = within(home.client().open()).await.unwrap();
        let able = session.call("fence.able", json!({})).await.unwrap();
        assert_eq!(able["fs"], true);
    }
    assert!(home.pid().is_some());
}

#[tokio::test]
async fn files_are_read_and_written_whole() {
    let home = Home::real();
    let (session, anchor, real) = opened(&home, "work").await;
    let whole: Vec<u8> = (0..2_621_440u32).map(|n| (n * 7 % 251) as u8).collect();
    anchor
        .write("/work/a/deep/one", &whole, Some(0o640))
        .await
        .unwrap();
    assert!(std::fs::read(format!("{real}/a/deep/one")).unwrap() == whole);
    assert!(anchor.read("/work/a/deep/one").await.unwrap() == whole);
    anchor.write("/work/a/none", b"", None).await.unwrap();
    assert_eq!(anchor.read("/work/a/none").await.unwrap(), b"");

    let stat = anchor.stat("/work/a/deep/one").await.unwrap();
    assert_eq!(
        (stat.kind, stat.size),
        (EntryKind::File, whole.len() as u64)
    );
    assert_eq!(stat.mode & 0o777, 0o640);
    // Written again with none said, it keeps its own.
    anchor
        .write("/work/a/deep/one", &whole, None)
        .await
        .unwrap();
    let again = anchor.stat("/work/a/deep/one").await.unwrap();
    assert_eq!(again.mode & 0o777, 0o640);
    anchor.symlink("/work/a/link", "deep/one").await.unwrap();
    let mut names = anchor.list("/work/a").await.unwrap();
    names.sort_by(|one, next| one.0.cmp(&next.0));
    let kinds: Vec<_> = names
        .iter()
        .map(|one| (one.0.as_str(), one.1.kind))
        .collect();
    let (dir, link, file) = (EntryKind::Dir, EntryKind::Link, EntryKind::File);
    assert_eq!(kinds, [("deep", dir), ("link", link), ("none", file)]);
    assert_eq!(names[1].1.target.as_deref(), Some("deep/one"));

    let refused = |said: Result<(), Failure>| errno(&said.unwrap_err());
    let over = anchor
        .rename("/work/a/none", "/work/a/deep/one", false)
        .await;
    assert_eq!(refused(over), Some(libc::EEXIST));
    anchor
        .rename("/work/a/none", "/work/moved", false)
        .await
        .unwrap();
    anchor.unlink("/work/moved").await.unwrap();
    let gone = anchor.stat("/work/moved").await.unwrap_err();
    assert_eq!((errno(&gone), is_gone(&gone)), (Some(libc::ENOENT), false));
    assert_eq!(
        refused(anchor.rmdir("/work/a").await),
        Some(libc::ENOTEMPTY)
    );
    assert_eq!(
        refused(anchor.mkdir("/work/a", false).await),
        Some(libc::EEXIST)
    );
    anchor.mkdir("/work/a", true).await.unwrap();
    anchor.symlink("/work/out", "/etc").await.unwrap();
    let out = anchor.read("/work/out/passwd").await.unwrap_err();
    assert_eq!(errno(&out), Some(libc::EXDEV));

    let said = check(&session, LOCAL, &[(WORK, &real)], None, None)
        .await
        .unwrap();
    assert_eq!(said["machine_id"], anchor.machine.0);
    assert_eq!(anchor.machine.1, nix::unistd::getuid().as_raw());
}

#[tokio::test]
async fn a_command_is_fed_read_and_told_of() {
    let home = Home::real();
    let (_session, anchor, _) = opened(&home, "work").await;
    let mut start = shell("cat; echo \"$SAID\" >&2; exit 3");
    start.env = [("SAID".to_owned(), "a word".to_owned())].into();
    let input = b"typed\n".repeat(300_000);
    let running = anchor.start(start).await.unwrap();
    let said = within(running.collect(&input, 1 << 21)).await.unwrap();
    assert_eq!((said.status, said.status.code()), (Status::Exited(3), 3));
    assert!(said.stdout == input);
    assert_eq!((said.stderr, said.cut), (b"a word\n".to_vec(), false));

    let running = anchor.start(shell("echo 0123456789; kill -TERM $$")).await;
    let said = within(running.unwrap().collect(b"", 4)).await.unwrap();
    assert_eq!(
        (said.status, said.status.code()),
        (Status::Signaled(15), 143)
    );
    assert_eq!((said.stdout, said.cut), (b"0123".to_vec(), true));

    let missing = anchor.start(Start::new(["/no/such/program"], WORK)).await;
    assert_eq!(errno(&missing.err().unwrap()), Some(libc::ENOENT));
}

#[tokio::test]
async fn a_command_dropped_is_killed() {
    let home = Home::real();
    let (_session, anchor, real) = opened(&home, "work").await;
    let running = anchor
        .start(shell("echo $$ >pid; exec sleep 600"))
        .await
        .unwrap();
    let at = format!("{real}/pid");
    let pid = || {
        std::fs::read_to_string(&at)
            .ok()?
            .trim()
            .parse::<i32>()
            .ok()
    };
    until(|| pid().is_some()).await;
    drop(running);
    let pid = pid().unwrap();
    // SAFETY: a plain system call, which signals nothing.
    until(|| unsafe { libc::kill(pid, 0) } != 0).await;
}

#[tokio::test]
async fn a_terminal_is_typed_at_and_resized() {
    let home = Home::real();
    let (_session, anchor, _) = opened(&home, "work").await;
    let mut start = shell("stty size; read line; stty size; echo \"got $line\"; read end");
    start.tty = Some((24, 80));
    let running = anchor.start(start).await.unwrap();
    assert_eq!(reads(&running, 7).await, b"24 80\r\n");
    running.resize(50, 132).await.unwrap();
    running.write(b"hello\r").await.unwrap();
    let said = String::from_utf8(reads(&running, 26).await).unwrap();
    assert!(said.ends_with("50 132\r\ngot hello\r\n"), "{said:?}");
    running.signal(libc::SIGHUP).await.unwrap();
    assert_eq!(within(running.wait()).await, Status::Signaled(libc::SIGHUP));
}

// A command that writes more than is read waits, and what it wrote is all there once it is.
#[tokio::test]
async fn a_command_nobody_reads_is_held() {
    let home = Home::real();
    let (_session, anchor, real) = opened(&home, "work").await;
    let much = 64 << 20;
    let writes = format!("head -c {much} /dev/zero; touch done");
    let running = anchor.start(shell(&writes)).await.unwrap();
    tokio::time::sleep(Duration::from_secs(2)).await;
    let done = std::path::PathBuf::from(format!("{real}/done"));
    assert!(!done.exists());
    let mut read = 0;
    while let Some((stream, some)) = within(running.read()).await {
        assert_eq!(stream, Stream::Out);
        read += some.len();
    }
    let ended = (running.status(), running.dropped());
    assert_eq!(read, much, "{ended:?}, and what was dropped");
    assert!(done.exists());
    assert_eq!(running.wait().await, Status::Exited(0));

    // Ended while it is held, it ends all the same, though nobody reads the rest.
    for signal in [None, Some(libc::SIGKILL), Some(libc::SIGTERM)] {
        let running = anchor.start(shell("exec cat /dev/zero")).await.unwrap();
        tokio::time::sleep(Duration::from_millis(500)).await;
        match signal {
            Some(signal) => running.signal(signal).await.unwrap(),
            None => running.kill().await.unwrap(),
        }
        let status = Status::Signaled(signal.unwrap_or(libc::SIGKILL));
        assert_eq!(within(running.wait()).await, status);
    }
}

#[tokio::test]
async fn a_connection_is_made_from_the_machine() {
    let home = Home::real();
    let (_session, anchor, _) = opened(&home, "work").await;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let serves = tokio::spawn(async move {
        let (mut stream, _) = listener.accept().await.unwrap();
        let mut said = Vec::new();
        stream.read_to_end(&mut said).await.unwrap();
        said.reverse();
        stream.write_all(&said).await.unwrap();
    });
    let tunnel = anchor.tunnel("127.0.0.1", port).await.unwrap();
    tunnel.send(b"abc").await.unwrap();
    tunnel.send(b"def").await.unwrap();
    tunnel.finish().await.unwrap();
    let mut said = Vec::new();
    while let Some(some) = within(tunnel.receive()).await.unwrap() {
        said.extend(some);
    }
    assert_eq!(said, b"fedcba");
    serves.await.unwrap();
    let refused = anchor.tunnel("127.0.0.1", port).await.err().unwrap();
    assert_eq!(errno(&refused), Some(libc::ECONNREFUSED));
}

#[tokio::test]
async fn closing_an_anchor_ends_what_is_its() {
    let home = Home::real();
    let (session, anchor, real) = opened(&home, "work").await;
    let other = Anchor::open(&session, LOCAL, &[(WORK, &real)], None)
        .await
        .unwrap();
    let running = anchor.start(shell("exec sleep 600")).await.unwrap();
    let stays = other.start(shell("exec cat")).await.unwrap();
    anchor.close().await;
    anchor.close().await;
    let ended = within(running.wait()).await;
    assert_ne!(ended, Status::Exited(0));
    let why = anchor.stat(WORK).await.unwrap_err();
    assert!(is_gone(&why), "{why}");
    assert!(anchor.start(shell("true")).await.is_err());
    let said = within(stays.collect(b"still here", 100)).await.unwrap();
    assert_eq!(said.stdout, b"still here");
}

#[tokio::test]
async fn a_machine_is_reached_by_a_command() {
    let home = Home::real();
    let (session, real) = (home.session(), home.dir("work"));
    let (command, far) = home.far("box");
    let target = target::exec("box", &[command.to_str().unwrap().to_owned()], false);
    let anchor = Anchor::open(&session, &target, &[(WORK, &real)], None)
        .await
        .unwrap();
    let said = anchor.start(shell("echo \"$HOME\"")).await.unwrap();
    let said = within(said.collect(b"", 4096)).await.unwrap();
    assert_eq!(said.stdout, format!("{}\n", far.display()).into_bytes());
    anchor
        .write("/work/note", b"through it", None)
        .await
        .unwrap();
    assert_eq!(
        std::fs::read(format!("{real}/note")).unwrap(),
        b"through it"
    );

    let nowhere = home.script("nowhere", "echo 'no route there' >&2; exit 255");
    let target = target::exec("nowhere", &[nowhere.to_str().unwrap().to_owned()], false);
    let why = Anchor::open(&session, &target, &[], None)
        .await
        .err()
        .unwrap();
    assert!(is_gone(&why), "{why:?}");
}

#[tokio::test]
async fn a_fence_holds_a_command_there() {
    let home = Home::real();
    let (session, anchor, real) = opened(&home, "work").await;
    let held = able(&session, None, "auto", false).await.unwrap();
    assert_eq!((&held["fs"], &held["net"]), (&json!(true), &json!(true)));
    std::fs::write(format!("{real}/note"), "kept").unwrap();
    let fence = Fence {
        rules: vec![("/".into(), Access::None), (".".into(), Access::Read)],
        online: false,
        hosts: Vec::new(),
    };
    let mut start = shell("cat note; echo changed >note");
    start.fence = Some(fence.told());
    let running = anchor.start(start).await.unwrap();
    let said = within(running.collect(b"", 4096)).await.unwrap();
    assert_eq!(said.stdout, b"kept");
    assert_ne!(said.status, Status::Exited(0));
    assert_eq!(std::fs::read(format!("{real}/note")).unwrap(), b"kept");
}

/// Answers each call of a worker's with what it was called with.
struct Runner(Mutex<Vec<(String, String)>>);

#[async_trait]
impl Answers for Runner {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        self.0.lock().unwrap().push((asked.of, asked.kind));
        let call: Value = serde_json::from_str(&asked.line).unwrap();
        let said = json!({ "jsonrpc": "2.0", "id": call["id"], "result": call["params"] });
        Ok(Some(said.to_string()))
    }
}

const WORKER: &str = r#"
import json, os, socket, sys, time
token, at = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)
one = socket.socket(socket.AF_UNIX)
one.connect(at)
hello = {"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}}
def kept(look):
    try:
        return not look()
    except OSError:
        return True
machine = os.path.dirname(os.path.dirname(os.path.dirname(at)))
out = kept(lambda: open(machine + "/node.json")) and kept(lambda: os.listdir(machine))
said = {"at": at, "env": os.environ.get("A"), "own": os.environ.get("XDG_RUNTIME_DIR"), "out": out}
call = {"jsonrpc": "2.0", "id": 1, "method": "worker.take", "params": said}
one.sendall((json.dumps(hello) + "\n" + json.dumps(call) + "\n").encode())
print(one.makefile().readline().strip(), flush=True)
time.sleep(600)
"#;

/// The interpreter of the PATH itself: a Mac's own `/usr/bin/python3` asks Xcode which it is, and
/// writes down what that said, which a fence keeps it from.
fn python3() -> String {
    let path = std::env::var_os("PATH").unwrap();
    let mut found = std::env::split_paths(&path).map(|one| one.join("python3"));
    let found = found.find(|one| one.is_file()).unwrap();
    let found = found.canonicalize().unwrap();
    found.into_os_string().into_string().unwrap()
}

// REQ-COGANCHOR-011: its
// fence keeps it out of the machine directory of the node there, which its own environment does
// not name, and leaves none where that environment would have it.
#[tokio::test]
async fn a_worker_on_another_machine_calls_back_through_the_controller() {
    let home = Home::real();
    let unnamed = std::path::PathBuf::from(format!("/tmp/hmz-{}", nix::unistd::getuid()));
    let before = unnamed.exists();
    let session = home.session();
    let (command, far) = home.far("box");
    let runner = Arc::new(Runner(Mutex::default()));
    let callbacks = session.answers(runner.clone()).await.unwrap();
    let fence = Fence {
        rules: vec![("/".into(), Access::Read)],
        online: true,
        hosts: Vec::new(),
    };
    let starting = Starting {
        target: target::exec("box", &[command.to_str().unwrap().to_owned()], false),
        token: None,
        argv: vec![python3(), "-c".to_owned(), WORKER.to_owned()],
        cwd: Some("/".into()),
        env: Some([("A".to_owned(), "b".to_owned())].into()),
        fence: fence.told(),
        callbacks: callbacks.clone(),
    };
    let worker = Worker::start(&session, starting.clone()).await.unwrap();
    let mut said = Vec::new();
    while !said.ends_with(b"\n")
        && let Some((Stream::Out, some)) = within(worker.read()).await
    {
        said.extend(some);
    }
    let said: Value = serde_json::from_slice(&said).unwrap();
    let at = said["result"]["at"].as_str().unwrap();
    assert!(at.starts_with(far.to_str().unwrap()), "{at}");
    assert_eq!(said["result"]["env"], "b");
    assert_eq!(said["result"]["own"], Value::Null);
    assert!(far.join("run/hmz/node.json").exists());
    assert_eq!(
        said["result"]["out"], true,
        "it reads the machine directory"
    );
    let heard = runner.0.lock().unwrap().clone();
    assert_eq!(heard, [(worker.id().to_owned(), "flow".to_owned())]);
    assert_eq!(worker.machine.1, nix::unistd::getuid().as_raw());
    let exports = [(WORK, home.dir("work"))];
    let exports = exports.each_ref().map(|one| (one.0, one.1.as_str()));
    let anchor = Anchor::open(&session, LOCAL, &exports, None).await.unwrap();
    let granted = within(worker.grant(&anchor)).await.unwrap();
    assert!(!granted.scope.is_empty() && !granted.authority.is_empty());
    assert_eq!(worker.status(), None);
    worker.stop().await.unwrap();
    assert_eq!(within(worker.wait()).await, Status::Stopped);
    worker.stop().await.unwrap();
    assert_eq!(unnamed.exists(), before, "{} is left", unnamed.display());

    let params = json!({ "callbacks": callbacks });
    session.call("callbacks.close", params).await.unwrap();
    let why = Worker::start(&session, starting).await.err().unwrap();
    assert_eq!(why.code, Some(404), "{why}");
}

/// Answers no call before whoever made it waits for it no more, and says so then.
struct Patient(tokio::sync::mpsc::UnboundedSender<String>);

#[async_trait]
impl Answers for Patient {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        asked.cancelled.cancelled().await;
        let _ = self.0.send(asked.line);
        Ok(None)
    }
}

const LEAVES: &str = r#"
import json, os, socket, time
token, at = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)
one = socket.socket(socket.AF_UNIX)
one.connect(at)
hello = {"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}}
one.sendall((json.dumps(hello) + "\nasked\n").encode())
time.sleep(1)
one.close()
time.sleep(600)
"#;

// What it asked is given up as it closes the connection, though it goes on
// running.
#[tokio::test]
async fn a_worker_on_another_machine_that_hung_up_is_told_of() {
    let home = Home::real();
    let session = home.session();
    let (command, _) = home.far("box");
    let (told, mut given_up) = tokio::sync::mpsc::unbounded_channel();
    let callbacks = session.answers(Arc::new(Patient(told))).await.unwrap();
    let starting = Starting {
        target: target::exec("box", &[command.to_str().unwrap().to_owned()], false),
        token: None,
        argv: ["/usr/bin/python3", "-c", LEAVES].map(str::to_owned).into(),
        cwd: Some("/".into()),
        env: None,
        fence: Fence {
            rules: Vec::new(),
            online: true,
            hosts: Vec::new(),
        }
        .told(),
        callbacks: callbacks.clone(),
    };
    let worker = Worker::start(&session, starting).await.unwrap();
    assert_eq!(within(given_up.recv()).await.unwrap(), "asked");
    assert_eq!(worker.status(), None, "the worker goes on");
    worker.stop().await.unwrap();
    let params = json!({ "callbacks": callbacks });
    session.call("callbacks.close", params).await.unwrap();
}

#[tokio::test]
async fn a_turn_of_this_machine_is_taken_and_logged() {
    let home = Home::real();
    let (session, real) = (home.session(), home.dir("work"));
    let mut taking = Taking {
        argv: [
            "/bin/sh",
            "-c",
            "read line; echo \"$line $A\"; exec sleep 600",
        ]
        .map(str::to_owned)
        .into(),
        cwd: Some(real),
        env: Some([("A".to_owned(), "b".to_owned())].into()),
        ..Taking::default()
    };
    let turn = Turn::start(&session, taking.clone()).await.unwrap();
    let pid = turn.pid.unwrap();
    turn.running.write(b"say\n").await.unwrap();
    assert_eq!(reads(&turn.running, 6).await, b"say b\n");
    turn.running.signal(libc::SIGTERM).await.unwrap();
    assert_eq!(within(turn.running.wait()).await, Status::Signaled(15));
    // SAFETY: a plain system call, which signals nothing.
    until(|| unsafe { libc::kill(pid, 0) } != 0).await;
    taking.argv = vec!["/no/such/agent".into()];
    let why = Turn::start(&session, taking).await.err().unwrap();
    assert_eq!(errno(&why), Some(libc::ENOENT));
}

#[tokio::test]
async fn a_controller_that_went_is_started_again() {
    let home = Home::real();
    let (session, anchor, real) = opened(&home, "work").await;
    let running = anchor.start(shell("exec sleep 600")).await.unwrap();
    let first = home.pid().unwrap();
    // SAFETY: the process is this home's controller, which holds its record.
    unsafe { libc::kill(first, libc::SIGKILL) };
    assert_eq!(within(running.wait()).await, Status::Lost);
    let exports = [(WORK, real.as_str())];
    let again = within(Anchor::open(&session, LOCAL, &exports, None))
        .await
        .unwrap();
    assert_ne!(home.pid(), Some(first));
    assert_ne!(again.id(), anchor.id());
    assert!(is_gone(&anchor.stat(WORK).await.unwrap_err()));
    assert_eq!(again.stat(WORK).await.unwrap().kind, EntryKind::Dir);
}
