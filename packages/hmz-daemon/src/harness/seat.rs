//! One conversation at one route, in whichever process of its harness driver serves it now.

use std::path::Path;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::harness::{
    self, Charge, ErrorKind, Event, GivenSkill, HarnessAt, Holder, HolderKind, HookInvokeParams,
    Kept, Nothing, SessionCloseParams, SessionMoveParams, SessionMoveResult, SessionOpenParams,
    SessionRecordParams, ToolInvokeParams, ToolInvokeResult, TurnProcess, TurnResult,
    TurnStartParams, Verdict, method,
};
use serde_json::{Map, Value, json};

use super::plan::Plan;
use super::process::Route;
use super::session::Talk;
use super::turn::{Flight, Running};
use super::{fence, hooks, said, tools};
use crate::plugins::drivers::Using;
use crate::seam::Failure;
use crate::seam::env::Placement;
use crate::seam::failure::Lost;
use crate::seam::record::SessionLine;
use crate::session::lock;

/// How long a turn given up is waited for to stop, before its driver is taken for hung.
const STOPPING: Duration = Duration::from_secs(60);
/// How long closing a session may take.
pub(super) const CLOSING: Duration = Duration::from_secs(30);

/// What a conversation goes on from, before its CLI has named it.
pub(super) enum From {
    Nothing,
    /// The conversation of another session of the same agent, as it stood once it had been asked
    /// for that many turns.
    Fork(Arc<Seat>, u64),
    Kept(Kept),
}

/// Why nothing can be forked of a session.
const UNNAMED: &str = "the session to fork has taken no turn to carry on from";

/// What a session is asked to go on from, of what its harness has.
#[derive(Default)]
struct GoesOn {
    fork_of: Option<String>,
    carry_on: Option<Kept>,
    /// Whether that is its own conversation, gone on with in its place.
    regain: bool,
}

impl From {
    /// What a fork of a conversation goes on from: where its session is closed, what was kept.
    pub fn fork(of: Arc<Seat>) -> Self {
        let closed = of.talk.upgrade().filter(|one| one.is_closed());
        if let (Some(talk), Some(id)) = (closed, of.ident()) {
            return Self::Kept(of.kept(talk.sessions(), id));
        }
        let sent = lock(&of.state).sent;
        Self::Fork(of, sent)
    }
}

/// The session of a driver's process a conversation is had in.
#[derive(Clone)]
pub(super) struct Live {
    pub id: String,
    pub driving: Using,
}

impl Live {
    /// Closes it, and lets go of what its driver says of it only then.
    async fn closes(&self) {
        if !self.driving.is_closed() {
            let asked = SessionCloseParams {
                session_id: self.id.clone(),
            };
            let closed = self.driving.call::<Nothing>(method::SESSION_CLOSE, &asked);
            let _ = tokio::time::timeout(CLOSING, closed).await;
        }
        self.driving.unroutes(&self.id);
    }
}

struct State {
    live: Option<Live>,
    from: From,
    /// Whether the conversation was named in the process it is in now, which can fork it.
    named: bool,
    /// What the CLI calls the conversation, and what holds it.
    ident: Option<String>,
    holder: Option<Value>,
    /// What it was forked from, or "".
    parent: String,
    /// What the session it is had in now goes on from in a copy, or "": a conversation that one
    /// names is a fork of that, and one named after it is no fork of the one before.
    copies: String,
    model: String,
    effort: String,
    /// How many attempts of a turn it was asked for.
    sent: u64,
    /// Whether a turn landed in the conversation it is.
    landed: bool,
}

pub(super) struct Seat {
    me: Weak<Seat>,
    pub plan: Arc<Plan>,
    talk: Weak<Talk>,
    opening: tokio::sync::Mutex<()>,
    state: Mutex<State>,
}

/// A session being opened. Given up before it is answered, it may have come to be all the same, so
/// it is closed.
struct Opens(Option<Live>);

impl Drop for Opens {
    fn drop(&mut self) {
        if let Some(live) = self.0.take() {
            // With the runtime gone, so is the driver.
            if let Ok(runtime) = tokio::runtime::Handle::try_current() {
                runtime.spawn(async move { live.closes().await });
            }
        }
    }
}

