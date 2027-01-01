//! A chat over an agent whose turns are written ahead, and a person who says what was.

use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::Moment;
use crate::wire::harness::{How, NativeCommand, Permission, Preset, Sigil};
use async_trait::async_trait;

use super::doubles::Here;
use super::titling::Untitled;
use super::*;
use crate::backup::Backups;
use crate::epic::{Had, Making};
use crate::plugins::drivers::Drivers;
use crate::seam::env::EnvDriver;
use crate::seam::fake::{FakeAgent, FakeAgents, FakeClock, FakePerson, Heard, Takes, placed};
use crate::seam::money::{Counting, Usage};
use crate::seam::reach::{Envs, Parts};
use crate::seam::run::{ChatChange, ChatRole, ChatSpec, Chatting, Running};
use crate::session::lock;

/// One environment, whichever is asked for.
struct Only(Arc<Here>);

#[async_trait]
impl Envs for Only {
    async fn local(&self, _: &Path) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.0.clone())
    }
    async fn open(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.0.clone())
    }
}

/// A home whose chats are had with one agent, in one environment.
struct Home {
    root: tempfile::TempDir,
    places: Places,
    parts: Parts,
    here: Arc<Here>,
    clock: Arc<FakeClock>,
}

impl Home {
    fn new(agent: &Arc<FakeAgent>, settings: &str) -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        std::fs::write(places.settings_toml(), settings).unwrap();
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/talker/hmz.toml");
        let at = places.harnessdrivers_dir().join("talker");
        std::fs::create_dir_all(&at).unwrap();
        std::fs::copy(double, at.join("hmz.toml")).unwrap();
        let (here, clock) = (Here::new("local"), FakeClock::new(false));
        let parts = Parts {
            agents: Arc::new(FakeAgents(agent.clone())),
            envs: Arc::new(Only(here.clone())),
            records: Arc::new(Making(places.clone())),
            clock: clock.clone(),
        };
        Self {
            root,
            places,
            parts,
            here,
            clock,
        }
    }

    fn spec(&self, task: &str) -> ChatSpec {
        ChatSpec {
            workspace: self.root.path().to_owned(),
            agent: "talker/m:high".into(),
            task: task.into(),
            ..ChatSpec::default()
        }
    }

    fn chat(&self, spec: ChatSpec, person: &Arc<FakePerson>) -> Arc<Chat> {
        let backups = Backups::of(&self.places, Drivers::own());
        let (places, parts) = (self.places.clone(), self.parts.clone());
        Chat::new(places, parts, backups, None, spec, person.clone()).unwrap()
    }

    /// Has a chat whole, and answers with it and what is written down of it.
    async fn had(&self, spec: ChatSpec, says: &[&str]) -> (Arc<Chat>, Arc<FakePerson>, Had) {
        let person = Arc::new(FakePerson::default());
        lock(&person.says).extend(says.iter().map(|one| (*one).to_owned()));
        let chat = self.chat(spec, &person);
        chat.clone().run(Arc::new(Heard::default())).await.unwrap();
        let had = read_chat(&chat.at().unwrap()).unwrap().unwrap();
        (chat, person, had)
    }
}

fn settings() -> &'static str {
    "[chat]\ntitles = false\n"
}

/// A chat set to prefer something once it has ended prefers it, and its record says
/// nothing after its end.
#[tokio::test]
async fn a_chat_that_ended_is_written_of_no_more() {
    let home = Home::new(&FakeAgent::new("Otter", []), settings());
    let (chat, _, had) = home.had(home.spec("hi"), &[]).await;
    let written = std::fs::read(had.at.join("chat.jsonl")).unwrap();
    let change = ChatChange {
        prefer: Some("flow".into()),
        permission: Some("read-only".into()),
        ..ChatChange::default()
    };
    chat.change(change).await.unwrap();
    assert_eq!(chat.prefer().as_deref(), Some("flow"));
    assert_eq!(std::fs::read(had.at.join("chat.jsonl")).unwrap(), written);
    let last = std::str::from_utf8(&written).unwrap().lines().last();
    assert!(last.unwrap().contains("\"ended\""), "{last:?}");
}

