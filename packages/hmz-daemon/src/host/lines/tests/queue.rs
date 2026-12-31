//! The queue as a whole, with turns that wait to begin while everything else goes on.

use std::sync::Arc;
use std::time::Duration;

use proptest::prelude::*;
use serde_json::{Value, json};
use tokio::task::JoinHandle;
use tokio::time::Instant;

use super::{AGAIN, came_to, early, landing, said, texts, unsent};
use crate::host::lines::doubles::{Client, Flow, Flows, Held, Seated, paused, settles};
use crate::host::questions::Shaped;
use crate::seam::Failure;
use crate::session::lock;

#[derive(Debug, Clone)]
enum Moves {
    Says(usize),
    Unsays(usize),
    /// A turn of a seat is to begin, and waits for as long as it does.
    Begins(usize),
    /// A turn that waits is given up.
    Drops(usize),
    Ends(usize),
    /// The oldest word being put into a seat comes to this.
    Lands(usize, u8),
    Took(usize),
    Passes(u64),
}

const SEATS: [(&str, &str); 4] = [("A", "A/1"), ("B", "B/1"), ("B", "B/2"), ("C", "C/1")];
const SAID_TO: [&str; 7] = ["", "A", "B", "B/1", "B/2", "C/1", "nobody"];
const HELD: Duration = Duration::from_secs(5);

fn moves() -> impl Strategy<Value = Moves> {
    let seat = 0..SEATS.len();
    prop_oneof![
        3 => Just(Moves::Says(0)),
        4 => (0..SAID_TO.len()).prop_map(Moves::Says),
        1 => (0..12usize).prop_map(Moves::Unsays),
        6 => seat.clone().prop_map(Moves::Begins),
        1 => seat.clone().prop_map(Moves::Drops),
        4 => seat.clone().prop_map(Moves::Ends),
        4 => (seat.clone(), 0..5u8).prop_map(|(seat, how)| Moves::Lands(seat, how)),
        2 => seat.prop_map(Moves::Took),
        2 => (1..6u64).prop_map(Moves::Passes),
    ]
}

/// A line, by when it was said: first of all is 1.
#[derive(Clone)]
struct Line {
    text: String,
    to: &'static str,
    number: usize,
    /// Whether it was given and came back.
    back: bool,
}

impl Line {
    fn is_for(&self, seat: usize) -> bool {
        let (agent, key) = SEATS[seat];
        ["", agent, key].contains(&self.to)
    }

    /// Whether a word of a turn that has ended is to be settled before this goes anywhere.
    fn is_behind(&self, word: &Self) -> bool {
        !(self.back && self.number < word.number)
    }
}

struct Played {
    run: Arc<Flow>,
    alice: Client,
    seats: Vec<Arc<Seated>>,
    working: [bool; SEATS.len()],
    waiting: [Option<JoinHandle<Vec<String>>>; SEATS.len()],
    /// The words being put into each seat, and when the turn that each was put into ended.
    landing: [Vec<(usize, Option<Instant>)>; SEATS.len()],
    written: [Vec<String>; SEATS.len()],
    lines: Vec<Line>,
    /// How often each reached an agent.
    reached: Vec<usize>,
    /// How many of the messages that say what waits have been looked at.
    looked: usize,
    /// Whether nothing has had the queue looked at since a turn ended or refused a word.
    is_stale: bool,
}

type Checked = Result<(), TestCaseError>;

impl Played {
    fn numbered(&self, text: &str) -> usize {
        let at = self.lines.iter().position(|one| one.text == text);
        at.expect("only what was said is told")
    }

    fn all(&self, said: &Value) -> Vec<usize> {
        texts(said).iter().map(|one| self.numbered(one)).collect()
    }

    fn queued(&self) -> Vec<usize> {
        let waiting = self.alice.last("waiting");
        waiting
            .get("queued")
            .map_or(Vec::new(), |one| self.all(one))
    }

    /// Every word being put into a seat, and into which.
    fn put(&self) -> Vec<(usize, usize)> {
        let all = self.landing.iter().enumerate();
        all.flat_map(|(at, some)| some.iter().map(move |one| (at, one.0)))
            .collect()
    }

    /// The words that hold others back now.
    fn holding(&self) -> Vec<Line> {
        let now = Instant::now();
        let all = self.landing.iter().flatten();
        let held = all.filter(|one| one.1.is_some_and(|ended| now < ended + HELD));
        held.map(|one| self.lines[one.0].clone()).collect()
    }