pub(super) fn session_error(why: impl Into<String>) -> Failure {
    Failure::new(ErrorKind::SessionError.as_str(), why)
}

/// Whether a driver turned down a conversation it was to carry on, rather than failed at it.
fn refuses(why: &Failure) -> bool {
    let kinds = [ErrorKind::SessionError, ErrorKind::UnsupportedOperation];
    kinds.iter().any(|one| one.as_str() == why.kind)
}

fn closed() -> Failure {
    session_error("the session is closed")
}

/// What a driver refuses an agent with names it as it was told of it, by what the run calls it.
/// Whoever gave the agent knows it by its role and what they wrote for it, as `-a` spells both.
fn by_role(talk: &Talk, mut why: Failure) -> Failure {
    let (who, role) = (&talk.who, &talk.opening.role);
    let named = why.message.strip_prefix(&who.name);
    let rest = named.and_then(|rest| rest.strip_prefix('='));
    let Some(rest) = rest.filter(|_| !role.is_empty()) else {
        return why;
    };
    // One of several of a role is given as every other of it is.
    let role = role.split('[').next().unwrap_or_default();
    why.message = match rest.split_once(": ") {
        Some((_, said)) if who.written => format!("{role}={}: {said}", who.root),
        _ => format!("{role}={rest}"),
    };
    why
}

/// Where a session's harness runs, as its record says it, where its work or its harness is on
/// another machine: `env` on the machine of its work, `local` here, or the machine it was put on,
/// `<driver>[@<provider>]`. "" where neither is, and where only its driver knows which of the two
/// it took: it says nothing of that but by what holds the session.
pub(super) fn ran_at(work: &harness::Placement, holder: Option<&Holder>) -> String {
    let is_away = |at: &harness::Placement| at.anchor.is_some();
    let of = |at: &harness::Placement| {
        let anchor = at.anchor.as_ref().map(|one| one.target.clone());
        (at.driver.clone(), at.provider.clone(), anchor)
    };
    let is_same = |at: &harness::Placement| match (&work.machine_id, &at.machine_id) {
        (Some(one), Some(other)) => one == other && work.uid == at.uid,
        _ => of(work) == of(at),
    };
    let asked = work.harness.as_ref();
    let asked = asked.filter(|one| one.kind == HarnessAt::Env);
    let said = match asked.map(|one| one.on.as_deref()) {
        Some(Some(on)) if is_away(on) && !is_same(on) => {
            return match &*on.provider {
                "" => on.driver.clone(),
                provider => format!("{}@{provider}", on.driver),
            };
        }
        _ if !is_away(work) => "",
        Some(Some(on)) if !is_away(on) => "local",
        Some(_) => "env",
        // Its commands alone are fenced there: the harness is here.
        None if holder.is_some_and(|one| one.kind == HolderKind::Supervised) => "local",
        None => "",
    };
    said.to_owned()
}