/// A chat counts the turns it has ended, which a `!` command is none of, and the
/// one it ends in.
#[tokio::test]
async fn a_chat_counts_its_turns_and_no_command() {
    for (says, turns) in [
        (&[][..], 1),
        (&["!true"], 1),
        (&["!true", "two", "!true"], 2),
        (&["two", "three"], 3),
    ] {
        let agent = FakeAgent::new("Otter", []);
        agent.lists(vec![NativeCommand {
            sigil: Sigil::Bang,
            name: String::new(),
            about: String::new(),
            how: How::Emulate,
        }]);
        let home = Home::new(&agent, settings());
        let (chat, ..) = home.had(home.spec("one"), says).await;
        assert_eq!(chat.turns(), turns, "{says:?}");
    }
    let home = Home::new(&FakeAgent::new("Otter", [Takes::Waits]), settings());
    let chat = home.chat(home.spec("one"), &Arc::default());
    let goes = tokio::spawn(chat.clone().run(Arc::new(Heard::default())));
    while !lock(&chat.state).took {
        tokio::task::yield_now().await;
    }
    assert_eq!(chat.turns(), 0);
    chat.stop();
    goes.await.unwrap().unwrap();
    assert_eq!(chat.turns(), 1);
}

/// One that its harness lists as its own to run is counted as the turn it is, though Humanize runs
/// it, and a failure after a chat begun with it is not the chat's.
#[tokio::test]
async fn a_command_of_the_harness_is_counted_as_a_turn() {
    for (first, says, turns) in [
        ("one", &["!true", "two", "!true"][..], 4),
        ("!true", &["fails", "two"], 3),
    ] {
        let fails = Takes::Fails(Failure::new("HarnessRefused", "it is down"));
        let takes = (first != "one").then_some(fails);
        let agent = FakeAgent::new("Otter", takes);
        agent.lists(vec![NativeCommand {
            sigil: Sigil::Bang,
            name: String::new(),
            about: String::new(),
            how: How::Call,
        }]);
        let home = Home::new(&agent, settings());
        let (chat, person, _) = home.had(home.spec(first), says).await;
        assert_eq!(chat.turns(), turns, "{first}: {:?}", lock(&person.shown));
        assert!(agent.requests().iter().all(|one| !one.native));
    }
}

/// A `!` command that the harness would run itself is given to it only where nothing holds the
/// conversation, and then alone; else it is none of its, and what came of it goes with the words
/// said next, but for one said as `!!`.
#[tokio::test]
async fn a_command_is_the_harness_s_own_only_where_nothing_holds_it() {
    let entry = |name: &str, how| NativeCommand {
        sigil: Sigil::Bang,
        name: name.into(),
        about: String::new(),
        how,
    };
    let had = async |one: How, two: How, frees: bool, says: &[&str]| {
        let agent = FakeAgent::new("Otter", []);
        agent.lists(vec![entry("", one), entry("!", two)]);
        if frees {
            agent.frees();
        }
        let home = Home::new(&agent, settings());
        let (_, person, _) = home.had(home.spec("one"), says).await;
        let asked = agent.requests().into_iter();
        let asked: Vec<_> = asked.map(|one| (one.prompt, one.native)).collect();
        (asked, lock(&person.shown).clone())
    };
    for how in [How::Call, How::Pass, How::Emulate] {
        let (asked, shown) = had(how, how, false, &["!a", "!! b", "two", "three"]).await;
        let prompts: Vec<&str> = asked.iter().map(|one| one.0.as_str()).collect();
        let [first, second, third] = prompts[..] else {
            panic!("{prompts:?}");
        };
        assert_eq!((first, third), ("one", "three"));
        assert!(second.starts_with("<bash-input>a</bash-input>"), "{second}");
        assert!(second.ends_with("\ntwo"), "{second}");
        assert!(!second.contains("<bash-input> b"), "{second}");
        assert!(asked.iter().all(|one| !one.1), "{asked:?}");
        assert!(shown.contains(&"!a".into()) && shown.contains(&"! b".into()));
    }
    let (asked, shown) = had(How::Emulate, How::Call, true, &["!a", "!!b", "two"]).await;
    let [_, own, next] = &asked[..] else {
        panic!("{asked:?}");
    };
    assert_eq!(own, &("!!b".to_owned(), true));
    assert!(next.0.starts_with("<bash-input>a</bash-input>") && next.0.ends_with("\ntwo"));
    assert!(!shown.contains(&"!b".into()), "{shown:?}");
}

