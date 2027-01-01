//! Calls that end something or open something, given up before their answer, with a controller
//! that says what the test has it say.

use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use hmz_daemon::coganchor::anchor::Anchor;
use hmz_daemon::coganchor::failure::is_gone;
use hmz_daemon::coganchor::flows::{Starting, Worker};
use hmz_daemon::coganchor::running::{Status, Stream};
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::reach::{Answers, Asked, ControllerSession};
use serde_json::{Value, json};
use tokio::task::JoinHandle;

use super::far::{PATIENCE, Scripted, Wire};

async fn within<T>(does: impl Future<Output = T>) -> T {
    let said = tokio::time::timeout(PATIENCE / 6, does).await;
    said.expect("it did not come to an end in time")
}

async fn worker(far: &Scripted) -> (Arc<dyn ControllerSession>, Arc<Worker>, Wire) {
    let session = far.home.session();
    let starting = Starting {
        target: "ssh://box".into(),
        token: None,
        argv: vec!["worker".into()],
        cwd: None,
        env: None,
        fence: json!({}),
        callbacks: "callbacks-1".into(),
    };
    let starts = tokio::spawn({
        let session = session.clone();
        async move { Worker::start(&session, starting).await }
    });
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "flows.start");
    let said = json!({ "flow": "flow-1", "sub": "sub-1", "machine_id": "box", "uid": 7 });
    wire.answers(&asked, said).await;
    let worker = starts.await.unwrap().unwrap();
    (session, Arc::new(worker), wire)
}

/// Asks for a worker's stop, and gives it up once the controller has heard of it.
async fn gives_up(worker: &Arc<Worker>, wire: &mut Wire) -> Value {
    let stops = tokio::spawn({
        let worker = worker.clone();
        async move { worker.stop().await }
    });
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "flows.stop");
    stops.abort();
    assert!(stops.await.unwrap_err().is_cancelled());
    asked
}

// A stop is answered once its worker's exit was told of, which says how the
// worker ended: by the stop, or by itself just before it.
#[tokio::test]
async fn a_worker_stopped_ended_as_its_exit_says() {
    for (how, status) in [
        (json!({ "sub": "sub-1", "signal": 9 }), Status::Stopped),
        (json!({ "sub": "sub-1", "exit_code": 3 }), Status::Exited(3)),
    ] {
        let far = Scripted::new();
        let (_session, worker, mut wire) = worker(&far).await;
        let stops = tokio::spawn({
            let worker = worker.clone();
            async move { worker.stop().await }
        });
        let asked = wire.next().await.unwrap();
        let last = json!({ "sub": "sub-1", "stream": 1, "data": "aA==" });
        wire.tells("flows.output", last).await;
        wire.tells("flows.exited", how).await;
        wire.answers(&asked, json!({})).await;
        stops.await.unwrap().unwrap();
        assert_eq!(within(worker.wait()).await, status);
        let said = Some((Stream::Out, b"h".to_vec()));
        assert_eq!(within(worker.read()).await, said);
        assert_eq!(within(worker.read()).await, None);
    }
}

// A controller started by an earlier Humanize, which runs on, says nothing of a worker stopped
// but the answer to its stop.
#[tokio::test]
async fn a_worker_whose_stop_is_given_up_has_ended_all_the_same() {
    let far = Scripted::new();
    let (_session, worker, mut wire) = worker(&far).await;
    let asked = gives_up(&worker, &mut wire).await;
    wire.answers(&asked, json!({})).await;
    assert_eq!(within(worker.wait()).await, Status::Stopped);
    assert_eq!(within(worker.read()).await, None);
}

// Stopping again waits for the stop that is under way: the controller forgets a worker before its
// machine has ended it, so what it answers a second stop says nothing of that.
#[tokio::test]
async fn a_worker_stopped_again_has_ended_only_once_the_first_stop_is_answered() {
    let far = Scripted::new();
    let (_session, worker, mut wire) = worker(&far).await;
    let asked = gives_up(&worker, &mut wire).await;
    let again = tokio::spawn({
        let worker = worker.clone();
        async move { worker.stop().await }
    });
    let more = tokio::time::timeout(Duration::from_millis(200), wire.next()).await;
    assert!(more.is_err(), "it is asked for twice: {more:?}");
    assert_eq!((worker.status(), again.is_finished()), (None, false));
    wire.answers(&asked, json!({})).await;
    within(again).await.unwrap().unwrap();
    assert_eq!(within(worker.wait()).await, Status::Stopped);
}

#[tokio::test]
async fn a_worker_that_is_not_there_to_stop_has_ended() {
    let far = Scripted::new();
    let (_session, worker, mut wire) = worker(&far).await;
    let stops = tokio::spawn({
        let worker = worker.clone();
        async move { worker.stop().await }
    });
    let asked = wire.next().await.unwrap();
    let none = json!({ "code": 404, "message": "There is no flow flow-1." });
    wire.refuses(&asked, none).await;
    stops.await.unwrap().unwrap();
    assert_eq!(within(worker.wait()).await, Status::Stopped);
}

struct Silent;

#[async_trait]
impl Answers for Silent {
    async fn answer(&self, _: Asked) -> Result<Option<String>, Failure> {
        Ok(None)
    }
}

