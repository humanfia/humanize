use std::sync::Arc;
use std::time::Duration;

use proptest::prelude::*;
use serde_json::{Value, json};

use super::doubles::{Client, Flow, Flows, Held, Lands, Seated, paused, settles};
use super::{AGAIN, LATEST};
use crate::seam::Failure;
use crate::session::lock;

mod ends;
mod queue;
mod telling;

fn texts(said: &Value) -> Vec<String> {
    let said = said.as_array().unwrap().iter();
    said.map(|one| one["text"].as_str().unwrap().to_owned())
        .collect()
}

fn unsent() -> Failure {
    Failure::new("SessionError", "no turn is running to take it").with("refusal", json!("no-turn"))
}

fn early() -> Failure {
    let why = "the turn is between two of its rounds";
    Failure::new("SessionError", why).with("refusal", json!("between-turns"))
}

fn landing(session: &Arc<Seated>) -> (String, Lands) {
    let word = lock(&session.landing).pop_front();
    word.expect("a word is being put into the turn")
}

async fn said(by: &Client, text: &str, to: &str) {
    let answer = by.asks("say", json!({"text": text, "to": to})).await;
    assert_eq!(answer, json!({"ok": true}));
    settles().await;
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": of two lines given to two agents
/// and both given back, the first said is first again, whichever comes back first.
#[tokio::test(start_paused = true)]
async fn lines_given_back_are_first_in_the_order_they_were_said() {
    for back in [[0, 1], [1, 0]] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seats = [run.opens("A").await, run.opens("B").await];
        for one in &seats {
            run.begins(one).await;
        }
        said(&alice, "first", "A").await;
        said(&alice, "second", "B").await;
        said(&alice, "third", "A").await;
        for one in back {
            landing(&seats[one]).1.send(Err(unsent())).unwrap();
            settles().await;
        }
        let waiting = texts(&alice.last("waiting")["queued"]);
        assert_eq!(waiting, ["first", "second", "third"], "{back:?}");
    }
}

/// REQ-DAEMON-030, "A harness that refuses a line".
#[tokio::test(start_paused = true)]
async fn a_line_refused_is_first_again_and_why_is_said() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    run.begins(&seat).await;
    said(&alice, "late word", "A/1").await;
    let why = Failure::new("UnsupportedOperation", "it takes no word");
    landing(&seat).1.send(Err(why)).unwrap();
    settles().await;
    let refused = alice.last("refused");
    assert_eq!(refused["text"], "late word");
    assert_eq!(refused["because"], "it takes no word");
    assert_eq!(texts(&alice.last("waiting")["queued"]), ["late word"]);
    run.says(&seat, "ends", "").await;
    assert_eq!(run.begins(&seat).await, ["late word"]);
    assert_eq!(alice.last("said")["key"], "A/1");
}

/// REQ-DAEMON-030, "Steering an open turn": a line said before the turn is at its agent goes into
/// that turn once it is, though nothing else moves: the agent has none open yet, or has not heard
/// of the turn.
#[tokio::test(start_paused = true)]
async fn a_line_said_too_early_for_its_turn_is_in_it_all_the_same() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    run.begins(&seat).await;
    said(&alice, "early word", "A").await;
    for (why, waits) in [(unsent(), 250), (early(), 500), (unsent(), 1000)] {
        landing(&seat).1.send(Err(why)).unwrap();
        settles().await;
        assert_eq!(texts(&alice.last("waiting")["queued"]), ["early word"]);
        assert!(lock(&seat.landing).is_empty(), "it is not asked at once");
        tokio::time::sleep(Duration::from_millis(waits)).await;
        settles().await;
    }
    landing(&seat).1.send(Ok(())).unwrap();
    settles().await;
    run.says(&seat, "took", "early word").await;
    assert_eq!(alice.last("said")["text"], "early word");
    assert_eq!(alice.of("refused"), Vec::<Value>::new());
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": a line refused as its turn ends is the
/// next turn's, and is given to no other, whenever it was to be tried again.
#[tokio::test(start_paused = true)]
async fn a_line_no_turn_took_is_given_once() {
    for is_over in [false, true] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        run.begins(&seat).await;
        said(&alice, "a word", "A").await;
        let (_, lands) = landing(&seat);
        if is_over {
            run.says(&seat, "ends", "").await;
        }
        lands.send(Err(unsent())).unwrap();
        settles().await;
        assert_eq!(texts(&alice.last("waiting")["queued"]), ["a word"]);
        if !is_over {
            run.says(&seat, "ends", "").await;
        }
        assert_eq!(run.begins(&seat).await, ["a word"]);
        tokio::time::sleep(LATEST * 2).await;
        settles().await;
        assert!(lock(&seat.landing).is_empty());
        assert_eq!(alice.of("said").len(), 1);
        assert_eq!(alice.last("waiting")["queued"], json!([]));
        assert!(alice.of("refused").is_empty() && alice.of("unheld").is_empty());
    }
}

