//! Turns walked by the book as the settings hold it, as the process of a run or a chat reads it.

use hmz_wire::harness::Profile;

use super::*;
use crate::accounts::store::Saved;
use crate::nous::reading::driven;

const BOTH: &str = "[nous.both.graph]\nstart = \"a\"\n[nous.both.graph.nodes.a]\n\
                    balance = \"usage\"\namong = { \"double/m\" = 1, \"other/m\" = 1 }\n";

/// A bench with the drivers `double` and `other`, driven by what is written in its home.
fn written(settings: &str) -> Bench {
    let mut bench = Bench::new();
    bench.installs("other", |said| said);
    let places = Places::under(bench.home.path());
    std::fs::create_dir_all(&places.config).unwrap();
    std::fs::write(places.settings_toml(), settings).unwrap();
    let (prices, clock) = (bench.means.prices.clone(), bench.means.clock.clone());
    bench.means = Means {
        prices,
        clock,
        ..driven(places)
    };
    bench
}

fn spends(tokens: u32) -> String {
    let steps = json!([{"charge": {"m": {"input": tokens, "output": 1}}}, {"say": "ok"}]);
    does(steps)
}

/// REQ-DAEMON-043: what a turn spent counts where it was taken, and a conversation goes on where
/// its last turn landed, whatever another would be given.
#[tokio::test]
async fn req_daemon_043_a_conversation_stays_where_it_landed() {
    let bench = written(BOTH);
    let agent = bench.agent("both").await;
    let first = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&first, &spends(100)).await, text("ok"));
    let at = |id: &str| bench.asked(id, "turn.start").len();
    let (was, other) = if at("double") == 1 {
        ("double", "other")
    } else {
        ("other", "double")
    };
    assert_eq!([at(was), at(other)], [1, 0]);

    // Another conversation is taken where less was spent, and the first is not.
    let second = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&second, &spends(1)).await, text("ok"));
    assert_eq!([at(was), at(other)], [1, 1]);
    assert_eq!(bench.turn(&first, &spends(1)).await, text("ok"));
    assert_eq!([at(was), at(other)], [2, 1]);

    // A fork of one that went on elsewhere is walked as that one is.
    let moved = if other == "other" { &second } else { &first };
    let fork = Opening {
        fork_of: Some(moved.clone()),
        ..bench.opening()
    };
    let fork = agent.open(fork).await.unwrap();
    let before = at("other");
    let more = if other == "other" { &first } else { &second };
    for _ in 0..2 {
        assert_eq!(bench.turn(&fork, &spends(500)).await, text("ok"));
    }
    assert_eq!(at("other"), before + 2);
    assert_eq!(bench.turn(more, "echo on").await, text("on"));
}

/// REQ-DAEMON-043: an agent on a saved account is opened as it, and one nobody saved is refused.
#[tokio::test]
async fn req_daemon_043_an_agent_runs_as_a_saved_account() {
    let bench = written("");
    let places = Places::under(bench.home.path());
    let accounts = crate::accounts::Accounts::over(places);
    let saved = Saved {
        cli: "double".into(),
        name: "work".into(),
        ..Saved::default()
    };
    accounts.store.write(saved, &Profile::default()).unwrap();
    let agent = bench.agent("double@work/m:high").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let opened = bench.asked("double", "session.open");
    assert_eq!(opened[0]["agent"]["account"]["name"], "work");
    let refused = bench.harnesses();
    let refused = refused.open("double@home/m", How::default()).await.err();
    let why = "double@home/m: double has no account called home.";
    assert_eq!(refused.unwrap().message, why);
}

/// A driver is asked what it is in the process that takes its turns, and one no turn at the nous
/// comes to is not started.
#[tokio::test]
async fn an_agent_starts_one_process_of_each_driver_it_needs() {
    let bench = written(BOTH);
    bench.installs("third", |said| said);
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
    for id in ["other", "third"] {
        assert!(!bench.package(id).join("heard.jsonl").exists(), "{id}");
    }
    bench.agent("both").await;
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
    assert_eq!(bench.asked("other", "driver.hello").len(), 1);
    assert!(!bench.package("third").join("heard.jsonl").exists());
}
