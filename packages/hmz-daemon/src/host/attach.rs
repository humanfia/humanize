//! A frontend attached to a host: what it is told first, and from where it goes on.

use serde_json::json;
use tokio::time::Instant;

use super::bus::{Frontend, Heard, Since};
use super::{Host, State, TELLING};
use crate::rpc::PROTOCOL_VERSION;
use crate::session::lock;

impl State {
    fn id_of(&self, client: &str) -> Option<u64> {
        let mut attached = self.frontends.iter();
        attached
            .find(|one| one.1.client == client)
            .map(|one| *one.0)
    }

    /// Keeps the run that ended last for somebody to come, as its daemon goes with the last who
    /// were attached, where that is so soon that it may not have told them.
    fn keeps_unheard(&mut self) {
        if self.told_at.is_some_and(|at| at.elapsed() < TELLING) {
            self.keeps = true;
        }
    }
}

impl Host {
    /// Takes a frontend on, and tells it everything it needs to read the runs from here: who it
    /// is, the run so far, how everything stands, and `live`. None where this has closed.
    pub fn attach(
        &self,
        name: &str,
        kind: &str,
        heard: Heard,
        replay: bool,
        since: Option<Since>,
    ) -> Option<String> {
        // Before the lock is taken: the system may take seconds to say who this is.
        let wanted = match name {
            "" => format!("{}@{kind}", self.places.user()),
            name => name.to_owned(),
        };
        let mut state = lock(&self.state);
        if state.closed {
            return None;
        }
        state.clients += 1;
        let id = state.clients;
        let client = format!("c{id}");
        let taken = |name: &str| state.frontends.values().any(|one| one.name == name);
        let named = (1..)
            .map(|count| match count {
                1 => wanted.clone(),
                count => format!("{wanted}#{count}"),
            })
            .find(|name| !taken(name))
            .expect("one is free");
        // A finished run kept for one frontend to come and read: this is that one.
        if std::mem::take(&mut state.keeps) {
            state.told_at = Some(Instant::now());
        }
        state.alone = None;
        heard(json!({
            "type": "welcome", "client": client, "name": named, "kind": kind,
            "workspace": state.workspace, "slot": state.slot, "pid": std::process::id(),
            "protocol": PROTOCOL_VERSION, "epoch": state.epoch,
        }));
        // Told only what it missed where all of that is kept still, and else the whole.
        let after = since.as_ref().and_then(|(epoch, seq)| {
            let first = state.history.front();
            let first = first.map_or(state.seq + 1, |one| one.0["seq"].as_u64().unwrap_or(0));
            let known = *epoch == state.epoch && first <= seq + 1 && *seq <= state.seq;
            known.then_some(*seq)
        });
        if replay || since.is_some() {
            for (message, _) in &state.history {
                if message["seq"].as_u64() > after {
                    heard(message.clone());
                }
            }
        }
        let frontend = Frontend {
            client: client.clone(),
            name: named,
            kind: kind.to_owned(),
            heard: heard.clone(),
        };
        // Everybody else hears of it now, and this one with the rest of the state.
        state.frontends.insert(id, frontend);
        state.snap_clients(Some(id));
        for (_, message) in &state.snapshots {
            heard(message.clone());
        }
        heard(json!({"type": "live", "seq": state.seq, "elided": state.elided}));
        Some(client)
    }

    /// Lets one frontend go, which gives up the start it asked for where that is not admitted yet.
    pub fn detach(&self, client: &str) {
        self.lets_go(client, "let go", true);
    }

    fn lets_go(&self, client: &str, why: &str, is_asked: bool) {
        // Held until it is gone: a start it asks for in between would have nobody to give it up.
        let mut state = lock(&self.state);
        if is_asked {
            state.gives_up(Some(client));
        }
        if let Some(id) = state.id_of(client) {
            state.lets_go(id, why);
        }
        drop(state);
        self.desk.lets_go(client);
    }

    /// Lets every frontend go as [`Self::detach`] does, and answers how many there were.
    pub fn detach_all(&self) -> usize {
        self.lets_all_go(true)
    }

    /// Lets one frontend go whose daemon went as it was attached, as [`Self::loses_all`] does those
    /// attached before it: a kept end it was the first to come for is kept again.
    pub fn loses(&self, client: &str) {
        let mut state = lock(&self.state);
        if let Some(id) = state.id_of(client) {
            if state.frontends.len() == 1 {
                state.keeps_unheard();
            }
            state.lets_go(id, "let go");
        }
        drop(state);
        self.desk.lets_go(client);
    }

    /// Lets every frontend go whose daemon went, not they: what they had started goes on, and a
    /// run whose end it may not have passed on to them is kept as one that ended with nobody there.
    pub fn loses_all(&self) {
        self.lets_all_go(false);
    }

    fn lets_all_go(&self, is_asked: bool) -> usize {
        let mut state = lock(&self.state);
        let of = |(id, one): (&u64, &Frontend)| (*id, one.client.clone());
        let every: Vec<_> = state.frontends.iter().map(of).collect();
        if !is_asked && !every.is_empty() {
            state.keeps_unheard();
        }
        for (id, client) in &every {
            if is_asked {
                state.gives_up(Some(client));
            }
            state.lets_go(*id, "let go");
        }
        drop(state);
        for (_, client) in &every {
            self.desk.lets_go(client);
        }
        every.len()
    }

    /// Lets go of one frontend that takes what it is told slower than it is told it.
    pub fn falls_behind(&self, client: &str) {
        self.lets_go(client, "too far behind; attach again", false);
    }
}

#[cfg(test)]
mod tests;
