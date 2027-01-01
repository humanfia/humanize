//! The double does what the controller does, and what is written over it does too.

use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

use serde_json::Value;

use super::anchor::{Anchor, Start};
use super::failure::{errno, is_gone};
use super::fake::{Does, FakeController};
use super::flows::{Starting, Worker};
use super::running::{Fenced, Status, Stream};
use super::turns::{Taking, Turn};
use super::*;
use crate::seam::env::EntryKind;
use crate::seam::reach::{Answers, Asked};

async fn opened(far: &Arc<FakeController>) -> (Arc<dyn ControllerSession>, Anchor) {
    let session = far.open().await.unwrap();
    let anchor = Anchor::open(
        &session,
        "ssh://far",
        &[("/", "/"), ("/work", "/a/b")],
        None,
    );
    let anchor = anchor.await.unwrap();
    (session, anchor)
}

fn echoes() -> Arc<FakeController> {
    FakeController::new(|_| Does::Echoes)
}

/// Lets everything spawned do what it can.
async fn settles() {
    for _ in 0..50 {
        tokio::task::yield_now().await;
    }
}

#[tokio::test]
async fn files_are_kept_as_a_machine_keeps_them() {
    let far = echoes();
    far.puts("/a/b/one", b"1");
    let (_session, anchor) = opened(&far).await;
    assert_eq!(anchor.read("/work/one").await.unwrap(), b"1");
    assert_eq!(anchor.read("/a/b/one").await.unwrap(), b"1");
    let whole = vec![7; CHUNK * 2 + 3];
    anchor.write("/work/deep/two", &whole, None).await.unwrap();
    assert_eq!(far.called("fs.write"), 3);
    assert_eq!(far.holds("/a/b/deep/two"), Some(whole));
    anchor.symlink("/work/link", "/a/b/one").await.unwrap();
    anchor.write("/work/link", b"2", None).await.unwrap();
    assert_eq!(far.holds("/a/b/one"), Some(b"2".to_vec()));
    assert_eq!(
        anchor.stat("/work/link").await.unwrap().kind,
        EntryKind::Link
    );
    anchor.chmod("/work/one", 0o600).await.unwrap();
    assert_eq!(anchor.stat("/work/one").await.unwrap().mode, 0o600);
    let names = anchor.list("/work").await.unwrap();
    let names: Vec<_> = names.into_iter().map(|one| one.0).collect();
    assert_eq!(names, ["deep", "link", "one"]);
    anchor
        .rename("/work/deep", "/work/moved", false)
        .await
        .unwrap();
    assert!(far.holds("/a/b/moved/two").is_some());

    let refused = |said: Result<(), Failure>| errno(&said.unwrap_err());
    let over = anchor.rename("/work/link", "/work/one", false).await;
    assert_eq!(refused(over), Some(libc::EEXIST));
    assert_eq!(refused(anchor.unlink("/work/no").await), Some(libc::ENOENT));
    assert_eq!(
        refused(anchor.rmdir("/work/one").await),
        Some(libc::ENOTDIR)
    );
    assert_eq!(
        refused(anchor.rmdir("/work/moved").await),
        Some(libc::ENOTEMPTY)
    );
    assert_eq!(
        refused(anchor.mkdir("/work/x/y", false).await),
        Some(libc::ENOENT)
    );
    anchor.mkdir("/work/x/y", true).await.unwrap();
    anchor.rmdir("/work/x/y").await.unwrap();
    let why = Failure::new("EnvError", "the disk is full");
    far.fails("fs.write", why.clone());
    assert_eq!(anchor.write("/work/one", b"", None).await, Err(why));
}

#[tokio::test]
async fn a_file_two_write_at_once_is_one_of_theirs() {
    let far = echoes();
    let (_session, anchor) = opened(&far).await;
    let both = [vec![1; CHUNK * 2], vec![2; CHUNK * 3]];
    let writes = both
        .each_ref()
        .map(|one| anchor.write("/work/one", one, None));
    let [first, second] = writes;
    let (first, second) = tokio::join!(first, second);
    first.unwrap();
    second.unwrap();
    assert!(both.contains(&far.holds("/a/b/one").unwrap()));
}

