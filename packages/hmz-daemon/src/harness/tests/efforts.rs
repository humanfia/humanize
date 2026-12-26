//! An effort of one turn, asked about before any session is opened for it.

use std::collections::BTreeSet;

use super::walks::book;
use super::*;
use crate::accounts::Accounts;
use crate::nous::reading::Reader;
use crate::seam::agent::Rung;

fn at(bench: &Bench, effort: &str) -> Rung {
    Rung {
        effort: effort.into(),
        prompt: "echo a".into(),
        permission: bench.opening().permission,
        modes: BTreeSet::new(),
        session: None,
        forking: false,
    }
}

/// How an effort that no route from a nous takes is refused.
fn unmet(root: &str, effort: &str) -> (String, String) {
    let why = format!(
        "{root} has no model for effort '{effort}'. Use \"Refresh models\" under the account's \
         models to refresh its catalogue."
    );
    ("HarnessMissing".to_owned(), why)
}

fn said(answer: Result<(), Failure>) -> (String, String) {
    let why = answer.unwrap_err();
    (why.kind, why.message)
}

fn began(bench: &Bench, id: &str) -> usize {
    bench.asked(id, "session.open").len() + bench.asked(id, "turn.start").len()
}

/// A word the harness has none of is refused with those it has; none and `auto` ask for nothing.
#[tokio::test]
async fn a_harness_is_asked_for_an_effort_in_its_own_words() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    for effort in ["max", "low", "", "auto"] {
        agent.words(effort).await.unwrap();
    }
    let why = "double cannot be asked to think at 'bogus'; expected one of max, high, medium, low";
    let refused = said(agent.words("bogus").await);
    assert_eq!(refused, ("ValueError".to_owned(), why.to_owned()));
    // One that lists none takes any.
    std::fs::write(bench.package("double").join("efforts.json"), "[]").unwrap();
    let bare = Bench::new();
    std::fs::write(bare.package("double").join("efforts.json"), "[]").unwrap();
    bare.agent("double/m").await.words("bogus").await.unwrap();
}

/// An effort is met by the first route that takes it, whatever the agent's own does, and where
/// none does nothing was begun to find out.
#[tokio::test]
async fn an_effort_is_met_where_a_route_takes_it() {
    let lone = "double/m";
    let steps = [take(lone), take("other/n:low")];
    let all = [
        (lone, &steps[..]),
        ("double/k", &[take("double/k"), take("other/refused")]),
    ];
    let bench = Bench::new().walked(book(&all));
    bench.installs("other", |said| said);
    let agent = bench.agent(lone).await;
    agent.reaches(&at(&bench, "high")).await.unwrap();
    assert!(bench.asked("other", "agent.check").is_empty());
    agent.reaches(&at(&bench, "odd")).await.unwrap();
    let checked = bench.asked("double", "agent.check").pop().unwrap();
    assert_eq!(checked["agent"]["effort"], "odd");
    assert_eq!(checked["permission"]["preset"], "workspace-write");

    let agent = bench.agent("double/k").await;
    let refused = agent.reaches(&at(&bench, "odd")).await;
    assert_eq!(said(refused), unmet("double/k", "odd"));
    // A route nobody wrote a nous for is the agent's own alone.
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let refused = agent.reaches(&at(&bench, "odd")).await;
    assert_eq!(said(refused), unmet("double/m", "odd"));
    assert_eq!(began(&bench, "double"), 0);
}

/// A nous somebody wrote holds its entry to the rung it names, and the turn is asked about at that
/// one there; at a route that names none, at its own.
#[tokio::test]
async fn an_effort_is_asked_about_at_the_rung_a_route_is_pinned_to() {
    let steps = [take("double/m:max"), take("other/n:low"), take("other/k")];
    let bench = Bench::new().walked(book(&[("mine", &steps), ("other/x", &steps[1..])]));
    bench.installs("other", |said| said);
    let agent = bench.agent("mine").await;
    agent.reaches(&at(&bench, "odd")).await.unwrap();
    let checked = |harness: &str| {
        let all = bench.asked(harness, "agent.check").into_iter();
        let of = |one: serde_json::Value| {
            (
                one["agent"]["model"].clone(),
                one["agent"]["effort"].clone(),
            )
        };
        all.map(of).collect::<Vec<_>>()
    };
    // Opened, it was checked once already.
    assert_eq!(
        checked("double"),
        [(); 2].map(|()| (json!("m"), json!("max")))
    );
    let agent = bench.agent("other/x").await;
    agent.reaches(&at(&bench, "high")).await.unwrap();
    assert_eq!(checked("other").pop(), Some((json!("n"), json!("low"))));
}

