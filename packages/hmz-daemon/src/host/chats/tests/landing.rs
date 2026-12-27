//! A chat whose turn ends while a word is still being put into it.

use proptest::prelude::*;

use super::*;
use crate::seam::fake::Takes;

fn prompts(had: &Had) -> Vec<String> {
    had.agent.asked().into_iter().map(|one| one.1).collect()
}

fn texts(said: &Value) -> Vec<String> {
    let said = said.as_array().into_iter().flatten();
    said.map(|one| one["text"].as_str().unwrap().to_owned())
        .collect()
}

/// A chat in its first turn, with a word being put into it that does not land.
async fn lands(had: &Had) -> Client {
    let alice = had.client();
    had.starts("hello").await;
    had.turned(1, true).await;
    had.agent.holds(true);
    had.says("a word").await.unwrap();
    until("it is given", || {
        texts(&alice.last("waiting")["given"]) == ["a word"]
    })
    .await;
    alice
}

async fn stops(had: &Had, alice: &Client) {
    had.asks(json!({"do": "stop"})).await.unwrap();
    let ends = |one: &Value| one["kind"] == "ends";
    until("its turn ends", || alice.of("event").iter().any(ends)).await;
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": a chat's turn is not over while a word
/// is still being put into it, and one given back is the next turn, before the chat is told to end.
#[tokio::test]
async fn a_chat_listens_once_the_word_put_into_its_turn_has_landed() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    let alice = lands(&had).await;
    stops(&had, &alice).await;
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert_eq!(had.host.status()["turn"], "running");
    assert!(alice.of("asked").is_empty());
    assert!(had.asks(json!({"do": "stop"})).await.is_ok());
    had.agent.holds(false);
    until("it listens", || !alice.of("asked").is_empty()).await;
    had.says("").await.unwrap();
    until("it ended", || !alice.of("ended").is_empty()).await;
    assert_eq!(prompts(&had), ["hello", "a word"]);
    assert!(alice.of("dropped").is_empty());
}

/// REQ-DAEMON-030: a word that never comes back is waited for five seconds, and no longer.
#[tokio::test]
async fn a_chat_listens_though_a_word_never_lands() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    let alice = lands(&had).await;
    let began = Instant::now();
    stops(&had, &alice).await;
    tokio::time::pause();
    until("it listens", || !alice.of("asked").is_empty()).await;
    let waited = began.elapsed();
    let least = Duration::from_secs(5);
    assert!((least..least * 2).contains(&waited), "{waited:?}");
    had.says("").await.unwrap();
    until("it ended", || !alice.of("ended").is_empty()).await;
    assert_eq!(prompts(&had), ["hello"]);
    assert_eq!(texts(&alice.last("dropped")["given"]), ["a word"]);
}