/// What a `!` command printed goes after a line that names files, whose first paragraph alone its
/// harness reads for them, and ahead of any other.
#[tokio::test]
async fn what_a_command_printed_goes_after_a_line_that_names_files() {
    let entry = |sigil, how| NativeCommand {
        sigil,
        name: String::new(),
        about: String::new(),
        how,
    };
    let bang = entry(Sigil::Bang, How::Call);
    let had = async |lists: Vec<NativeCommand>| {
        let agent = FakeAgent::new("Otter", []);
        agent.lists(lists);
        let home = Home::new(&agent, settings());
        home.had(home.spec("one"), &["!a", "@b is?"]).await;
        let last = agent.requests().pop().unwrap();
        (last.prompt, last.native)
    };
    let (prompt, native) = had(vec![bang.clone(), entry(Sigil::At, How::Pass)]).await;
    assert!(
        native && prompt.starts_with("@b is?\n\n<bash-input>a</bash-input>"),
        "{prompt}"
    );
    // It names none where the harness takes none.
    let (prompt, native) = had(vec![bang]).await;
    assert!(
        !native && prompt.starts_with("<bash-input>a</bash-input>"),
        "{prompt}"
    );
    assert!(prompt.ends_with("\n@b is?"), "{prompt}");
}

/// A chat lets go of its session, of its agent and of where it worked, once each,
/// however it ends.
#[tokio::test]
async fn a_chat_that_ends_lets_go_of_all_it_had() {
    let fails = Takes::Fails(Failure::new("HarnessRefused", "it is down"));
    for (first, ends) in [(vec![], true), (vec![fails], false)] {
        let agent = FakeAgent::new("Otter", first);
        let home = Home::new(&agent, settings());
        let chat = home.chat(home.spec("hi"), &Arc::default());
        let ended = chat.run(Arc::new(Heard::default())).await;
        assert_eq!(ended.is_ok(), ends);
        assert_eq!(
            agent.sessions(),
            (vec!["Otter-1".into()], vec!["Otter-1".into()])
        );
        assert!(agent.is_closed());
        assert_eq!(home.here.closed(), 1);
    }
}

/// What the turns of a chat cost is written down, each opening's of it, and is what
/// the chat spent in all.
#[tokio::test]
async fn what_the_turns_of_a_chat_cost_is_written_down() {
    let spent = |cost: f64, counting| {
        let usage = Usage {
            cost,
            output_tokens: 2,
            counting,
            ..Usage::default()
        };
        Takes::Answers("did it".into(), usage)
    };
    let turns = [
        spent(0.5, Counting::Exact),
        spent(0.25, Counting::Exact),
        spent(1.0, Counting::Exact),
    ];
    let home = Home::new(&FakeAgent::new("Otter", turns), settings());
    let (_, person, had) = home.had(home.spec("hi"), &["more"]).await;
    assert_eq!(*lock(&person.shown), ["did it", "did it"]);
    let cost = |had: &Had| {
        let row = rows::detail(&home.places, had, None, false);
        (
            row["spent"]["cost"].clone(),
            row["spent"]["output_tokens"].clone(),
        )
    };
    assert_eq!(cost(&had), (json!(0.75), json!(4)));
    let spec = ChatSpec {
        resume: Some(had.at),
        ..home.spec("and more")
    };
    let (_, _, had) = home.had(spec, &[]).await;
    assert_eq!(cost(&had), (json!(1.75), json!(6)));
}

/// REQ-DAEMON-031: an agent of a harness that asks nobody anything has nothing hung for it to ask
/// by.
#[tokio::test]
async fn an_agent_that_cannot_ask_has_nothing_to_ask_by() {
    let asks = || {
        Takes::Fires(Moment::AskUser {
            question: "Which?".into(),
            options: Vec::new(),
        })
    };
    for (able, left) in [(&["ask-user-hook"][..], 0), (&[], 1)] {
        let agent = FakeAgent::serving("Otter", able, [asks()]);
        let home = Home::new(&agent, settings());
        let person = Arc::new(FakePerson::default());
        lock(&person.answers).push_back("red".into());
        let chat = home.chat(home.spec("hi"), &person);
        chat.run(Arc::new(Heard::default())).await.unwrap();
        assert_eq!(lock(&person.answers).len(), left, "{able:?}");
    }
}

