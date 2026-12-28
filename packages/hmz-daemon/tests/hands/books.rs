//! What everybody did beside what became of it: as each client was told, as the harness and the
//! flow had it, and as each client was answered.

use std::collections::BTreeMap;

use serde_json::Value;

use super::Lane;
use super::hand::{Done, Hand};
use super::told::told;
use crate::chatting::lines;

/// What became of a line, by the last record of it, and to whom it was given by then.
#[derive(Debug, PartialEq, Clone, Copy)]
enum Fate {
    /// In front of an agent, as `said` is.
    Said,
    /// The answer of a question that asked what to say next.
    Next,
    /// The answer of a question asked mid-turn.
    Answer,
    Unsaid,
    Unheld,
    /// Dropped before any agent was given it.
    Dropped,
    /// Dropped where an agent had been given it.
    Left,
}

pub struct Books {
    /// Every record of the run, in order.
    pub story: Vec<Value>,
    /// What the harness says it was told, in order.
    told: Vec<Value>,
    /// What the flow says its questions were answered.
    answered: Vec<Value>,
    /// Whether nobody was there to be told the last of it.
    is_cut: bool,
}

fn text<'a>(of: &'a Value, name: &str) -> &'a str {
    of[name]
        .as_str()
        .unwrap_or_else(|| panic!("{name} of {of}"))
}

fn all(at: &std::path::Path) -> Vec<Value> {
    if at.exists() { lines(at) } else { Vec::new() }
}

impl Books {
    /// Those of one run, every client of which was told the same of it. An epic that is `attempt`
    /// may have ended with nobody there, where one of them stopped it, or may have, and its own
    /// record says that it was: any other is kept for whoever comes next to be told of.
    pub fn new(lane: &Lane, hands: &[Hand], run: &Value, slot: &str, attempt: &Value) -> Self {
        let fresh = lane.hand("last".into(), super::dice::Dice::new(1), slot);
        // Once the run is over a host all of whose clients go at once goes too, and who comes after
        // finds another: what became of the run is what they were told by the one that had it.
        let mut started = hands.iter().chain([&fresh]).flat_map(Hand::records);
        let started = started.find(|one| one.1["type"] == "started" && one.1["run"] == *run);
        let epoch = started.expect("they were told it started").0.to_owned();
        let mut story: BTreeMap<u64, Value> = BTreeMap::new();
        for one in hands.iter().chain([&fresh]) {
            for (of, said) in one.records() {
                if of != epoch {
                    continue;
                }
                let seq = said["seq"].as_u64().unwrap();
                let was = story.entry(seq).or_insert_with(|| said.clone());
                assert_eq!(was, said, "{} was told otherwise", one.name);
            }
        }
        let of = |said: &&Value| said["run"] == *run;
        let seqs = story.values().filter(of).map(|one| one["seq"].as_u64());
        let (first, last) = (seqs.clone().min().flatten(), seqs.max().flatten());
        let (first, last) = (first.unwrap(), last.unwrap());
        let story: Vec<_> = story.range(first..=last).map(|one| one.1.clone()).collect();
        assert_eq!(story[0]["type"], "started");
        assert_eq!(story.len() as u64, last - first + 1, "records are missing");
        let is_cut = story.last().unwrap()["type"] != "ended";
        if is_cut {
            let mut done = hands.iter().flat_map(|one| &one.done);
            let is_stopped = done.any(|one| matches!(one, Done::Stopped));
            let is_known = !attempt.is_null() && is_stopped;
            assert!(is_known, "nobody was told of the end: {:?}", story.last());
            lane.is_over(attempt);
        }
        Self {
            story,
            told: all(&lane.harness().join("told.jsonl")),
            answered: all(&lane.flow().join("answered.jsonl")),
            is_cut,
        }
    }

    fn of<'a>(&'a self, kind: &'a str) -> impl Iterator<Item = &'a Value> {
        self.story.iter().filter(move |one| one["type"] == kind)
    }