/// REQ-DAEMON-030, "Taking a line back".
#[tokio::test(start_paused = true)]
async fn a_line_taken_back_goes_nowhere_and_one_taken_stays() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let bob = held.client("bob");
    assert_eq!(
        alice.asks("unsay", json!({"id": "l1"})).await,
        json!({"ok": false, "why": "no flow is running"})
    );
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    said(&alice, "one", "A").await;
    said(&alice, "two", "A").await;
    let ids = alice.last("waiting")["queued"].clone();
    // "Nobody is working": whoever looks sees them, until a turn takes them.
    let waits = || texts(&bob.last("waiting")["queued"]);
    assert_eq!(waits(), ["one", "two"]);
    let (one, two) = (&ids[0]["id"], &ids[1]["id"]);
    assert_eq!(
        alice.asks("unsay", json!({ "id": one })).await,
        json!({"ok": true, "id": one, "text": "one", "to": "A"})
    );
    assert_eq!(alice.last("unsaid")["by"], "alice");
    assert_eq!(waits(), ["two"]);
    assert_eq!(run.begins(&seat).await, ["two"]);
    settles().await;
    assert!(waits().is_empty());
    let why = "that line has already been claimed by a turn";
    assert_eq!(
        alice.asks("unsay", json!({ "id": two })).await,
        json!({"ok": false, "why": why})
    );
    let why = "no waiting line matches l999";
    assert_eq!(alice.asks("unsay", json!({"id": "l999"})).await["why"], why);
}

/// What happens to a run and its lines, by the numbers of the seats and the lines it is of.
#[derive(Debug, Clone)]
enum Moves {
    Says(usize),
    Unsays(usize),
    /// The words still being put into turns that have ended come to this for as long as it
    /// waits for them.
    Begins(usize, u8),
    /// A seat's agent has the prompt of its turn.
    Gives(usize),
    Ends(usize),
    /// A word being put into a seat's turn comes to this.
    Lands(usize, u8),
    /// The agent says it has the oldest word written to it.
    Took(usize),
}

const SEATS: [(&str, &str); 3] = [("A", "A/1"), ("B", "B/1"), ("B", "B/2")];
const SAID_TO: [&str; 6] = ["", "A", "A/1", "B", "B/2", "nobody"];

fn moves() -> impl Strategy<Value = Moves> {
    let seat = 0..SEATS.len();
    prop_oneof![
        4 => (0..SAID_TO.len()).prop_map(Moves::Says),
        1 => (0..12usize).prop_map(Moves::Unsays),
        3 => (seat.clone(), 0..5u8).prop_map(|(seat, how)| Moves::Begins(seat, how)),
        3 => seat.clone().prop_map(Moves::Gives),
        3 => seat.clone().prop_map(Moves::Ends),
        5 => (seat.clone(), 0..5u8).prop_map(|(seat, how)| Moves::Lands(seat, how)),
        3 => seat.prop_map(Moves::Took),
    ]
}

struct Played {
    run: Arc<Flow>,
    alice: Client,
    seats: Vec<Arc<Seated>>,
    working: [bool; SEATS.len()],
    /// How many of the words being put into each seat are of a turn of it that has ended: it may
    /// have begun another since.
    late: [usize; SEATS.len()],
    /// The words written into each seat's turn that its agent has not said it has.
    written: [Vec<String>; SEATS.len()],
    /// The words in the prompt of each seat's turn, which its agent does not have yet.
    folded: [Vec<String>; SEATS.len()],
    /// Every word that reached an agent, by the seat it did.
    reached: Vec<(String, usize)>,
    said: Vec<(String, &'static str)>,
    /// The words being put into a turn still going as a later one to the same went elsewhere,
    /// which nothing holds back.
    passed: Vec<String>,
}

impl Played {
    /// Plays one, and keeps which words another passed meanwhile.
    async fn plays(&mut self, one: Moves) {
        let going = self.going();
        let (queued, before) = (self.queued(), self.said.len());
        self.moves(one).await;
        let left = self.queued();
        let went = |(at, one): &(usize, &(String, &str))| {
            (*at >= before || queued.contains(&one.0)) && !left.contains(&one.0)
        };
        let gone = self.said.iter().enumerate().filter(went);
        let gone: Vec<&str> = gone.map(|(_, one)| one.1).collect();
        let passed = |text: &String| {
            let mut said = self.said.iter();
            said.any(|one| one.0 == *text && gone.contains(&one.1))
        };
        let mut passed: Vec<_> = going.iter().filter(|one| passed(one)).cloned().collect();
        // Or put into it and passed in this one move: it left the queue ahead of what passed it.
        for text in self.going().into_iter().filter(|one| !going.contains(one)) {
            let to = self.said.iter().find(|one| one.0 == text).map(|one| one.1);
            let mut others = self.said.iter().enumerate().filter(went);
            if others.any(|(_, one)| Some(one.1) == to && self.last(&text) < self.last(&one.0)) {
                passed.push(text);
            }
        }
        self.passed.extend(passed);
    }