impl Seat {
    /// A conversation at a route, at a rung; opened with whatever it is first asked.
    pub fn new(plan: Arc<Plan>, effort: String, from: From, talk: Weak<Talk>) -> Arc<Self> {
        let parent = match &from {
            From::Nothing => String::new(),
            From::Fork(of, _) => of.ident().unwrap_or_default(),
            From::Kept(kept) => kept.id.clone(),
        };
        let state = State {
            live: None,
            from,
            named: false,
            ident: None,
            holder: None,
            copies: parent.clone(),
            parent,
            model: plan.model.clone(),
            effort,
            sent: 0,
            landed: false,
        };
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            plan,
            talk,
            opening: tokio::sync::Mutex::default(),
            state: Mutex::new(state),
        })
    }

    pub fn ident(&self) -> Option<String> {
        lock(&self.state).ident.clone()
    }

    /// The conversation the next attempt goes on in, where that is known. Its CLI may have kept
    /// nothing of one no turn landed in, and begin anew; but one whose process is gone is given it.
    pub fn resumes(&self) -> Option<String> {
        let goes_on = self.live().is_none() || lock(&self.state).landed;
        self.ident().filter(|_| goes_on)
    }

    /// The conversation, as it is kept with others of its harness.
    fn kept(&self, sessions: &Path, id: String) -> Kept {
        let harness = self.plan.harness.clone();
        Kept {
            at: said(&sessions.join(&harness)),
            harness,
            id,
        }
    }

    pub fn runs_at(&self) -> (String, String) {
        let state = lock(&self.state);
        (state.model.clone(), state.effort.clone())
    }

    /// Where it is had now, where its process still runs.
    pub fn live(&self) -> Option<Live> {
        let live = lock(&self.state).live.clone();
        live.filter(|one| !one.driving.is_closed())
    }

    fn talk(&self) -> Result<Arc<Talk>, Failure> {
        self.talk.upgrade().ok_or_else(closed)
    }

    /// Whether it is a fork, with no turn of its own yet, of a conversation that has gone on.
    pub fn is_outrun(&self) -> bool {
        match &lock(&self.state).from {
            From::Fork(of, sent) => lock(&of.state).sent != *sent,
            _ => false,
        }
    }

    /// What a new session of a process goes on from: the conversation it had, however its process
    /// went, or what it was to begin with.
    fn goes_on(&self, driving: &Using) -> Result<GoesOn, Failure> {
        if self.is_outrun() {
            return Err(session_error(format!(
                "{}: the conversation this one was forked from has taken a turn since; fork it \
                 again to branch from where it is now",
                self.plan.id()
            )));
        }
        let talk = self.talk()?;
        let state = lock(&self.state);
        let none = GoesOn::default();
        if let Some(ident) = &state.ident {
            return Ok(GoesOn {
                carry_on: Some(self.kept(talk.sessions(), ident.clone())),
                regain: true,
                ..none
            });
        }
        match &state.from {
            From::Nothing => Ok(none),
            From::Kept(kept) => Ok(GoesOn {
                carry_on: Some(kept.clone()),
                ..none
            }),
            From::Fork(of, _) => {
                let (live, named) = {
                    let of = lock(&of.state);
                    (of.live.clone(), of.named)
                };
                let live = live.filter(|one| named && one.driving.is(driving));
                if let Some(live) = live {
                    return Ok(GoesOn {
                        fork_of: Some(live.id),
                        ..none
                    });
                }
                let ident = of.ident().ok_or_else(|| session_error(UNNAMED))?;
                Ok(GoesOn {
                    carry_on: Some(of.kept(talk.sessions(), ident)),
                    ..none
                })
            }
        }
    }

    /// Where its session works. A harness that starts no program is asked to run it nowhere: an
    /// agent whose own does was, whose turn it takes.
    fn placed(&self, mut at: harness::Placement) -> harness::Placement {
        if !self.plan.needs_environment()
            && let Some(harness) = &mut at.harness
        {
            (harness.kind, harness.on) = (HarnessAt::Auto, None);
        }
        at
    }

    /// Refuses a placement where nothing would hold it to its permission.
    fn held(&self, talk: &Talk, at: &harness::Placement) -> Result<(), Failure> {
        if !self.plan.needs_environment() {
            return Ok(());
        }
        fence::held(&self.plan.harness, &talk.opening.permission, at)
    }

    /// The session it is had in, opened where none is: in a new process, where the last is gone.
    pub async fn opens(&self) -> Result<Live, Failure> {
        let _opening = self.opening.lock().await;
        if let Some(live) = self.live() {
            return Ok(live);
        }
        self.leaves().await;
        let talk = self.talk()?;
        let opened = self.begins(&talk, talk.placement(), None).await;
        let lost = opened.as_ref().err().and_then(|why| why.lost.as_ref());
        let Some(lost) = lost.filter(|_| !std::ptr::eq(self, &*talk.current())) else {
            return opened;
        };
        // The talk goes on in the conversation of another route, and is not lost with this one,
        // which begins from nothing as at a route it never was at.
        let (harness, why) = (&self.plan.harness, &lost.why);
        talk.narrates(format!(
            "what was said to {harness} before could not be carried on ({why}); beginning anew there"
        ));
        self.forgets();
        self.begins(&talk, talk.placement(), None).await
    }

    /// Waits for the end of the process it was had in, or the one it is a fork of, where that is
    /// ending: what works on it there is not to go on beside another that carries it on.
    async fn leaves(&self) {
        let was = {
            let state = lock(&self.state);
            let of = match &state.from {
                From::Fork(of, _) if state.ident.is_none() => Some(of.clone()),
                _ => None,
            };
            of.map_or_else(|| state.live.clone(), |of| lock(&of.state).live.clone())
        };
        if let Some(was) = was.filter(|one| one.driving.is_closed()) {
            was.driving.ends().await;
        }
    }

    /// Has no process have the conversation it is a fork of open, where that was regained and has
    /// had no turn since: its session cannot be forked before, and only what none has is copied.
    async fn frees(&self) -> Result<(), Failure> {
        let of = match &lock(&self.state).from {
            From::Fork(of, _) => of.clone(),
            _ => return Ok(()),
        };
        let regained = {
            let of = lock(&of.state);
            of.live.is_some() && !of.named && of.ident.is_some()
        };
        if regained && self.ident().is_none() {
            let Some(talk) = of.talk.upgrade() else {
                return Ok(());
            };
            let Ok(_turning) = talk.turning.try_lock() else {
                return Err(session_error(UNNAMED));
            };
            of.close().await;
        }
        Ok(())
    }

    /// Opens a session for it to go on in: from what is said, or what it goes on from.
    async fn begins(
        &self,
        talk: &Talk,
        placement: Placement,
        from: Option<GoesOn>,
    ) -> Result<Live, Failure> {
        if talk.is_closed() {
            return Err(closed());
        }
        let placement = placement.wire;
        self.held(talk, &placement)?;
        let who = &talk.who;
        self.frees().await?;
        let driving = who.harnesses.driving(&self.plan.plugin).await?;
        let from = from.map_or_else(|| self.goes_on(&driving), Ok)?;
        let opening = &talk.opening;
        let (model, effort) = self.runs_at();
        let (tools, clis) = tools::offers(&opening.tools);
        let skills = opening.skills.iter().map(|one| GivenSkill {
            name: one.name.clone(),
            at: said(&one.at),
        });
        let id = uuid::Uuid::new_v4().simple().to_string();
        let asked = SessionOpenParams {
            session_id: id.clone(),
            agent: who.agent(&self.plan, &model, &effort, opening.memory.as_deref())?,
            placement: self.placed(placement),
            permission: opening.permission.clone(),
            skills: skills.collect(),
            hooks: hooks::hung(&opening.hooks, &self.plan.capabilities()),
            tools,
            clis,
            sessions: super::kept(talk.sessions()).map(said),
            prices: match who.prices().map(|one| one.sheet()) {
                Some(Value::Object(sheet)) => sheet,
                _ => Map::new(),
            },
            fork_of: from.fork_of,
            carry_on: from.carry_on,
            regain: from.regain.then_some(true),
        };
        // Before it is asked for: what the driver says of it may come ahead of the answer.
        let route: Weak<dyn Route> = self.me.clone();
        driving.routes(&id, route);
        let live = Live {
            id,
            driving: driving.clone(),
        };
        {
            let mut state = lock(&self.state);
            state.copies = match &state.ident {
                Some(_) if asked.regain.is_some() => String::new(),
                had => had.as_ref().unwrap_or(&state.parent).clone(),
            };
        }
        let mut opens = Opens(Some(live.clone()));
        let opened = driving.call::<Nothing>(method::SESSION_OPEN, &asked).await;
        opens.0 = None;
        if let Err(why) = opened {
            driving.unroutes(&live.id);
            let mut why = by_role(talk, why);
            if asked.carry_on.is_some() && refuses(&why) {
                why.lost = Some(Box::new(Lost {
                    why: why.message.clone(),
                    ..Lost::default()
                }));
            }
            return Err(why);
        }
        {
            let mut state = lock(&self.state);
            state.live = Some(live.clone());
            state.named = false;
        }
        if talk.is_closed() {
            // Closed meanwhile, which found none to close here.
            self.close().await;
            return Err(closed());
        }
        Ok(live)
    }

    /// Sends one attempt of a turn, until it lands, fails or is cut off, which it is answered by
    /// the driver all the same.
    pub async fn attempts(
        &self,
        flight: &Flight,
        turn_id: &str,
        asked: TurnStartParams,
    ) -> Result<TurnResult, Failure> {
        let cut = flight.cut();
        let gone = || Failure::new(ErrorKind::Cancelled.as_str(), "The turn was cut off.");
        let live = tokio::select! {
            live = self.opens() => live?,
            () = cut.cancelled() => return Err(gone()),
        };
        let talk = self.talk()?;
        let asked = TurnStartParams {
            session_id: live.id.clone(),
            ..asked
        };
        talk.meter.opens(turn_id);
        flight.attempts(turn_id);
        let driving = &live.driving;
        // Before it is asked for: what an agent says at once may be answered with words for it.
        flight.runs(Some(Running {
            live: live.clone(),
            turn_id: turn_id.to_owned(),
        }));
        let mut asked = match driving.ask(method::TURN_START, &asked).await {
            Ok(asked) => asked,
            Err(why) => {
                flight.runs(None);
                return Err(by_role(&talk, why));
            }
        };
        flight.gives();
        lock(&self.state).sent += 1;
        let answered = tokio::select! {
            answered = driving.answer(&mut asked) => Some(answered),
            () = cut.cancelled() => None,
        };
        let answered: Result<TurnResult, Failure> = match answered {
            Some(answered) => answered,
            None => {
                asked.cancel();
                let answered = driving.answer(&mut asked);
                match tokio::time::timeout(STOPPING, answered).await {
                    Ok(answered) => answered,
                    Err(_) => {
                        // Nothing else of its process can be trusted to answer either.
                        driving.ends().await;
                        talk.meter.unknown(turn_id);
                        let why = "The turn did not stop, and its driver was killed.";
                        Err(Failure::new(ErrorKind::HarnessKilled.as_str(), why))
                    }
                }
            }
        };
        flight.runs(None);
        match &answered {
            Ok(landed) => {
                let mut state = lock(&self.state);
                state.model.clone_from(&landed.model);
                state.effort.clone_from(&landed.effort);
                state.named = true;
                state.landed = true;
            }
            Err(why) if why.kind == ErrorKind::HarnessDropped.as_str() && driving.is_closed() => {
                talk.meter.unknown(turn_id);
            }
            Err(_) => {}
        }
        answered.map_err(|why| by_role(&talk, why))
    }

    /// Has it work somewhere else from its next turn on, and says whether it was renamed for it.
    pub async fn moves(&self, placement: &Placement) -> Result<bool, Failure> {
        self.held(&*self.talk()?, &placement.wire)?;
        let had = {
            let state = lock(&self.state);
            let live = state.live.as_ref();
            let turned = state.named && live.is_some_and(|one| !one.driving.is_closed());
            state.ident.clone().filter(|_| !turned)
        };
        if let Some(had) = had {
            self.copies(had, placement).await?;
            return Ok(true);
        }
        let live = self.opens().await?;
        let asked = SessionMoveParams {
            session_id: live.id,
            placement: self.placed(placement.wire.clone()),
        };
        let moved = live.driving.call(method::SESSION_MOVE, &asked);
        let moved: SessionMoveResult = moved.await?;
        if moved.renamed {
            let talk = self.talk()?;
            let mut state = lock(&self.state);
            if let Some(was) = state.ident.take() {
                state.from = From::Kept(self.kept(talk.sessions(), was.clone()));
                state.copies.clone_from(&was);
                state.parent = was;
            }
            state.holder = None;
        }
        Ok(moved.renamed)
    }

    /// Has a conversation whose process is lost go on somewhere else, in a copy: its session, gone
    /// on with in its place, has had no turn that could be moved. Refused, it stays where it is.
    async fn copies(&self, had: String, placement: &Placement) -> Result<(), Failure> {
        let _opening = self.opening.lock().await;
        self.leaves().await;
        self.close().await;
        let talk = self.talk()?;
        let kept = self.kept(talk.sessions(), had.clone());
        let from = GoesOn {
            carry_on: Some(kept.clone()),
            ..GoesOn::default()
        };
        let opened = self.begins(&talk, placement.clone(), Some(from)).await;
        opened.map_err(|why| Failure { lost: None, ..why })?;
        let mut state = lock(&self.state);
        // Its driver may have named the copy already.
        if state.ident.take_if(|one| *one == had).is_some() {
            (state.from, state.parent, state.holder) = (From::Kept(kept), had, None);
        }
        Ok(())
    }

    /// Has it go on from nothing, as a conversation that never was.
    pub fn forgets(&self) {
        let mut state = lock(&self.state);
        state.from = From::Nothing;
        state.ident = None;
        state.holder = None;
        state.parent.clear();
        state.copies.clear();
        state.landed = false;
    }

    /// Ends its session. The conversation can still be gone on from.
    pub async fn close(&self) {
        let live = lock(&self.state).live.take();
        if let Some(live) = live {
            live.closes().await;
        }
    }
}