    /// The turn a line would go into now.
    fn target(&self, to: &str) -> Option<usize> {
        let mut working = (0..SEATS.len()).filter(|&at| self.working[at]);
        match to {
            "" => working.next(),
            _ if to.contains('/') => working.find(|&at| SEATS[at].1 == to),
            _ => working.rfind(|&at| SEATS[at].0 == to),
        }
    }

    async fn plays(&mut self, one: Moves) -> Checked {
        let (held, queued) = (self.holding(), self.queued());
        let was = self.put();
        self.moves(one, !held.is_empty()).await;
        settles().await;
        // Those that waited and no longer do.
        let mut began = Vec::new();
        for at in 0..SEATS.len() {
            if self.waiting[at]
                .as_ref()
                .is_some_and(JoinHandle::is_finished)
            {
                let words = self.waiting[at].take().unwrap().await.unwrap();
                self.working[at] = true;
                self.is_stale = false;
                let words: Vec<_> = words.iter().map(|one| self.numbered(one)).collect();
                words.iter().for_each(|&one| self.reached[one] += 1);
                began.push((at, words));
            }
        }
        settles().await;
        self.looks()?;
        for (at, words) in &began {
            self.began(*at, words)?;
        }
        // What went into a turn that was going, though a turn waited for it that got nothing.
        let empty: Vec<_> = began.iter().filter(|one| one.1.is_empty()).collect();
        for (into, at) in self.put().into_iter().filter(|one| !was.contains(one)) {
            let line = &self.lines[at];
            let waited = queued.contains(&at) || held.iter().any(|one| one.number == line.number);
            for (seat, _) in empty.iter().filter(|one| waited && line.is_for(one.0)) {
                let both = |word: &Line| word.is_for(*seat) && word.is_for(into);
                let kept = held.iter().any(|word| both(word) && line.is_behind(word));
                let (into, seat) = (SEATS[into].1, SEATS[*seat].1);
                prop_assert!(!kept, "{} went to {into}, not {seat}", line.text);
            }
        }
        self.is_handed_over()
    }

    async fn moves(&mut self, one: Moves, held: bool) {
        match one {
            Moves::Says(to) => {
                let (number, to) = (self.lines.len() + 1, SAID_TO[to]);
                let (text, back) = (format!("line {number}"), false);
                self.lines.push(Line {
                    text: text.clone(),
                    to,
                    number,
                    back,
                });
                self.reached.push(0);
                said(&self.alice, &text, to).await;
                self.is_stale = false;
            }
            Moves::Unsays(at) => {
                let id = format!("l{}", at + 1);
                let _ = self.alice.asks("unsay", json!({ "id": id })).await;
            }
            Moves::Begins(at) if !self.working[at] && self.waiting[at].is_none() => {
                let (run, seat) = (self.run.clone(), self.seats[at].clone());
                self.waiting[at] = Some(tokio::spawn(async move { run.begins(&seat).await }));
            }
            Moves::Drops(at) => {
                if let Some(waiting) = self.waiting[at].take() {
                    waiting.abort();
                    self.is_stale = false;
                }
            }
            Moves::Ends(at) if self.working[at] => {
                self.working[at] = false;
                self.written[at].clear();
                for one in &mut self.landing[at] {
                    one.1.get_or_insert_with(Instant::now);
                }
                self.is_stale = true;
                self.run.says(&self.seats[at].clone(), "ends", "").await;
            }
            Moves::Lands(at, how) => self.lands(at, how),
            Moves::Took(at) if self.working[at] && !self.written[at].is_empty() => {
                let word = self.written[at].remove(0);
                self.is_stale = false;
                self.run.says(&self.seats[at].clone(), "took", &word).await;
            }
            Moves::Passes(seconds) => {
                tokio::time::sleep(Duration::from_secs(seconds)).await;
                if held && self.holding().is_empty() {
                    self.is_stale = false;
                }
            }
            _ => {}
        }
    }

    fn lands(&mut self, at: usize, how: u8) {
        let word = lock(&self.seats[at].landing).pop_front();
        let Some((word, lands)) = word else { return };
        let (line, ended) = self.landing[at].remove(0);
        let went = match how {
            0 => Err(unsent()),
            1 => Err(early()),
            2 => Err(Failure::new("HarnessError", "turn is over")),
            _ => Ok(()),
        };
        self.is_stale = ended.is_none() && (self.is_stale || went.is_err());
        if went.is_ok() {
            self.reached[line] += 1;
            if ended.is_none() {
                self.written[at].push(word);
            }
        }
        lands.send(went).unwrap();
    }

