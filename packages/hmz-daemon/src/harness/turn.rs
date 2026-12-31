//! A turn in flight: what puts words into it, and what stops it.

use std::collections::HashSet;
use std::sync::{Arc, Mutex};

use crate::wire::harness::ErrorKind;
use tokio_util::sync::CancellationToken;

use super::seat::{Live, Seat};
use crate::seam::Failure;
use crate::session::lock;
use crate::trace::own::{self, Hosted};

/// Why a turn past a limit that is not graceful is cut off.
pub const SPENT: &str = "its budget is spent";
const INTERRUPTED: &str = "interrupted";
const STEERED: &str = "steered";

/// The attempt a CLI is taking now.
#[derive(Clone)]
pub(super) struct Running {
    pub live: Live,
    pub turn_id: String,
    /// Set once it is cut off, or answered.
    pub over: CancellationToken,
}

#[derive(Default)]
struct State {
    interrupted: bool,
    /// Whether it is past a limit that is not graceful.
    spent: bool,
    /// What a hook of it failed with, which is what it fails with.
    raised: Option<Failure>,
    /// Words the round that begins next goes on with.
    steers: Vec<String>,
    running: Option<Running>,
    /// The processes that attempt runs in, where its driver did not start them.
    hosted: Vec<Hosted>,
    /// The attempts of the round going that were asked for: an agent has had its prompt.
    given: HashSet<String>,
    /// The attempt going, or the last there was.
    attempt: String,
    /// Whether anything was heard of it that only an agent that has it does.
    heard: bool,
    /// Whether its driver said anything of what it spends, were it nothing.
    charged: bool,
    /// Whether an agent is known to have the prompt of the round going.
    told: bool,
    /// What cuts the round going off, and why.
    cut: CancellationToken,
    why: Option<&'static str>,
    /// Whether it takes no more words.
    done: bool,
    /// Whether what it answers is settled, which nothing that fails after changes.
    answered: bool,
}

impl State {
    /// Whether it has no other round, whatever is said to it.
    fn is_ending(&self) -> bool {
        self.done || self.interrupted || self.spent || self.raised.is_some()
    }
}

/// One turn, from being asked for to being answered: one round after another of the agent's.
#[derive(Default)]
pub(super) struct Flight {
    state: Mutex<State>,
    /// Whoever asked for it no longer waits for it.
    gone: CancellationToken,
    /// The conversations it was tried in.
    tried: Mutex<Vec<Arc<Seat>>>,
    /// The ids of its attempts.
    attempts: Mutex<HashSet<String>>,
}

impl Flight {
    fn cuts(state: &mut State, why: &'static str) {
        state.why.get_or_insert(why);
        state.cut.cancel();
    }

    /// Begins a round, with the words that wait for one; None where the turn is stopped.
    pub fn round(&self) -> Option<Vec<String>> {
        let mut state = lock(&self.state);
        if state.interrupted || state.raised.is_some() {
            return None;
        }
        state.cut = CancellationToken::new();
        state.why = None;
        state.given.clear();
        state.told = false;
        Some(std::mem::take(&mut state.steers))
    }

    pub fn cut(&self) -> CancellationToken {
        lock(&self.state).cut.clone()
    }

    pub fn is_cut(&self) -> bool {
        lock(&self.state).cut.is_cancelled()
    }

