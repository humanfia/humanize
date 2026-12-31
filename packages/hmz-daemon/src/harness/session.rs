//! One session with an agent: its turns, each from what brackets it to what it answers.

use std::collections::HashSet;
use std::path::Path;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use crate::wire::flow::{Moment, Verdict};
use crate::wire::harness::{
    Charge, ErrorKind, Event, EventKind, Kept, NativeCommand, Nothing, Refusal, SessionFenceParams,
    SessionFenceResult, SessionKeepParams, SessionNativesParams, SessionNativesResult,
    TurnSteerParams, method,
};
use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::driver::Driver;
use super::meter::{Meter, afford, spent};
use super::plan::Who;
use super::seat::{CLOSING, From, Seat, session_error};
use super::turn::Flight;
use super::{answers, hooks};
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Answer, Opening, Said, TurnRequest};
use crate::seam::env::Placement;
use crate::seam::money::{Usage, UsageSink};
use crate::seam::reach::Picked;
use crate::session::lock;

/// How long a turn that was interrupted has to be answered before its conversation is ended.
const HEEDING: Duration = Duration::from_secs(1);

struct State {
    /// The conversations it was had in: its agent's own, and one at each route a turn went on to.
    seats: Vec<Arc<Seat>>,
    /// The one that answered last, which is what the session is now.
    current: Arc<Seat>,
    /// The route a fork of a conversation had elsewhere is walked from, until it answers.
    carried: Option<String>,
    placement: Placement,
    flight: Option<Arc<Flight>>,
    /// The turns asked for that wait for it to be answered.
    waiting: Vec<Arc<Flight>>,
    /// What the agent said in the round going.
    sofar: Vec<String>,
    /// Whether the driver has said by itself that the round going was cut off.
    told_cut: bool,
    /// What was said of its fence where it works, which every route of it is held by.
    fenced: HashSet<String>,
    turns: u64,
    started: bool,
    closed: bool,
    /// Whether it is past its last hook, the one of its end.
    ended: bool,
}

pub(super) struct Talk {
    me: Weak<Talk>,
    pub who: Arc<Who>,
    pub opening: Opening,
    pub meter: Meter,
    /// Where its turns landed, which the next is walked by.
    pub picked: Picked,
    id: String,
    /// Held by the turn going, for as long as its driver has not answered it.
    pub turning: Arc<tokio::sync::Mutex<()>>,
    state: Mutex<State>,
}

/// What a round cut off is said as, before why.
const CUT_OFF: &str = "turn cut off: ";
/// What one is said as while it is being cut off.
const CUTTING: &str = "cutting the turn off: ";
/// Why it is, as a driver says it that was told to stop and not what for.
const TOLD_TO: &str = "interrupted";
/// What a driver begins with what a fence of a session takes away with, whichever it is.
const FENCED: &str = "Landlock ";

/// Interrupts a turn whoever asked for it no longer waits for.
struct Waits(Arc<Flight>);

impl Drop for Waits {
    fn drop(&mut self) {
        if !self.0.is_done() {
            self.0.abandons();
        }
    }
}

/// Ends a task with what it was for.
struct Until(tokio::task::JoinHandle<()>);

impl Drop for Until {
    fn drop(&mut self) {
        self.0.abort();
    }
}

fn interrupted() -> Failure {
    Failure::new(ErrorKind::Cancelled.as_str(), "the turn was interrupted")
}

