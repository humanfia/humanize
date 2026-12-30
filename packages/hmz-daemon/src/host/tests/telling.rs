//! What the frontends of a host are told, whole: who they are, how a run ends, and what it is at.

use std::path::Path;

use crate::wire::harness::{Permission, Preset};

use super::*;
use crate::host::bus::LONGEST;
use crate::host::lines::doubles::settles;
use crate::seam::agent::{AgentDriver, AgentSession, HookTable, Opening, Unwatched};
use crate::seam::fake::{FakeAgent, FakeRecord, placed};

fn members_of(said: &Value, names: &[&str]) -> Value {
    let of = names.iter().map(|name| (*name).to_owned());
    of.map(|name| (name.clone(), said[&name].clone()))
        .collect::<Map<_, _>>()
        .into()
}

/// REQ-DAEMON-019: what a run came to spend is told ahead of its end, however soon that is, and the
/// status says which run ended last, of which flow and with what to do.
#[tokio::test(start_paused = true)]
async fn what_a_run_spent_is_told_before_it_is_over() {
    let one = flow("attempt-1", true);
    let held = held("", [one.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    one.ends.notify_one();
    while of(&told, "ended").is_empty() {
        tokio::task::yield_now().await;
    }
    let all = lock(&told).clone();
    let at = |kind: &str| all.iter().rposition(|one| one["type"] == kind).unwrap();
    assert_eq!(all[at("usage")]["usage"]["output_tokens"], json!(7));
    assert!(at("usage") < at("ended"));
    let mut ended = held.host.status()["ended"].clone();
    assert!(
        ended
            .as_object_mut()
            .unwrap()
            .shift_remove("at")
            .unwrap()
            .is_f64()
    );
    assert_eq!(
        ended,
        json!({
            "how": "stopped", "why": "", "error": "", "fields": ended["fields"], "epic": "",
            "chat": "", "run": 1, "kind": "flow", "flow": "a-flow", "task": "",
        })
    );
}

/// REQ-DAEMON-019, REQ-DAEMON-027: who stopped a run is told, an end somebody asked for is kept
/// for nobody, and a frontend attached keeps a host with nothing going.
#[tokio::test(start_paused = true)]
async fn a_run_that_was_stopped_leaves_its_host_idle() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    assert!(held.host.is_idle());
    let (client, told) = held.attach(None);
    assert!(!held.host.is_idle());
    held.starts(&client, "attempt-1").await;
    held.asks(&client, json!({"do": "stop"})).await.unwrap();
    let stopping = of(&told, "stopping").pop().unwrap();
    assert_eq!(
        members_of(&stopping, &["run", "by", "client"]),
        json!({"run": 1, "by": "somebody", "client": client})
    );
    held.host.detach(&client);
    assert!(!held.host.is_idle());
    one.ends.notify_one();
    tokio::time::sleep(TICK).await;
    assert!(held.host.is_idle());
}

/// REQ-DAEMON-025, REQ-DAEMON-028: an end the daemon had no time to pass on before it went is kept
/// for whoever comes first by the next, who is told of it as of all it missed. If that daemon goes
/// as soon, it is kept again.
#[tokio::test(start_paused = true)]
async fn an_end_the_daemon_took_with_it_is_kept() {
    let one = flow("attempt-1", true);
    let held = held("", [one.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let epoch = of(&told, "welcome")[0]["epoch"]
        .as_str()
        .unwrap()
        .to_owned();
    let seq = lock(&told)
        .iter()
        .filter_map(|one| one["seq"].as_u64())
        .max();
    one.ends.notify_one();
    settles().await;
    assert_eq!(of(&told, "ended").len(), 1);
    for _ in 0..2 {
        held.host.loses_all();
        tokio::time::sleep(TICK * 20).await;
        assert!(!held.host.is_idle());
        let (_, told) = held.attach(Some((epoch.clone(), seq.unwrap())));
        assert_eq!(of(&told, "ended").len(), 1);
        assert!(of(&told, "started").is_empty());
    }
    tokio::time::sleep(TELLING).await;
    held.host.loses_all();
    assert!(held.host.is_idle());
}

/// REQ-DAEMON-019: an end that was told, or that nobody is to be told of, keeps no host for
/// anybody as its daemon goes.
#[tokio::test(start_paused = true)]
async fn an_end_that_was_told_keeps_no_host() {
    for (slot, how) in [
        ("", "told"),
        ("", "left"),
        ("", "stopped"),
        ("exec:a", "at once"),
    ] {
        let one = flow("attempt-1", true);
        let held = held(slot, [one.clone()]);
        let (client, told) = held.attach(None);
        held.starts(&client, "attempt-1").await;
        if how == "stopped" {
            held.asks(&client, json!({"do": "stop"})).await.unwrap();
        } else {
            one.ends.notify_one();
        }
        settles().await;
        assert_eq!(of(&told, "ended").len(), 1, "{how}");
        match how {
            "told" => tokio::time::sleep(TELLING).await,
            "left" => held.host.detach(&client),
            _ => {}
        }
        held.host.loses_all();
        assert!(held.host.is_idle(), "{how}");
    }
}

/// REQ-DAEMON-019: a text too long to carry is cut at the limit, and what more there was is counted
/// in characters, whatever each takes to write.
#[tokio::test(start_paused = true)]
async fn what_is_too_long_to_carry_is_cut_and_counted() {
    let held = held("", []);
    let (_, told) = held.attach(None);
    let whole = "\u{e9}".repeat(LONGEST);
    held.host.printed(&whole);
    held.host.printed(&format!("{whole}\u{4e16}\u{754c}!"));
    let said: Vec<_> = of(&told, "printed")
        .iter()
        .map(|one| one["text"].clone())
        .collect();
    assert!(said[0] == json!(whole));
    assert!(said[1] == json!(format!("{whole}\u{2026} (3 more characters)")));
}

/// A session whose CLI writes, opened under `root`.
async fn session(root: &Path) -> Arc<dyn AgentSession> {
    let opening = Opening {
        role: "worker".into(),
        placement: placed("/work"),
        permission: Permission {
            preset: Preset::WorkspaceWrite,
            network: true,
            granular: None,
        },
        skills: Vec::new(),
        hooks: Arc::new(HookTable::default()),
        tools: Vec::new(),
        fork_of: None,
        carry_on: None,
        sessions: PathBuf::new(),
        memory: None,
        watch: Arc::new(Unwatched),
        record: FakeRecord::at(root),
    };
    FakeAgent::new("ada", []).open(opening).await.unwrap()
}

fn printed(told: &Told_) -> Vec<Value> {
    let lines = of(told, "printed").into_iter();
    lines.map(|one| one["text"].clone()).collect()
}

/// REQ-DAEMON-054: a CLI that outlives its epic is heard of until another starts, and not as of
/// that one.
#[tokio::test(start_paused = true)]
async fn req_daemon_054_no_line_of_an_epic_is_told_of_the_next() {
    let (one, two) = (flow("attempt-1", true), flow("attempt-2", true));
    let held = held("", [one.clone(), two.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let hears = lock(&one.told).clone().unwrap();
    let root = tempfile::tempdir().unwrap();
    let session = session(root.path()).await;
    // As its CLI starts, before anybody was told that it opened.
    hears.wrote(&session, "starting");
    one.ends.notify_one();
    while of(&told, "ended").is_empty() {
        tokio::task::yield_now().await;
    }
    hears.wrote(&session, "killed");
    held.starts(&client, "attempt-2").await;
    hears.wrote(&session, "killed again");
    lock(&two.told).clone().unwrap().wrote(&session, "its own");
    assert_eq!(printed(&told), ["starting", "killed", "its own"]);
}

/// REQ-DAEMON-054: nor where the next starts while the one stopped has not ended yet.
#[tokio::test(start_paused = true)]
async fn req_daemon_054_no_line_of_an_epic_still_stopping_is_told_of_the_next() {
    let (one, two) = (flow("attempt-1", false), flow("attempt-2", true));
    let held = held("", [one.clone(), two.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let hears = lock(&one.told).clone().unwrap();
    let root = tempfile::tempdir().unwrap();
    let session = session(root.path()).await;
    held.asks(&client, json!({"do": "stop"})).await.unwrap();
    hears.wrote(&session, "interrupted");
    held.starts(&client, "attempt-2").await;
    assert!(of(&told, "ended").is_empty());
    hears.wrote(&session, "interrupted again");
    lock(&two.told).clone().unwrap().wrote(&session, "its own");
    // Nor of one that attaches now.
    let (_, later) = held.attach(None);
    assert_eq!(printed(&told), ["interrupted", "its own"]);
    assert_eq!(printed(&later), ["its own"]);
}

/// REQ-DAEMON-019: the status says how long each call has been going, in seconds to three places.
#[tokio::test(start_paused = true)]
async fn each_call_says_how_long_it_has_been_going() {
    let one = flow("attempt-1", true);
    let call = |number: u64, ago: f64| LiveCall {
        number,
        since: mono() - ago,
        ..LiveCall::default()
    };
    *lock(&one.calls) = vec![call(1, 90.123_456), call(2, 1.5)];
    let held = held("", [one]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let status = held.host.status();
    for (at, least) in [(0, 90.123), (1, 1.5)] {
        let said = &status["calls"][at];
        assert_eq!(said.get("since"), None);
        let seconds = said["seconds"].as_f64().unwrap();
        assert!((least..least + 30.0).contains(&seconds), "{seconds}");
        assert_eq!(seconds, (seconds * 1e3).round() / 1e3);
    }
}

/// REQ-DAEMON-019: a frontend that gives no name goes by whose it is and its kind, and each other
/// of a name by a number too, one given up being free again.
#[tokio::test(start_paused = true)]
async fn the_same_name_twice_is_told_apart() {
    let held = held("", []);
    let attach = |name: &str| {
        let told: Told_ = Arc::default();
        let hears = told.clone();
        let heard: Heard = Arc::new(move |message| lock(&hears).push(message));
        let client = held.host.attach(name, "tui", heard, true, None).unwrap();
        let named = of(&told, "welcome")[0]["name"].as_str().unwrap().to_owned();
        (client, named)
    };
    let own = format!("{}@tui", held.host.places.user());
    let (_, one) = attach("");
    let (second, two) = attach("");
    let (_, three) = attach("");
    assert_eq!(
        [one, two, three],
        [own.clone(), format!("{own}#2"), format!("{own}#3")]
    );
    held.host.detach(&second);
    assert_eq!(attach("").1, format!("{own}#2"));
    assert_eq!(attach("ada").1, "ada");
    assert_eq!(attach("ada").1, "ada#2");
    assert_eq!(held.host.detach_all(), 5);
    assert_eq!(held.host.detach_all(), 0);
    assert_eq!(attach("ada").1, "ada");
}

/// openrpc.json `hosts.detach`: every frontend is let go, each told so, and how many there were
/// is answered.
#[tokio::test(start_paused = true)]
async fn every_frontend_is_let_go_of_at_once() {
    let held = held("", []);
    let all = [held.attach(None), held.attach(None), held.attach(None)];
    assert_eq!(held.host.detach_all(), 3);
    for (_, told) in &all {
        let gone = of(told, "gone");
        assert_eq!(gone.len(), 1, "{gone:?}");
        assert_eq!(gone[0]["why"], "let go");
    }
    assert_eq!(held.host.status()["attached"], 0);
}

/// REQ-DAEMON-025: one who attaches just as an idle host was to close keeps it up, and is not let
/// go of at once; one who comes after is refused.
#[tokio::test(start_paused = true)]
async fn one_who_comes_as_an_idle_host_closes_keeps_it() {
    let held = held("", []);
    assert!(!held.host.closes_idle(|| false).await);
    let mut came = None;
    let comes = || {
        came = Some(held.attach(None));
        true
    };
    let closed = held.host.closes_idle(comes).await;
    let (client, told) = came.unwrap();
    assert!(of(&told, "gone").is_empty(), "it is let go of at once");
    assert!(!closed && !held.host.is_closed());
    held.host.detach(&client);
    assert!(held.host.closes_idle(|| true).await);
    let heard: Heard = Arc::new(|_| ());
    let late = held.host.attach("late", "cli", heard, true, None);
    assert_eq!(late, None);
}
