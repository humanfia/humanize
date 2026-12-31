//! Turns that wait to begin while where they are to work is rewound, by this host or another.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use tokio::time::Instant;

use super::runs::Run;
use super::{Host, State};
use crate::desk::{Machine, Working};
use crate::seam::agent::AgentSession;
use crate::session::lock;

/// How long turns wait for a rewind that is never said to be over, as where the daemon that said
/// it began has gone: longer than one is waited for.
pub const LONGEST: Duration = Duration::from_secs(300);
/// How often one that is still going is said to be.
pub const RENEWING: Duration = Duration::from_secs(100);

/// One rewind going.
struct Hold {
    /// The machine it is on, or None where it may be any.
    on: Option<Machine>,
    /// The run whose turns do not wait: the one whose flow rewinds.
    but: Option<u64>,
    /// Until when it is waited for.
    until: Instant,
}

/// The rewinds going, by name.
#[derive(Default)]
pub(super) struct Holds(HashMap<String, Hold>);

impl Holds {
    /// Until when a turn of a run on a machine waits at most, or None where it may begin.
    pub fn until(&mut self, at: &Machine, run: Option<u64>) -> Option<Instant> {
        let now = Instant::now();
        self.0.retain(|_, one| one.until > now);
        let on_it = |one: &&Hold| one.on.as_ref().is_none_or(|on| on.is(at));
        let waits = |one: &&Hold| on_it(one) && (one.but.is_none() || one.but != run);
        self.0.values().filter(waits).map(|one| one.until).max()
    }
}

impl State {
    /// Every session with a turn open: of each run but one, shown or not, and beside them. Each
    /// with the epic or chat it is of, and its role.
    fn working(&self, but: Option<u64>) -> Vec<(String, String, Arc<dyn AgentSession>)> {
        let mut working = Vec::new();
        for run in self.held.values().filter(|run| but != Some(run.number)) {
            let seats = run.seats.iter().filter(|one| one.working);
            let of = run.of();
            working
                .extend(seats.map(|one| (of.clone(), one.about.role.clone(), one.session.clone())));
        }
        // What is asked beside a run is about the last.
        if but.is_none() || but != self.last {
            let last = self.last.and_then(|one| self.held.get(&one));
            let of = last.map(Run::of).unwrap_or_default();
            let asides = self.asides.working();
            working.extend(asides.map(|(role, session)| (of.clone(), role, session)));
        }
        working
    }
}

impl Host {
    /// Has every turn about to begin on a machine, or on any, wait until this is let go of;
    /// and answers the ones open there already.
    pub(crate) fn holds(&self, hold: &str, on: Option<Machine>) -> Vec<Working> {
        self.holds_but(hold, on, None)
    }

    /// The same of every run but one, whose turns go on.
    pub(super) fn holds_but(
        &self,
        hold: &str,
        on: Option<Machine>,
        but: Option<u64>,
    ) -> Vec<Working> {
        let working = {
            let mut state = lock(&self.state);
            let one = Hold {
                on: on.clone(),
                but,
                until: Instant::now() + LONGEST,
            };
            state.holds.0.insert(hold.to_owned(), one);
            state.working(but)
        };
        // None of them moves while its turn is open.
        let there = |(of, role, session): (String, String, Arc<dyn AgentSession>)| {
            let at = session.placement()?;
            let is_there = on.as_ref().is_none_or(|on| on.is(&Machine::of(&at)));
            let workdir = at.wire.workdir;
            is_there.then_some(Working { of, role, workdir })
        };
        working.into_iter().filter_map(there).collect()
    }

    /// Has one that is still going be waited for as long again.
    pub(super) fn renews(&self, hold: &str) {
        if let Some(one) = lock(&self.state).holds.0.get_mut(hold) {
            one.until = Instant::now() + LONGEST;
        }
    }

    pub(crate) fn unholds(&self, hold: &str) {
        let mut state = lock(&self.state);
        state.holds.0.remove(hold);
        state.wakes();
    }

    /// Waits until the turn of a session beside the runs may begin, and has it `begin` before a
    /// rewind can.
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
                let last = state.last;
                let held = at.as_ref().and_then(|at| state.holds.until(at, last));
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
            of: "an epic of ralph".to_owned(),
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
