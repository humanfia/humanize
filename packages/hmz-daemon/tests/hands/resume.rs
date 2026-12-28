//! Several clients that carry one ended epic on at once.

use std::sync::Barrier;
use std::thread;

use serde_json::{Value, json};

use super::Lane;
use super::dice::Dice;
use super::hand::Hand;

impl Hand {
    /// Starts an epic, and answers its name and how it ended: None where it was not begun.
    fn carries(&mut self, start: &Value) -> Option<(String, Value)> {
        let run = match self.asks("epic.start", start.clone()) {
            Ok(said) => said["run"].clone(),
            Err((code, why)) => {
                assert_eq!(code, 409, "{why}");
                return None;
            }
        };
        let is = |said: &Value| said["type"] == "ended" && said["run"] == run;
        self.until("the end", |one| one.records().any(|one| is(one.1)));
        let ended = self.records().find(|one| is(one.1)).unwrap().1.clone();
        // Said with it, and after it.
        self.until("what is left of it", |one| {
            one.view().snapshots["run"]["state"] == "idle"
        });
        let name = self.view().snapshots["run"]["epic"].as_str().unwrap();
        Some((name.to_owned(), ended["how"].clone()))
    }
}

impl Lane {
    /// REQ-DAEMON-029: whoever is first, one of them has it, and it is had again after that one.
    pub fn resumes(&mut self, seed: u64) {
        self.count += 1;
        let mut dice = Dice::new(seed);
        let name = format!("r{}", self.count);
        let turns = json!([{
            "gap": 0, "anew": false, "script": {"how": "end", "lasts": 5},
        }]);
        let task = json!({
            "name": name, "desks": [{"agent": "ada", "turns": turns}], "asks": [],
            "ends": {"after": 30, "ok": false},
        });
        let mut start = json!({
            "flow": "./hands", "task": task.to_string(), "budget": {"duration": 600},
            "agents": {"ada": "hands/m", "bob": "hands/m"},
        });
        // Those of the workspace's own host are kept from it by that host, the others by nobody.
        let slots: Vec<&str> = (0..dice.among(2, 5))
            .map(|_| dice.pick(&["", "exec:", "exec:"]).unwrap())
            .collect();
        let mut first = self.hand(format!("{name}f"), dice.apart(), "");
        let (mut last, how) = first.carries(&start).unwrap();
        assert_eq!(how, "crashed");
        for round in 0..2 {
            start["resume"] = json!(last);
            let hands = slots.iter().enumerate();
            let hands = hands
                .map(|(at, slot)| self.hand(format!("{name}h{round}{at}"), dice.apart(), slot));
            let mut hands: Vec<Hand> = hands.collect();
            let together = Barrier::new(hands.len());
            let went: Vec<_> = thread::scope(|scope| {
                let going = hands.iter_mut().map(|one| {
                    scope.spawn(|| {
                        together.wait();
                        one.carries(&start)
                    })
                });
                let going: Vec<_> = going.collect();
                going.into_iter().map(|one| one.join().unwrap()).collect()
            });
            let had: Vec<_> = went
                .iter()
                .flatten()
                .filter(|one| one.1 != "refused")
                .collect();
            assert_eq!(had.len(), 1, "{last} was carried on by {went:?}");
            last.clone_from(&had[0].0);
        }
    }
}