    /// Everything that became of a line.
    fn fates(&self, line: &str) -> Vec<Fate> {
        let mut fates = Vec::new();
        for one in &self.story {
            let is = |one: &Value| one["text"] == line;
            match one["type"].as_str().unwrap() {
                "said" if is(one) => fates.push(Fate::Said),
                "unsaid" if is(one) => fates.push(Fate::Unsaid),
                "answered" if is(one) => {
                    let mut asked = self.of("asked");
                    let asked = asked.find(|asked| asked["question"] == one["question"]);
                    let is_next = asked.unwrap()["mode"] == "listen";
                    fates.push(if is_next { Fate::Next } else { Fate::Answer });
                }
                "unheld" => {
                    let texts = one["texts"].as_array().unwrap().iter();
                    fates.extend(texts.filter(|one| *one == line).map(|_| Fate::Unheld));
                }
                "dropped" => {
                    for (of, fate) in [("queued", Fate::Dropped), ("given", Fate::Left)] {
                        let all = one[of].as_array().unwrap().iter();
                        fates.extend(all.filter(|one| is(one)).map(|_| fate));
                    }
                }
                _ => {}
            }
        }
        fates
    }

    /// Everything the harness was told that holds a line, and counts.
    fn told(&self, line: &str) -> Vec<&Value> {
        let ident = line.trim_start_matches("/echo ").trim_start_matches('#');
        let ident = ident.split(' ').next().unwrap();
        let is_lost = |one: &&Value| {
            one["text"] == line
                && text(one, "because").starts_with("The driver process of hands is gone")
        };
        let lost = match self.is_cut {
            // It may have been given back with nobody there.
            true => usize::MAX,
            false => self.of("refused").filter(is_lost).count(),
        };
        let least = usize::from(self.fates(line) == [Fate::Said]);
        told(&self.told, ident, lost, least)
    }

    /// Whether a line is in the prompt of a turn nothing was ever heard of: its process went, or
    /// it was stopped, as it was asked for, and whether an agent had it nobody can say.
    fn is_unheard(&self, line: &str) -> bool {
        let is_of = |one: &&Value, kind: &str| one["type"] == "event" && one["kind"] == kind;
        let begins = |one: &Value| is_of(&one, "begins") && text(one, "text").contains(line);
        let Some(at) = self.story.iter().rposition(begins) else {
            return false;
        };
        let turn = self.story[at + 1..].iter();
        let turn = turn.filter(|one| one["key"] == self.story[at]["key"]);
        let mut turn = turn.take_while(|one| !is_of(one, "ends"));
        !turn.any(|one| is_of(&one, "text"))
    }

    /// Holds all of it to what is stated.
    pub fn balance(&self, hands: &[Hand]) {
        let done = || hands.iter().flat_map(|one| &one.done);
        let is_chat = self.story[0]["kind"] == "chat";
        let (mut unsaid, mut maybe) = (0, 0);
        for one in done() {
            match one {
                Done::Said { text, taken } => {
                    // What the one that went made of it, where it may have been either.
                    let is_known = self.fates(text).len() + self.told(text).len() > 0;
                    self.settled(text, taken.unwrap_or(is_known), is_chat);
                }
                Done::Unsaid { text: None } => maybe += 1,
                Done::Unsaid { text: Some(text) } => {
                    unsaid += 1;
                    let fates = self.fates(text);
                    let is_untold = self.is_cut && fates.is_empty();
                    assert!(is_untold || fates == [Fate::Unsaid], "{text}: {fates:?}");
                    assert!(
                        self.told(text).is_empty(),
                        "{text} was taken back, and told"
                    );
                }
                Done::Answered { .. } | Done::Stopped => {}
            }
        }
        let back = self.of("unsaid").count();
        let least = if self.is_cut { 0 } else { unsaid };
        assert!(
            (least..=unsaid + maybe).contains(&back),
            "{back} lines were taken back"
        );
        self.questions(&done().collect::<Vec<_>>(), is_chat);
    }