#[tokio::test]
async fn commands_do_as_the_script_says() {
    let far = FakeController::new(|run| match run.argv[0].as_str() {
        "where" => Does::Ends(2, run.cwd.clone().into_bytes(), run.env["A"].clone().into()),
        "cat" => Does::Echoes,
        _ => Does::Fails(libc::ENOENT),
    });
    let (session, anchor) = opened(&far).await;
    let mut start = Start::new(["where"], "/work/in");
    start.env = [("A".to_owned(), "b".to_owned())].into();
    let said = anchor.start(start).await.unwrap().collect(b"", 100).await;
    let said = said.unwrap();
    assert_eq!(
        (said.status, said.stdout),
        (Status::Exited(2), b"/a/b/in".to_vec())
    );
    assert_eq!(said.stderr, b"b");
    let missing = anchor.start(Start::new(["no"], "/")).await.err().unwrap();
    assert_eq!(errno(&missing), Some(libc::ENOENT));

    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    running.write(b"hello").await.unwrap();
    assert_eq!(running.read().await, Some((Stream::Out, b"hello".to_vec())));
    running.signal(15).await.unwrap();
    assert_eq!(running.wait().await, Status::Signaled(15));
    assert_eq!(running.read().await, None);

    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    let tunnel = anchor.tunnel("localhost", 80).await.unwrap();
    tunnel.send(b"back").await.unwrap();
    assert_eq!(tunnel.receive().await.unwrap(), Some(b"back".to_vec()));
    far.cuts();
    assert_eq!(running.wait().await, Status::Lost);
    assert!(is_gone(&tunnel.receive().await.unwrap_err()));
    assert!(is_gone(&anchor.stat("/").await.unwrap_err()));
    let again = Anchor::open(&session, "ssh://far", &[("/", "/")], None);
    assert!(again.await.unwrap().stat("/").await.is_ok());
    session.close();
    let why = session.call("fence.able", serde_json::json!({})).await;
    assert!(is_gone(&why.unwrap_err()));
}

/// What a command had written by the time the connection went is read all the same, and only then
/// is it over.
#[tokio::test]
async fn what_was_written_before_a_connection_went_is_read() {
    let far = echoes();
    let (_, anchor) = opened(&far).await;
    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    for some in [&b"one "[..], b"two ", b"three"] {
        running.write(some).await.unwrap();
    }
    far.cuts();
    assert_eq!(running.wait().await, Status::Lost);
    let mut read = Vec::new();
    while let Some((_, some)) = running.read().await {
        read.extend(some);
    }
    assert_eq!(read, b"one two three");
}

#[tokio::test]
async fn a_signal_ends_a_command_only_where_it_would() {
    let far = echoes();
    let (_session, anchor) = opened(&far).await;
    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    for signal in [0, libc::SIGCONT, libc::SIGWINCH] {
        running.signal(signal).await.unwrap();
    }
    running.write(b"still here").await.unwrap();
    let said = (Stream::Out, b"still here".to_vec());
    assert_eq!(running.read().await, Some(said));
    running.signal(libc::SIGINT).await.unwrap();
    assert_eq!(running.wait().await, Status::Signaled(libc::SIGINT));
}

