//! What is said to a run's agents: waiting, put into a turn, taken, or given back.

#[cfg(test)]
pub(super) mod doubles;
#[cfg(test)]
mod tests;

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::time::Instant;

use super::runs::{Run, Seat};
use super::{By, Done, Host, No, State, members};
use crate::chat::{Kind, resolve};
use crate::desk::Machine;
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::session::lock;

/// How long, at most, a word still being put into a turn that has ended holds back the lines it
/// would be ahead of, were it given back.
const LANDING: Duration = Duration::from_secs(5);

/// How long after a turn had nowhere to put a word yet it is tried again, the first time: twice
/// as long each time after, up to [`LATEST`]. Nothing says when it has.
const AGAIN: Duration = Duration::from_millis(250);
const LATEST: Duration = Duration::from_secs(30);

/// What a line said to whoever is outside a flow is addressed to, ahead of the role.
pub(super) const OUTWORLDER: &str = "outworlder:";
/// What a native line said in a chat is addressed to: the next turn alone, which it is.
pub(super) const NATIVE: &str = "native:";
/// Why a chat's host takes no line nor answer of `epic.say`.
pub(super) const TO_CHAT: &str = "say it to the chat with chat.say";

/// One line said to the run and not taken yet, and what it was said to.
#[derive(Clone)]
pub(super) struct Line {
    pub id: String,
    /// How many were said before it, and it: what its `id` is made of.
    number: u64,
    /// Whether it was given to an agent and came back, ahead of all that never were.
    back: bool,
    /// How often a turn that was going had nowhere to put it yet, since it was last refused.
    early: u32,
    pub text: String,
    pub by: String,
    pub client: String,
    pub to: String,
}

impl Line {
    /// Whether it is ahead of a line that is given back, in the queue.
    fn is_before(&self, given: &Self) -> bool {
        self.back && self.number < given.number
    }
}

/// One line put into an agent's turn, which the agent has not said it has yet.
pub(super) struct Given {
    line: Line,
    agent: String,
    key: String,
    /// Whether it is in the prompt of the turn, which no agent has been given yet.
    folded: bool,
    /// Whether it is still being written.
    landing: bool,
    /// Whether the turn it was put into has ended.
    ended: bool,
    /// Until when it holds back what it would be ahead of were it given back, where the turn
    /// ended while it was being written. A write may never return.
    holds: Option<Instant>,
}

/// How a word put into a turn went.
enum Went {
    Written,
    /// Nothing of it went: its agent has no turn open for it yet, or not again, or has not heard of
    /// the turn, which is told as going before it is asked for. One that is over is so refused too,
    /// and is no turn a line is tried in again.
    Early,
    /// Nothing of it went, and why: the harness has nowhere to put one.
    Unsent(String),
    Refused(String),
}

impl From<Failure> for Went {
    fn from(why: Failure) -> Self {
        let refusal = why.fields.get("refusal").and_then(Value::as_str);
        match refusal {
            Some("no-turn" | "between-turns") => Self::Early,
            _ if why.kind == "UnsupportedOperation" => Self::Unsent(why.message),
            _ if why.message.is_empty() => Self::Refused("the agent refused it".to_owned()),
            _ => Self::Refused(why.message),
        }
    }
}

impl State {
    fn seat(&mut self, number: u64, session: &Arc<dyn AgentSession>) -> Option<&mut Seat> {
        let run = self.held.get_mut(&number);
        run.and_then(|run| run.seat(session))
    }

    pub fn whose(&mut self, number: u64, session: &Arc<dyn AgentSession>) -> Option<Whose> {
        let seat = self.seat(number, session)?;
        Some((seat.about.agent.clone(), seat.key.clone()))
    }

    pub fn snap_waiting(&mut self) {
        let queued = self.queue.iter().map(|one| {
            json!({
                "id": one.id, "text": one.text, "by": one.by, "client": one.client,
                "to": one.to,
            })
        });
        let given = self.given.iter().map(|one| {
            json!({
                "id": one.line.id, "agent": one.agent, "text": one.line.text,
                "by": one.line.by, "client": one.line.client,
            })
        });
        let said = json!({
            "queued": queued.collect::<Vec<_>>(), "given": given.collect::<Vec<_>>(),
        });
        self.snap("waiting", said);
    }

