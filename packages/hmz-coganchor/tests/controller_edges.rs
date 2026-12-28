//! The controller keeping an edge up: a cog and an anchor of this machine,
//! joined by an edge that is closed under them again and again, which comes up each time in the state
//! after the one it was up in, through a relay last, and fails once the relay's closes too; and
//! a turn run over an edge brought up by p2p, and through a relay. And what the controller
//! keeps: one control channel to each shared node, lent to every turn and ended once idle or
//! opened again once lost; and one edge between two channels, which turns in scopes of their
//! own share, kept while any holds it, closed once idle, and lost with a channel of it.
//!
//! The controller starts a relay as this program (`coganchor anchor --control stdio`), and the
//! cog is this program's shared one (`coganchor attach cog`, starting `coganchor cog --listen`),
//! so this test is a program of its own, without libtest: run as one of those, it is
//! `coganchor`. Its machine directory is a directory of its own.

use std::sync::Arc;
use std::time::{Duration, Instant};

use coganchor::controller::edges::{self, STATES};
use coganchor::controller::link::{Node, Reach};
use coganchor::controller::nodes::{Kind, Pool, Scoped};
use coganchor::transport::Target;
use serde_json::{Map, Value, json};
use tokio::sync::oneshot;

use clap::Parser as _;
use coganchor::cli::{Attach, Cli, Mode};

#[path = "common/alone.rs"]
mod alone;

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
            Mode::Node(args) => coganchor::node::flow::main(args),
            Mode::Cog(args) => coganchor::cog::main(args),
            Mode::Anchor(args) => coganchor::anchor::main(args),
            Mode::Attach(Attach::Node(args)) => coganchor::node::attach::main_node(args),
            Mode::Attach(Attach::Cog(args)) => {
                coganchor::node::attach::main(coganchor::node::attach::Kind::Cog, args)
            }
            Mode::Attach(Attach::Anchor(args)) => {
                coganchor::node::attach::main(coganchor::node::attach::Kind::Anchor, args)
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
            a_pool_lends_one_channel_and_ends_it_once_idle().await;
            turns_share_one_edge_each_in_a_scope_of_its_own().await;
            an_edge_is_lost_with_a_channel_of_it().await;
        });
    // The shared nodes this test started end with it.
    for name in ["cog.json", "anchor.json"] {
        let record = machine.join("hmz").join(name);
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
    let client = node(&["attach", "cog"], "cog", Map::new()).await;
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
    let server = node(&["anchor", "--control", "stdio"], "anchor", Map::new()).await;
    server
        .call(
            "scope.open",
            json!({"scope": "t1", "exports": [{"virtual": at, "real": at}]}),
        )
        .await
        .unwrap_or_else(|fault| panic!("{}", fault.message));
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
                "scope": "t1",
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

/// How long a test's pool and edges keep what nothing holds.
const KEEP: Duration = Duration::from_millis(1500);

fn local() -> Target {
    Target::parse("local").unwrap()
}

/// Waits until `done`, failing with `what` past [`WAIT`].
async fn until(what: &str, mut done: impl FnMut() -> bool) {
    let since = Instant::now();
    while !done() {
        assert!(since.elapsed() < WAIT, "{what}");
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
}

async fn a_pool_lends_one_channel_and_ends_it_once_idle() {
    let pool = Pool::new(KEEP);
    let one = pool.attach(Kind::Cog, &local(), &[]).await.unwrap();
    // Every directory of this machine is the one machine.
    let elsewhere = Target::parse("local:/tmp").unwrap();
    let two = pool.attach(Kind::Cog, &elsewhere, &[]).await.unwrap();
    assert!(Arc::ptr_eq(one.node(), two.node()), "one channel");
    assert_eq!(pool.open(Kind::Cog, &local()), 1);
    drop(one);
    tokio::time::sleep(KEEP * 2).await;
    assert!(!two.is_ended(), "held still");
    let node = Arc::clone(two.node());
    drop(two);
    tokio::time::sleep(KEEP / 3).await;
    assert!(!node.is_ended(), "kept a while");
    until("the idle channel ended", || node.is_ended()).await;
    assert_eq!(pool.open(Kind::Cog, &local()), 0);
    let again = pool.attach(Kind::Cog, &local(), &[]).await.unwrap();
    assert!(!Arc::ptr_eq(again.node(), &node), "opened again");
    // A channel lost under its holders: the next to need it opens another.
    let pid = again.pid().expect("this machine's");
    nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(pid as i32),
        nix::sys::signal::Signal::SIGKILL,
    )
    .unwrap();
    until("the killed channel ended", || again.is_ended()).await;
    let after = pool.attach(Kind::Cog, &local(), &[]).await.unwrap();
    assert!(!after.is_ended());
    assert!(!Arc::ptr_eq(after.node(), again.node()));
}

/// Runs the native turn `turn` of `argv` in `workspace` on `cog`, over `edge` in `scope`; what
/// it wrote and its exit status.
async fn native(
    cog: &Node,
    turn: &str,
    workspace: &str,
    edge: &str,
    scope: &str,
    argv: &[&str],
) -> (String, Value) {
    let mut heard = cog.listen(&format!("turn:{turn}"));
    cog.call(
        "turn.start",
        json!({
            "turn": turn,
            "options": {"native": true, "workspace": workspace},
            "argv": argv,
            "target_edge": edge,
            "scope": scope,
        }),
    )
    .await
    .unwrap_or_else(|fault| panic!("{}", fault.message));
    let mut said = Vec::new();
    loop {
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
            "turn.exited" => return (String::from_utf8_lossy(&said).into_owned(), params),
            other => panic!("the cog said {other}"),
        }
    }
}