/// A route that takes the effort but not the tools of the role, or not a goal, meets it for none
/// of those; the agent's own is held to the tools too.
#[tokio::test]
async fn an_effort_is_met_only_where_the_rest_of_the_turn_is() {
    let steps = [take("double/m"), take("plain/n:low")];
    let bench = Bench::new().walked(book(&[("double/m", &steps)]));
    bench.serving("double", r#"["goal-command"]"#);
    bench.installs("plain", |said| {
        let said = format!("{said}reflective = [\"mcp\"]\n");
        said.replace(r#"["ask-user-hook", "steering", "fork"]"#, "[]")
    });
    let agent = bench.agent("double/m").await;
    agent.reaches(&at(&bench, "odd")).await.unwrap();
    let modes = |mode: &str| Rung {
        modes: [mode.to_owned()].into(),
        ..at(&bench, "odd")
    };
    agent.reaches(&modes("mcp")).await.unwrap();
    assert_eq!(
        said(agent.reaches(&modes("cli")).await),
        unmet("double/m", "odd")
    );
    let goal = |effort: &str| Rung {
        prompt: "/goal win".into(),
        ..at(&bench, effort)
    };
    assert_eq!(
        said(agent.reaches(&goal("odd")).await),
        unmet("double/m", "odd")
    );
    agent.reaches(&goal("high")).await.unwrap();
    let own = bench.agent("plain/k").await;
    let cli = Rung {
        effort: "high".into(),
        ..modes("cli")
    };
    assert_eq!(said(own.reaches(&cli).await), unmet("plain/k", "high"));
    assert_eq!(began(&bench, "double") + began(&bench, "plain"), 0);
}

/// A route whose harness refuses the permission wherever it runs takes no turn at any effort.
#[tokio::test]
async fn an_effort_is_met_only_under_the_permission_of_the_session() {
    let steps = [take("double/m"), take("other/n")];
    let bench = Bench::new().walked(book(&[("double/m", &steps)]));
    bench.installs("other", |said| said);
    let agent = bench.agent("double/m").await;
    let mut asked = at(&bench, "high");
    agent.reaches(&asked).await.unwrap();
    assert!(bench.asked("other", "agent.check").is_empty());
    asked.permission.preset = Preset::ReadOnly;
    let refused = agent.reaches(&asked).await;
    assert_eq!(said(refused), unmet("double/m", "high"));
    assert_eq!(bench.asked("other", "agent.check").len(), 1);

    let held = Bench::new().walked(book(&[("double/m", &steps)]));
    held.installs("other", |said| said);
    let driver = held.package("other").join("harness_driver.py");
    let text = std::fs::read_to_string(&driver).unwrap();
    let holds = text.replace("\"It was not asked.\" if asks else \"\"", "\"\"");
    assert_ne!(holds, text);
    std::fs::write(&driver, holds).unwrap();
    let agent = held.agent("double/m").await;
    agent.reaches(&asked).await.unwrap();
    assert_eq!(began(&held, "double") + began(&held, "other"), 0);
}

/// It is asked of what the conversation goes on at: the model its session runs at now, and for a
/// fork yet to be made, the route its parent went on to.
#[tokio::test]
async fn an_effort_is_asked_of_where_the_conversation_is() {
    let here = "double/m";
    let steps = [take(here), take("other/n")];
    let there = "other/n";
    let bench = Bench::new().walked(book(&[(here, &steps), (there, &[take("other/refused")])]));
    bench.installs("other", |said| said);
    let agent = bench.agent(here).await;
    let session = agent.open(bench.opening()).await.unwrap();
    let chosen = does(json!([{"answer": "at j", "model": "j", "effort": ""}]));
    assert_eq!(bench.turn(&session, &chosen).await, text("at j"));
    let of = |session: &Arc<dyn AgentSession>, forking| Rung {
        session: Some(session.clone()),
        forking,
        ..at(&bench, "high")
    };
    agent.reaches(&of(&session, false)).await.unwrap();
    let checked = bench.asked("double", "agent.check").pop().unwrap();
    assert_eq!(checked["agent"]["model"], "j");
    let moved = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&moved, &does(script)).await, text("there"));
    let before = began(&bench, "double") + began(&bench, "other");
    agent.reaches(&of(&moved, false)).await.unwrap();
    let refused = agent.reaches(&of(&moved, true)).await;
    assert_eq!(said(refused), unmet(there, "high"));
    assert_eq!(began(&bench, "double") + began(&bench, "other"), before);
}

/// REQ-DAEMON-043: a model whose own name ends as one with an effort does is the agent's own to
/// ask and to take turns at, and where another route is of such a one, a fork begins there too.
#[tokio::test]
async fn a_model_named_as_with_an_effort_is_no_other() {
    let of = |bench: &Bench, harness: &str| {
        let asked = ["agent.check", "session.open"].map(|method| bench.asked(harness, method));
        let all = asked.into_iter().flatten().map(|one| {
            let of = |name: &str| one["agent"][name].as_str().unwrap_or("").to_owned();
            (of("model"), of("effort"))
        });
        all.collect::<BTreeSet<_>>()
    };
    let own = |effort: &str| ("x:latest".to_owned(), effort.to_owned());
    // Over the book as it is read where agents are run.
    let mut bench = Bench::new();
    let places = Places::under(bench.home.path());
    let accounts = Arc::new(Accounts::over(places, bench.drivers.clone()));
    let clock = bench.clock.clone();
    bench.means = Arc::new(Reader::over(accounts, clock)).means();
    let agent = bench.agent("double/x:latest:auto").await;
    agent.reaches(&at(&bench, "high")).await.unwrap();
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(of(&bench, "double"), [own(""), own("high")].into());

    let steps = [take("double/m"), take("other/x:latest:auto")];
    let bench = Bench::new().walked(book(&[("double/m", &steps)]));
    bench.installs("other", |said| said);
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
    let forking = Rung {
        session: Some(session.clone()),
        forking: true,
        ..at(&bench, "high")
    };
    agent.reaches(&forking).await.unwrap();
    let fork = Opening {
        fork_of: Some(session),
        ..bench.opening()
    };
    let fork = agent.open(fork).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    assert_eq!(of(&bench, "other"), [own(""), own("high")].into());
}