    /// Puts a line in the queue, and has a wait it answers answered.
    pub fn queues(&mut self, text: &str, by: &str, client: &str, to: &str) {
        self.saying += 1;
        self.queue.push_back(Line {
            id: format!("l{}", self.saying),
            number: self.saying,
            back: false,
            early: 0,
            text: text.to_owned(),
            by: by.to_owned(),
            client: client.to_owned(),
            to: to.to_owned(),
        });
        self.snap_waiting();
        self.listened();
    }

    /// The conversation a line said to one of these goes into, where one is working: that
    /// conversation; an agent's newest working one; or, said to every agent, the first.
    fn target<'a>(run: &'a Run, to: &str) -> Option<(&'a str, &'a str, Arc<dyn AgentSession>)> {
        let mut working = run.seats.iter().filter(|one| one.working);
        let seat = if to.is_empty() {
            working.next()
        } else if to.contains('/') {
            working.find(|one| one.key == to)
        } else {
            working.rfind(|one| one.about.agent == to)
        }?;
        Some((&seat.about.agent, &seat.key, seat.session.clone()))
    }

    /// Whether one of `could`, still being written into a turn that has ended, would be ahead of
    /// the line that is next, or of there being none.
    pub fn is_held_back(&self, next: Option<&Line>, could: impl Fn(&Line) -> bool) -> bool {
        let now = Instant::now();
        let holds = |one: &&Given| one.holds.is_some_and(|until| now < until);
        let mut held = self.given.iter().filter(holds);
        held.any(|one| could(&one.line) && next.is_none_or(|next| !next.is_before(&one.line)))
    }

    /// Whether a line is still being written into a turn of the run going that has ended.
    pub fn is_landing(&self, run: u64) -> bool {
        self.current == Some(run) && !self.closed && self.is_held_back(None, |_| true)
    }

    /// Whether a line may go to a conversation's next turn. Where the person has just answered
    /// what to say next, which that turn is already about, none said to the run at large does.
    fn is_wanted(&self, line: &Line, agent: &str, key: &str) -> bool {
        is_for(&line.to, agent, key) && !(self.handed && line.to.is_empty())
    }

    /// Whether a line is kept from a conversation for a turn that waits to begin: what is waited
    /// for is the line, or held it back from that conversation too.
    fn is_kept(&self, line: &Line, agent: &str, key: &str) -> bool {
        let holds = |word: &Line| !line.is_before(word) && is_for(&word.to, agent, key);
        self.folding.iter().any(|one| {
            self.is_wanted(line, &one.whose.0, &one.whose.1) && one.words.iter().any(holds)
        })
    }

    /// Takes down that a turn of a conversation waits to begin, and for which words. Whether it
    /// waits for fewer than it did, and so may keep less from the turns going.
    fn waits(&mut self, whose: &Whose) -> bool {
        let now = Instant::now();
        let held = self.given.iter().filter(|one| {
            one.holds.is_some_and(|until| now < until)
                && self.is_wanted(&one.line, &whose.0, &whose.1)
        });
        let words: Vec<_> = held.map(|one| one.line.clone()).collect();
        let Some(one) = self.folding.iter_mut().find(|one| one.whose == *whose) else {
            let whose = whose.clone();
            self.folding.push(Waiting { whose, words });
            return false;
        };
        let is_left = |was: &Line| words.iter().any(|one| one.id == was.id);
        let fewer = !one.words.iter().all(is_left);
        one.words = words;
        fewer
    }

    /// Reads what was said to a chat again, which may have been said before its harness had listed
    /// what it takes as no words: that is a turn of its own, and so is what it refuses, which that
    /// turn is told why.
    fn rereads(&mut self) {
        let is_read =
            |one: &Line| one.to.is_empty() && one.text.trim().starts_with(['/', '$', '!', '@']);
        if !self.queue.iter().any(is_read) {
            return;
        }
        let Some(chat) = self.going().and_then(|run| run.driven.chat()) else {
            return;
        };
        let (natives, listed) = chat.natives();
        for one in self.queue.iter_mut().filter(|one| is_read(one)) {
            // One that names a flow was refused as it was said.
            let read = resolve(one.text.trim(), &natives, &[], "native", listed);
            if matches!(read.kind, Kind::Native(_) | Kind::Refused(_)) {
                NATIVE.clone_into(&mut one.to);
            }
        }
    }

    /// The next line to put into a turn: the oldest for each target whose agent has none it has
    /// yet to say it has, nor has been handed one this time round, and that is no waiting turn's.
    fn picks(&mut self, handed: &mut Vec<String>) -> Option<(String, Arc<dyn AgentSession>)> {
        self.rereads();
        let run = self.going()?;
        let mut tried: Vec<&str> = Vec::new();
        let mut picked = None;
        for (at, line) in self.queue.iter().enumerate() {
            if tried.contains(&line.to.as_str()) || line.to.starts_with(OUTWORLDER) {
                continue;
            }
            tried.push(&line.to);
            if let Some((agent, key, session)) = Self::target(run, &line.to)
                && !handed.iter().any(|one| one == agent)
                && !self.given.iter().any(|one| one.agent == agent)
                && !self.is_kept(line, agent, key)
                && !self.is_held_back(Some(line), |one| is_for(&one.to, agent, key))
            {
                picked = Some((at, agent.to_owned(), key.to_owned(), session));
                break;
            }
        }
        let (at, agent, key, session) = picked?;
        let line = self.queue.remove(at)?;
        let id = line.id.clone();
        handed.push(agent.clone());
        self.given.push(Given {
            line,
            agent,
            key,
            folded: false,
            landing: true,
            ended: false,
            holds: None,
        });
        self.snap_waiting();
        Some((id, session))
    }

    /// Whether a line a turn had nowhere to put yet is to be tried again: not where the turn has
    /// refused it since, nor, where it waits no more, one that is then next.
    fn is_due(&self, id: &str) -> bool {
        let is_refused = |one: &Line| one.back && one.early == 0;
        self.is_early(|one| one.id == id) || !self.queue.iter().any(is_refused)
    }

    /// Whether one of these waits for a turn that is going to have somewhere to put it.
    fn is_early(&self, these: impl Fn(&Line) -> bool) -> bool {
        self.queue.iter().any(|one| one.early > 0 && these(one))
    }

    /// Puts a line given to an agent first in the queue again, behind any said before it that
    /// came back too.
    fn gives_back(&mut self, mut line: Line) {
        line.back = true;
        let before = self.queue.iter().take_while(|one| one.is_before(&line));
        let at = before.count();
        self.queue.insert(at, line);
    }

    /// Settles a word whose write has returned.
    ///
    /// One written is the agent's to say it has. One of which nothing went is at the head of the
    /// queue again, and so is one refused, unless its turn had ended first: a backend may refuse
    /// a word that went all the same, so that is said to be held, and is not given again.
    ///
    /// Answers after how long the queue is to be looked at again, if at all: at once where its turn
    /// has ended, for what it held back may go into turns going now.
    fn settles(&mut self, run: u64, id: &str, went: Went) -> Option<Duration> {
        let Some(at) = self.given.iter().position(|one| one.line.id == id) else {
            self.wakes();
            return None;
        };
        self.given[at].landing = false;
        let ended = self.given[at].ended;
        let (agent, text) = {
            let one = &self.given[at];
            (one.agent.clone(), one.line.text.clone())
        };
        let mut again = ended.then_some(Duration::ZERO);
        let because = match went {
            Went::Written => None,
            Went::Early => {
                let mut line = self.given.remove(at).line;
                let waits = AGAIN * 2u32.saturating_pow(line.early.min(16));
                again = again.or(Some(waits.min(LATEST)));
                line.early += 1;
                self.gives_back(line);
                None
            }
            Went::Unsent(because) => {
                let line = self.given.remove(at).line;
                self.gives_back(Line { early: 0, ..line });
                Some(because)
            }
            Went::Refused(because) => {
                if !ended {
                    let line = self.given.remove(at).line;
                    self.gives_back(Line { early: 0, ..line });
                }
                Some(because)
            }
        };
        if ended {
            self.unheld(run, &agent, |one| one.line.id == id);
        }
        if let Some(because) = because {
            let said = json!({"run": run, "agent": agent, "text": text, "because": because});
            self.records("refused", said);
        }
        self.snap_waiting();
        self.listened();
        self.wakes();
        again
    }

    /// Takes a word off what is given, its agent having said it has it. Whether it was one.
    pub fn took(&mut self, run: u64, agent: &str, key: &str, text: &str) -> bool {
        let found = |one: &Given| !one.folded && one.agent == agent && one.line.text == text;
        let Some(at) = self.given.iter().position(found) else {
            return false;
        };
        let line = self.given.remove(at).line;
        self.taken(run, line, key);
        true
    }

    /// Says a line is in front of an agent now.
    fn taken(&mut self, run: u64, line: Line, key: &str) {
        self.claimed_lines.insert(line.id);
        let said = json!({
            "run": run, "text": line.text, "key": key, "by": line.by, "client": line.client,
        });
        self.records("said", said);
        self.snap_waiting();
    }

    /// Says what a conversation was holding when its turn ended. A word still being written into
    /// it is settled as its write returns, and until when it holds others back is answered, for
    /// [`Host::looks_again`].
    pub fn unholds(&mut self, run: u64, agent: &str, key: &str) -> Option<Instant> {
        let until = Instant::now() + LANDING;
        let mut holding = None;
        let mut words = Vec::new();
        for one in &mut self.given {
            if one.agent == agent && one.key == key && !one.folded && !one.ended {
                one.ended = true;
                one.holds = one.landing.then_some(until);
                holding = holding.or(one.holds);
                words.extend(one.landing.then(|| one.line.clone()));
            }
        }
        // A turn that waits already waits for these too.
        let mut folding = std::mem::take(&mut self.folding);
        for one in &mut folding {
            let wanted = |word: &&Line| self.is_wanted(word, &one.whose.0, &one.whose.1);
            one.words.extend(words.iter().filter(wanted).cloned());
        }
        self.folding = folding;
        self.unheld(run, agent, |one| one.ended && !one.landing);
        holding
    }

    fn unheld(&mut self, run: u64, agent: &str, held: impl Fn(&Given) -> bool) {
        let (held, kept): (Vec<_>, Vec<_>) = std::mem::take(&mut self.given)
            .into_iter()
            .partition(|one| one.agent == agent && held(one));
        self.given = kept;
        if held.is_empty() {
            return;
        }
        let texts: Vec<&str> = held.iter().map(|one| one.line.text.as_str()).collect();
        let said = json!({"run": run, "agent": agent, "texts": texts});
        self.claimed_lines
            .extend(held.iter().map(|one| one.line.id.clone()));
        self.records("unheld", said);
        self.snap_waiting();
    }

    /// Says what was still waiting when a run stopped or ended, and lets go of it.
    pub fn drops(&mut self, run: u64, because: &str) {
        if self.queue.is_empty() && self.given.is_empty() {
            return;
        }
        let given = std::mem::take(&mut self.given);
        let given = given.iter().map(|one| {
            json!({
                "agent": one.agent, "text": one.line.text, "by": one.line.by,
                "client": one.line.client,
            })
        });
        let queued = std::mem::take(&mut self.queue);
        let queued = queued
            .iter()
            .map(|one| json!({"text": one.text, "by": one.by, "client": one.client, "to": one.to}));
        let said = json!({
            "run": run, "given": given.collect::<Vec<_>>(),
            "queued": queued.collect::<Vec<_>>(), "because": because,
        });
        self.records("dropped", said);
        self.claimed_lines.clear();
        self.snap_waiting();
    }

    /// Takes the lines in the prompt of a turn off what is given, where its run is the one going:
    /// what waits is of no other.
    fn takes_folded(&mut self, run: u64, key: &str) -> Vec<Line> {
        if self.current != Some(run) {
            return Vec::new();
        }
        let (folded, kept): (Vec<_>, Vec<_>) = std::mem::take(&mut self.given)
            .into_iter()
            .partition(|one| one.folded && one.key == key);
        self.given = kept;
        folded.into_iter().map(|one| one.line).collect()
    }

    /// Has the lines in a turn's prompt first in the queue again, as it ends with that given to
    /// no agent. Whether there were any.
    pub fn unfolds(&mut self, run: u64, key: &str) -> bool {
        let folded = self.takes_folded(run, key);
        if folded.is_empty() {
            return false;
        }
        for line in folded {
            self.gives_back(line);
        }
        self.snap_waiting();
        self.listened();
        self.wakes();
        true
    }

    /// What a turn starting folds in, or None where what is next is held back.
    fn words_for(&mut self, number: u64, whose: &Whose) -> Option<Vec<String>> {
        if self.going().is_none() || self.current != Some(number) {
            return Some(Vec::new());
        }
        self.rereads();
        let (agent, key) = whose;
        let wanted = |one: &Line| self.is_wanted(one, agent, key);
        let at = self.queue.iter().position(wanted);
        if self.is_held_back(at.map(|at| &self.queue[at]), wanted) {
            return None;
        }
        self.handed = false;
        let Some(line) = at.and_then(|at| self.queue.remove(at)) else {
            return Some(Vec::new());
        };
        let text = line.text.clone();
        self.given.push(Given {
            line,
            agent: agent.clone(),
            key: key.clone(),
            folded: true,
            landing: false,
            ended: false,
            holds: None,
        });
        self.snap_waiting();
        Some(vec![text])
    }
}