// What it wrote is held at a mebibyte unread and let go on at half, and never held once killed.
#[tokio::test]
async fn a_command_is_held_while_what_it_wrote_waits() {
    let far = echoes();
    let (_session, anchor) = opened(&far).await;
    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    let some = vec![0; CHUNK / 4];
    let held = || {
        let calls = far.calls().into_iter().filter(|one| one.0 == "exec.hold");
        calls.map(|one| one.1["held"] == true).collect::<Vec<_>>()
    };
    for _ in 0..4 {
        running.write(&some).await.unwrap();
    }
    settles().await;
    assert_eq!(held(), [] as [bool; 0]);
    running.write(b"more").await.unwrap();
    settles().await;
    assert_eq!(held(), [true]);
    running.read().await.unwrap();
    settles().await;
    assert_eq!(held(), [true]);
    for _ in 0..2 {
        running.read().await.unwrap();
    }
    settles().await;
    assert_eq!(held(), [true, false]);
    for _ in 0..4 {
        running.write(&some).await.unwrap();
    }
    settles().await;
    assert_eq!(held(), [true, false, true]);
    running.kill().await.unwrap();
    settles().await;
    assert_eq!(held().last(), Some(&false));
}

// One signaled to end is let go of only while somebody waits for it, and what it wrote is then
// kept to a bound; one signaled otherwise is held as before.
#[tokio::test]
async fn a_held_command_is_let_go_of_for_whoever_waits_for_its_end() {
    let far = FakeController::new(|_| Does::Outlives);
    let (_session, anchor) = opened(&far).await;
    let running = anchor.start(Start::new(["cat"], "/")).await.unwrap();
    let held = || {
        let mut calls = far.calls().into_iter().filter(|one| one.0 == "exec.hold");
        calls.next_back().map(|one| one.1["held"] == true)
    };
    let waits = async |lasting: Duration| {
        let waited = tokio::time::timeout(lasting, running.wait()).await;
        assert!(waited.is_err());
        held()
    };
    let moment = Duration::from_millis(50);
    let some = vec![0; CHUNK];
    for _ in 0..2 {
        running.write(&some).await.unwrap();
    }
    settles().await;
    assert_eq!(held(), Some(true));
    running.signal(libc::SIGWINCH).await.unwrap();
    assert_eq!(waits(moment).await, Some(true));
    // One that was never sent ends nothing.
    far.fails("exec.signal", Failure::new("EnvError", "not sent"));
    running.signal(libc::SIGTERM).await.unwrap_err();
    assert_eq!(waits(moment).await, Some(true));
    running.signal(libc::SIGTERM).await.unwrap();
    settles().await;
    assert_eq!(held(), Some(true));
    assert_eq!(waits(moment).await, Some(false));
    settles().await;
    assert_eq!(held(), Some(true));

    let writes = async {
        settles().await;
        for _ in 0..12 {
            running.write(&some).await.unwrap();
        }
        settles().await;
    };
    tokio::select! {
        _ = running.wait() => panic!("it has not ended"),
        () = writes => {}
    }
    // It is told of what was dropped, though all that was kept fits.
    let said = running.collect(b"", 1 << 30).await.unwrap();
    assert_eq!(
        (said.status, said.stdout.len()),
        (Status::Exited(0), 8 << 20)
    );
    assert!(said.cut);
    assert_eq!(running.dropped(), 6 << 20);
}

#[tokio::test]
async fn what_is_dropped_is_ended_and_what_is_given_up_too() {
    let far = echoes();
    let (session, anchor) = opened(&far).await;
    drop(anchor.start(Start::new(["cat"], "/")).await.unwrap());
    settles().await;
    assert_eq!(far.called("exec.signal"), 1);
    // Given up before its answer: it is started, and then ended.
    tokio::select! {
        biased;
        _ = anchor.start(Start::new(["cat"], "/")) => panic!("it was answered at once"),
        () = std::future::ready(()) => {}
    }
    settles().await;
    assert_eq!(
        (far.called("exec.start"), far.called("exec.signal")),
        (2, 2)
    );
    drop(anchor);
    settles().await;
    assert_eq!(far.called("anchors.close"), 1);
    let turn = Turn::start(&session, Taking::default()).await.unwrap();
    drop(turn);
    settles().await;
    assert_eq!(far.called("turns.signal"), 1);
}

