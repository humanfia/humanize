//! One conversation at one route, in whichever process of its harness driver serves it now.

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, PoisonError, Weak};
use std::time::Duration;

use crate::wire::Fault;
use crate::wire::harness::{
    Charge, ErrorKind, Event, HarnessAt, HookInvokeParams, HookKind, Kept, Nothing, Printed,
    Profile, SessionCloseParams, SessionMoveParams, SessionMoveResult, SessionOpenParams,
    SessionRecordParams, ToolInvokeParams, ToolInvokeResult, TurnResult, TurnStartParams, Verdict,
    Whither, method,
};
use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::composing::Place;
use super::composing::session::Composer;
use super::landing::{self, Goes, Ran};
use super::plan::{Plan, Who};
use super::process::{Afar, Offers, Route, Turning};
use super::programs::HeldBy;
use super::session::Talk;
use super::turn::{Flight, Running};
use super::{crossing, driver, fence, hooks, keeping, said, tools, trusting, walk};
use crate::plugins::drivers::Using;
use crate::seam::Failure;
use crate::seam::agent::Admission;
use crate::seam::env::Placement;
use crate::seam::failure::Lost;
use crate::seam::record::SessionLine;
use crate::seam::spot::{Runtime, Spot};
use crate::session::lock;
use crate::store::bundle::Strikes;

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
    /// Where the CLI of the session it is a fork of runs, which its own is to run at.
    follows: Option<Place>,
}

impl From {
    /// What a fork of a conversation goes on from: where its session is closed, what was kept.
    pub fn fork(of: Arc<Seat>) -> Self {
        let closed = of.talk.upgrade().filter(|one| one.is_closed());
        if let (Some(talk), Some(id)) = (closed, of.ident()) {
            let home = lock(&of.state).home.clone();
            return Self::Kept(of.kept(talk.sessions(), home.as_deref(), id));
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
    /// Whether it carries a conversation on, and whether that is its own, gone on with in its
    /// place: such a one can be forked and moved before it has taken a turn.
    carries: bool,
    regains: bool,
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
        self.driving.leaves(&self.id).await;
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
    /// Whether it is a conversation that was moved, whose copy its CLI has not named yet.
    unnamed: bool,
    /// What holds the CLI that was started last for its session.
    held_by: Option<HeldBy>,
    /// What its fence takes away, until a turn is there to say it in.
    owed: Vec<String>,
    /// The own home of its CLI, where that keeps it, as a driver is to find it.
    home: Option<PathBuf>,
    /// Where its CLI was last put, where that was left to this.
    ran: Option<Ran>,
    /// What it was forked from, or "".
    parent: String,
    /// What the session it is had in now goes on from in a copy, or "": a conversation that one
    /// names is a fork of that, and one named after it is no fork of the one before.
    copies: String,
    model: String,
    effort: String,
    /// What composes the programs of its session, and where they run, once it is opened.
    composer: Option<Arc<Composer>>,
    /// How many attempts of a turn it was asked for.
    sent: u64,
    /// Whether a turn landed in the conversation it is.
    landed: bool,
}

impl State {
    /// What holds it by now, where this process knows.
    fn held(&self) -> Option<Value> {
        let by = self.held_by.as_ref()?;
        let before = self.holder.as_ref().and_then(|one| one["there"].as_array());
        let before = before.into_iter().flatten().filter_map(Value::as_str);
        Some(json!(
            by.now(&before.map(str::to_owned).collect::<Vec<_>>())
        ))
    }
}

pub(super) struct Seat {
    me: Weak<Seat>,
    pub plan: Arc<Plan>,
    talk: Weak<Talk>,
    opening: tokio::sync::Mutex<()>,
    state: Mutex<State>,
    /// What is struck out of what its CLI writes.
    strikes: Mutex<Arc<Strikes>>,
}

/// A session being opened. Given up before it is answered, it may have come to be all the same, so
/// it is closed.
struct Opens(Option<Live>);

impl Drop for Opens {
    fn drop(&mut self) {
        lets_go(self.0.take(), None);
    }
}

/// Closes a session nobody is left to close, and then what its programs were composed in.
fn lets_go(live: Option<Live>, composer: Option<Arc<Composer>>) {
    // With the runtime gone, so is the driver.
    if let (Some(live), Ok(runtime)) = (live, tokio::runtime::Handle::try_current()) {
        runtime.spawn(async move {
            live.closes().await;
            if let Some(composer) = composer {
                composer.leaves().await;
            }
        });
    }
}

/// What a seat had before it was had on another machine.
struct Was {
    live: Option<Live>,
    composer: Option<Arc<Composer>>,
    held_by: Option<HeldBy>,
    ran: Option<Ran>,
}

/// A seat that is being had on another machine. Refused or given up before it is, it is where it
/// was, in the session it had, and one that came to be there is closed.
struct Crossing<'a> {
    seat: &'a Seat,
    was: Option<Was>,
}

impl Drop for Crossing<'_> {
    fn drop(&mut self) {
        let Some(was) = self.was.take() else { return };
        let (had, mut state) = (
            was.live.as_ref().map(|one| one.id.clone()),
            lock(&self.seat.state),
        );
        let live = std::mem::replace(&mut state.live, was.live);
        let composer = std::mem::replace(&mut state.composer, was.composer);
        (state.held_by, state.ran) = (was.held_by, was.ran);
        drop(state);
        lets_go(live.filter(|one| Some(&one.id) != had.as_ref()), composer);
    }
}