    /// Looks at everything said to wait since the last time: whatever left the queue was the first
    /// of its target there, and those that came back are ahead, each kind in the order said.
    fn looks(&mut self) -> Checked {
        let all = self.alice.of("waiting");
        let unsaid = self.alice.of("unsaid");
        for at in self.looked..all.len() {
            let queued = self.all(&all[at]["queued"]);
            if let Some(before) = at.checked_sub(1) {
                let given = self.all(&all[before]["given"]);
                for &one in queued.iter().filter(|one| given.contains(one)) {
                    self.lines[one].back = true;
                }
                let before = self.all(&all[before]["queued"]);
                for (place, &one) in before.iter().enumerate() {
                    let line = &self.lines[one];
                    let taken_back = unsaid.iter().any(|said| said["text"] == *line.text);
                    if queued.contains(&one) || taken_back {
                        continue;
                    }
                    let first = before.iter().position(|&one| self.lines[one].to == line.to);
                    prop_assert_eq!(first, Some(place), "{} was not next", &line.text);
                }
            }
            let order = |&one: &usize| (!self.lines[one].back, one);
            prop_assert!(queued.is_sorted_by_key(order), "out of order: {:?}", queued);
        }
        self.looked = all.len();
        for (at, seat) in self.seats.iter().enumerate() {
            let words: Vec<_> = lock(&seat.landing)
                .iter()
                .map(|one| one.0.clone())
                .collect();
            for word in words.iter().skip(self.landing[at].len()) {
                self.landing[at].push((self.numbered(word), None));
            }
        }
        Ok(())
    }

    /// A turn begins with the next line for it, once no word is ahead of that.
    fn began(&self, at: usize, words: &[usize]) -> Checked {
        prop_assert!(words.len() <= 1);
        let line = words.first().map(|&one| &self.lines[one]);
        prop_assert!(line.is_none_or(|one| one.is_for(at)));
        for word in self.holding().iter().filter(|one| one.is_for(at)) {
            let behind = line.is_none_or(|one| one.is_behind(word));
            prop_assert!(!behind, "{} began ahead of {}", SEATS[at].1, word.text);
        }
        Ok(())
    }

    /// No line waits that a turn going may have now, once anything had the queue looked at.
    fn is_handed_over(&self) -> Checked {
        let given = self.alice.last("waiting")["given"].clone();
        let given = given.as_array().cloned().unwrap_or_default();
        let holding = self.holding();
        for line in self.queued().into_iter().map(|one| &self.lines[one]) {
            let Some(at) = self.target(line.to).filter(|_| !self.is_stale) else {
                continue;
            };
            let is_busy = given.iter().any(|one| one["agent"] == SEATS[at].0);
            let is_held = holding
                .iter()
                .any(|one| one.is_for(at) && line.is_behind(one));
            prop_assert!(
                is_busy || is_held,
                "{} waits, and {} is free",
                line.text,
                SEATS[at].1
            );
        }
        Ok(())
    }
}

async fn comes_out(all: Vec<Moves>) -> Checked {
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
        waiting: Default::default(),
        landing: Default::default(),
        written: Default::default(),
        lines: Vec::new(),
        reached: Vec::new(),
        looked: 0,
        is_stale: false,
    };
    for one in all {
        // By the second: what comes due at two times is looked at after each of them.
        if let Moves::Passes(seconds) = one {
            for _ in 0..seconds {
                played.plays(Moves::Passes(1)).await?;
            }
        } else {
            played.plays(one).await?;
        }
    }
    for at in 0..SEATS.len() {
        while !played.landing[at].is_empty() {
            played.plays(Moves::Lands(at, 4)).await?;
        }
    }
    let waits = played.waiting.iter().filter(|one| one.is_some()).count();
    prop_assert_eq!(waits, 0, "a turn waits for nothing");
    played.run.ends();
    settles().await;
    let came = came_to(&played.alice);
    for (line, &reached) in played.lines.iter().zip(&played.reached) {
        let of = came.iter().filter(|one| one.0 == line.text);
        let of: Vec<_> = of.map(|one| one.1).collect();
        prop_assert_eq!(of.len(), 1, "{} came to {:?}", &line.text, of);
        let may = match of[0] {
            "said" => 1..=1,
            "unsaid" => 0..=0,
            _ => 0..=1,
        };
        prop_assert!(
            may.contains(&reached),
            "{} was {} and reached {reached}",
            &line.text,
            of[0]
        );
    }
    Ok(())
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(512))]

    /// REQ-DAEMON-030: with turns that wait, are given up and begin, no line is lost or given
    /// twice; each goes in the order said for its target; none waits that a turn going may have
    /// and nothing holds back; and one held back from both is the turn's that waited.
    #[test]
    fn a_line_goes_once_in_order_and_as_soon_as_it_may(
        all in prop::collection::vec(moves(), 1..50),
    ) {
        paused(comes_out(all))?;
    }
}