/// Counts what it is asked, and answers how many that makes.
struct Counts(AtomicUsize);

#[async_trait]
impl Answers for Counts {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        let count = self.0.fetch_add(1, Ordering::Relaxed) + 1;
        Ok(Some(format!("{} {} {count}", asked.of, asked.kind)))
    }
}

#[tokio::test]
async fn a_turn_says_what_calls_back_and_a_worker_what_holds_it() {
    let far = echoes();
    let (session, _anchor) = opened(&far).await;
    let counts = Arc::new(Counts(AtomicUsize::new(0)));
    let callbacks = session.answers(counts).await.unwrap();
    let taking = Taking {
        callbacks: Some(callbacks.clone()),
        clis: vec!["ask".into()],
        preload: Some("HOOKS".into()),
        ..Taking::default()
    };
    Turn::start(&session, taking).await.unwrap();
    Turn::start(&session, Taking::default()).await.unwrap();
    let turns = far.calls().into_iter().filter(|one| one.0 == "turns.start");
    let turns: Vec<_> = turns.map(|one| one.1).collect();
    assert_eq!(turns[0]["clis"], serde_json::json!(["ask"]));
    assert_eq!(turns[0]["preload"], "HOOKS");
    // Neither is taken without a callbacks handle.
    assert_eq!(
        (turns[1].get("clis"), turns[1].get("preload")),
        (None, None)
    );

    // What is not given is not said, rather than said to be null.
    super::anchor::check(&session, "local:", &[], None, None)
        .await
        .unwrap();
    super::fence::able(&session, None, "auto", false)
        .await
        .unwrap();
    let bare = serde_json::json!({ "target": "local:", "exports": [] });
    let calls = far.calls();
    let asked = |method: &str| calls.iter().rfind(|one| one.0 == method).unwrap().1.clone();
    assert_eq!(asked("targets.check"), bare);
    assert_eq!(
        asked("fence.able"),
        serde_json::json!({ "sandbox": "auto" })
    );
    let names = [("virtual", "/"), ("real", "/")].map(|(name, at)| (name.to_owned(), at.into()));
    let root = Value::Object(names.into_iter().collect());
    assert_eq!(asked("anchors.open")["exports"][0], root);
    assert_eq!(asked("anchors.open").as_object().unwrap().len(), 2);

    let worker = Worker::start(&session, starting(&callbacks)).await.unwrap();
    assert_eq!((worker.pid, worker.backend.as_str()), (Some(1), "open"));
    settles().await;
    let fenced = Fenced {
        backend: "open".into(),
        command: false,
    };
    assert_eq!(worker.fenced(), [fenced]);
}

fn starting(callbacks: &str) -> Starting {
    Starting {
        target: "ssh://far".into(),
        token: None,
        argv: vec!["worker".into()],
        cwd: None,
        env: None,
        fence: serde_json::json!({}),
        callbacks: callbacks.to_owned(),
    }
}

// As the controller has it: one connection ends, and the session is served over another.
#[tokio::test]
async fn what_was_of_a_connection_cut_is_gone() {
    let far = echoes();
    let (session, _anchor) = opened(&far).await;
    let counts = || Arc::new(Counts(AtomicUsize::new(0)));
    let old = session.answers(counts()).await.unwrap();
    for _ in 0..2 {
        far.cuts();
        assert!(far.asks(&old, "", "flow", "x").await.is_err());
        let why = Worker::start(&session, starting(&old)).await.err().unwrap();
        assert!(is_gone(&why), "{why}");
        let callbacks = session.answers(counts()).await.unwrap();
        let worker = Worker::start(&session, starting(&callbacks)).await;
        let worker = worker.unwrap();
        let said = far.asks(&callbacks, worker.id(), "flow", "x").await;
        assert!(said.unwrap().is_some());
    }
}