impl Talk {
    /// A session with an agent that has begun nothing, going on from what `opening` names; `of`
    /// is the conversation it is a fork of, and where its turns landed.
    pub fn new(who: Arc<Who>, mut opening: Opening, of: Option<(Arc<Seat>, Picked)>) -> Arc<Self> {
        opening.fork_of = None;
        // One that went on elsewhere is walked as its parent's next turn would be.
        let picked = Picked::default();
        if let Some((_, was)) = of.as_ref().filter(|(of, _)| !who.has(of)) {
            lock(&picked.0).clone_from(&lock(&was.0));
        }
        let of = of.map(|one| one.0);
        let kept = opening.carry_on.take();
        Arc::new_cyclic(|me: &Weak<Self>| {
            let (here, elsewhere) = match of {
                Some(of) if who.has(&of) => (Some(of), None),
                of => (None, of),
            };
            let from = kept.map_or(From::Nothing, From::Kept);
            let from = here.map_or(from, From::fork);
            let own = Seat::new(who.own.clone(), who.own.effort.clone(), from, me.clone());
            let mut seats = vec![own.clone()];
            let (mut current, mut carried) = (own, None);
            if let Some(of) = elsewhere {
                carried = Some(answers::spelled(&of.plan.route()));
                let (plan, (_, effort)) = (of.plan.clone(), of.runs_at());
                // Its account may be gone by now, which the other goes on as.
                who.takes(&plan);
                current = Seat::new(plan, effort, From::fork(of), me.clone());
                seats.push(current.clone());
            }
            Self {
                me: me.clone(),
                picked,
                meter: Meter::new(who.harnesses.means.clock.clone(), who.prices()),
                id: uuid::Uuid::new_v4().simple().to_string(),
                turning: Arc::default(),
                state: Mutex::new(State {
                    seats,
                    current,
                    carried,
                    placement: opening.placement.clone(),
                    flight: None,
                    waiting: Vec::new(),
                    sofar: Vec::new(),
                    told_cut: false,
                    fenced: HashSet::new(),
                    turns: 0,
                    started: false,
                    closed: false,
                    ended: false,
                }),
                who,
                opening,
            }
        })
    }

    pub fn weak(&self) -> Weak<Self> {
        self.me.clone()
    }

    pub fn me(&self) -> Arc<dyn AgentSession> {
        self.me.upgrade().expect("called through what holds it")
    }

    pub fn says(&self, said: &Said) {
        self.opening.watch.said(&self.me(), said);
    }

    /// Tells a line its CLI wrote to its standard error, with no credential in it any more.
    pub fn wrote(&self, line: &str) {
        self.opening.watch.wrote(&self.me(), line);
    }

    pub fn tells(&self, kind: &str, text: impl Into<String>) {
        self.says(&Said {
            kind: kind.into(),
            text: text.into(),
            ..Said::default()
        });
    }

    /// Notes that an agent has the prompt of the round going, by what was heard of an attempt or
    /// of its conversation. It is said once.
    pub fn given(&self, turn_id: Option<&str>) {
        if self.flight().is_some_and(|flight| flight.hears(turn_id)) {
            self.opening.watch.given(&self.me());
        }
    }

    /// Says a step of a recovery to whoever follows it.
    pub fn narrates(&self, text: impl Into<String>) {
        self.tells("notice", text);
    }

    /// Whether what a fence of it takes away was not said yet, which it is from now on.
    fn is_news(&self, text: &str) -> bool {
        lock(&self.state).fenced.insert(text.to_owned())
    }

    /// Says what a fence of it takes away, once.
    pub fn warns(&self, text: String) {
        if self.is_news(&text) {
            self.narrates(text);
        }
    }

    /// Says that the round going was cut off, once: a driver on Humanize's own Python engine has
    /// said so by itself.
    pub fn cut_off(&self, why: &str) {
        if !lock(&self.state).told_cut {
            self.narrates(format!("{CUT_OFF}{why}"));
        }
    }

    pub fn is_closed(&self) -> bool {
        lock(&self.state).closed
    }

    pub fn has_ended(&self) -> bool {
        lock(&self.state).ended
    }

    fn open(&self) -> Result<(), Failure> {
        if self.is_closed() {
            return Err(session_error("the session is closed"));
        }
        Ok(())
    }

    pub fn current(&self) -> Arc<Seat> {
        lock(&self.state).current.clone()
    }

    pub fn placement(&self) -> Placement {
        lock(&self.state).placement.clone()
    }

    pub fn sessions(&self) -> &Path {
        &self.opening.sessions
    }

    pub fn flight(&self) -> Option<Arc<Flight>> {
        lock(&self.state).flight.clone()
    }

    /// The turn a word or an interruption is for: the one in flight, or the next where that one is
    /// ending already.
    fn meant(&self) -> Option<Arc<Flight>> {
        let state = lock(&self.state);
        let mut all = state.flight.iter().chain(&state.waiting);
        all.find(|one| !one.is_ending()).cloned()
    }

