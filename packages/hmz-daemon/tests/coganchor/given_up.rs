//! Calls that end something or open something, given up before their answer, with a controller
//! that says what the test has it say.

use std::sync::Arc;

use hmz_daemon::coganchor::flows::{Starting, Worker};
use hmz_daemon::coganchor::running::Status;
use hmz_daemon::seam::reach::ControllerSession;
use serde_json::{Value, json};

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

// REQ-COGANCHOR-012: nothing is said of a worker stopped but the answer to its stop.
#[tokio::test]
async fn a_worker_whose_stop_is_given_up_has_ended_all_the_same() {
    let far = Scripted::new();
    let (_session, worker, mut wire) = worker(&far).await;
    let asked = gives_up(&worker, &mut wire).await;
    wire.answers(&asked, json!({})).await;
    assert_eq!(within(worker.wait()).await, Status::Stopped);
    assert_eq!(within(worker.read()).await, None);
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