    /// Why the round going is being cut off, where it is.
    pub fn why(&self) -> Option<&'static str> {
        lock(&self.state).why
    }

    pub fn runs(&self, running: Option<Running>) {
        let mut state = lock(&self.state);
        if let Some(was) = std::mem::replace(&mut state.running, running) {
            was.over.cancel();
        }
        state.hosted.clear();
    }

    /// Counts a process its agent runs in among the run's programs, until the attempt it is told
    /// for is answered; one told for another is none of it.
    pub fn hosts(&self, turn_id: &str, pid: i32) {
        let mut state = lock(&self.state);
        let is_its = state
            .running
            .as_ref()
            .is_some_and(|one| one.turn_id == turn_id);
        if is_its && state.hosted.iter().all(|one| one.pid() != pid) {
            state.hosted.extend(own::hosts(pid));
        }
    }

    /// Notes that an agent has the prompt of the round going.
    pub fn gives(&self, turn_id: &str) {
        lock(&self.state).given.insert(turn_id.to_owned());
    }

    /// Whether the prompt of the round going was given to an agent.
    pub fn is_given(&self) -> bool {
        !lock(&self.state).given.is_empty()
    }

    /// Notes that an agent has the attempt going, which is the one named where any is: one heard
    /// of late says nothing of it. Whether it is the first known to of the round.
    pub fn hears(&self, turn_id: Option<&str>) -> bool {
        let mut state = lock(&self.state);
        if turn_id.is_some_and(|one| one != state.attempt) {
            return false;
        }
        state.heard = true;
        if state.given.is_empty() {
            return false;
        }
        !std::mem::replace(&mut state.told, true)
    }

    /// Notes that something was said of what an attempt spends, which may be nothing.
    pub fn charges(&self, turn_id: &str) {
        let mut state = lock(&self.state);
        state.charged |= state.attempt == turn_id;
    }

    /// Whether the attempt going was sent nobody, as it failed with this. A CLI that has a prompt
    /// may well be gone, or stopped, before a word of it: what it is then charged tells.
    pub fn is_unsent(&self, why: &Failure) -> bool {
        let state = lock(&self.state);
        let none = [ErrorKind::SessionError, ErrorKind::HarnessNotInstalled];
        let silent = why.kind == ErrorKind::Cancelled.as_str() && !state.charged;
        !state.heard && (silent || none.iter().any(|one| one.as_str() == why.kind))
    }

    pub fn running(&self) -> Option<Running> {
        lock(&self.state).running.clone()
    }

    /// Whether a conversation was tried in this turn before; it has been from now on.
    pub fn tries(&self, conversation: &Arc<Seat>) -> bool {
        let mut tried = lock(&self.tried);
        let before = tried.iter().any(|one| Arc::ptr_eq(one, conversation));
        if !before {
            tried.push(conversation.clone());
        }
        before
    }

    /// Notes an attempt of it, before it is asked for.
    pub fn attempts(&self, turn_id: &str) {
        {
            let mut state = lock(&self.state);
            state.attempt = turn_id.to_owned();
            (state.heard, state.charged) = (false, false);
        }
        lock(&self.attempts).insert(turn_id.to_owned());
    }

    /// The attempt going, or the last there was.
    pub fn last(&self) -> String {
        lock(&self.state).attempt.clone()
    }

    /// Notes that one begins from nothing, which nothing was tried in.
    pub fn restarts(&self, conversation: &Seat) {
        lock(&self.tried).retain(|one| !std::ptr::eq(&raw const **one, conversation));
    }

    /// Takes an attempt back that its driver sent nobody.
    pub fn takes_back(&self, turn_id: &str) {
        lock(&self.attempts).remove(turn_id);
        lock(&self.state).given.remove(turn_id);
    }

    /// What it fails with where its conversation is lost: whether any attempt of it was asked for
    /// before, and what the last failed with.
    pub fn loses(&self, mut why: Failure, went: Option<Failure>) -> Failure {
        if let Some(lost) = &mut why.lost {
            lost.asked = !lock(&self.attempts).is_empty();
            lost.went = went.map(Box::new);
        }
        why
    }

    /// Whether an agent had its prompt, in whichever round, and may have acted on it.
    pub fn is_asked(&self) -> bool {
        !lock(&self.attempts).is_empty()
    }

    /// Whether an attempt is one of it.
    pub fn attempted(&self, turn_id: &str) -> bool {
        lock(&self.attempts).contains(turn_id)
    }

    /// Cuts the round going off for a limit reached.
    pub fn spends(&self) {
        let mut state = lock(&self.state);
        state.spent = true;
        Self::cuts(&mut state, SPENT);
    }

    pub fn interrupts(&self) {
        let mut state = lock(&self.state);
        state.interrupted = true;
        Self::cuts(&mut state, INTERRUPTED);
    }

    pub fn is_interrupted(&self) -> bool {
        lock(&self.state).interrupted
    }

    /// Stops the turn for what a hook of it failed with; or false, where it was answered already.
    pub fn fails(&self, why: Failure) -> bool {
        let mut state = lock(&self.state);
        if state.answered {
            return false;
        }
        state.raised.get_or_insert(why);
        Self::cuts(&mut state, INTERRUPTED);
        true
    }

    /// Settles what it answers: what the first of its hooks to fail did, where any has by now.
    pub fn answers(&self) -> Option<Failure> {
        let mut state = lock(&self.state);
        state.answered = true;
        state.raised.clone()
    }

    pub fn is_stopped(&self) -> bool {
        let state = lock(&self.state);
        state.interrupted || state.raised.is_some()
    }

    pub fn is_ending(&self) -> bool {
        lock(&self.state).is_ending()
    }

    /// Has the next round go on with these words, `now` cutting this one off for them. Whether
    /// there is to be one.
    pub fn steers(&self, text: &str, now: bool) -> bool {
        let mut state = lock(&self.state);
        if state.is_ending() {
            return false;
        }
        state.steers.push(text.to_owned());
        if now {
            Self::cuts(&mut state, STEERED);
        }
        true
    }

    pub fn is_steered(&self) -> bool {
        !lock(&self.state).steers.is_empty()
    }

    /// Ends it, which takes no more words from then on; or the words that came first.
    pub fn finishes(&self) -> Option<Vec<String>> {
        let mut state = lock(&self.state);
        if !state.steers.is_empty() {
            return Some(std::mem::take(&mut state.steers));
        }
        state.done = true;
        None
    }

    /// Ends it whatever words wait.
    pub fn ends(&self) {
        lock(&self.state).done = true;
    }

    pub fn is_done(&self) -> bool {
        lock(&self.state).done
    }

    /// Whoever waited for it is gone: it is interrupted, and waits for no hook of theirs.
    pub fn abandons(&self) {
        self.gone.cancel();
        self.interrupts();
    }

    pub async fn abandoned(&self) {
        self.gone.cancelled().await;
    }
}