    /// The words being put into turns still going.
    fn going(&self) -> Vec<String> {
        let going = (0..SEATS.len()).filter(|&at| self.working[at]);
        let going = going.flat_map(|at| {
            let landing = lock(&self.seats[at].landing);
            let landing = landing.iter().map(|one| one.0.clone());
            landing.chain(self.folded[at].clone()).collect::<Vec<_>>()
        });
        going.collect()
    }

    /// When a line was last said to be in the queue.
    fn last(&self, text: &String) -> Option<usize> {
        let waiting = self.alice.of("waiting");
        let is_in = |one: &Value| texts(&one["queued"]).contains(text);
        waiting.iter().rposition(is_in)
    }

    fn queued(&self) -> Vec<String> {
        let waiting = self.alice.last("waiting");
        waiting.get("queued").map_or(Vec::new(), texts)
    }

    async fn moves(&mut self, one: Moves) {
        match one {
            Moves::Says(to) => {
                let text = format!("line {}", self.said.len() + 1);
                said(&self.alice, &text, SAID_TO[to]).await;
                self.said.push((text, SAID_TO[to]));
            }
            Moves::Unsays(at) => {
                let id = format!("l{}", at + 1);
                let _ = self.alice.asks("unsay", json!({ "id": id })).await;
            }
            Moves::Begins(at, how) if !self.working[at] => {
                let (run, seat) = (self.run.clone(), self.seats[at].clone());
                let began = tokio::spawn(async move { run.folds(&seat).await });
                settles().await;
                for ended in 0..SEATS.len() {
                    while !began.is_finished() && self.late[ended] > 0 {
                        self.lands(ended, how);
                        settles().await;
                    }
                }
                assert!(
                    began.is_finished(),
                    "it waits for a word of no turn that ended"
                );
                self.folded[at] = began.await.unwrap();
                self.working[at] = true;
            }
            Moves::Gives(at) if self.working[at] => {
                let words = std::mem::take(&mut self.folded[at]);
                self.reached.extend(words.into_iter().map(|one| (one, at)));
                self.run.gives(&self.seats[at].clone()).await;
            }
            Moves::Ends(at) if self.working[at] => {
                self.working[at] = false;
                self.late[at] = lock(&self.seats[at].landing).len();
                self.written[at].clear();
                self.folded[at].clear();
                let seat = self.seats[at].clone();
                self.run.says(&seat, "ends", "").await;
            }
            Moves::Lands(at, how) => self.lands(at, how),
            Moves::Took(at) if self.working[at] && !self.written[at].is_empty() => {
                let word = self.written[at].remove(0);
                let seat = self.seats[at].clone();
                self.run.says(&seat, "took", &word).await;
            }
            _ => {}
        }
        settles().await;
    }

    fn lands(&mut self, at: usize, how: u8) {
        let word = lock(&self.seats[at].landing).pop_front();
        let Some((word, lands)) = word else { return };
        let is_late = self.late[at] > 0;
        self.late[at] -= usize::from(is_late);
        let went = match how {
            0 => Err(unsent()),
            1 => Err(Failure::new("UnsupportedOperation", "nowhere to put it")),
            2 => Err(Failure::new("HarnessError", "turn is over")),
            _ => Ok(()),
        };
        if went.is_ok() {
            self.reached.push((word.clone(), at));
            if self.working[at] && !is_late {
                self.written[at].push(word);
            }
        }
        lands.send(went).unwrap();
    }