#[async_trait]
impl Route for Seat {
    fn said(&self, event: Event) {
        if let Some(talk) = self.talk.upgrade() {
            talk.heard(event);
        }
    }

    fn charged(&self, charge: Charge) {
        if let Some(talk) = self.talk.upgrade() {
            talk.charged(charge);
        }
    }

    fn hosted(&self, process: TurnProcess) {
        let flight = self.talk.upgrade().and_then(|talk| talk.flight());
        if let (Some(flight), Ok(pid)) = (flight, i32::try_from(process.pid)) {
            flight.hosts(&process.turn_id, pid);
        }
    }

    fn recorded(&self, record: SessionRecordParams) -> Result<(), Fault> {
        let internal = |why: String| ErrorKind::InternalError.fault(why);
        let talk = self.talk().map_err(|why| internal(why.message))?;
        let line = SessionLine {
            agent: talk.who.name.clone(),
            backend: self.plan.harness.clone(),
            provider: self.plan.provider.clone(),
            holder: record.holder.as_ref().map(|one| json!(one)),
            harness: ran_at(&talk.opening.placement.wire, record.holder.as_ref()),
            ident: record.conversation,
            ..SessionLine::default()
        };
        let (known, parent) = {
            let mut state = lock(&self.state);
            let known = state.ident.as_ref() == Some(&line.ident);
            let same = line.holder.is_none() || state.holder == line.holder;
            // What it goes on from was written down where it was had.
            if known && same || state.ident.is_none() && state.parent == line.ident {
                state.named |= known;
                return Ok(());
            }
            let parent = if known { &state.parent } else { &state.copies };
            (known, parent.clone())
        };
        let line = SessionLine { parent, ..line };
        let written = if known {
            talk.opening.record.held(&line)
        } else {
            talk.opening.record.session(&line)
        };
        written.map_err(|why| internal(why.to_string()))?;
        let mut state = lock(&self.state);
        state.ident = Some(line.ident);
        state.parent = line.parent;
        state.holder = line.holder.or(state.holder.take());
        state.named = true;
        state.from = From::Nothing;
        Ok(())
    }