/// A directory of the test's own holding `said.txt`, whose text is `said`.
fn workspace(said: &str) -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("hmz.edges.{}.{said}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("said.txt"), said).unwrap();
    dir.canonicalize().unwrap()
}

async fn turns_share_one_edge_each_in_a_scope_of_its_own() {
    let pool = Pool::new(KEEP);
    let shared = edges::Shared::new(KEEP);
    let cog = pool.attach(Kind::Cog, &local(), &[]).await.unwrap();
    let anchor = pool.attach(Kind::Anchor, &local(), &[]).await.unwrap();
    let names = std::sync::atomic::AtomicU64::new(0);
    let name = || {
        format!(
            "e{}",
            names.fetch_add(1, std::sync::atomic::Ordering::SeqCst)
        )
    };
    let dirs = ["first", "second", "third"].map(workspace);
    let mut scopes = Vec::new();
    for (index, dir) in dirs.iter().enumerate() {
        let at = dir.to_str().unwrap();
        let exports = vec![json!({"virtual": at, "real": at})];
        let scoped = Scoped::open(anchor.again(), format!("t{index}"), exports)
            .await
            .unwrap_or_else(|fault| panic!("{}", fault.message));
        scopes.push(scoped);
    }
    let mut lent = Vec::new();
    for _ in 0..3 {
        lent.push(
            shared
                .lend(&cog, &anchor, name, "local", &[])
                .await
                .unwrap(),
        );
    }
    let edge = lent[0].name().to_owned();
    assert!(lent.iter().all(|one| one.name() == edge), "one edge");
    assert_eq!(shared.up(), 1);
    // Every turn at once over the one edge, each served from its own scope.
    let runs = dirs.iter().enumerate().map(|(index, dir)| {
        let (cog, edge) = (&cog, edge.as_str());
        async move {
            let at = dir.to_str().unwrap();
            native(
                cog,
                &format!("t{index}"),
                at,
                edge,
                &format!("t{index}"),
                &["sh", "-c", "cat said.txt; pwd"],
            )
            .await
        }
    });
    let ran = futures_util::future::join_all(runs).await;
    for ((said, ended), dir) in ran.iter().zip(&dirs) {
        assert_eq!(ended["exit_code"], 0, "{said}");
        let name = dir.file_name().unwrap().to_str().unwrap();
        let expected = format!("{}{}\n", name.rsplit('.').next().unwrap(), dir.display());
        assert_eq!(*said, expected);
    }
    // Ending one turn's hold leaves the edge up for the others.
    drop(lent.pop());
    drop(scopes.pop());
    tokio::time::sleep(KEEP * 2).await;
    assert_eq!(shared.up(), 1);
    let (said, ended) = native(
        &cog,
        "t0-again",
        dirs[0].to_str().unwrap(),
        &edge,
        "t0",
        &["sh", "-c", "cat said.txt"],
    )
    .await;
    assert_eq!((said.as_str(), &ended["exit_code"]), ("first", &json!(0)));
    let later = shared
        .lend(&cog, &anchor, name, "local", &[])
        .await
        .unwrap();
    assert_eq!(later.name(), edge, "the same edge");
    // Unheld, it is closed once idle, and the next turn brings up another.
    drop(later);
    lent.clear();
    tokio::time::sleep(KEEP / 3).await;
    assert_eq!(shared.up(), 1, "kept a while");
    let since = Instant::now();
    while shared.up() != 0 {
        assert!(since.elapsed() < WAIT, "the idle edge stayed");
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    let next = shared
        .lend(&cog, &anchor, name, "local", &[])
        .await
        .unwrap();
    assert_ne!(next.name(), edge);
    drop(next);
    drop(scopes);
    for dir in dirs {
        let _ = std::fs::remove_dir_all(dir);
    }
}

async fn an_edge_is_lost_with_a_channel_of_it() {
    let pool = Pool::new(KEEP);
    let shared = edges::Shared::new(KEEP);
    let cog = pool.attach(Kind::Cog, &local(), &[]).await.unwrap();
    let anchor = pool.attach(Kind::Anchor, &local(), &[]).await.unwrap();
    let lent = shared
        .lend(&cog, &anchor, || "lost".into(), "local", &[])
        .await
        .unwrap();
    let mut lost = lent.lost();
    assert!(!*lost.borrow());
    let pid = anchor.pid().expect("this machine's");
    nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(pid as i32),
        nix::sys::signal::Signal::SIGKILL,
    )
    .unwrap();
    tokio::time::timeout(WAIT, lost.wait_for(|lost| *lost))
        .await
        .expect("the edge was lost")
        .unwrap();
    assert_eq!(shared.up(), 0);
    // The next turn opens the anchor's channel again, and an edge to it.
    drop(anchor);
    let anchor = pool.attach(Kind::Anchor, &local(), &[]).await.unwrap();
    let again = shared
        .lend(&cog, &anchor, || "found".into(), "local", &[])
        .await
        .unwrap();
    assert_eq!(again.name(), "found");
    assert!(!*again.lost().borrow());
    drop(lent);
}
