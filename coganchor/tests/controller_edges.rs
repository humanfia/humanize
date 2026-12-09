//! The controller keeping an edge up: a cog and an anchor of this machine,
//! joined by an edge that is closed under them again and again, which comes up each time in the state
//! after the one it was up in, through a relay last, and fails once the relay's closes too; and
//! a turn run over an edge brought up by p2p, and through a relay.
//!
//! The controller starts a relay as this program (`coganchor anchor --control stdio`), and the
//! cog is this program's shared one (`coganchor attach cog`, starting `coganchor cog --listen`),
//! so this test is a program of its own, without libtest: run as one of those, it is
//! `coganchor`. Its machine directory is a directory of its own.

use std::sync::Arc;
use std::time::{Duration, Instant};

use coganchor::controller::edges::{self, STATES};
use coganchor::controller::link::{Node, Reach};
use serde_json::{Map, json};
use tokio::sync::oneshot;

use clap::Parser as _;
use coganchor::cli::{Attach, Cli, Mode};

fn main() {
    if std::env::args()
        .any(|arg| arg == "--control" || arg == "attach" || arg.starts_with("--listen"))
    {
        // A node the controller started as this program: be `coganchor`.
        let cli = Cli::parse();
        if cli.no_ssh_reuse {
            coganchor::transport::road::unshared();
        }
        std::process::exit(match cli.mode {
            Mode::Cog(args) => coganchor::cog::main(args),
            Mode::Anchor(args) => coganchor::anchor::main(args),
            Mode::Attach(Attach::Cog(args)) => {
                coganchor::node::attach::main(coganchor::node::attach::Kind::Cog, args)
            }
            _ => 2,
        });
    }
    let machine = std::env::temp_dir().join(format!("hmz.edges.run.{}", std::process::id()));
    std::fs::create_dir_all(&machine).unwrap();
    // SAFETY: no thread has started yet.
    unsafe { std::env::set_var("XDG_RUNTIME_DIR", &machine) };
    tokio::runtime::Builder::new_multi_thread()
        .worker_threads(4)
        .enable_all()
        .build()
        .expect("a runtime")
        .block_on(async {
            a_closed_edge_comes_up_in_each_later_state_and_then_fails().await;
            for state in ["p2p", "relay"] {
                a_turn_runs_over_an_edge_up_in(state).await;
            }
        });
    // The shared cog this test started ends with it.
    let record = machine.join("hmz").join("cog.json");
    if let Some(pid) = std::fs::read(&record)
        .ok()
        .and_then(|raw| serde_json::from_slice::<serde_json::Value>(&raw).ok())
        .and_then(|said| said["pid"].as_i64())
    {
        let _ = nix::sys::signal::kill(
            nix::unistd::Pid::from_raw(pid as i32),
            nix::sys::signal::Signal::SIGTERM,
        );
    }
    let _ = std::fs::remove_dir_all(&machine);
    println!("controller_edges: ok");
}

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// How long the edge is given to come up again in one state: p2p gathers its candidates first.
const WAIT: Duration = Duration::from_secs(90);

/// A node of this machine started as `argv` and configured as `role`, with `said` besides.
async fn node(argv: &[&str], role: &str, said: Map<String, serde_json::Value>) -> Arc<Node> {
    let mut whole = vec![BIN];
    whole.extend(argv);
    let node = Node::open(
        "local".into(),
        true,
        Reach::Started {
            argv: whole.into_iter().map(Into::into).collect(),
            cwd: None,
            env: None,
        },
    )
    .await
    .unwrap_or_else(|fault| panic!("{}", fault.message));
    node.configure(Some(role), said)
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
    node
}

async fn up_in(kept: &edges::Kept, state: usize) {
    let since = Instant::now();
    while kept.state() != state {
        assert!(
            since.elapsed() < WAIT,
            "the edge is in {:?}, not {}",
            STATES.get(kept.state()),
            STATES.get(state).copied().unwrap_or("failed"),
        );
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
}

async fn a_closed_edge_comes_up_in_each_later_state_and_then_fails() {
    let mut targeted = Map::new();
    targeted.insert("target_edge".into(), json!("e1"));
    let client = node(&["attach", "cog"], "cog", targeted).await;
    let server = node(&["anchor", "--control", "stdio"], "anchor", Map::new()).await;
    let joined = edges::join(&client, &server, "e1", "local", &[], 0)
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
    assert_eq!(STATES[joined.state], "unix");
    let (told, failed) = oneshot::channel();
    let kept = edges::keep(
        Arc::clone(&client),
        Arc::clone(&server),
        "e1".into(),
        "local".into(),
        Vec::new(),
        joined,
        move |fault| {
            let _ = told.send(fault.code);
        },
    );
    for next in 1..STATES.len() {
        // Closed on one side: both say so, and the edge is brought up again.
        server
            .call("link.close", json!({"edge": "e1"}))
            .await
            .unwrap_or_else(|fault| panic!("{}", fault.message));
        up_in(&kept, next).await;
    }
    server
        .call("link.close", json!({"edge": "e1"}))
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
    let code = tokio::time::timeout(WAIT, failed)
        .await
        .expect("the edge failed")
        .expect("told");
    assert_eq!(code, 503);
    assert_eq!(kept.state(), STATES.len());
    kept.end();
    client.end();
    server.end();
}

/// A native turn whose program runs on the anchor, over an edge first tried in `state`.
async fn a_turn_runs_over_an_edge_up_in(state: &str) {
    let from = STATES.iter().position(|one| *one == state).unwrap();
    let dir = std::env::temp_dir().join(format!("hmz.edges.{}.{state}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let dir = dir.canonicalize().unwrap();
    let at = dir.to_str().unwrap();
    let client = node(&["attach", "cog"], "cog", Map::new()).await;
    let mut exports = Map::new();
    exports.insert("exports".into(), json!([{"virtual": at, "real": at}]));
    let server = node(&["anchor", "--control", "stdio"], "anchor", exports).await;
    let joined = edges::join(&client, &server, "e1", "local", &[], from)
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
    assert_eq!(STATES[joined.state], state);
    let mut heard = client.listen("turn:t1");
    client
        .call(
            "turn.start",
            json!({
                "turn": "t1",
                "options": {"native": true, "workspace": at},
                "argv": ["sh", "-c", "echo over-the-edge; pwd"],
                "target_edge": "e1",
            }),
        )
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
    let mut said = Vec::new();
    let ended = loop {
        let (method, params) = tokio::time::timeout(WAIT, heard.recv())
            .await
            .expect("the turn said something")
            .expect("the cog is still there");
        match method.as_str() {
            "turn.output" => {
                use base64::Engine as _;
                said.extend(
                    base64::engine::general_purpose::STANDARD
                        .decode(params["data"].as_str().unwrap())
                        .unwrap(),
                );
            }
            "turn.exited" => break params,
            other => panic!("the cog said {other}"),
        }
    };
    let said = String::from_utf8_lossy(&said);
    assert_eq!(ended["exit_code"], 0, "{state}: {said}");
    assert_eq!(said, format!("over-the-edge\n{at}\n"), "{state}");
    if let Some(relay) = joined.relay {
        relay.end();
    }
    client.end();
    server.end();
    let _ = std::fs::remove_dir_all(&dir);
}
