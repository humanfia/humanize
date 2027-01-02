//! A sequence on an epic: agents that take turns side by side, and roles that ask.

use std::thread;
use std::time::Duration;

use serde_json::{Value, json};

use super::Lane;
use super::books::Books;
use super::dice::Dice;
use super::hand::{Answer, Hand, is_late};

/// What a client may do.
#[derive(Clone, Copy)]
enum Does {
    Say,
    Unsay,
    Answer,
    Afk,
    Claim,
    Wonder,
    Leave,
    Reconnect,
    Stall,
    Status,
    Stop,
}

const ALL: [(u64, Does); 11] = [
    (34, Does::Say),
    (13, Does::Unsay),
    (16, Does::Answer),
    (3, Does::Afk),
    (5, Does::Claim),
    (4, Does::Wonder),
    (5, Does::Leave),
    (5, Does::Reconnect),
    (5, Does::Stall),
    (4, Does::Status),
    (1, Does::Stop),
];

fn turn(dice: &mut Dice) -> Value {
    let hows = [
        (70, "end"),
        (12, "fail"),
        (6, "lost"),
        (3, "die"),
        (9, "mute"),
    ];
    let mut script = json!({"how": dice.weighs(&hows), "lasts": dice.among(0, 60)});
    if dice.chance(12) {
        script["deaf"] = json!(true);
    }
    json!({"gap": dice.among(0, 30), "anew": dice.chance(20), "script": script})
}

/// What the flow is to do, as its task says it.
fn plan(name: &str, dice: &mut Dice, floods: bool) -> Value {
    let agents = ["ada", "ada", "bob"];
    let desks = agents[..dice.among(1, 3) as usize].iter().map(|agent| {
        let turns = (0..12).map(|_| turn(dice)).collect::<Vec<_>>();
        json!({"agent": agent, "turns": turns})
    });
    let mut desks: Vec<_> = desks.collect();
    if floods {
        // More than may wait for a client.
        let script = json!({"how": "end", "lasts": 10, "flood": 300});
        desks[0]["first"] = json!({"gap": 0, "anew": false, "script": script});
    }
    let roles = ["boss", "critic", "boss"];
    let asks = roles[..dice.among(1, 3) as usize].iter().map(|role| {
        let one = |dice: &mut Dice| {
            json!({
                "gap": dice.among(0, 40), "form": dice.chance(45), "checks": dice.among(0, 12),
            })
        };
        let asks = (0..8).map(|_| one(dice)).collect::<Vec<_>>();
        json!({"role": role, "asks": asks})
    });
    let asks: Vec<_> = asks.collect();
    let ends = (!floods && dice.chance(15))
        .then(|| json!({"after": dice.among(50, 500), "ok": dice.chance(60)}));
    json!({"name": name, "desks": desks, "asks": asks, "ends": ends})
}

/// What the double does with a line put into a turn of its.
pub fn word(dice: &mut Dice) -> Value {
    let words = [
        (55, "take"),
        (12, "silent"),
        (8, "early"),
        (8, "refuse"),
        (5, "nowhere"),
        (12, "slow"),
    ];
    json!({"word": dice.weighs(&words), "late": dice.among(1, 40)})
}

impl Hand {
    /// Whom a line may be said to, as far as it knows of any.
    fn whom(&mut self) -> String {
        let opened = self.view().records.iter().rev();
        let opened = opened.filter(|one| one["type"] == "opened").take(6);
        let mut all = vec!["outworlder:boss".into(), "outworlder:critic".into()];
        for one in opened {
            all.extend(["agent", "key"].map(|of| one[of].as_str().unwrap().to_owned()));
        }
        match self.dice.chance(35) {
            true => String::new(),
            false => self.dice.pick(&all).unwrap(),
        }
    }

    fn acts(&mut self, does: Does) {
        let role = self.dice.pick(&["boss", "critic"]).unwrap();
        let known = |said: Answer| {
            let refused = said.err();
            let is_known = refused.as_ref().is_none_or(|why| is_late(why.0));
            assert!(is_known, "{refused:?}");
        };
        match does {
            Does::Say => {
                let script = word(&mut self.dice);
                let (text, to) = (self.texts(&script), self.whom());
                self.says("epic.say", json!({"to": to}), text);
            }
            Does::Unsay => self.unsays(),
            Does::Answer => self.answers(),
            Does::Afk => {
                let role = self.dice.pick(&["", role]).unwrap();
                let on = self.dice.chance(40);
                known(self.asks("epic.afk", json!({"on": on, "role": role})));
            }
            Does::Claim if self.dice.chance(50) => {
                known(self.asks("epic.release", json!({"role": role})));
            }
            Does::Claim => {
                let take = self.dice.chance(50);
                known(self.asks("epic.claim", json!({"role": role, "take": take})));
            }
            Does::Wonder => self.wonders(),
            Does::Leave => {
                self.leaves();
                thread::sleep(Duration::from_millis(self.dice.among(0, 30)));
                self.returns();
            }
            Does::Reconnect => self.reconnects(),
            Does::Stall => {
                let long = self.dice.among(5, 60);
                self.stalls(Duration::from_millis(long));
            }
            Does::Status => known(self.asks("epic.status", json!({}))),
            Does::Stop => {
                let method = self.dice.pick(&["epic.stop", "epic.stop", "epic.force"]);
                known(self.stops(method.unwrap()));
            }
        }
    }