/// An agent, and one of its conversations.
type Whose = (String, String);

/// A turn of a conversation that waits to begin.
pub(super) struct Waiting {
    whose: Whose,
    /// What it waits for: words still being written into turns that have ended.
    words: Vec<Line>,
}

/// Has a turn waiting to begin forgotten once it is dropped.
struct Folding<'a>(&'a Arc<Host>, &'a Whose);

impl Drop for Folding<'_> {
    fn drop(&mut self) {
        {
            let mut state = lock(&self.0.state);
            let at = state.folding.iter().position(|one| one.whose == *self.1);
            at.map(|at| state.folding.swap_remove(at));
        }
        // What it was to have and did not take.
        self.0.hands_over();
    }
}

/// Whether a line said to one of these may be put into a turn of this conversation.
fn is_for(to: &str, agent: &str, key: &str) -> bool {
    to.is_empty() || to == agent || to == key
}

impl Host {
    pub(super) fn say(self: &Arc<Self>, by: &By, said: &Map<String, Value>) -> Done {
        let text = said.get("text").and_then(Value::as_str).unwrap_or("");
        let to = said.get("to").and_then(Value::as_str).unwrap_or("");
        {
            let mut state = lock(&self.state);
            if state.slot.starts_with("chat:") {
                return Err(No::new(TO_CHAT));
            }
            if text.is_empty() {
                return Err(No::new("a line says something"));
            }
            if state.current.is_none() {
                return Err(No::new("no flow is running to say it to"));
            }
            if let Some(role) = to.strip_prefix(OUTWORLDER) {
                state.may(&by.client, role)?;
            }
            state.queues(text, &by.name, &by.client, to);
        }
        self.hands_over();
        Ok(Map::new())
    }