    /// Takes no more words for the turn in flight, and holds it no longer.
    fn lands(&self, flight: &Flight) {
        flight.ends();
        lock(&self.state).flight = None;
    }

    /// The nous its next turn is walked from.
    pub fn root(&self) -> String {
        let carried = lock(&self.state).carried.clone();
        carried.unwrap_or_else(|| self.who.root.clone())
    }

    /// The conversations it was had in.
    pub fn seats(&self) -> Vec<Arc<Seat>> {
        lock(&self.state).seats.clone()
    }

    /// Holds a conversation opened at a route, for as long as the session is.
    pub fn holds(&self, seat: &Arc<Seat>) {
        lock(&self.state).seats.push(seat.clone());
    }

    /// Notes which conversation answered: what the session is from here on.
    pub fn answered(&self, at: &Arc<Seat>) {
        let mut state = lock(&self.state);
        state.current = at.clone();
        state.carried = None;
    }

    /// Whether this is its first turn; it has begun from now on.
    pub fn starts(&self) -> bool {
        !std::mem::replace(&mut lock(&self.state).started, true)
    }

    /// What the agent said in the round going, up to now.
    pub fn sofar(&self) -> String {
        lock(&self.state).sofar.join("\n").trim().to_owned()
    }

    pub fn unsays(&self) {
        let mut state = lock(&self.state);
        state.sofar.clear();
        state.told_cut = false;
    }

    /// The id of an attempt no other has.
    pub fn numbers(&self) -> String {
        let mut state = lock(&self.state);
        state.turns += 1;
        format!("{}-{}", self.id, state.turns)
    }

    /// A notice of a driver's, saying why a round was cut off here where that was what it was.
    fn reasoned(&self, said: &mut String) {
        for one in [CUTTING, CUT_OFF] {
            if said.strip_prefix(one) == Some(TOLD_TO)
                && let Some(why) = self.flight().and_then(|flight| flight.why())
            {
                *said = format!("{one}{why}");
            }
        }
        if said.starts_with(CUT_OFF) {
            lock(&self.state).told_cut = true;
        }
    }

    pub fn heard(&self, mut event: Event) {
        if event.kind == EventKind::Text {
            lock(&self.state).sofar.push(event.text.clone());
        }
        if event.kind == EventKind::Notice {
            self.reasoned(&mut event.text);
            if event.text.starts_with(FENCED) && !self.is_news(&event.text) {
                return;
            }
        } else {
            self.given(Some(&event.turn_id));
        }
        self.says(&Said {
            kind: event.kind.as_str().to_owned(),
            text: event.text,
            whose: event.whose.unwrap_or_default(),
            ..Said::default()
        });
    }

    pub fn charged(&self, charge: Charge) {
        // Most drivers say as an attempt opens that what it spends is not known.
        if spent(&charge) {
            self.given(Some(&charge.turn_id));
        } else if let Some(flight) = self.flight() {
            flight.charges(&charge.turn_id);
        }
        if self.meter.charged(charge).is_some()
            && let Some(flight) = self.flight()
        {
            flight.spends();
        }
    }

    /// Fires a moment that brackets a turn, unless the session is past its last hook or nobody
    /// waits for the turn any more. What its hook fails with, the turn does, and the moment goes
    /// on as if none were hung there.
    pub async fn fires(&self, flight: &Flight, moment: Moment) -> Result<Option<Verdict>, Failure> {
        if self.has_ended() {
            return Err(interrupted());
        }
        let verdict = tokio::select! {
            verdict = hooks::fires(&self.opening.hooks, self.me(), moment) => verdict,
            () = flight.abandoned() => return Err(interrupted()),
        };
        Ok(verdict.unwrap_or_else(|why| {
            flight.fails(why);
            None
        }))
    }