/// Opens a callbacks handle, up to the controller's having heard of it.
async fn opens(
    session: &Arc<dyn ControllerSession>,
    wire: &mut Wire,
    answering: Arc<dyn Answers>,
) -> (JoinHandle<Result<String, Failure>>, Value) {
    let session = session.clone();
    let opens = tokio::spawn(async move { session.answers(answering).await });
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "callbacks.open");
    (opens, asked)
}

// Nobody else could close a handle that nobody was told of.
#[tokio::test]
async fn a_callbacks_handle_nobody_waited_for_is_closed() {
    let far = Scripted::new();
    let (session, _worker, mut wire) = worker(&far).await;
    let (opens, asked) = opens(&session, &mut wire, Arc::new(Silent)).await;
    opens.abort();
    assert!(opens.await.unwrap_err().is_cancelled());
    wire.answers(&asked, json!({ "callbacks": "callbacks-2" }))
        .await;
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "callbacks.close");
    assert_eq!(asked["params"], json!({ "callbacks": "callbacks-2" }));
    let line = json!({ "callbacks": "callbacks-2", "flow": "flow-1", "line": "x" });
    let said = wire.asks(1, "flows.callback", line).await;
    assert_eq!(said["error"]["code"], 404);
}

// A handle is gone with the connection it was opened on, and one another
// session opened is the controller's to know.
#[tokio::test]
async fn a_callbacks_handle_ends_with_its_connection() {
    let far = Scripted::new();
    let (session, worker, mut wire) = worker(&far).await;
    let (opens, asked) = opens(&session, &mut wire, Arc::new(Silent)).await;
    wire.answers(&asked, json!({ "callbacks": "callbacks-2" }))
        .await;
    let handle = opens.await.unwrap().unwrap();
    drop(wire);
    assert_eq!(within(worker.wait()).await, Status::Lost);
    let starts = |handle: &str| {
        let (session, params) = (session.clone(), json!({ "callbacks": handle }));
        tokio::spawn(async move { session.call("flows.start", params).await })
    };
    let theirs = starts("callbacks-9");
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["params"], json!({ "callbacks": "callbacks-9" }));
    let none = json!({ "code": 404, "message": "There is no callbacks callbacks-9." });
    wire.refuses(&asked, none).await;
    let why = theirs.await.unwrap().unwrap_err();
    assert_eq!((why.code, is_gone(&why)), (Some(404), false));

    let why = within(starts(&handle)).await.unwrap().unwrap_err();
    assert!(is_gone(&why), "{why:?}");
    let params = json!({ "callbacks": handle });
    let why = within(session.call("callbacks.close", params)).await;
    assert!(is_gone(&why.unwrap_err()));
}

#[tokio::test]
async fn an_anchor_whose_closing_is_given_up_is_closed_all_the_same() {
    let far = Scripted::new();
    let (session, _worker, mut wire) = worker(&far).await;
    let opens = tokio::spawn({
        let session = session.clone();
        async move { Anchor::open(&session, "ssh://box", &[("/", "/")], None).await }
    });
    let asked = wire.next().await.unwrap();
    let said = json!({ "anchor": "anchor-1", "machine_id": "box", "uid": 7 });
    wire.answers(&asked, said).await;
    let anchor = opens.await.unwrap().unwrap();
    let closes = tokio::spawn(async move { anchor.close().await });
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "anchors.close");
    closes.abort();
    assert!(closes.await.unwrap_err().is_cancelled());
    tokio::spawn(async move { session.call("fence.able", json!({})).await });
    // And not that the closing is given up, which a controller may heed.
    assert_eq!(wire.next().await.unwrap()["method"], "fence.able");
}

/// Answers a line with one as long as it says.
struct Long;

#[async_trait]
impl Answers for Long {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        let long = asked.line.trim().parse().unwrap();
        Ok(Some("x".repeat(long)))
    }
}

// A line of a flow's worker, and one answered to it, has the same bound: one as long as that is
// carried whole, and one longer by a byte is refused.
#[tokio::test]
async fn a_flows_line_and_its_answer_are_whole_up_to_their_bound() {
    const BOUND: usize = 65_536;
    let far = Scripted::new();
    let (session, _worker, mut wire) = worker(&far).await;
    let (opens, asked) = opens(&session, &mut wire, Arc::new(Long)).await;
    let handle = json!({ "callbacks": "callbacks-2" });
    wire.answers(&asked, handle).await;
    opens.await.unwrap().unwrap();
    for (id, line, answered) in [
        (1, format!("1{}", " ".repeat(BOUND - 1)), Some(1)),
        (2, format!("1{}", " ".repeat(BOUND)), None),
        (3, BOUND.to_string(), Some(BOUND)),
        (4, (BOUND + 1).to_string(), None),
    ] {
        let asks = json!({ "callbacks": "callbacks-2", "flow": "flow-1", "line": line });
        let said = wire.asks(id, "flows.callback", asks).await;
        let line = said["result"]["line"].as_str().map(str::len);
        assert_eq!(line, answered, "{id}");
        if answered.is_none() {
            assert_eq!(said["error"]["code"], 413, "{id}");
        }
    }
}