    pub(super) fn unsay(self: &Arc<Self>, by: &By, said: &Map<String, Value>) -> Done {
        let mut state = lock(&self.state);
        if state.slot.starts_with("chat:") {
            return Err(No::new(TO_CHAT));
        }
        let id = said.get("id").and_then(Value::as_str).unwrap_or("");
        if id.is_empty() {
            return Err(No::new("a line id is required"));
        }
        let Some(run) = state.current else {
            return Err(No::new("no flow is running"));
        };
        let at = state.queue.iter().position(|one| one.id == id);
        if let Some(line) = at.and_then(|at| state.queue.remove(at)) {
            let said = members(json!({"id": line.id, "text": line.text, "to": line.to}));
            let mut record = members(json!({ "run": run }));
            record.extend(said.clone());
            record.extend(members(json!({"by": by.name, "client": by.client})));
            state.records("unsaid", Value::Object(record));
            state.snap_waiting();
            drop(state);
            if line.back {
                // Those behind it have been tried in no turn that is going.
                self.hands_over();
            }
            return Ok(said);
        }
        let claimed =
            state.claimed_lines.contains(id) || state.given.iter().any(|one| one.line.id == id);
        Err(No::new(if claimed {
            "that line has already been claimed by a turn".to_owned()
        } else {
            format!("no waiting line matches {id}")
        }))
    }