    /// Takes one turn to its end, on a task of its own.
    async fn takes(
        self: Arc<Self>,
        flight: Arc<Flight>,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
    ) -> Result<Answer, Failure> {
        let _turning = self.turning.clone().lock_owned().await;
        {
            let mut state = lock(&self.state);
            state.waiting.retain(|one| !Arc::ptr_eq(one, &flight));
            state.flight = Some(flight.clone());
        }
        let now = self.who.harnesses.means.clock.now();
        let ready = self.open().and_then(|()| {
            if flight.is_interrupted() {
                return Err(interrupted());
            }
            afford(&request.limits, now)
        });
        if let Err(why) = ready {
            self.lands(&flight);
            return Err(why);
        }
        self.meter.begin(sink, request.limits);
        let limits = &request.limits;
        let hard = limits.deadline.filter(|_| !limits.deadline_graceful);
        let _until = hard.map(|deadline| {
            let (talk, flight) = (self.clone(), flight.clone());
            Until(tokio::spawn(async move {
                let clock = &talk.who.harnesses.means.clock;
                clock.sleep(deadline - clock.now()).await;
                if talk.meter.expires() {
                    flight.spends();
                }
            }))
        });
        let asked = |why| Failure {
            asked: flight.is_asked(),
            ..why
        };
        let said = self.rounds(&flight, &request).await.map_err(asked);
        self.lands(&flight);
        let over = self.meter.ends();
        if let Some(why) = flight.answers() {
            return Err(asked(why));
        }
        over?;
        if flight.is_interrupted() {
            return Err(interrupted());
        }
        // One to a schema too: whoever asked for it reads the value out of it.
        said.map(Answer::Text)
    }

    fn steerable(&self) -> Result<(), Failure> {
        self.open()?;
        let own = &self.who.own;
        if own.capabilities().contains("steering") {
            return Ok(());
        }
        let why = format!("{} cannot be steered", own.id());
        Err(Failure::new(ErrorKind::UnsupportedOperation.as_str(), why))
    }

    /// Puts words into what the CLI is taking now.
    async fn puts(&self, flight: &Flight, text: &str) -> Result<(), Failure> {
        let Some(running) = flight.running() else {
            let why = session_error("the turn is between two of its rounds");
            return Err(why.with("refusal", json!(Refusal::BetweenTurns)));
        };
        let asked = TurnSteerParams {
            session_id: running.live.id,
            turn_id: running.turn_id,
            text: text.to_owned(),
        };
        let driving = running.live.driving;
        let done = driving.call::<Nothing>(method::TURN_STEER, &asked).await;
        done.map(drop)
    }
}

fn no_turn() -> Failure {
    let why = session_error("no turn is in flight to steer");
    why.with("refusal", json!(Refusal::NoTurn))
}

#[async_trait]
impl AgentSession for Talk {
    fn id(&self) -> Option<String> {
        self.current().ident()
    }

    fn usage(&self) -> Usage {
        self.meter.usage()
    }

    async fn turn(
        &self,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
    ) -> Result<Answer, Failure> {
        let me = self.me.upgrade().expect("called through what holds it");
        let flight = Arc::new(Flight::default());
        // From here on, so that what is said or stopped before it begins is said to it.
        lock(&self.state).waiting.push(flight.clone());
        let _waits = Waits(flight.clone());
        // Apart from whoever waits for it: one that stops waiting leaves it to be interrupted and
        // answered, before which the driver takes no other.
        let taken = tokio::spawn(me.takes(flight, request, sink));
        taken.await.unwrap_or_else(|why| {
            let why = Failure::unanswered(&why);
            let message = format!("The turn was lost: {why}");
            Err(Failure { message, ..why })
        })
    }

