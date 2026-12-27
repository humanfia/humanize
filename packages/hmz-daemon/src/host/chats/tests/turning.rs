//! A chat in the middle of a turn, and as it is stopped, closed or left alone.

use hmz_wire::flow::Moment;

use super::*;
use crate::epic::{events, journal};
use crate::seam::fake::{Heard, Takes};

fn asks_which() -> Takes {
    Takes::Fires(Moment::AskUser {
        question: "Which?".into(),
        options: vec!["red".into(), "blue".into()],
    })
}

/// An agent that asks its person things, which the first of its turns does.
fn asking() -> Arc<FakeAgent> {
    FakeAgent::serving("Otter", &["ask-user-hook"], [asks_which()])
}

fn pending(host: &Host) -> Value {
    let pending = host.status()["pending"].clone();
    let pending = pending.as_array().unwrap().iter();
    pending.map(|one| one["text"].clone()).collect()
}

/// REQ-DAEMON-026: closing the host of a chat ends it in the middle of its turn: its harness is
/// let go of, and its record says it was stopped.
#[tokio::test]
async fn closing_a_host_ends_the_chat_in_its_turn() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    had.starts("hello").await;
    had.turned(1, true).await;
    let at = had.host.record().unwrap();
    had.host.close().await;
    assert_eq!(
        had.agent.sessions(),
        (vec!["Otter-1".into()], vec!["Otter-1".into()])
    );
    let last = events(&journal(&at)).pop().unwrap();
    assert_eq!(
        (&last["event"], &last["how"]),
        (&json!("ended"), &json!("stopped"))
    );
    assert_eq!(had.host.status()["ended"]["how"], "stopped");
}

/// `envs`: where a chat works is listed from its start on, however soon its first turn is
/// over.
#[tokio::test]
async fn where_a_chat_works_is_listed_before_its_first_turn_is_over() {
    let had = Had::with(FakeAgent::new("Otter", []));
    let alice = had.client();
    had.starts("hello").await;
    until("it listens", || !alice.of("asked").is_empty()).await;
    assert_eq!(alice.last("envs")["envs"][0]["role"], "workspace");
}

/// REQ-DAEMON-016: a chat stopped before it began has no harness, and nothing is written down.
#[tokio::test]
async fn a_chat_stopped_before_it_began_runs_nothing() {
    let had = Had::with(FakeAgent::new("Otter", []));
    let spec = ChatSpec {
        workspace: had.root.path().to_owned(),
        agent: "talker/m".into(),
        task: "hello".into(),
        ..ChatSpec::default()
    };
    let person = Arc::new(Talker {
        host: Arc::downgrade(&had.host),
        run: 1,
    });
    let chat = had.talks.chat(spec, person).unwrap();
    chat.stop();
    let told: Arc<Heard> = Arc::default();
    let running: Arc<dyn Running> = chat;
    let ended = running.clone().run(told.clone()).await.unwrap();
    assert_eq!(ended, crate::seam::run::Outcome::Stopped);
    assert_eq!(running.at(), None);
    assert!(told.all().is_empty());
    assert!(had.agent.sessions().0.is_empty());
    let mut kept = std::fs::read_dir(had.places.chats_dir())
        .into_iter()
        .flatten();
    assert!(kept.next().is_none());
}

/// REQ-DAEMON-032: `epic.stop` of a chat's host is `chat.stop`: it stops the turn that is open and
/// never the chat, which takes the next line.
#[tokio::test]
async fn stopping_a_chats_host_stops_its_open_turn_alone() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    let alice = had.client();
    had.starts("hello").await;
    had.turned(1, true).await;
    assert_eq!(alice.asks("stop", json!({})).await, json!({"ok": true}));
    had.turned(1, false).await;
    let why = "no turn is open, so there is nothing to stop";
    let none = json!({"ok": false, "why": why, "code": 409});
    assert_eq!(alice.asks("stop", json!({})).await, none);
    assert!(alice.of("stopping").is_empty() && alice.of("ended").is_empty());
    had.says("again").await.unwrap();
    had.turned(2, false).await;
    assert_eq!(had.host.status()["state"], "running");
}

