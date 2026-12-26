//! A sequence on a chat: one conversation that several clients speak to.

use std::thread;
use std::time::Duration;

use serde_json::{Value, json};

use super::Lane;
use super::books::Books;
use super::dice::Dice;
use super::epic::word;
use super::hand::{Done, Hand, is_late};

/// What a client may do.
#[derive(Clone, Copy)]
enum Does {
    Say,
    Native,
    Unknown,
    Stop,
    Unsay,
    Wonder,
    Leave,
    Reconnect,
    Stall,
}

const ALL: [(u64, Does); 9] = [
    (40, Does::Say),
    (10, Does::Native),
    (3, Does::Unknown),
    (16, Does::Stop),
    (3, Does::Unsay),
    (5, Does::Wonder),
    (6, Does::Leave),
    (6, Does::Reconnect),
    (6, Does::Stall),
];

/// What the double does with a line, whichever way it gets it.
fn script(dice: &mut Dice) -> Value {
    let hows = [
        (72, "end"),
        (10, "fail"),
        (6, "lost"),
        (4, "die"),
        (8, "mute"),
    ];
    let mut script = word(dice);
    script["how"] = json!(dice.weighs(&hows));
    script["lasts"] = json!(dice.among(0, 80));
    if dice.chance(15) {
        script["deaf"] = json!(true);
    }
    if dice.chance(12) {
        script["asks"] = json!("which?");
    }
    script
}

impl Hand {
    fn speaks(&mut self, sigil: &str, slot: Value) {
        let script = script(&mut self.dice);
        let text = self.texts(&script);
        self.says("chat.say", slot, format!("{sigil}{text}"));
    }

    fn does_of_a_chat(&mut self, does: Does, slot: &Value) {
        match does {
            Does::Say => self.speaks("", slot.clone()),
            Does::Native => self.speaks("/echo ", slot.clone()),
            Does::Unknown => {
                // A line of hmz's own, which is no chat's to take.
                let mut given = slot.clone();
                given["text"] = json!("/flow it");
                assert_eq!(self.calls("chat.say", &given).unwrap_err().0, 400);
            }
            Does::Stop => {
                let said = if self.dice.chance(50) {
                    self.asks("epic.stop", json!({}))
                } else {
                    self.calls("chat.stop", slot)
                };
                match said {
                    Ok(_) => self.done.push(Done::Stopped),
                    Err((code, why)) => {
                        assert!(is_late(code), "{code} {why}");
                    }
                }
            }
            Does::Unsay => {
                let refused = self.asks("epic.unsay", json!({"id": "l1"})).unwrap_err();
                assert!(is_late(refused.0), "{refused:?}");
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
        }
    }
}

impl Lane {
    /// As [`Lane::epic`], on a chat, which is ended as they are done.
    pub fn chat(&mut self, seed: u64) {
        self.count += 1;
        let mut dice = Dice::new(seed);
        let name = format!("c{}", self.count);
        let mut starts = Hand::apart(
            format!("{name}s"),
            dice.apart(),
            self.env.sock(),
            self.slot("chat:"),
        );
        // The turn a chat begins with is the whole of it where it fails.
        let first = json!({"how": "end", "lasts": dice.among(0, 60), "word": "take"});
        let started = json!({
            "workspace": self.env.workspace, "agent": "hands/m",
            "task": starts.texts(&first),
        });
        let slot = starts.does("chat.start", &started)["slot"].clone();
        let slot = slot.as_str().unwrap();
        let mut hands: Vec<Hand> = (0..dice.among(2, 5))
            .map(|at| self.hand(format!("{name}h{at}"), dice.apart(), slot))
            .collect();
        let steps = dice.among(8, 24);
        let named = self.slot(slot);
        thread::scope(|scope| {
            for one in &mut hands {
                let named = named.clone();
                scope.spawn(move || {
                    for _ in 0..steps {
                        one.pauses();
                        let does = one.dice.weighs(&ALL);
                        one.does_of_a_chat(does, &named);
                    }
                });
            }
        });
        hands[0].ends(named);
        for one in &mut hands {
            one.until("the end", |one| {
                one.view().records.iter().any(|one| one["type"] == "ended")
            });
        }
        self.agrees(&mut hands, slot);
        let books = Books::new(self, &hands, &json!(1), slot, &Value::Null);
        books.balance(&hands);
        for one in &mut hands {
            one.leaves();
        }
    }
}