    /// The lines said to one, by when each last left the queue for good, in the order they were
    /// said: but for those taken back, and those passed.
    fn left(&self, to: &str, came: &[(String, &'static str)]) -> Vec<(String, usize)> {
        let kept = |text: &String| {
            !self.passed.contains(text) && !came.contains(&(text.clone(), "unsaid"))
        };
        let said = self.said.iter().filter(|one| one.1 == to && kept(&one.0));
        let left = said.map(|(text, _)| {
            let last = self.last(text);
            (text.clone(), last.expect("every line waits first"))
        });
        left.collect()
    }
}

/// What each line came to, as the records say it, in order.
fn came_to(alice: &Client) -> Vec<(String, &'static str)> {
    let heard = lock(&alice.heard);
    let mut came = Vec::new();
    for one in heard.iter() {
        let text = |one: &Value| one["text"].as_str().unwrap().to_owned();
        match one["type"].as_str().unwrap() {
            "said" => came.push((text(one), "said")),
            "unsaid" => came.push((text(one), "unsaid")),
            "unheld" => {
                let texts = one["texts"].as_array().unwrap().iter();
                came.extend(texts.map(|one| (one.as_str().unwrap().to_owned(), "unheld")));
            }
            "dropped" => {
                let given = one["given"].as_array().unwrap().iter();
                let queued = one["queued"].as_array().unwrap().iter();
                came.extend(given.chain(queued).map(|one| (text(one), "dropped")));
            }
            _ => {}
        }
    }
    came
}

/// Plays them all and lets the run end, and says whether each line came to one thing, in order.
async fn comes_out(all: Vec<Moves>) -> Result<(), TestCaseError> {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let mut seats = Vec::new();
    for (agent, _) in SEATS {
        seats.push(run.opens(agent).await);
    }
    let mut played = Played {
        run,
        alice,
        seats,
        working: Default::default(),
        late: Default::default(),
        written: Default::default(),
        folded: Default::default(),
        reached: Vec::new(),
        said: Vec::new(),
        passed: Vec::new(),
    };
    for one in all {
        played.plays(one).await;
    }
    for at in 0..SEATS.len() {
        while !lock(&played.seats[at].landing).is_empty() {
            played.lands(at, 4);
            settles().await;
        }
    }
    played.run.ends();
    settles().await;

    let came = came_to(&played.alice);
    for (text, to) in &played.said {
        let of: Vec<_> = came.iter().filter(|one| one.0 == *text).collect();
        prop_assert_eq!(of.len(), 1, "{} to {:?} came to {:?}", text, to, of);
        let reached = played.reached.iter().filter(|one| one.0 == *text).count();
        prop_assert!(reached <= 1, "{} reached {} times", text, reached);
        if of[0].1 == "said" {
            prop_assert_eq!(reached, 1, "{} was said and never reached", text);
        }
        if of[0].1 == "unsaid" {
            prop_assert_eq!(reached, 0, "{} was taken back and reached", text);
        }
    }
    for to in SAID_TO {
        let left = played.left(to, &came);
        prop_assert!(
            left.is_sorted_by_key(|one| one.1),
            "to {:?}: {:?}",
            to,
            left
        );
    }
    let ours = |text: &String| {
        played
            .said
            .iter()
            .any(|one| one.0 == *text && one.1.starts_with('A'))
    };
    let number = |text: &str| text["line ".len()..].parse::<u32>().unwrap();
    let reached = played.reached.iter().filter(|one| ours(&one.0));
    let reached: Vec<u32> = reached.map(|one| number(&one.0)).collect();
    prop_assert!(reached.is_sorted(), "out of order: {:?}", reached);
    Ok(())
}

/// A line put into a turn that is going, as a turn that waited begins and has the next.
#[test]
fn a_line_passed_as_it_is_put_into_a_turn_going_is_no_disorder() {
    use Moves::{Begins, Ends, Gives, Lands, Says};
    let all = [
        Says(0),
        Says(1),
        Begins(0, 0),
        Gives(0),
        Begins(1, 0),
        Gives(1),
        Says(0),
        Says(0),
        Ends(0),
        Begins(0, 0),
        Gives(0),
        Lands(1, 0),
    ];
    paused(comes_out(all.into())).unwrap();
}

/// A turn that waits for a word of a conversation's turn before the one it has going now.
#[test]
fn a_word_of_a_turn_before_the_one_going_is_landed_too() {
    use Moves::{Begins, Ends, Gives, Lands, Says};
    let some = [
        vec![
            Begins(0, 0),
            Gives(0),
            Says(0),
            Begins(1, 0),
            Gives(1),
            Says(0),
            Says(3),
            Ends(1),
            Ends(0),
            Ends(0),
            Says(0),
            Begins(1, 0),
            Gives(1),
            Begins(2, 0),
            Gives(2),
        ],
        vec![
            Begins(1, 0),
            Gives(1),
            Begins(0, 0),
            Gives(0),
            Says(0),
            Says(3),
            Lands(0, 0),
            Ends(1),
            Begins(1, 0),
            Gives(1),
            Begins(2, 0),
            Gives(2),
        ],
    ];
    for all in some {
        paused(comes_out(all)).unwrap();
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// REQ-DAEMON-030: however lines, turns and the words put into them interleave, each line
    /// comes to one thing, reaches an agent once at most, those said to an agent of one
    /// conversation reach it in the order they were said, and those said to any one leave the
    /// queue in that order.
    #[test]
    fn every_line_comes_to_one_thing_in_order(all in prop::collection::vec(moves(), 1..60)) {
        paused(comes_out(all))?;
    }
}