/// REQ-DAEMON-032, REQ-DAEMON-031: an empty line said in a turn ends the chat only once that turn
/// is done, the question it has open being answered still, by the number of what it offers.
#[tokio::test]
async fn an_empty_line_ends_a_chat_once_its_turn_is_done() {
    let had = Had::with(asking());
    let alice = had.client();
    had.starts("hello").await;
    until("it asks", || pending(&had.host) == json!(["Which?"])).await;
    had.says("").await.unwrap();
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert_eq!(had.host.status()["state"], "running");
    assert_eq!(pending(&had.host), json!(["Which?"]));
    had.says("2").await.unwrap();
    until("it ended", || had.host.status()["state"] == "idle").await;
    assert_eq!(alice.last("answered")["text"], "blue");
    assert_eq!(had.host.status()["ended"]["how"], "stopped");
    assert_eq!(had.agent.asked().len(), 1);
}

/// A chat stopped with a word still being put into its turn, and an empty line said as it listens.
async fn ends_as_a_word_lands(had: &Had) -> Client {
    let alice = had.client();
    had.starts("hello").await;
    had.turned(1, true).await;
    had.agent.holds(true);
    had.says("a word").await.unwrap();
    until("it is given", || {
        alice.last("waiting")["given"][0]["text"] == "a word"
    })
    .await;
    had.asks(json!({"do": "stop"})).await.unwrap();
    until("it listens", || !alice.of("asked").is_empty()).await;
    had.says("").await.unwrap();
    alice
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": what is still being put into a turn as
/// it ends is the next turn's, though the chat is told to end before it has come back.
#[tokio::test]
async fn an_empty_line_ends_a_chat_after_a_word_still_landing() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    let alice = ends_as_a_word_lands(&had).await;
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert!(alice.of("ended").is_empty(), "{:?}", alice.of("dropped"));
    had.agent.holds(false);
    until("it ended", || !alice.of("ended").is_empty()).await;
    assert_eq!(prompts(&had), ["hello", "a word"]);
    assert!(alice.of("dropped").is_empty());
    assert_eq!(alice.last("ended")["how"], "stopped");
}

/// REQ-DAEMON-030: a word that never comes back keeps a chat told to end for five seconds at most.
#[tokio::test]
async fn an_empty_line_ends_a_chat_whose_word_never_lands() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    let began = Instant::now();
    let alice = ends_as_a_word_lands(&had).await;
    tokio::time::pause();
    until("it ended", || !alice.of("ended").is_empty()).await;
    assert!(began.elapsed() >= Duration::from_secs(5));
    assert_eq!(prompts(&had), ["hello"]);
    assert_eq!(alice.last("dropped")["given"][0]["text"], "a word");
}

fn prompts(had: &Had) -> Vec<String> {
    had.agent.asked().into_iter().map(|one| one.1).collect()
}

/// REQ-DAEMON-032: a chat goes on asking its person, in a turn and between two, whoever is said to
/// be away.
#[tokio::test]
async fn a_chat_goes_on_whoever_is_away() {
    let had = Had::with(asking());
    let alice = had.client();
    had.starts("hello").await;
    until("it asks", || pending(&had.host) == json!(["Which?"])).await;
    assert_eq!(
        alice.asks("afk", json!({"on": true})).await,
        json!({"ok": true})
    );
    assert_eq!(alice.last("away")["all"], true);
    assert_eq!(pending(&had.host), json!(["Which?"]));
    had.says("red").await.unwrap();
    had.turned(1, false).await;
    until("it listens", || alice.of("asked").len() == 2).await;
    alice
        .asks("afk", json!({"on": true, "role": "human"}))
        .await;
    assert_eq!(had.host.status()["pending"][0]["mode"], "listen");
    had.says("more").await.unwrap();
    had.turned(2, false).await;
    assert!(alice.of("withdrawn").is_empty());
}

/// REQ-DAEMON-032: one frontend attached keeps a chat between its turns for as long as it stays.
#[tokio::test]
async fn a_chat_somebody_is_attached_to_does_not_fold() {
    let had = Had::with(FakeAgent::new("Otter", []));
    had.starts("hello").await;
    had.turned(1, false).await;
    let alice = had.client();
    assert!(!looks(&had.host, Duration::from_secs(120)));
    had.host.detach(&alice.id);
    assert!(looks(&had.host, Duration::from_secs(60)));
}
