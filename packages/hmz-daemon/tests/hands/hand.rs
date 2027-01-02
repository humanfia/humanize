//! One client among several: what it asks, and what it is told.

use std::collections::BTreeMap;
use std::io::Write;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::dice::Dice;
use super::view::View;
use super::wire::{Closed, Wire};

/// How long an answer, or what has to be told, is waited for on a machine with much else to do.
pub const PATIENCE: Duration = Duration::from_secs(60);

/// How long each text of a flood is.
const FLOOD: usize = 250_000;

/// What a call came to, or what it was refused with.
pub type Answer = Result<Value, (i64, String)>;

/// What a call whose daemon went before it answered is refused with here: it may have been carried
/// out.
pub const LOST: i64 = 0;

/// Whether a refusal is one that whoever comes too late, or is not the one asked, is given.
pub fn is_late(code: i64) -> bool {
    [409, 410, LOST].contains(&code)
}

/// What was asked and answered that something has to have become of.
#[derive(Clone, Debug)]
pub enum Done {
    /// A line, and whether it was taken, where that is known.
    Said { text: String, taken: Option<bool> },
    /// A line taken back, by its text, where that is known.
    Unsaid { text: Option<String> },
    /// A question answered, with what, and what a refusal said.
    Answered {
        question: String,
        text: String,
        refused: Option<(i64, String)>,
    },
    /// A turn, or the epic, stopped, or maybe so where its daemon went before it answered.
    Stopped,
}

pub struct Hand {
    pub name: String,
    pub dice: Dice,
    pub done: Vec<Done>,
    at: PathBuf,
    /// What an attach names: the workspace and the slot.
    slot: Value,
    wire: Wire,
    sub: String,
    views: BTreeMap<String, View>,
    /// What each subscription of the connections before this one was told.
    pub past: Vec<View>,
    count: u64,
    /// What it did and was answered, for a sequence that fails.
    log: Vec<String>,
    /// The call it waits for the answer of, as it was noted.
    waits: Option<String>,
    began: Instant,
    /// Where it notes each text of a flood it was told, which no more is said before.
    pub takes: Option<PathBuf>,
    /// Whether its daemon goes nowhere, which keeps what it answered a call only while it is there.
    pub steady: bool,
}

impl Hand {
    /// One that has attached to a slot.
    pub fn new(name: String, dice: Dice, at: PathBuf, slot: Value) -> Self {
        let mut hand = Self::apart(name, dice, at, slot);
        let replay = hand.dice.chance(70);
        hand.attaches(None, replay);
        hand
    }

    /// One that has said hello, and has attached to nothing.
    pub fn apart(name: String, dice: Dice, at: PathBuf, slot: Value) -> Self {
        let mut hand = Self {
            wire: Wire::new(&at),
            name,
            dice,
            done: Vec::new(),
            at,
            slot,
            sub: String::new(),
            views: BTreeMap::new(),
            past: Vec::new(),
            count: 0,
            log: Vec::new(),
            waits: None,
            began: Instant::now(),
            takes: None,
            steady: true,
        };
        hand.connects();
        hand
    }

    /// Dials, however often it takes, and says hello.
    fn connects(&mut self) {
        self.past
            .extend(std::mem::take(&mut self.views).into_values());
        let client = json!({"name": self.name, "kind": "cli"});
        let said = json!({"protocol": "5.0.0", "client": client});
        loop {
            self.wire = Wire::new(&self.at);
            let id = self.sends("session.hello", &said);
            if let Some(said) = self.answer(id, "session.hello") {
                said.unwrap();
                return;
            }
        }
    }

    fn notes(&mut self, said: String) {
        let at = self.began.elapsed().as_millis();
        let said = said.chars().take(600).collect::<String>();
        self.log.push(format!("{at:>6} {said}"));
    }

    /// Attaches, from what it was told last where that is said.
    pub fn attaches(&mut self, since: Option<(String, u64)>, replay: bool) {
        let mut given = self.slot.clone();
        given["replay"] = json!(replay);
        if let Some((epoch, seq)) = &since {
            given["since"] = json!({"epoch": epoch, "seq": seq});
        }
        let until = Instant::now() + PATIENCE;
        loop {
            let id = self.sends("epic.attach", &given);
            match self.answer(id, "epic.attach") {
                None => self.connects(),
                Some(Ok(said)) => {
                    said["sub"].as_str().unwrap().clone_into(&mut self.sub);
                    let view = View::new(since.clone());
                    self.views.insert(self.sub.clone(), view);
                    if self.catches_up() {
                        return;
                    }
                    self.connects();
                }
                // One nobody was on any more goes, and the next is another.
                Some(Err((409, why))) if why == "this host has closed" => {
                    assert!(Instant::now() < until, "{why}, still");
                    std::thread::sleep(Duration::from_millis(5));
                }
                Some(Err(why)) => panic!("epic.attach was refused: {why:?}"),
            }
        }
    }