    async fn steer(&self, text: &str, queued: bool) -> Result<(), Failure> {
        self.steerable()?;
        let flight = self.meant().ok_or_else(no_turn)?;
        let gone = || {
            let why = session_error("the turn ended before it could be steered");
            why.with("refusal", json!(Refusal::NoTurn))
        };
        if queued && flight.running().is_some() && self.puts(&flight, text).await.is_ok() {
            return Ok(());
        }
        // The CLI has no turn of its own to put it into: the turn goes on with it as the next.
        flight.steers(text, !queued).then_some(()).ok_or_else(gone)
    }

    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steerable()?;
        let flight = self.meant().ok_or_else(no_turn)?;
        self.puts(&flight, text).await
    }

    async fn keep(&self, sessions: &Path) -> Result<Kept, Failure> {
        // Also of a turn nobody waits for any more, until its driver has answered it.
        let _turning = self.turning.lock().await;
        self.open()?;
        let seat = self.current();
        if seat.ident().is_none() {
            let harness = seat.plan.id();
            let why = format!("{harness}: the session has not been named yet");
            return Err(session_error(why));
        }
        let live = seat.opens().await?;
        let asked = SessionKeepParams {
            session_id: live.id,
            sessions: super::said(sessions),
        };
        let kept = live.driving.call(method::SESSION_KEEP, &asked).await;
        kept.map(|kept: Kept| Kept {
            harness: seat.plan.id().to_owned(),
            ..kept
        })
    }

    async fn relocate(&self, placement: Placement) -> Result<bool, Failure> {
        let _turning = self.turning.lock().await;
        self.open()?;
        if self.placement().wire == placement.wire {
            return Ok(false);
        }
        let current = self.current();
        let renamed = current.moves(&placement).await?;
        let others = {
            let mut state = lock(&self.state);
            state.placement = placement;
            state.fenced.clear();
            state.seats.clone()
        };
        // Where it was had elsewhere it goes on from nothing there: only this one moved.
        for one in others.iter().filter(|one| !Arc::ptr_eq(one, &current)) {
            one.close().await;
            one.forgets();
        }
        Ok(renamed)
    }

    fn placement(&self) -> Option<Placement> {
        Some(self.placement())
    }

    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        let live = self.current().opens().await?;
        let asked = SessionNativesParams {
            session_id: live.id,
        };
        let said = live.driving.call(method::SESSION_NATIVES, &asked).await;
        said.map(|said: SessionNativesResult| said.commands)
    }

    fn runs_at(&self) -> (String, String) {
        self.current().runs_at()
    }

    fn set_to(&self) -> String {
        self.seats()[0].runs_at().0
    }

    fn forks(&self) -> bool {
        self.current().forks()
    }

    fn copies(&self, name: &str) -> Arc<dyn AgentDriver> {
        // Its agent's own, wherever it answers now.
        let own = lock(&self.state).seats[0].runs_at();
        Arc::new(Driver::of(self.who.copied(name, own)))
    }

    async fn fence(&self) -> Result<Option<Map<String, Value>>, Failure> {
        let live = self.current().opens().await?;
        if live.driving.starts() {
            return Ok(live.driving.fence(&live.id).await?);
        }
        let asked = SessionFenceParams {
            session_id: live.id,
        };
        let said = live.driving.call(method::SESSION_FENCE, &asked).await?;
        let said: SessionFenceResult = said;
        Ok(said.fence)
    }

    fn interrupt(&self) {
        if let Some(flight) = self.meant() {
            flight.interrupts();
        }
    }

    async fn rests(&self) {
        let mut within = CLOSING;
        {
            let state = lock(&self.state);
            for one in state.flight.iter().chain(&state.waiting) {
                one.interrupts();
                // One that takes no notice is ended with what has it.
                within = HEEDING;
            }
        }
        // After whatever keeps the conversation now, and before what is yet to.
        let _turning = tokio::time::timeout(within, self.turning.lock()).await;
        for one in self.seats() {
            one.close().await;
        }
    }

    async fn close(&self) {
        let started = {
            let mut state = lock(&self.state);
            if std::mem::replace(&mut state.closed, true) {
                return;
            }
            for one in state.flight.iter().chain(&state.waiting) {
                one.interrupts();
            }
            state.started
        };
        if started {
            let end = hooks::fires(&self.opening.hooks, self.me(), Moment::SessionEnd {});
            if let Err(why) = end.await {
                hooks::astray(&why);
            }
        }
        lock(&self.state).ended = true;
        for one in self.seats() {
            one.close().await;
        }
        // The turn in flight has been answered by now, and says it ends before the session does.
        let _ = tokio::time::timeout(CLOSING, self.turning.lock()).await;
        self.opening.watch.closed(&self.me());
    }
}