    /// Puts the oldest line for each target into its turn, one per agent each time it is asked:
    /// a word its agent refuses is tried again when something next moves rather than at once.
    pub(super) fn hands_over(self: &Arc<Self>) {
        let mut handed = Vec::new();
        loop {
            let mut state = lock(&self.state);
            let Some(run) = state.current else { return };
            let Some((id, session)) = state.picks(&mut handed) else {
                return;
            };
            let given = state.given.last().map(|one| one.line.text.clone());
            drop(state);
            let (host, text) = (self.clone(), given.unwrap_or_default());
            tokio::spawn(async move {
                let went = session.interject(&text).await;
                let went = went.map_or_else(Went::from, |()| Went::Written);
                let again = lock(&host.state).settles(run, &id, went);
                if let Some(again) = again {
                    if !again.is_zero() {
                        tokio::time::sleep(again).await;
                        if !lock(&host.state).is_due(&id) {
                            return;
                        }
                    }
                    host.hands_over();
                }
            });
        }
    }

    /// Has what was held back until then looked at again.
    pub(super) fn looks_again(self: &Arc<Self>, until: Instant) {
        let host = self.clone();
        tokio::spawn(async move {
            tokio::time::sleep_until(until).await;
            {
                let mut state = lock(&host.state);
                state.listened();
                state.wakes();
            }
            host.hands_over();
        });
    }

