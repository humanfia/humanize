//! Turns walked by the book as the settings hold it, as the process of a run or a chat reads it.

use crate::wire::harness::Profile;

use super::*;
use crate::accounts::Accounts;
use crate::accounts::store::Saved;
use crate::nous::reading::Reader;

const BOTH: &str = "[nous.both.graph]\nstart = \"a\"\n[nous.both.graph.nodes.a]\n\
                    balance = \"usage\"\namong = { \"double/m\" = 1, \"other/m\" = 1 }\n";

fn reader(places: Places, bench: &Bench) -> Reader {
    let accounts = Accounts::over(places, bench.drivers.clone());
    Reader::over(Arc::new(accounts), Arc::new(SystemClock))
}

/// A bench with the drivers `double` and `other`, driven by what is written in its home.
fn written(settings: &str) -> Bench {
    let mut bench = Bench::new();
    bench.installs("other", |said| said);
    let places = Places::under(bench.home.path());
    std::fs::create_dir_all(&places.config).unwrap();
    std::fs::write(places.settings_toml(), settings).unwrap();
    let reader = Arc::new(self::reader(places, &bench));
    let (prices, clock) = (bench.means.prices.clone(), bench.means.clock.clone());
    bench.means = Means {
        prices,
        clock,
        ..reader.means()
    };
    bench
}

/// REQ-HRNDRV-020: an agent given a nous is refused under that name, wherever it was to go first.
#[tokio::test]
async fn a_refusal_names_the_nous_an_agent_was_given() {
    let bench = written(
        "[nous.held.graph]\nstart = \"a\"\n[nous.held.graph.nodes.a]\n\
         balance = \"usage\"\namong = { \"double/unfenced\" = 1 }\n",
    );
    let agent = bench.agent("held").await;
    let why = agent.open(bench.opening()).await.err().unwrap();
    assert_eq!(why.message, "worker=held: cannot put the fence up here");
}

