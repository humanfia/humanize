//! One edge many turns share: an anchor serving each request on it from the exports of the
//! scope its authority names, so that a turn's requests reach its own scope's exports and no
//! other's, and a scope closed is served no more, a command started in it ending with it, while
//! the edge and the other scopes go on.

use std::sync::Arc;
use std::time::Duration;

use coganchor::anchor::{ExportTable, grpc, s3};
use coganchor::client::{Edge, Event, RemoteClient};
use coganchor::fence::Able;
use coganchor::meta;
use coganchor::node::edges::Scopes;
use coganchor::node::http::serve_scoped;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;

fn table(virtual_path: &str, real: &std::path::Path) -> Option<Arc<ExportTable>> {
    let spec = format!("{virtual_path}:{}", real.display());
    Some(Arc::new(ExportTable::parse(&[spec]).unwrap()))
}

#[test]
fn turns_on_one_edge_see_their_own_exports_alone() {
    let (a, b) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
    let (a, b) = (
        a.path().canonicalize().unwrap(),
        b.path().canonicalize().unwrap(),
    );
    std::fs::write(a.join("f"), b"of a").unwrap();
    std::fs::write(b.join("g"), b"of b").unwrap();
    let scopes = Scopes::default();
    // Both serve the same virtual path, each from a directory of its own.
    assert!(scopes.open("turn-1", table("/w", &a)));
    assert!(scopes.open("turn-2", table("/w", &b)));
    assert!(!scopes.open("turn-2", table("/w", &a)), "open already");

    let runtime = tokio::runtime::Runtime::new().unwrap();
    let (ours, theirs) = tokio::io::duplex(1 << 20);
    runtime.spawn(serve_scoped(
        theirs,
        Scopes::clone(&scopes),
        |exports: Option<Arc<ExportTable>>| {
            let exports = exports.expect("every scope here has exports");
            (
                grpc::services(Arc::clone(&exports), Able::default()).prepare(),
                Some(s3::service(ExportTable::clone(&exports))),
            )
        },
    ));
    let edge = runtime.block_on(Edge::connect(ours)).unwrap();
    let _entered = runtime.enter();
    let client = |scope: &str| {
        let client = RemoteClient::over(runtime.handle().clone(), edge.scoped(scope));
        client.start().unwrap();
        client
    };
    let (one, two) = (client("turn-1"), client("turn-2"));
    assert_eq!(one.read_file("/w/f").unwrap().0, b"of a");
    assert_eq!(two.read_file("/w/g").unwrap().0, b"of b");
    // What another scope serves is not there for this one.
    assert_eq!(one.read_file("/w/g").unwrap_err().errno, libc::ENOENT);
    assert_eq!(two.read_file("/w/f").unwrap_err().errno, libc::ENOENT);

    // A scope closed is served no more; the edge and the other scope go on.
    assert!(scopes.close("turn-1"));
    let closed = one.read_file("/w/f").unwrap_err();
    // By S3 an unavailable service (503), which the client says as EIO.
    assert_eq!(closed.errno, libc::EIO, "{closed:?}");
    assert_eq!(two.read_file("/w/g").unwrap().0, b"of b");
    let unknown = RemoteClient::over(runtime.handle().clone(), edge.scoped("turn-3"));
    assert_eq!(unknown.start().unwrap_err().errno, libc::EPIPE);

    // A command a turn started over the edge ends as its scope closes.
    let running = two
        .start_exec(meta! {
            "argv" => json!(["sh", "-c", "echo started; exec sleep 30"]),
            "program" => Value::Null,
            "cwd" => "/w",
            "env" => json!({"PATH": "/usr/bin:/bin"}),
            "tty" => false,
            "winsize" => Value::Null,
            "fence" => Value::Null,
        })
        .unwrap();
    let wait = Duration::from_secs(10);
    assert!(
        matches!(running.events.recv_timeout(wait), Ok(Event::Chunk(_, said)) if said == b"started\n")
    );
    assert!(scopes.close("turn-2"));
    let ended = loop {
        match running
            .events
            .recv_timeout(wait)
            .expect("the command ended")
        {
            Event::Done(done) => break done,
            _ => continue,
        }
    };
    assert!(ended.is_err(), "{ended:?}");
    for client in [one, two, unknown] {
        client.close();
    }
    drop(_entered);
    runtime.shutdown_timeout(Duration::from_secs(1));
}