/// A `$` name that is both a skill and a flow is read as the chat was set to, from
/// the next line on, and as the settings say where it was set to nothing.
#[tokio::test]
async fn a_name_that_is_both_goes_by_what_is_preferred() {
    let read = async |settings: &str, prefer: Option<&str>| {
        let agent = FakeAgent::new("Otter", []);
        agent.lists(vec![NativeCommand {
            sigil: Sigil::Dollar,
            name: "review".into(),
            about: "It reviews.".into(),
            how: How::Pass,
        }]);
        let home = Home::new(&agent, settings);
        let spec = ChatSpec {
            prefer: prefer.map(str::to_owned),
            flows: vec!["review".into()],
            ..home.spec("$review it")
        };
        home.had(spec, &["$other", "$review again"]).await;
        let asked = agent.requests();
        let all: Vec<bool> = asked.iter().map(|one| one.native).collect();
        all
    };
    let flow = "[chat]\ntitles = false\nprefer = \"flow\"\n";
    assert_eq!(read(settings(), None).await, [true, false, true]);
    assert_eq!(read(flow, None).await, [false; 3]);
    assert_eq!(read(settings(), Some("flow")).await, [false; 3]);
    assert_eq!(read(flow, Some("native")).await, [true, false, true]);
}

/// Ai-chan's conversation keeps its nous, and a chat that has not begun is given no
/// other.
#[tokio::test]
async fn her_conversation_and_a_chat_not_begun_are_given_no_agent() {
    let home = Home::new(&FakeAgent::new("Otter", []), settings());
    let role = ChatRole {
        workdir: home.root.path().to_owned(),
        permission: Permission {
            preset: Preset::ReadOnly,
            network: true,
            granular: None,
        },
        briefing: "You are her.".into(),
        tools: Vec::new(),
        fence: String::new(),
    };
    let hers = ChatSpec {
        role: Some(Arc::new(role)),
        ..home.spec("hi")
    };
    let gives = async |chat: &Arc<Chat>| {
        let change = ChatChange {
            agent: Some("talker/n:high".into()),
            ..ChatChange::default()
        };
        let why = chat.change(change).await.unwrap_err();
        assert_eq!(chat.agent(), "talker/m:high");
        (why.code, why.message)
    };
    let kept = (Some(409), changing::KEPT_NOUS.to_owned());
    let chat = home.chat(hers.clone(), &Arc::default());
    assert_eq!(gives(&chat).await, kept);
    let (chat, _, _) = home.had(hers, &[]).await;
    assert_eq!(gives(&chat).await, kept);
    let none = (Some(409), "no chat is going here".to_owned());
    let chat = home.chat(home.spec("hi"), &Arc::default());
    assert_eq!(gives(&chat).await, none);
}

/// A title not answered in two minutes is given up, its conversation closed, and
/// the chat keeps its first line.
#[tokio::test]
async fn a_title_not_answered_in_time_is_given_up() {
    let home = Home::new(&FakeAgent::new("Otter", []), settings());
    let (_, _, had) = home.had(home.spec("the word is papaya"), &[]).await;
    let agent = FakeAgent::new("Title", [Takes::Waits]);
    let mut parts = home.parts.clone();
    parts.agents = Arc::new(FakeAgents(agent.clone()));
    let at = had.at.clone();
    let written = std::fs::read(at.join("chat.jsonl")).unwrap();
    let untitled = Untitled {
        places: home.places.clone(),
        parts,
        at: at.clone(),
        task: "the word is papaya".into(),
        agent: had.agents[0].clone(),
        placement: placed("/work"),
    };
    let giving = tokio::spawn(untitled.gives());
    let goes_on = async || {
        for _ in 0..64 {
            tokio::task::yield_now().await;
        }
    };
    goes_on().await;
    assert_eq!(agent.asked().len(), 1);
    assert!(home.clock.is_waited(Duration::from_secs(120)));
    home.clock.passes(Duration::from_secs(119));
    goes_on().await;
    assert!(!giving.is_finished() && !agent.is_closed());
    home.clock.passes(Duration::from_secs(1));
    let given_up = tokio::time::timeout(Duration::from_secs(10), giving).await;
    given_up.expect("it is given up").unwrap();
    assert_eq!(agent.sessions().1, ["Title-1"]);
    assert!(agent.is_closed());
    assert_eq!(std::fs::read(at.join("chat.jsonl")).unwrap(), written);
}