    /// Attaches again, from where it was.
    pub fn returns(&mut self) {
        let since = self.view().last();
        self.attaches(since, true);
    }

    /// Goes, its connection closed with whatever was still to be told, and comes back.
    pub fn reconnects(&mut self) {
        self.notes("reconnects".into());
        let since = self.view().last();
        self.connects();
        self.attaches(since, true);
    }

    pub fn view(&self) -> &View {
        &self.views[&self.sub]
    }

    pub fn is_gone(&self) -> bool {
        self.view().gone.is_some()
    }

    /// Every record it was told, under the epoch it was told it in.
    pub fn records(&self) -> impl Iterator<Item = (&str, &Value)> {
        let views = self.past.iter().chain(self.views.values());
        views.flat_map(|one| one.records.iter().map(|said| (one.epoch.as_str(), said)))
    }

    fn told(&mut self, said: &Value) {
        assert_eq!(said["method"], "epic.event", "{said}");
        let (sub, message) = (&said["params"]["sub"], &said["params"]["message"]);
        self.notes(format!("  {sub} {message}"));
        let sub = sub.as_str().unwrap();
        let view = self.views.get_mut(sub);
        let view = view.unwrap_or_else(|| panic!("told of {sub} before it was answered: {said}"));
        view.told(message.clone());
        let is_of_flood = message["text"]
            .as_str()
            .is_some_and(|one| one.len() >= FLOOD);
        if let Some(at) = self.takes.as_ref().filter(|_| is_of_flood) {
            let mut taken = std::fs::OpenOptions::new().append(true).open(at).unwrap();
            taken.write_all(b".").unwrap();
        }
    }

    fn sends(&mut self, method: &str, params: &Value) -> u64 {
        self.notes(format!("{method} {params}"));
        self.waits = self.log.last().cloned();
        self.wire.sends(method, params)
    }

    /// What a call was answered, or None where its connection closed before.
    fn answer(&mut self, id: u64, method: &str) -> Option<Answer> {
        let until = Instant::now() + PATIENCE;
        loop {
            let left = until.saturating_duration_since(Instant::now());
            let Ok(said) = self.wire.next(left) else {
                self.waits = None;
                return None;
            };
            let Some(said) = said else {
                panic!("{method} was not answered");
            };
            if said.get("method").is_some() {
                self.told(&said);
                continue;
            }
            assert_eq!(said["id"], id, "answered twice, or another: {said}");
            self.notes(format!("= {said}"));
            self.waits = None;
            if let Some(result) = said.get("result") {
                return Some(Ok(result.clone()));
            }
            let error = &said["error"];
            let why = error["message"].as_str().unwrap().to_owned();
            return Some(Err((error["code"].as_i64().unwrap(), why)));
        }
    }

    /// Calls a method: refused with [`LOST`] where its daemon went first, and it is attached to
    /// the next again.
    pub fn calls(&mut self, method: &str, params: &Value) -> Answer {
        let id = self.sends(method, params);
        self.answer(id, method).unwrap_or_else(|| {
            self.reconnects();
            Err((LOST, "its daemon went".into()))
        })
    }

    pub fn does(&mut self, method: &str, params: &Value) -> Value {
        let said = self.calls(method, params);
        said.unwrap_or_else(|why| panic!("{method} was refused: {why:?}"))
    }

    /// Calls a method of its subscription, attached again first where that has ended.
    pub fn asks(&mut self, method: &str, mut params: Value) -> Answer {
        if self.is_gone() {
            self.returns();
        }
        params["sub"] = json!(self.sub);
        let said = self.calls(method, &params);
        if said.as_ref().is_err_and(|why| why.0 == 410) {
            // Let go of as it was sent.
            assert!(self.is_gone(), "{method} was refused: {said:?}");
        }
        said
    }