    /// REQ-DAEMON-030: a line is told to the agent once, or given back once, and never both.
    fn settled(&self, line: &str, taken: bool, is_chat: bool) {
        let (fates, told) = (self.fates(line), self.told(line));
        let why = || {
            let ident = line.split(' ').find(|one| one.starts_with('#')).unwrap();
            let story = self
                .story
                .iter()
                .filter(|one| one.to_string().contains(ident));
            let mut story: Vec<String> = story.map(Value::to_string).collect();
            // What came of it all, right after the last of it.
            let last = self
                .story
                .iter()
                .rposition(|one| one.to_string().contains(ident));
            let after = &self.story[last.map_or(0, |at| at + 1)..];
            story.push("and then".to_owned());
            story.extend(after.iter().take(12).map(Value::to_string));
            format!("{line}: {fates:?}, told {told:?}\n{}", story.join("\n"))
        };
        if !taken {
            assert!(fates.is_empty() && told.is_empty(), "refused: {}", why());
            return;
        }
        assert!(told.len() <= 1, "told once at most: {}", why());
        if self.is_cut && fates.is_empty() {
            return;
        }
        assert_eq!(fates.len(), 1, "settled once: {}", why());
        let is_told = match fates[0] {
            Fate::Said => (!self.is_unheard(line)).then_some(true),
            // In a chat it is what its next turn is about.
            Fate::Next if is_chat => None,
            Fate::Next | Fate::Answer | Fate::Unsaid | Fate::Dropped => Some(false),
            // It may have it, and nothing says so.
            Fate::Unheld | Fate::Left => None,
        };
        assert!(
            is_told.is_none_or(|is| is != told.is_empty()),
            "said to be told, and is not, or the other way round: {}",
            why()
        );
        if line.starts_with('/')
            && let Some(told) = told.first()
        {
            assert_eq!(told["text"], line, "a native command is a turn of its own");
        }
    }

    /// REQ-DAEMON-031: a question is answered once, by one, and is closed for all.
    fn questions(&self, done: &[&Done], is_chat: bool) {
        for asked in self.of("asked") {
            let ident = text(asked, "question");
            let is = |one: &&Value| one["question"] == ident;
            let answers: Vec<_> = self.of("answered").filter(is).collect();
            let gone = self.of("withdrawn").filter(is).count();
            let closed = answers.len() + gone;
            let is_open = self.is_cut && closed == 0;
            assert!(is_open || closed == 1, "{asked}: {answers:?}, {gone}");
            let taken = done.iter().filter_map(|one| match one {
                Done::Answered {
                    question,
                    text,
                    refused: None,
                } => (question == ident).then_some(text),
                _ => None,
            });
            let taken: Vec<&String> = taken.collect();
            assert!(
                taken.len() <= if is_open { 1 } else { answers.len() },
                "{asked}: {taken:?} {answers:?}"
            );
            let compact = |one: &str| one.replace(' ', "");
            if let Some(taken) = taken.first()
                && !is_open
            {
                let said = text(answers[0], "text");
                assert_eq!(compact(said), compact(taken), "{asked}");
            }
            if is_chat || is_open {
                continue;
            }
            // What the flow has of it.
            let has = self.answered.iter();
            let has: Vec<_> = has.filter(|one| one["asked"] == asked["text"]).collect();
            assert!(has.len() <= 1, "{asked}: {has:?}");
            let Some(has) = has.first() else { continue };
            match answers.first() {
                None => assert_eq!(has["away"], true, "{asked}: {has}"),
                Some(answer) => {
                    let has = match has.get("text") {
                        Some(text) => text.as_str().unwrap().to_owned(),
                        None => has["value"].to_string(),
                    };
                    assert_eq!(compact(&has), compact(text(answer, "text")), "{asked}");
                }
            }
        }
    }
}