/// REQ-DAEMON-030, "The epic ends first": an empty line said before the chat listens ends it after
/// the turn it is in, and what waits for the next is dropped, be it given back.
#[tokio::test]
async fn an_empty_line_said_before_a_chat_listens_ends_it_with_its_turn() {
    for (empty_first, more) in [(true, false), (false, false), (false, true)] {
        let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
        let alice = lands(&had).await;
        if empty_first {
            had.says("").await.unwrap();
        }
        stops(&had, &alice).await;
        if more {
            had.says("second").await.unwrap();
        }
        if !empty_first {
            had.says("").await.unwrap();
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert!(alice.of("ended").is_empty());
        had.agent.holds(false);
        until("it ended", || !alice.of("ended").is_empty()).await;
        assert_eq!(prompts(&had), ["hello"]);
        let dropped = texts(&alice.last("dropped")["queued"]);
        assert_eq!(dropped, ["a word", "second"][..1 + usize::from(more)]);
        assert!(alice.of("asked").is_empty());
    }
}

#[derive(Debug, Clone, Copy)]
enum Does {
    Says,
    Empty,
    Stops,
    /// What `chat.delete` does: ends the chat where it is told to be between turns.
    Deletes,
    /// Has words wait to land from here on, or land.
    Holds(bool),
}

/// What is done, and for how many milliseconds all else goes on after it.
fn moves() -> impl Strategy<Value = Vec<(Does, u64)>> {
    let does = prop_oneof![
        6 => Just(Does::Says),
        1 => Just(Does::Empty),
        3 => Just(Does::Stops),
        1 => Just(Does::Deletes),
        2 => Just(Does::Holds(true)),
        2 => Just(Does::Holds(false)),
    ];
    prop::collection::vec((does, 0..4u64), 1..16)
}

/// Whether a word is in no turn that goes on, and has not come back.
fn is_landing(waiting: &Value) -> bool {
    !texts(&waiting["given"]).is_empty()
}

async fn comes_out(all: Vec<(Does, u64)>) -> Result<(), TestCaseError> {
    let had = Had::with(FakeAgent::new("Otter", vec![Takes::Waits; 40]));
    let alice = had.client();
    had.starts("hello").await;
    let mut said = Vec::new();
    // How much was told by when it was first told to end.
    let mut told_to_end = None;
    for (does, passes) in all {
        let ends = match does {
            Does::Says => {
                let line = format!("line {:02}", said.len());
                if had.says(&line).await.is_ok() {
                    said.push(line);
                }
                false
            }
            Does::Empty => true,
            Does::Stops => {
                let _ = had.asks(json!({"do": "stop"})).await;
                false
            }
            Does::Deletes => {
                let is_done = had.host.status()["turn"] == "done";
                let landing = is_landing(&alice.last("waiting"));
                prop_assert!(
                    !(is_done && landing),
                    "it would be deleted with a word landing"
                );
                is_done
            }
            Does::Holds(held) => {
                had.agent.holds(held);
                false
            }
        };
        if ends && had.says("").await.is_ok() {
            told_to_end.get_or_insert_with(|| lock(&alice.heard).len());
        }
        if passes > 0 {
            tokio::time::sleep(Duration::from_millis(passes)).await;
        }
    }
    had.agent.holds(false);
    let _ = had.says("").await;
    let _ = had.asks(json!({"do": "stop"})).await;
    until("it ended", || {
        let _ = had.host.chat_stop();
        !alice.of("ended").is_empty()
    })
    .await;

    let heard = lock(&alice.heard).clone();
    let mut came_to = Vec::new();
    let (mut taken, mut waiting) = (Vec::new(), Value::Null);
    for one in &heard {
        match one["type"].as_str().unwrap() {
            "waiting" => waiting = one.clone(),
            "asked" => prop_assert!(!is_landing(&waiting), "it listens as a word lands"),
            "said" | "answered" if one["text"] != "" => {
                let text = one["text"].as_str().unwrap().to_owned();
                taken.push(text.clone());
                came_to.push(text);
            }
            "unheld" => {
                let held = one["texts"].as_array().unwrap().iter();
                came_to.extend(held.map(|one| one.as_str().unwrap().to_owned()));
            }
            "dropped" => {
                came_to.extend(texts(&one["given"]));
                came_to.extend(texts(&one["queued"]));
            }
            _ => {}
        }
    }
    prop_assert!(taken.is_sorted(), "{taken:?}");
    came_to.sort();
    prop_assert_eq!(came_to, said);
    if let Some(at) = told_to_end {
        let after = |kind: &str| {
            let of = |one: &&Value| one["type"] == kind || one["kind"] == kind;
            heard[at..].iter().filter(of).count()
        };
        prop_assert_eq!(after("asked"), 0);
        // The turn of a line that had answered what it listened for by then, at the most.
        prop_assert!(after("begins") <= 1, "{} began", after("begins"));
    }
    Ok(())
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// REQ-DAEMON-030, REQ-DAEMON-032: in whatever order lines, an empty one, a stop and a delete
    /// come while words are slow to land, each line comes to one thing, those taken are taken in the
    /// order they were said, and a chat told to end asks nothing more.
    #[test]
    fn a_chat_loses_no_line_and_ends_when_told_in_any_order(all in moves()) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
        runtime.unwrap().block_on(comes_out(all))?;
    }
}