    /// Does one thing after another.
    fn goes(&mut self, steps: u64, floods: bool) {
        for step in 0..steps {
            self.pauses();
            let does = match self.dice.weighs(&ALL) {
                // An epic stopped at once has nothing said to it.
                Does::Stop if floods || step * 3 < steps * 2 => Does::Say,
                does => does,
            };
            self.acts(does);
        }
    }
}

/// What a sequence is about.
#[derive(Clone, Copy, PartialEq)]
enum About {
    /// Whatever comes.
    All,
    /// One that reads nothing while more is said than may wait for it.
    Floods,
    /// An epic stopped as its daemon goes, whose host has gone when the next one comes.
    Unseen,
}

impl Lane {
    /// Has an epic with several clients on it, each going its own way, and holds what came of it
    /// all to what is stated. The seed draws what each of them does, but not who is first.
    pub fn epic(&mut self, seed: u64) {
        self.clients(seed, About::All);
    }

    /// The same with two, one of which reads nothing until it is let go of, and comes back.
    pub fn flood(&mut self, seed: u64) {
        self.clients(seed, About::Floods);
    }

    /// The same on an epic that ends while nobody is there to be told.
    pub fn unseen(&mut self, seed: u64) {
        self.clients(seed, About::Unseen);
    }

    fn clients(&mut self, seed: u64, about: About) {
        let floods = about == About::Floods;
        self.count += 1;
        let mut dice = Dice::new(seed);
        let name = format!("e{}", self.count);
        let task = plan(&name, &mut dice, floods);
        let mut hands: Vec<Hand> = (0..if floods { 2 } else { dice.among(2, 5) })
            .map(|at| self.hand(format!("{name}h{at}"), dice.apart(), ""))
            .collect();
        let start = json!({
            "flow": "./hands", "task": task.to_string(), "budget": {"duration": 600},
            "agents": {"ada": "hands/m", "bob": "hands/m"},
        });
        hands[1].shuts(floods);
        if floods {
            let taken = self.harness().join("taken");
            std::fs::write(&taken, "").unwrap();
            hands[0].takes = Some(taken);
        }
        let start = hands[0].asks("epic.start", start).unwrap();
        let run = start["run"].clone();
        for one in hands.iter_mut().take(if floods { 1 } else { 5 }) {
            let started = |one: &Hand| {
                let mut all = one.records();
                all.any(|one| one.1["type"] == "started" && one.1["run"] == run)
            };
            one.until("the epic", started);
        }
        let epoch = hands[0].view().epoch.clone();
        let steps = dice.among(8, 24);
        let unseen = about == About::Unseen;
        let restarts = !floods && dice.chance(10) || unseen;
        let after = Duration::from_millis(dice.among(20, 300));
        if floods {
            let [one, behind] = &mut hands[..] else {
                unreachable!("there are two")
            };
            one.goes(steps, floods);
            behind.falls_behind(one);
        }
        let mut stopped = Vec::new();
        let mut stops = unseen.then(|| self.hand(format!("{name}s"), dice.apart(), ""));
        thread::scope(|scope| {
            for one in &mut hands {
                one.steady = !restarts;
                scope.spawn(|| one.goes(steps, floods));
            }
            if restarts {
                thread::sleep(after);
                if let Some(mut stops) = stops.take() {
                    // It may be over by itself, or be stopped already.
                    let refused = stops.stops("epic.stop").err();
                    stopped.append(&mut stops.done);
                    assert!(refused.is_none_or(|why| is_late(why.0)));
                }
                // Longer than a host nobody is on stays, once its epic has ended.
                self.restarts(Duration::from_secs(if unseen { 3 } else { 0 }));
            }
        });
        hands[0].done.append(&mut stopped);
        self.stills(true);
        self.agrees(&mut hands, "");
        let ends = |one: &Hand| {
            let mut all = one.records();
            all.any(|one| one.1["type"] == "ended" && one.1["run"] == run)
        };
        if !ends(&hands[0]) {
            let last = dice.pick(&[0, 1]).unwrap();
            let method = dice.pick(&["epic.stop", "epic.force"]).unwrap();
            // It may have been stopped already, and be on its way.
            let _ = hands[last].stops(method);
        }
        self.stills(false);
        for one in &mut hands {
            if one.is_gone() {
                one.returns();
            }
            // A host whose epic was stopped goes as soon as nobody is on it, and the next knows
            // nothing of that epic.
            let is_elsewhere = |one: &Hand| one.view().epoch != epoch;
            one.until("the end", |one| {
                ends(one) || one.is_gone() || is_elsewhere(one)
            });
        }
        self.agrees(&mut hands, "");
        let books = Books::new(self, &hands, &run, "", &start["attempt"]);
        books.balance(&hands);
    }
}