fn rewrites(bench: &Bench, settings: &str) {
    let places = Places::under(bench.home.path());
    std::fs::write(places.settings_toml(), settings).unwrap();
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
    let accounts = crate::accounts::Accounts::over(places, bench.drivers.clone());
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

/// A driver is asked what it is in the process that takes its turns, and not before a turn is taken
/// there or everywhere one may be is asked for. One no turn at the nous comes to is not started.
#[tokio::test]
async fn an_agent_starts_one_process_of_each_driver_it_needs() {
    let bench = written(BOTH);
    bench.installs("third", |said| said);
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
    let both = bench.agent("both").await;
    for id in ["other", "third"] {
        assert!(!bench.package(id).join("heard.jsonl").exists(), "{id}");
    }
    let plain = walk::plainly(bench.opening().permission);
    assert_eq!(both.check(&plain).await.unwrap().len(), 2);
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
    assert_eq!(bench.asked("other", "driver.hello").len(), 1);
    assert!(!bench.package("third").join("heard.jsonl").exists());
}

/// REQ-DAEMON-041, REQ-DAEMON-043: a conversation of no run is walked by the book as it stands
/// when each turn of it begins, and one of a run by the one its run read.
#[tokio::test]
async fn req_daemon_043_each_turn_is_walked_by_the_book_as_it_stands() {
    let to = |id: &str| format!("[nous.v]\ngraph = \"{id}/m\"\n");
    let bench = written(&to("double"));
    let reader = self::reader(Places::under(bench.home.path()), &bench);
    let run = How {
        nous: Some(Books::read(&reader).unwrap()),
        ..How::default()
    };
    let run = bench.harnesses().open("v", run).await.unwrap();
    let run = run.open(bench.opening()).await.unwrap();
    let chat = bench.agent("v").await.open(bench.opening()).await.unwrap();
    let at = || ["double", "other"].map(|id| bench.asked(id, "turn.start").len());
    for session in [&run, &chat] {
        assert_eq!(bench.turn(session, "echo a").await, text("a"));
    }
    assert_eq!(at(), [2, 0]);

    rewrites(&bench, &to("other"));
    for session in [&run, &chat] {
        assert_eq!(bench.turn(session, "echo b").await, text("b"));
    }
    assert_eq!(at(), [3, 1]);

    // One taken away names nobody, and is walked again once it is back.
    rewrites(&bench, "");
    let failed = bench.turn(&chat, "echo c").await.unwrap_err();
    let why = "v names no agent that can take this turn";
    assert_eq!(failed.message, why);
    assert_eq!(bench.turn(&run, "echo c").await, text("c"));
    rewrites(&bench, &to("double"));
    assert_eq!(bench.turn(&chat, "echo d").await, text("d"));
    assert_eq!(at(), [5, 1]);
}

/// A price list by which one model costs more a token than all others.
struct Dear(&'static str);

impl Prices for Dear {
    fn quote(&self, model: &str, _: &Tokens) -> Result<Quote, Failure> {
        Ok(Quote {
            dollars: if model == self.0 { 9.0 } else { 1.0 },
            complete: true,
            counting: Counting::Exact,
        })
    }
    fn sheet(&self) -> serde_json::Value {
        json!({})
    }
}

/// The cheapest route is that by the price list as each turn begins, and for a run by its own.
#[tokio::test]
async fn req_daemon_043_the_cheapest_is_by_the_list_there_is() {
    let kept: Arc<Mutex<Arc<dyn Prices>>> = Arc::new(Mutex::new(Arc::new(Dear("m"))));
    let cost = "[nous.v.graph.nodes.a]\nbalance = \"cost\"\n\
                among = { \"double/m\" = 1, \"other/n\" = 1 }\n";
    let mut bench = written(cost);
    let read = kept.clone();
    bench.means.prices = Some(Arc::new(move || Ok(lock(&read).clone())));
    // Those the bench holds were made before.
    *lock(&bench.held) = None;
    let run = How {
        prices: Some(Arc::new(std::sync::OnceLock::from(lock(&kept).clone()))),
        ..How::default()
    };
    let run = bench.harnesses().open("v", run).await.unwrap();
    let chat = bench.agent("v").await;
    let at = || ["double", "other"].map(|id| bench.asked(id, "turn.start").len());
    for agent in [&run, &chat] {
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    }
    assert_eq!(at(), [0, 2]);
    *lock(&kept) = Arc::new(Dear("n"));
    // What a token costs is by the list there was as its agent was opened.
    for agent in [&run, &chat] {
        let session = agent.open(bench.opening()).await.unwrap();
        let before = bench.spent().cost;
        assert_eq!(bench.turn(&session, &spends(1)).await, text("ok"));
        assert_eq!(bench.spent().cost - before, 9.0);
    }
    assert_eq!(at(), [1, 3]);
}

/// REQ-DAEMON-043: a conversation goes on where its nous begins, at whatever rung that now is: as
/// hard as it was opened to think, and a turn that asks for a rung of its own at the nous's.
#[tokio::test]
async fn req_daemon_043_another_rung_of_the_entry_is_the_same_conversation() {
    let at = |rung: &str| format!("[nous.v]\ngraph = \"double/m{rung}\"\n");
    let bench = written(&at(":high"));
    let chat = bench.agent("v").await;
    let chat = chat.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&chat, "echo a").await, text("a"));
    for rung in [":low", ""] {
        rewrites(&bench, &at(rung));
        assert_eq!(bench.turn(&chat, "echo b").await, text("b"));
        let asked = TurnRequest {
            effort: Some("high".into()),
            ..asks("echo c")
        };
        assert_eq!(chat.turn(asked, bench.spent.clone()).await, text("c"));
    }
    assert_eq!(bench.asked("double", "session.open").len(), 1);
    let turns = bench.asked("double", "turn.start");
    assert!(
        turns
            .iter()
            .all(|one| one["session_id"] == turns[0]["session_id"])
    );
    let efforts: Vec<_> = turns.iter().map(|one| one["effort"].as_str()).collect();
    assert_eq!(efforts, [None, None, Some("low"), None, Some("high")]);
}