    /// Stops the epic by one of the ways to.
    pub fn stops(&mut self, method: &str) -> Answer {
        let said = self.asks(method, json!({}));
        let is_stopped = said.as_ref().err().is_none_or(|why| why.0 == LOST);
        self.done.extend(is_stopped.then_some(Done::Stopped));
        said
    }

    /// Takes in what is told until nothing has been for so long.
    pub fn hears(&mut self, quiet: Duration) {
        loop {
            match self.wire.next(quiet) {
                Ok(Some(said)) => self.told(&said),
                Ok(None) => return,
                Err(Closed) => return self.reconnects(),
            }
        }
    }

    /// Takes in what is told for a moment, between two things it does.
    pub fn pauses(&mut self) {
        let quiet = Duration::from_millis(self.dice.among(0, 12));
        self.hears(quiet);
    }

    /// Takes in what is told until something holds.
    pub fn until(&mut self, what: &str, holds: impl Fn(&Self) -> bool) {
        while !self.reads(what, &holds) {
            self.reconnects();
        }
    }

    /// The same, or answers false where the connection closed before.
    fn reads(&mut self, what: &str, holds: impl Fn(&Self) -> bool) -> bool {
        let until = Instant::now() + PATIENCE;
        while !holds(self) {
            let left = until.saturating_duration_since(Instant::now());
            match self.wire.next(left) {
                Ok(Some(said)) => self.told(&said),
                Ok(None) => panic!("{} was never told of {what}", self.name),
                Err(Closed) => return false,
            }
        }
        true
    }

    /// Takes in what was ever said until it is told what goes on now, and gives up only where it is
    /// told nothing: all of it may be tens of megabytes. False where its daemon went.
    fn catches_up(&mut self) -> bool {
        while !(self.view().is_live() || self.is_gone()) {
            match self.wire.next(PATIENCE) {
                Ok(Some(said)) => self.told(&said),
                Ok(None) => panic!("{} was never told of live", self.name),
                Err(Closed) => return false,
            }
        }
        true
    }

    /// Has a chat ended once the turn it is in is over, which no question is to hold up.
    pub fn ends(&mut self, mut slot: Value) {
        slot["text"] = json!("");
        self.does("chat.say", &slot);
        let has = |one: &Self, kind: &str| one.view().records.iter().any(|one| one["type"] == kind);
        loop {
            self.until("the end", |one| {
                let pending = &one.view().snapshots["pending"]["pending"];
                has(one, "ended") || pending != &json!([])
            });
            if has(self, "ended") {
                return;
            }
            let _ = self.asks("epic.stop", json!({}));
            self.pauses();
        }
    }

    /// Reads nothing for a while.
    pub fn stalls(&mut self, long: Duration) {
        self.notes(format!("stalls for {long:?}"));
        self.wire.shuts(true);
        std::thread::sleep(long);
        self.wire.shuts(false);
    }

    /// Reads nothing from here on, or goes on reading.
    pub fn shuts(&mut self, shut: bool) {
        self.notes(format!("shuts: {shut}"));
        self.wire.shuts(shut);
    }

    /// Reads nothing until it is let go of, which another is told, and comes back from where it was.
    /// What it missed meanwhile may be kept no more: the other alone was told it.
    pub fn falls_behind(&mut self, watch: &mut Self) {
        let is_alone = |watch: &Self| {
            let clients = &watch.view().snapshots["clients"]["clients"];
            let mut clients = clients.as_array().unwrap().iter();
            !clients.any(|one| one["name"] == json!(self.name))
        };
        while !is_alone(watch) {
            assert!(!watch.is_gone(), "{} was let go of too", watch.name);
            // For as long as it is told more: what puts the other behind is still under way.
            let told = watch.records().count();
            let goes_on = |one: &Self| one.records().count() > told;
            watch.until("one let go of", |one| {
                one.is_gone() || is_alone(one) || goes_on(one)
            });
        }
        self.shuts(false);
        self.until("its being let go of", Self::is_gone);
        let why = self.view().gone.as_deref();
        assert_eq!(why, Some("too far behind; attach again"));
        self.returns();
    }

    /// A text nobody else says, which holds what the double is to do with it.
    pub fn texts(&mut self, script: &Value) -> String {
        self.count += 1;
        format!("#{}.{} {script}", self.name, self.count)
    }