/// One dropped while its session is open was closed by nobody: whoever asked for it may be gone
/// before it was given to them.
impl Drop for Seat {
    fn drop(&mut self) {
        let state = self.state.get_mut();
        let live = state.unwrap_or_else(PoisonError::into_inner).live.take();
        lets_go(live, None);
    }
}

pub(super) fn session_error(why: impl Into<String>) -> Failure {
    Failure::new(ErrorKind::SessionError.as_str(), why)
}

/// What a turn its driver sent nobody failed with, where that is for the conversation its session
/// goes on with: the driver says that there is none.
fn lost(mut why: Failure) -> Failure {
    let said = why.fields.shift_remove("lost");
    if said == Some(Value::Bool(true)) && why.kind == ErrorKind::SessionError.as_str() {
        why.lost = Some(Box::new(Lost {
            why: why.message.clone(),
            ..Lost::default()
        }));
    }
    why
}

fn closed() -> Failure {
    session_error("the session is closed")
}

fn by_role(talk: &Talk, why: Failure) -> Failure {
    given_as(&talk.who, &talk.opening.role, why)
}

/// What a driver refuses an agent with names it as it was told of it, by what the run calls it.
/// Whoever gave the agent knows it by its role and what they wrote for it, as `-a` spells both.
pub(super) fn given_as(who: &Who, role: &str, mut why: Failure) -> Failure {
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
/// `<driver>[@<provider>]`. Which of the first two, where that was left to this, is where it was
/// `put`. "" where neither is, and until it is known.
pub(super) fn ran_at(work: &Spot, put: Option<Ran>) -> String {
    let is_away = |at: &Spot| at.anchor.is_some();
    let of = |at: &Spot| {
        let anchor = at.anchor.as_ref().map(|one| one.target.clone());
        (at.driver.clone(), at.provider.clone(), anchor)
    };
    let is_same = |at: &Spot| match (&work.machine_id, &at.machine_id) {
        (Some(one), Some(other)) => one == other && work.uid == at.uid,
        _ => of(work) == of(at),
    };
    let asked = work.harness.as_ref();
    let asked = asked.filter(|one| one.kind == HarnessAt::Env);
    let ran = match asked.map(|one| one.on.as_deref()) {
        Some(Some(on)) if is_away(on) && !is_same(on) => {
            return match &*on.provider {
                "" => on.driver.clone(),
                provider => format!("{}@{provider}", on.driver),
            };
        }
        _ if !is_away(work) => "",
        Some(Some(on)) if !is_away(on) => "local",
        Some(_) => "env",
        None => put.map_or("", Ran::as_str),
    };
    ran.to_owned()
}

/// Where a session that goes on with its conversation is placed: its harness where it was `put`,
/// where that was left to this. What is found here says nothing of that, as
/// what a CLI logs on another machine is copied here, and its home may be seen from both.
fn settled(mut at: Spot, put: Option<Ran>) -> Spot {
    let asked = at.harness.as_ref();
    let is_left = at.anchor.is_some() && asked.is_none_or(|one| one.kind == HarnessAt::Auto);
    let Some(put) = put.filter(|_| is_left) else {
        return at;
    };
    at.harness = Some(Runtime {
        kind: HarnessAt::Env,
        on: (put == Ran::Here).then(|| Box::new(Spot::here("/"))),
        env_vars: at.harness.and_then(|one| one.env_vars),
    });
    at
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
            unnamed: false,
            held_by: None,
            owed: Vec::new(),
            home: None,
            ran: None,
            copies: parent.clone(),
            parent,
            model: plan.model.clone(),
            effort,
            composer: None,
            sent: 0,
            landed: false,
        };
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            plan,
            talk,
            opening: tokio::sync::Mutex::default(),
            state: Mutex::new(state),
            strikes: Mutex::default(),
        })
    }

    /// Whether its harness copies a conversation, by what its driver says of it where that has.
    pub fn forks(&self) -> bool {
        let talk = self.talk.upgrade();
        let info = talk.and_then(|talk| talk.who.harnesses.known(&self.plan.plugin));
        self.plan.forks() && info.is_none_or(|one| one.profile.forks == Some(true))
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

    /// The conversation, as it is kept with others of its harness: in the home of that, or else
    /// with those of its run.
    fn kept(&self, sessions: &Path, home: Option<&Path>, id: String) -> Kept {
        let harness = self.plan.harness.clone();
        Kept {
            at: home.map_or_else(|| said(&sessions.join(&harness)), said),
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
    /// `leaves` where a copy of its own goes on instead of that.
    fn goes_on(&self, driving: &Using, leaves: bool) -> Result<GoesOn, Failure> {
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
            // Its driver goes on in its place with one of its run alone, and looks for it itself.
            let home = state.home.as_deref().filter(|_| leaves);
            return Ok(GoesOn {
                carry_on: Some(self.kept(talk.sessions(), home, ident.clone())),
                regain: !leaves,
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
                let (live, named, home, follows) = {
                    let of = lock(&of.state);
                    let follows = of.composer.as_ref().map(|one| one.place);
                    (of.live.clone(), of.named, of.home.clone(), follows)
                };
                let has_had = |one: &Live| named || one.regains;
                let live = live.filter(|one| has_had(one) && one.driving.is(driving));
                if let Some(live) = live {
                    return Ok(GoesOn {
                        fork_of: Some(live.id),
                        follows,
                        ..none
                    });
                }
                let ident = of.ident().ok_or_else(|| session_error(UNNAMED))?;
                Ok(GoesOn {
                    carry_on: Some(of.kept(talk.sessions(), home.as_deref(), ident)),
                    ..none
                })
            }
        }
    }

    /// Where its session works. A harness that starts no program is asked to run it nowhere: an
    /// agent whose own does was, whose turn it takes.
    fn placed(&self, mut at: Spot) -> Spot {
        if !self.plan.needs_environment()
            && let Some(harness) = &mut at.harness
        {
            (harness.kind, harness.on) = (HarnessAt::Auto, None);
        }
        at
    }

    /// Refuses a placement where nothing would hold it to its permission.
    fn held(&self, talk: &Talk, at: &Spot) -> Result<(), Failure> {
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
        self.regains().await?;
        let talk = self.talk()?;
        let opened = self.begins(&talk, talk.placement(), false).await;
        let lost = opened.as_ref().err().and_then(|why| why.lost.as_ref());
        let Some(lost) = lost.filter(|_| !std::ptr::eq(self, &*talk.current())) else {
            return opened;
        };
        // The talk goes on in the conversation of another route, and is not lost with this one,
        // which begins from nothing as at a route it never was at.
        self.restarts(&talk, &lost.why).await;
        self.begins(&talk, talk.placement(), false).await
    }

    /// The same for a turn, which needs the directory it is to work in.
    pub async fn opens_to_work(&self) -> Result<Live, Failure> {
        let talk = self.talk()?;
        if self.live().is_none()
            && !talk.is_closed()
            && let Some(why) = absent(&talk.placement())
        {
            return Err(why);
        }
        self.opens().await
    }

    /// Has it go on from nothing where its conversation is lost, and says so.
    pub async fn restarts(&self, talk: &Talk, why: &str) {
        let harness = &self.plan.harness;
        talk.narrates(format!(
            "what was said to {harness} before could not be carried on ({why}); beginning anew there"
        ));
        self.close().await;
        self.forgets();
        if let Some(flight) = talk.flight() {
            flight.restarts(self);
        }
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

    /// Has the session of the conversation it is a fork of go on with that, where the process it was
    /// had in is gone: the driver cuts the fork from it, wherever the harness of the two runs.
    async fn regains(&self) -> Result<(), Failure> {
        let of = match &lock(&self.state) {
            state if state.ident.is_some() => return Ok(()),
            state => match &state.from {
                From::Fork(of, _) => of.clone(),
                _ => return Ok(()),
            },
        };
        // Where it had it is gone, it is opened there no more: the fork is of what was kept.
        let open = of.talk.upgrade().filter(|one| !one.is_closed());
        let is_open = open.is_some_and(|one| absent(&one.placement()).is_none());
        if !is_open || of.live().is_some() || of.ident().is_none() || self.is_outrun() {
            return Ok(());
        }
        // One of these may be a fork itself.
        Box::pin(of.opens()).await.map(drop)
    }

    /// Opens a session for it to go on in, from what it goes on from.
    /// `leaves` where it is a copy of its own conversation that does, somewhere else.
    async fn begins(
        &self,
        talk: &Talk,
        placement: Placement,
        leaves: bool,
    ) -> Result<Live, Failure> {
        if talk.is_closed() {
            return Err(closed());
        }
        // One that only has its own conversation again may be asked for that alone, and a turn is
        // refused before.
        let regains = !leaves && self.ident().is_some();
        if let Some(why) = absent(&placement).filter(|_| !regains) {
            return Err(why);
        }
        let placement = placement.spot;
        self.held(talk, &placement)?;
        let who = &talk.who;
        let driving = who.harnesses.driving(&self.plan.plugin).await?;
        if let Some(info) = who.harnesses.known(&self.plan.plugin) {
            // Before its driver says where the conversation is written down.
            let ran = ran_at(&placement, None);
            let looks = who
                .harnesses
                .looks(&info.profile, talk.sessions(), (&placement, &ran));
            looks.await;
        }
        let mut from = self.goes_on(&driving, leaves)?;
        let unkept = |one: &&mut Kept| !Path::new(&one.at).is_absolute();
        if let Some(kept) = from.carry_on.as_mut().filter(unkept)
            && let Some(profile) = who.profile(&self.plan).await
        {
            // No run keeps it, so it is where its CLI keeps its own.
            let home = keeping::own(&self.plan, &profile, &placement);
            kept.at = said(&keeping::found(&home, &placement, talk.sessions()));
        }
        let placement = match from.regain {
            true => settled(placement, lock(&self.state).ran),
            false => placement,
        };
        let placement = self.placed(placement);
        let opening = &talk.opening;
        let (model, effort) = self.runs_at();
        let agent = who.agent(&self.plan, &model, &effort, opening.memory.as_deref())?;
        let account = agent.account.as_ref();
        if let Some(env) = account.and_then(|one| one.env.as_ref()) {
            Arc::make_mut(&mut lock(&self.strikes)).learns(env.values());
        }
        {
            let mut state = lock(&self.state);
            state.copies = match &state.ident {
                Some(_) if from.regain => String::new(),
                had => had.as_ref().unwrap_or(&state.parent).clone(),
            };
            state.held_by = None;
        }
        self.stays_held(talk, &placement, (&model, &effort)).await?;
        let goes = Goes {
            carries: from.carry_on.is_some() && !from.regain,
            follows: from.follows,
        };
        let (tools, clis) = tools::offers(&opening.tools);
        let of = (&agent, &opening.permission);
        let mut composer = self.lands(talk, of, &placement, (&goes, false)).await?;
        let mut asked = SessionOpenParams {
            session_id: String::new(),
            agent: agent.clone(),
            placement: placement.told(),
            permission: opening.permission.clone(),
            skills: landing::given(opening),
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
            runs: composer.runs.clone(),
        };
        let mut unserved = false;
        let live = loop {
            self.works(composer.clone()).await?;
            match self.asks(&driving, &mut asked).await {
                Ok(live) => break live,
                Err(why) => {
                    if !unserved && landing::is_unserved(&composer, &placement, &why) {
                        unserved = true;
                        composer = self.lands(talk, of, &placement, (&goes, true)).await?;
                        asked.runs = composer.runs.clone();
                        continue;
                    }
                    let mut why = by_role(talk, why);
                    let regains = asked.regain.is_some();
                    if asked.carry_on.is_some() && self.loses(who, &why, regains).await {
                        why.lost = Some(Box::new(Lost {
                            why: why.message.clone(),
                            ..Lost::default()
                        }));
                    }
                    return Err(why);
                }
            }
        };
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

    /// Refuses a harness that starts no program, and so none that is refused its fence as it starts,
    /// where its driver does not say that it holds itself and this machine can fence nothing.
    async fn stays_held(&self, talk: &Talk, at: &Spot, runs: (&str, &str)) -> Result<(), Failure> {
        let permission = &talk.opening.permission;
        if self.plan.needs_environment() || !fence::holds(permission, Some(&at.workdir)) {
            return Ok(());
        }
        let here = at.anchor.is_none().then(|| at.workdir.clone().into());
        let asked = Admission {
            dirs: here.into_iter().collect(),
            probe: true,
            ..walk::plainly(permission.clone())
        };
        let said = walk::admits(&talk.who, &self.plan, runs, &asked).await;
        let said = said.map_err(|why| by_role(talk, why))?;
        match said.unheld.is_empty() {
            true => Ok(()),
            false => Err(Failure::new(
                ErrorKind::HarnessSandboxed.as_str(),
                said.unheld,
            )),
        }
    }

    /// What composes its programs now, None before it is opened.
    pub fn composer(&self) -> Option<Arc<Composer>> {
        lock(&self.state).composer.clone()
    }

    /// Asks its driver for a session, by an id that no other had.
    async fn asks(&self, driving: &Using, asked: &mut SessionOpenParams) -> Result<Live, Failure> {
        asked.session_id = uuid::Uuid::new_v4().simple().to_string();
        let live = Live {
            id: asked.session_id.clone(),
            driving: driving.clone(),
            carries: asked.carry_on.is_some(),
            regains: asked.regain.is_some(),
        };
        // Before it is asked for: what the driver says of it may come ahead of the answer.
        let route: Weak<dyn Route> = self.me.clone();
        driving.routes(&live.id, route);
        let mut opens = Opens(Some(live.clone()));
        let opened = driving.call::<Nothing>(method::SESSION_OPEN, &*asked).await;
        opens.0 = None;
        if let Err(why) = opened {
            // What was started for it before it was refused goes with it.
            driving.leaves(&live.id).await;
            driving.unroutes(&live.id);
            return Err(why);
        }
        Ok(live)
    }

    /// Has what is started for the session run as this composes it, where no setting of its
    /// project would act on another machine than its own by that.
    async fn works(&self, composer: Arc<Composer>) -> Result<(), Failure> {
        self.crosses(&composer).await?;
        let mut state = lock(&self.state);
        if let Some(ran) = landing::ran(&composer) {
            state.ran = Some(ran);
        }
        let was = state.composer.replace(composer);
        drop(state);
        drop(was);
        Ok(())
    }

    /// Refuses the settings its project has by now, as [`Self::works`] did those it had, and the
    /// hooks that are hung by now, as they were where its CLI was put.
    async fn stays_whole(&self) -> Result<(), Failure> {
        let Some(composer) = self.composer() else {
            return Ok(());
        };
        landing::gates(&self.plan, &*self.talk()?, &composer)?;
        self.crosses(&composer).await
    }

    /// Refuses a session whose project has settings that would act on another machine than the
    /// project's, or that the user has not trusted as they are now.
    async fn crosses(&self, composer: &Composer) -> Result<(), Failure> {
        let runs = &composer.runs;
        let talk = self.talk()?;
        let launchers = composer.profile.launchers.as_deref().unwrap_or_default();
        let harnesses = &talk.who.harnesses;
        let controller = harnesses.controller();
        let at = (&composer.placement, runs);
        let harness = &self.plan.harness;
        if runs.whither != Whither::There {
            crossing::crosses(controller, harness, launchers, at).await?;
        }
        let settings = harnesses.places.settings_toml();
        let at = (at.0, at.1, composer.there.as_deref());
        trusting::refuses(controller, harness, launchers, at, &settings).await
    }

    /// Whether a driver turned down the conversation it was to carry on, rather than failed at it.
    /// One it `regains` is there all the same where its harness cannot be used so, as with a hook
    /// hung since that would gate its tools on another machine: unless the harness says of itself
    /// that it goes on with none.
    async fn loses(&self, who: &Who, why: &Failure, regains: bool) -> bool {
        if why.kind != ErrorKind::UnsupportedOperation.as_str() {
            return why.kind == ErrorKind::SessionError.as_str();
        }
        let resumes = |one: Profile| one.resumes != Some(false);
        !regains || !who.profile(&self.plan).await.is_none_or(resumes)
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
        let opens = async {
            let was_open = self.live().is_some();
            let live = self.opens_to_work().await?;
            // A turn before may have written what its CLI reads of its project at each.
            if was_open {
                self.stays_whole().await?;
            }
            Ok::<_, Failure>(live)
        };
        let live = tokio::select! {
            live = opens => live?,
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
            over: cut.child_token(),
        }));
        let mut asked = match driving.ask(method::TURN_START, &asked).await {
            Ok(asked) => asked,
            Err(why) => {
                flight.runs(None);
                return Err(by_role(&talk, why));
            }
        };
        flight.gives(turn_id);
        let owed = {
            let mut state = lock(&self.state);
            state.sent += 1;
            std::mem::take(&mut state.owed)
        };
        owed.into_iter().for_each(|one| talk.warns(one));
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
        let answered = answered.map_err(|why| {
            let why = by_role(&talk, why);
            if live.carries { lost(why) } else { why }
        });
        match &answered {
            Ok(landed) => {
                let mut state = lock(&self.state);
                state.model.clone_from(&landed.model);
                state.effort.clone_from(&landed.effort);
                state.named = true;
                state.landed = true;
            }
            Err(why) if why.lost.is_some() => {
                lock(&self.state).sent -= 1;
                flight.takes_back(turn_id);
            }
            Err(why) if flight.is_unsent(why) => flight.takes_back(turn_id),
            Err(why) if why.kind == ErrorKind::HarnessDropped.as_str() && driving.is_closed() => {
                talk.meter.unknown(turn_id);
            }
            Err(_) => {}
        }
        talk.given(Some(turn_id));
        self.reheld(&talk);
        answered
    }

    /// Writes down what holds the conversation by now, where that changed since it was named: as an
    /// attempt ends, and as the next one does where it cannot be written.
    fn reheld(&self, talk: &Talk) {
        let (line, holder) = {
            let state = lock(&self.state);
            let holder = state.held();
            let (Some(ident), true) = (&state.ident, holder.is_some() && holder != state.holder)
            else {
                return;
            };
            let line = SessionLine {
                agent: talk.who.name.clone(),
                backend: self.plan.harness.clone(),
                provider: self.plan.provider.clone(),
                ident: ident.clone(),
                holder: holder.clone(),
                ..SessionLine::default()
            };
            (line, holder)
        };
        if talk.opening.record.held(&line).is_ok() {
            lock(&self.state).holder = holder;
        }
    }

    /// Has it work somewhere else from its next turn on, and says whether it was renamed for it.
    pub async fn moves(&self, placement: &Placement) -> Result<bool, Failure> {
        let talk = self.talk()?;
        self.held(&talk, &placement.spot)?;
        if let Some(why) = absent(placement) {
            return Err(why);
        }
        // Refused, it stays where it is, lost there or not.
        let stays = |why| Failure { lost: None, ..why };
        if absent(&talk.placement()).is_some()
            && self.departs(&talk, placement).await.map_err(stays)?
        {
            return Ok(true);
        }
        let live = self.opens().await.map_err(stays)?;
        if !driver::reached_alike(&talk.placement(), placement, self.is_here()) {
            self.crosses_over(&talk, placement).await.map_err(stays)?;
            return Ok(true);
        }
        let placement = self.placed(placement.spot.clone());
        let (model, effort) = self.runs_at();
        let is_held = self.stays_held(&talk, &placement, (&model, &effort));
        is_held.await.map_err(stays)?;
        let (was, goes) = {
            let state = lock(&self.state);
            let place = |one: &Option<Arc<Composer>>| one.as_ref().map(|one| one.place);
            let follows = match &state.from {
                _ if state.ident.is_some() => place(&state.composer),
                From::Fork(of, _) => place(&lock(&of.state).composer),
                _ => None,
            };
            let carries = state.ident.is_none() && matches!(state.from, From::Kept(_));
            let was = (state.composer.clone(), state.ran);
            (was, Goes { carries, follows })
        };
        let mut unserved = false;
        let moved = loop {
            let moved = self
                .moving(&talk, &live, &placement, (&goes, unserved))
                .await;
            let composer = lock(&self.state).composer.clone();
            let mut again = composer.iter().filter(|_| !unserved);
            match moved {
                Ok(moved) => break moved,
                Err(why) if again.any(|one| landing::is_unserved(one, &placement, &why)) => {
                    unserved = true;
                }
                Err(why) => {
                    let refused = {
                        let mut state = lock(&self.state);
                        state.ran = was.1;
                        std::mem::replace(&mut state.composer, was.0)
                    };
                    drop(refused);
                    return Err(by_role(&talk, why));
                }
            }
        };
        if moved.renamed {
            self.renames(&talk);
        }
        Ok(moved.renamed)
    }

    /// Asks its driver to have it work there, its programs composed anew for that.
    async fn moving(
        &self,
        talk: &Talk,
        live: &Live,
        to: &Spot,
        how: (&Goes, bool),
    ) -> Result<SessionMoveResult, Failure> {
        let (model, effort) = self.runs_at();
        let opening = &talk.opening;
        let agent = talk
            .who
            .agent(&self.plan, &model, &effort, opening.memory.as_deref())?;
        let of = (&agent, &opening.permission);
        let composer = self.lands(talk, of, to, how).await?;
        let asked = SessionMoveParams {
            session_id: live.id.clone(),
            placement: to.told(),
            runs: composer.runs.clone(),
        };
        self.works(composer).await?;
        live.driving.call(method::SESSION_MOVE, &asked).await
    }

    /// Whether its CLI runs here, where it finds a conversation by the directory it works in, so
    /// that another mirror of one machine's work is another place to it.
    pub fn is_here(&self) -> bool {
        self.composer().is_some_and(|one| one.place.is_here())
    }

    /// Whether it has a conversation, which goes on from the next turn on.
    fn is_had(&self) -> bool {
        let state = lock(&self.state);
        state.ident.is_some() || state.unnamed || matches!(state.from, From::Fork(..))
    }

    /// Has it work on another machine from its next turn on, in a session of its own there, as no
    /// driver is told how a machine is reached, and may take two for one. Refused where it has a
    /// conversation, which goes on where it was had.
    async fn crosses_over(&self, talk: &Talk, to: &Placement) -> Result<(), Failure> {
        if self.is_had() {
            let how = ("move", self.is_here());
            return driver::reaches(&self.plan, &talk.placement(), to, how);
        }
        let _opening = self.opening.lock().await;
        let mut crossing = {
            let mut state = lock(&self.state);
            let held_by = state.held_by.take();
            Crossing {
                seat: self,
                was: Some(Was {
                    live: state.live.clone(),
                    composer: state.composer.clone(),
                    held_by,
                    ran: state.ran,
                }),
            }
        };
        self.begins(talk, to.clone(), false).await?;
        // Nothing is waited for from here on: it is there, and whoever asked for it is to know.
        if let Some(Was { live, composer, .. }) = crossing.was.take() {
            lets_go(live, composer);
        }
        Ok(())
    }

    /// Has it work somewhere else from its next turn on where the directory it worked in is gone, in
    /// which no process can go on with it: in a copy of what was kept of it. False where its process
    /// still is, which can move it, or refuse to.
    async fn departs(&self, talk: &Talk, to: &Placement) -> Result<bool, Failure> {
        let _opening = self.opening.lock().await;
        if self.live().is_some() {
            return Ok(false);
        }
        if self.is_had() {
            // No driver knows where it was had, so none would refuse it.
            let how = ("move", self.is_here());
            driver::reaches(&self.plan, &talk.placement(), to, how)?;
        }
        self.leaves().await;
        self.regains().await?;
        self.begins(talk, to.clone(), true).await?;
        self.renames(talk);
        Ok(true)
    }

    /// Notes that it goes on in a copy, which has no name until its CLI says it.
    fn renames(&self, talk: &Talk) {
        let mut state = lock(&self.state);
        if let Some(was) = state.ident.take() {
            let home = state.home.take();
            state.from = From::Kept(self.kept(talk.sessions(), home.as_deref(), was.clone()));
            state.copies.clone_from(&was);
            state.parent = was;
            state.unnamed = true;
        }
        state.holder = None;
    }

    /// Has it go on from nothing, as a conversation that never was.
    pub fn forgets(&self) {
        let mut state = lock(&self.state);
        state.from = From::Nothing;
        state.ident = None;
        state.holder = None;
        state.unnamed = false;
        state.home = None;
        state.ran = None;
        state.parent.clear();
        state.copies.clear();
        state.landed = false;
    }

    /// Ends its session. The conversation can still be gone on from.
    pub async fn close(&self) {
        let (live, composer) = {
            let mut state = lock(&self.state);
            (state.live.take(), state.composer.clone())
        };
        if let Some(live) = live {
            live.closes().await;
        }
        // It stays to be asked where the session was.
        if let Some(composer) = composer {
            composer.leaves().await;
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

    fn printed(&self, line: Printed) {
        if let Some(talk) = self.talk.upgrade() {
            let strikes = lock(&self.strikes).clone();
            talk.wrote(&strikes.struck(&line.text));
        }
    }

    fn recorded(&self, record: SessionRecordParams) -> Result<(), Fault> {
        let internal = |why: String| ErrorKind::InternalError.fault(why);
        let talk = self.talk().map_err(|why| internal(why.message))?;
        let placement = self.placed(talk.placement().spot);
        let (ran, holder) = {
            let state = lock(&self.state);
            let holder = state.held().or_else(|| {
                let starts_none = !self.plan.needs_environment();
                let composer = state.composer.as_ref().filter(|_| starts_none)?;
                Some(json!(composer.holder_of_none()))
            });
            (state.ran, holder)
        };
        let harness = ran_at(&placement, ran);
        let info = talk.who.harnesses.known(&self.plan.plugin);
        let profile = info.as_ref().map(|one| &one.profile);
        let harnesses = &talk.who.harnesses;
        let line = SessionLine {
            agent: talk.who.name.clone(),
            backend: self.plan.harness.clone(),
            provider: self.plan.provider.clone(),
            holder,
            kept: harnesses.homes(&self.plan, profile, talk.sessions(), (&placement, &harness)),
            harness,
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
        // As it leads now: made a link of later, it is not where the conversation is.
        let home = line.kept.as_deref();
        let home = home.map(|home| keeping::found(home, &placement, talk.sessions()));
        // Its CLI has begun it.
        talk.given(None);
        let mut state = lock(&self.state);
        state.ident = Some(line.ident);
        state.unnamed = false;
        state.parent = line.parent;
        state.home = home;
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
        if flight.is_some() {
            talk.given(Some(&asked.turn_id));
        }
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
        talk.given(Some(&asked.turn_id));
        Ok(tools::calls(&talk.opening.tools, asked.call).await)
    }

    fn offers(&self) -> Offers {
        let Some(talk) = self.talk.upgrade() else {
            return Offers::default();
        };
        let (tools, clis) = tools::offers(&talk.opening.tools);
        let hung = hooks::hung(&talk.opening.hooks, &self.plan.capabilities());
        Offers {
            tools,
            clis,
            gated: hung.contains(&HookKind::PreToolUse),
        }
    }

    fn holds(&self, by: HeldBy) {
        let mut state = lock(&self.state);
        let was = state.held_by.as_ref();
        if was.is_none_or(|was| was.is_followed_by(&by)) {
            state.held_by = Some(by);
        }
    }

    fn warns(&self, said: Vec<String>) {
        let talk = self.talk.upgrade();
        match talk.filter(|one| one.flight().is_some_and(|one| one.running().is_some())) {
            Some(talk) => said.into_iter().for_each(|one| talk.warns(one)),
            None => lock(&self.state).owed.extend(said),
        }
    }

    fn turning(&self, session: &str) -> Option<Turning> {
        let running = self.talk.upgrade()?.flight()?.running()?;
        // Its flight may have gone on in another session, at this route or another.
        (running.live.id == session).then_some(Turning {
            turn_id: running.turn_id,
            over: running.over,
        })
    }

    fn afar(&self) -> Option<Afar> {
        let state = lock(&self.state);
        let composer = state.composer.as_ref()?;
        let (placement, runs) = (&composer.placement, &composer.runs);
        let anchor = match runs.whither {
            Whither::Here => None,
            Whither::There => placement.anchor.as_ref(),
            Whither::Apart => {
                let on = placement.harness.as_ref().and_then(|one| one.on.as_ref());
                on.and_then(|one| one.anchor.as_ref())
            }
        };
        Some(Afar {
            target: anchor?.target.clone(),
            home: runs.home.clone()?,
            kept: runs.kept.clone()?.into(),
            conversation: state.ident.clone(),
        })
    }

    async fn crosses(&self) -> Result<(), Failure> {
        self.stays_whole().await
    }

    fn composes(&self) -> Option<Arc<Composer>> {
        self.composer()
    }
}

/// Whether a placement is a directory of this machine, and not one there is.
pub(super) fn absent(placement: &Placement) -> Option<Failure> {
    let at = &placement.spot;
    let here = at.driver == "local" && at.anchor.is_none();
    if !here || Path::new(&at.workdir).is_dir() {
        return None;
    }
    let where_ = &at.workdir;
    let why = format!("{where_} is not a directory to open a session in");
    Some(session_error(why))
}
