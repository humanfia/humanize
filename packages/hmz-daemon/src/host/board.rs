//! The lines a run and the person both write on, and neither waits at.

use std::sync::Mutex;

use serde_json::{Value, json};

use super::{By, Done, Host, No, State};
use crate::seam::run::mono;
use crate::session::lock;

#[cfg(test)]
mod tests;

/// Who writes a line, or whose alone it is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Whose {
    Both,
    User,
    Flow,
}

impl Whose {
    fn as_str(self) -> &'static str {
        match self {
            Self::Both => "both",
            Self::User => "user",
            Self::Flow => "flow",
        }
    }

    fn lets(self, by: Self) -> bool {
        self == Self::Both || self == by
    }
}

struct Item {
    key: String,
    value: String,
    about: String,
    whose: Whose,
    by: Whose,
    at: f64,
}

/// One run's board. Whoever writes on it from the run tells its host so, by
/// [`changed`](crate::seam::run::Told::changed).
#[derive(Default)]
pub struct Board(Mutex<Vec<Item>>);

impl Board {
    /// Writes a line, made where there is none of that name: what it is about and whose it is
    /// stay as they are where they are not said. Refused where it is the other side's alone.
    pub fn put(
        &self,
        key: &str,
        value: &str,
        about: Option<&str>,
        whose: Option<Whose>,
        by: Whose,
    ) -> Result<(), String> {
        let key = key.trim();
        if key.is_empty() {
            return Err("a line of the board is named".to_owned());
        }
        let mut items = lock(&self.0);
        let at = items.iter().position(|one| one.key == key);
        let at = match at {
            Some(at) if !items[at].whose.lets(by) => return Err(kept(&items[at], by)),
            Some(at) => at,
            None => {
                items.push(Item {
                    key: key.to_owned(),
                    value: String::new(),
                    about: String::new(),
                    whose: Whose::Both,
                    by,
                    at: 0.0,
                });
                items.len() - 1
            }
        };
        let one = &mut items[at];
        value.clone_into(&mut one.value);
        if let Some(about) = about {
            about.clone_into(&mut one.about);
        }
        one.whose = whose.unwrap_or(one.whose);
        one.by = by;
        one.at = mono();
        Ok(())
    }

    /// Takes a line away, and says whether there was one.
    pub fn remove(&self, key: &str, by: Whose) -> Result<bool, String> {
        let mut items = lock(&self.0);
        let Some(at) = items.iter().position(|one| one.key == key) else {
            return Ok(false);
        };
        if !items[at].whose.lets(by) {
            return Err(kept(&items[at], by));
        }
        items.remove(at);
        Ok(true)
    }

    /// Every line, in the order they were first written.
    pub fn items(&self) -> Vec<Value> {
        let items = lock(&self.0);
        let items = items.iter().map(|one| {
            json!({
                "key": one.key, "value": one.value, "about": one.about,
                "whose": one.whose.as_str(), "by": one.by.as_str(), "at": one.at,
            })
        });
        items.collect()
    }
}

fn kept(one: &Item, by: Whose) -> String {
    let (key, whose, by) = (&one.key, one.whose.as_str(), by.as_str());
    format!("{key} is {whose}'s to change, not {by}'s")
}

impl State {
    /// Says how the board of the last run stands.
    pub fn snap_board(&mut self) {
        let last = self.last.and_then(|one| self.held.get(&one));
        let board = last.and_then(|run| run.driven.running().board());
        let items = board.map(|board| board.items());
        self.snap("board", json!({ "items": items }));
    }
}

impl Host {
    /// Writes a line of the last run's board as the person, or takes it away.
    pub(super) fn board(&self, _by: &By, said: &serde_json::Map<String, Value>) -> Done {
        let text = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or("");
        let (key, value) = (text("key"), text("value"));
        let mut state = lock(&self.state);
        let last = state.last.and_then(|one| state.held.get(&one));
        let board = last.and_then(|run| run.driven.running().board());
        let Some(board) = board else {
            return Err(No::new("this run has no board"));
        };
        if !value.is_empty() {
            board
                .put(key, value, None, None, Whose::User)
                .map_err(No::new)?;
        } else if !board.remove(key, Whose::User).map_err(No::new)? {
            return Err(No::new(format!("{key} is not on the board")));
        }
        state.snap_board();
        Ok(serde_json::Map::new())
    }
}