    /// Says a line as `method` does, and maybe again as one that never heard the answer.
    pub fn says(&mut self, method: &str, mut given: Value, text: String) {
        given["text"] = json!(text);
        let of_sub = method.starts_with("epic.");
        let answered = if self.steady && self.dice.chance(8) {
            given["idem"] = json!(text.split(' ').find(|one| one.starts_with('#')));
            if self.is_gone() {
                self.returns();
            }
            if of_sub {
                given["sub"] = json!(self.sub);
            }
            self.sends(method, &given);
            self.reconnects();
            if of_sub {
                given["sub"] = json!(self.sub);
            }
            self.calls(method, &given)
        } else if of_sub {
            self.asks(method, given)
        } else {
            self.calls(method, &given)
        };
        let is_lost = answered.as_ref().is_err_and(|why| why.0 == LOST);
        let taken = (!is_lost).then_some(answered.is_ok());
        self.done.push(Done::Said { text, taken });
    }

    /// Takes one of the lines waiting back, as far as it knows of any.
    pub fn unsays(&mut self) {
        let waiting = &self.view().snapshots["waiting"]["queued"];
        let waiting = waiting.as_array().unwrap().clone();
        let Some(line) = self.dice.pick(&waiting) else {
            return;
        };
        match self.asks("epic.unsay", json!({"id": line["id"]})) {
            Ok(said) => {
                assert_eq!(said["text"], line["text"]);
                let text = said["text"].as_str().unwrap().to_owned();
                self.done.push(Done::Unsaid { text: Some(text) });
            }
            Err((LOST, _)) => self.done.push(Done::Unsaid { text: None }),
            Err((code, why)) => assert!(is_late(code), "{code} {why}"),
        }
    }

    /// Answers one of the questions waiting, as far as it knows of any: with what may not fit.
    pub fn answers(&mut self) {
        let pending = &self.view().snapshots["pending"]["pending"];
        let pending = pending.as_array().unwrap().clone();
        let Some(asked) = self.dice.pick(&pending) else {
            return;
        };
        let question = asked["question"].as_str().unwrap().to_owned();
        let (given, text, fits) = if asked["schema"].is_null() {
            let text = self.texts(&json!({}));
            (json!({"text": text}), text, true)
        } else {
            let n = self.dice.among(1, 8);
            let value = json!({"n": n});
            (
                json!({"value": value}),
                value.to_string(),
                n.is_multiple_of(2),
            )
        };
        let mut given = given;
        given["question"] = json!(question);
        let refused = self.asks("epic.answer", given).err();
        if let Some((code, why)) = &refused {
            let known = is_late(*code) || *code == 400 && !fits;
            assert!(known, "{code} {why}");
        } else {
            assert!(fits, "{text} was taken for {asked}");
        }
        self.done.push(Done::Answered {
            question,
            text,
            refused,
        });
    }

    /// Asks beside the run, and is answered what it asked.
    pub fn wonders(&mut self) {
        let opened = self.view().records.iter().rev();
        let opened = opened.filter(|one| one["type"] == "opened");
        let keys: Vec<Value> = opened.take(4).map(|one| one["key"].clone()).collect();
        let Some(key) = self.dice.pick(&keys) else {
            return;
        };
        let forks = self.dice.chance(50);
        let Ok(side) = self.asks("epic.aside", json!({"key": key, "fork": forks})) else {
            return;
        };
        let side = side["side"].clone();
        let asked = self.texts(&json!("?"));
        let prompt = format!("<user_question>\n{asked}\n</user_question>");
        if let Ok(said) = self.asks("epic.aside", json!({"side": side, "prompt": prompt})) {
            let answer = said["answer"].as_str().unwrap();
            assert!(answer.contains(&asked), "{asked} was answered {answer}");
        }
        if self.dice.chance(50) {
            let _ = self.asks("epic.unaside", json!({"side": side}));
        }
    }

    pub fn leaves(&mut self) {
        if self.asks("epic.detach", json!({})).is_ok() {
            self.until("its own going", Self::is_gone);
        }
    }
}

impl Drop for Hand {
    fn drop(&mut self) {
        if std::thread::panicking() {
            let from = self.log.len().saturating_sub(400);
            let log = self.log[from..].join("\n");
            // What it waits for may have been asked long before the first of those.
            let waits = self.waits.iter().map(|one| format!("\nit waits for {one}"));
            let waits: String = waits.collect();
            eprintln!("--- {}{waits}\n{log}", self.name);
        }
    }
}