#[tokio::test]
async fn a_worker_is_stopped_once() {
    let far = echoes();
    let (session, _anchor) = opened(&far).await;
    let counts = Arc::new(Counts(AtomicUsize::new(0)));
    let callbacks = session.answers(counts).await.unwrap();
    let worker = Worker::start(&session, starting(&callbacks)).await.unwrap();
    let mut told = session.follow(worker.id());
    worker.stop().await.unwrap();
    worker.stop().await.unwrap();
    assert_eq!(told.recv().await.unwrap().0, "flows.exited");
    assert_eq!(told.recv().await, None);
    let params = serde_json::json!({ "flow": worker.id() });
    let why = session.call("flows.stop", params).await.unwrap_err();
    assert_eq!((why.code, is_gone(&why)), (Some(404), false));
}

#[tokio::test]
async fn a_worker_is_answered_until_its_callbacks_are_closed() {
    let far = echoes();
    let (session, anchor) = opened(&far).await;
    let counts = Arc::new(Counts(AtomicUsize::new(0)));
    let callbacks = session.answers(counts).await.unwrap();
    let starting = starting(&callbacks);
    let worker = Worker::start(&session, starting).await.unwrap();
    let said = far.asks(&callbacks, worker.id(), "flow", "x").await;
    assert_eq!(said.unwrap(), Some(format!("{} flow 1", worker.id())));
    assert_eq!(worker.grant(&anchor).await.unwrap().authority, "authority");
    worker.stop().await.unwrap();
    assert_eq!(worker.wait().await, Status::Stopped);
    let params = serde_json::json!({ "callbacks": callbacks });
    session.call("callbacks.close", params).await.unwrap();
    assert!(far.asks(&callbacks, "", "flow", "x").await.is_err());
}

/// What a program writes is kept whole for whoever reads it late, the program being held meanwhile,
/// where it is started so.
#[tokio::test]
async fn a_turn_kept_whole_waits_to_be_read_and_loses_nothing() {
    const SIZE: usize = 100_000;
    let all: Vec<(u8, Vec<u8>)> = (0..100).map(|one| (1, vec![one; SIZE])).collect();
    let far = FakeController::new(move |_| Does::Writes(all.clone(), 3));
    let session = far.open().await.unwrap();
    let taking = Taking {
        whole: true,
        ..Taking::default()
    };
    let turn = Turn::start(&session, taking).await.unwrap();
    let held = async {
        while far.called("turns.hold") == 0 {
            settles().await;
        }
    };
    tokio::time::timeout(std::time::Duration::from_secs(20), held)
        .await
        .unwrap();
    assert_eq!(turn.running.status(), None);
    let mut said = Vec::new();
    while let Some((_, data)) = turn.running.read_most(70_000).await {
        assert!(data.len() <= 70_000);
        said.extend(data);
    }
    let whole: Vec<u8> = (0..100).flat_map(|one| vec![one; SIZE]).collect();
    assert!(said == whole, "{} bytes", said.len());
    assert_eq!(
        (turn.running.wait().await, turn.running.dropped()),
        (Status::Exited(3), 0)
    );
}

#[tokio::test]
async fn a_home_is_kept_between_two_turns_and_used_by_one_at_a_time() {
    use super::homes::Home;

    let far = echoes();
    let session = far.open().await.unwrap();
    let mut home = Home::open(&session).await.unwrap();
    let starts = async || {
        let taking = Taking {
            home: Some(serde_json::json!({ "at": home.at })),
            ..Taking::default()
        };
        Turn::start(&session, taking).await
    };
    let first = starts().await.unwrap();
    assert_eq!(starts().await.err().unwrap().code, Some(409));
    first.running.kill().await.unwrap();
    first.running.wait().await;
    let second = starts().await.unwrap();
    assert!(Home::is_used(&home.close().await.unwrap_err()));
    second.running.kill().await.unwrap();
    second.running.wait().await;
    home.close().await.unwrap();
    home.close().await.unwrap();
    assert_eq!(far.called("homes.close"), 2);
}