    /// Waits until a session's turn may begin, and has it begin before a rewind can. Answers what
    /// it folds into its prompt, where it `takes` any: the oldest line for it, or none. Where the
    /// person has just answered what to say next, which this turn is already about, none said to
    /// the run at large: each of those waits to be a turn of its own.
    pub(super) async fn may_begin(
        self: &Arc<Self>,
        number: u64,
        session: &Arc<dyn AgentSession>,
        takes: bool,
    ) -> Vec<String> {
        let at = session.placement().map(|at| Machine::of(&at));
        let (mut spoke, whose) = {
            let mut state = lock(&self.state);
            let whose = state.whose(number, session).filter(|_| takes);
            (state.spoke.subscribe(), whose)
        };
        let mut waits = None;
        loop {
            let (until, fewer) = {
                let mut state = lock(&self.state);
                let held = at
                    .as_ref()
                    .and_then(|at| state.holds.until(at, Some(number)));
                // Taken as it begins alone: a line taken by one that still waits would be nobody's.
                let words = match &whose {
                    _ if held.is_some() => None,
                    Some(whose) => state.words_for(number, whose),
                    None => Some(Vec::new()),
                };
                if let Some(words) = words {
                    if let Some(seat) = state.seat(number, session) {
                        seat.working = true;
                    }
                    return words;
                }
                let fewer = whose.as_ref().is_some_and(|whose| {
                    let fewer = state.waits(whose);
                    waits.get_or_insert_with(|| Folding(self, whose));
                    fewer
                });
                (held, fewer)
            };
            if fewer {
                self.hands_over();
            }
            let spoken = spoke.changed();
            match until {
                Some(until) => drop(tokio::time::timeout_at(until, spoken).await),
                None => drop(spoken.await),
            }
        }
    }

    /// Says the lines in the prompt of a session's turn are in front of its agent now.
    pub(super) fn folded(self: &Arc<Self>, number: u64, session: &Arc<dyn AgentSession>) {
        {
            let mut state = lock(&self.state);
            let Some((agent, key)) = state.whose(number, session) else {
                return;
            };
            let folded = state.takes_folded(number, &key);
            let waits = |one: &Line| is_for(&one.to, &agent, &key);
            if folded.is_empty() && !state.is_early(waits) {
                // Nothing waited for this, and a line it refused would be put to it again.
                return;
            }
            for line in folded {
                state.taken(number, line, &key);
            }
        }
        // The next said to it may be put into the turn now.
        self.hands_over();
    }
}