/// REQ-DAEMON-030: a line goes into the turn that begins as the word ahead of both is given up,
/// though another waits for it that a word of its own agent still holds back.
#[test]
fn a_line_goes_to_the_turn_that_nothing_holds_back_any_more() {
    let all = vec![
        Moves::Says(2),
        Moves::Begins(0),
        Moves::Says(0),
        Moves::Says(0),
        Moves::Says(2),
        Moves::Begins(2),
        Moves::Ends(0),
        Moves::Passes(1),
        Moves::Ends(2),
        Moves::Says(0),
        Moves::Begins(3),
        Moves::Begins(1),
        Moves::Passes(5),
    ];
    paused(comes_out(all)).unwrap();
}

/// REQ-DAEMON-030, "A harness that refuses a line": what becomes of it is recorded once, and not
/// again as the agent is first heard in the same turn.
#[tokio::test(start_paused = true)]
async fn a_line_refused_is_not_put_into_the_same_turn_again() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    assert!(run.folds(&seat).await.is_empty());
    said(&alice, "a word", "").await;
    let why = Failure::new("UnsupportedOperation", "it takes no word");
    landing(&seat).1.send(Err(why)).unwrap();
    settles().await;
    run.gives(&seat).await;
    settles().await;
    assert!(lock(&seat.landing).is_empty(), "it is asked again");
    assert_eq!(alice.of("refused").len(), 1);
    run.says(&seat, "ends", "").await;
    assert_eq!(run.begins(&seat).await, ["a word"]);
}

/// REQ-DAEMON-030, "Steering an open turn": a line said before the agent has heard of its turn is
/// put into it as soon as the agent has, though it was to be tried again only later. Refused
/// then, it is put into that turn no more.
#[tokio::test(start_paused = true)]
async fn a_line_said_too_early_is_put_in_as_its_agent_is_first_heard() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    assert!(run.folds(&seat).await.is_empty());
    said(&alice, "a word", "").await;
    landing(&seat).1.send(Err(early())).unwrap();
    settles().await;
    assert!(lock(&seat.landing).is_empty(), "it is not asked at once");
    run.gives(&seat).await;
    settles().await;
    let (word, lands) = landing(&seat);
    assert_eq!(word, "a word");
    let why = Failure::new("UnsupportedOperation", "it takes no word");
    lands.send(Err(why)).unwrap();
    tokio::time::sleep(HELD).await;
    settles().await;
    assert!(lock(&seat.landing).is_empty(), "it is asked again");
    assert_eq!(alice.of("refused").len(), 1);
    run.says(&seat, "ends", "").await;
    assert_eq!(run.begins(&seat).await, ["a word"]);
}

/// REQ-DAEMON-030, "Steering an open turn": what waits behind a line said too early is put into the
/// turn once that one waits no more: taken back, or an answer.
#[tokio::test(start_paused = true)]
async fn a_line_behind_one_said_too_early_is_put_in_once_that_one_has_gone() {
    for is_answer in [false, true] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let role = json!({"role": "human"});
        let bob = held.client("bob");
        bob.asks("claim", role.clone()).await;
        let host = held.host.clone();
        let asks = async move {
            host.waits(1, "human", "?", &[], Some(true), Shaped::default())
                .await
        };
        let answer = is_answer.then(|| tokio::spawn(asks));
        settles().await;
        let seat = run.opens("A").await;
        assert!(run.folds(&seat).await.is_empty());
        said(&alice, "one", "").await;
        said(&alice, "two", "").await;
        landing(&seat).1.send(Err(early())).unwrap();
        settles().await;
        assert_eq!(texts(&alice.last("waiting")["queued"]), ["one", "two"]);
        if let Some(answer) = answer {
            bob.asks("release", role).await;
            assert_eq!(answer.await.unwrap().as_deref(), Some("one"));
            tokio::time::sleep(AGAIN).await;
        } else {
            let id = alice.last("waiting")["queued"][0]["id"].clone();
            alice.asks("unsay", json!({ "id": id })).await;
        }
        settles().await;
        let (word, lands) = landing(&seat);
        assert_eq!(word, "two");
        lands.send(Ok(())).unwrap();
        settles().await;
        run.says(&seat, "took", "two").await;
        assert_eq!(texts(&json!(alice.of("said"))), ["two"]);
        tokio::time::sleep(HELD).await;
        settles().await;
        assert!(lock(&seat.landing).is_empty(), "it is asked again");
    }
}
