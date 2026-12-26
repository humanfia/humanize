//! Turns that wait to begin while where they are to work is rewound, by this host or another.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use tokio::time::Instant;

use super::{Host, State};
use crate::desk::{Machine, Working};
use crate::seam::agent::AgentSession;
use crate::session::lock;

/// How long turns wait for a rewind that is never said to be over, as where the daemon that said
/// it began has gone: longer than one is waited for.
const LONGEST: Duration = Duration::from_secs(300);

/// The rewinds going, by name: the machine of each, or None where it may be any, and until when
/// it is waited for.
#[derive(Default)]
pub(super) struct Holds(HashMap<String, (Option<Machine>, Instant)>);

impl Holds {
    /// Until when a turn on a machine waits at most, or None where it may begin.
    pub fn until(&mut self, at: &Machine) -> Option<Instant> {
        let now = Instant::now();
        self.0.retain(|_, one| one.1 > now);
        let on_it = |one: &&(Option<Machine>, Instant)| one.0.as_ref().is_none_or(|on| on.is(at));
        self.0.values().filter(on_it).map(|one| one.1).max()
    }
}

impl State {
    /// Every session with a turn open: of each run, shown or not, and beside them.
    fn working(&self) -> Vec<(String, Arc<dyn AgentSession>)> {
        let seats = self.held.values().flat_map(|run| &run.seats);
        let seats = seats.filter(|one| one.working);
        let mut working: Vec<_> = seats
            .map(|one| (one.about.role.clone(), one.session.clone()))
            .collect();
        working.extend(self.asides.working());
        working
    }
}

impl Host {
    /// Has every turn about to begin on a machine, or on any, wait until this is let go of;
    /// and answers the ones open there already.
    pub(crate) fn holds(&self, hold: &str, on: Option<Machine>) -> Vec<Working> {
        let working = {
            let mut state = lock(&self.state);
            let until = Instant::now() + LONGEST;
            state.holds.0.insert(hold.to_owned(), (on.clone(), until));
            state.working()
        };
        // None of them moves while its turn is open.
        let there = |(role, session): (String, Arc<dyn AgentSession>)| {
            let at = session.placement()?;
            let is_there = on.as_ref().is_none_or(|on| on.is(&Machine::of(&at)));
            let workdir = at.wire.workdir;
            is_there.then_some(Working { role, workdir })
        };
        working.into_iter().filter_map(there).collect()
    }

    pub(crate) fn unholds(&self, hold: &str) {
        let mut state = lock(&self.state);
        state.holds.0.remove(hold);
        state.wakes();
    }

    /// Waits until a session's turn may begin, and has it `begin` before a rewind can.
    pub(super) async fn clears(
        &self,
        session: &Arc<dyn AgentSession>,
        begin: impl FnOnce(&mut State) + Send,
    ) {
        let at = session.placement().map(|at| Machine::of(&at));
        let mut spoke = lock(&self.state).spoke.subscribe();
        loop {
            let until = {
                let mut state = lock(&self.state);
                let held = at.as_ref().and_then(|at| state.holds.until(at));
                let Some(until) = held else {
                    return begin(&mut state);
                };
                until
            };
            let _ = tokio::time::timeout_at(until, spoke.changed()).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host::lines::doubles::{Flows, Held};
    use crate::seam::fake::placed;

    /// REQ-DAEMON-034: a turn waits for a rewind on its machine alone, for as long as it is not said
    /// to be over, and at most for a while; and one begun before is said to be open there.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_034_turns_wait_for_a_rewind_on_their_machine() {
        let held = Held::new(Flows::default());
        let client = held.client("alice");
        let flow = held.started(&client).await;
        let session = flow.opens("coder").await;
        let as_said: Arc<dyn AgentSession> = session.clone();
        let told = flow.told().await;
        let begins = async || {
            let began =
                tokio::time::timeout(Duration::from_secs(1), told.may_begin(&as_said, true)).await;
            began.is_ok()
        };
        let here = || Some(Machine::of(&placed("/work")));
        let mut far = placed("/work");
        far.wire.driver = "ssh".to_owned();
        let working = |on: Option<Machine>, hold: &str| {
            let working = held.host.holds(hold, on);
            held.host.unholds(hold);
            working
        };

        assert!(held.host.holds("one", here()).is_empty());
        assert!(!begins().await);
        held.host.holds("two", None);
        held.host.unholds("one");
        assert!(!begins().await, "another rewind goes on still");
        held.host.unholds("two");
        held.host.holds("far", Some(Machine::of(&far)));
        assert!(begins().await, "it is of another machine");
        let only = &[Working {
            role: "builder".to_owned(),
            workdir: "/work".to_owned(),
        }];
        assert_eq!(working(here(), "three")[..], *only);
        assert_eq!(working(None, "three")[..], *only);
        assert!(working(Some(Machine::of(&far)), "three").is_empty());

        // Of a run that is being stopped too, and beside the one started after it.
        let number = lock(&held.host.state).current.unwrap();
        {
            let mut state = lock(&held.host.state);
            state.stopping = state.current.take();
        }
        let next = held.started(&client).await;
        assert_ne!(lock(&held.host.state).current, Some(number));
        assert_eq!(working(here(), "three")[..], *only);
        flow.says(&session, "ends", "").await;
        assert!(working(here(), "three").is_empty());

        // A line for one waits as long, and is left where the turn is given up meanwhile.
        let (its, told_next) = (next.opens("coder").await, next.told().await);
        let its: Arc<dyn AgentSession> = its;
        held.host.holds("line", here());
        client
            .asks("say", serde_json::json!({"text": "a line", "to": "coder"}))
            .await;
        let waits = told_next.may_begin(&its, true);
        let waits = tokio::time::timeout(Duration::from_secs(1), waits).await;
        assert!(waits.is_err());
        assert_eq!(client.last("waiting")["queued"][0]["text"], "a line");
        assert!(client.of("said").is_empty());
        held.host.unholds("line");
        assert_eq!(told_next.may_begin(&its, true).await, ["a line"]);

        held.host.holds("lost", here());
        let since = Instant::now();
        told.may_begin(&as_said, true).await;
        assert_eq!(since.elapsed().as_secs(), 300);
    }
}