    async fn hook(&self, asked: HookInvokeParams) -> Result<Verdict, Fault> {
        let talk = self.talk().map_err(|why| hooks::fault(&why))?;
        // One that comes after its turn is of no turn: nothing it answers stops the next.
        let flight = talk.flight().filter(|one| one.attempted(&asked.turn_id));
        let cut = || talk.is_closed() || flight.as_ref().is_some_and(|one| one.is_cut());
        let hung = &talk.opening.hooks;
        let able = self.plan.capabilities();
        let answered = hooks::answers(
            hung,
            &able,
            talk.clone(),
            &asked.moment,
            &cut,
            talk.has_ended(),
        )
        .await;
        answered.map_err(|why| {
            let fault = hooks::failed(&asked.moment, &why);
            let taken = flight.is_some_and(|one| one.fails(why.clone()));
            if !taken {
                hooks::astray(&why);
            }
            fault
        })
    }

    async fn tool(&self, asked: ToolInvokeParams) -> Result<ToolInvokeResult, Fault> {
        let talk = self.talk().map_err(|why| hooks::fault(&why))?;
        Ok(tools::calls(&talk.opening.tools, asked.call).await)
    }
}

/// Whether a placement is a directory of this machine, and not one there is.
pub(super) fn absent(placement: &Placement) -> Option<Failure> {
    let at = &placement.wire;
    let here = at.driver == "local" && at.anchor.is_none();
    if !here || Path::new(&at.workdir).is_dir() {
        return None;
    }
    let where_ = &at.workdir;
    let why = format!("{where_} is not a directory to open a session in");
    Some(session_error(why))
}
