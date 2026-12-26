//! The conversations a flow holds with its agents: opened at their first turn, forked, kept in a
//! state, and closed.

use std::collections::BTreeSet;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, Weak};

use async_trait::async_trait;
use hmz_wire::flow::{ErrorKind, Hook as Kind, Kept, SessionOpenParams};
use hmz_wire::harness::{self, HarnessAt, PlacedHarness};
use serde_json::{Map, Value, json};

use super::epic::{Agent, Epic};
use super::failing::failure;
use super::held::{Env, machine};
use super::journal::Journal;
use super::tree::Releasable;
use super::{hooks, mixins, permission, tools};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, HookTable, Opening, Skill};
use crate::seam::env::Placement;
use crate::seam::money::Usage;
use crate::seam::record::{Ending, Record, SessionLine};
use crate::session::lock;

/// What an agent and every agent derived from it share: its hooks, and its sessions.
#[derive(Default)]
pub struct Line {
    pub hung: Mutex<BTreeSet<&'static str>>,
    pub sessions: Mutex<Vec<Weak<Session>>>,
}

/// One conversation of an agent.
pub struct Session {
    pub id: String,
    /// The agent it was opened by, under whose grant it runs.
    pub agent: Arc<Agent>,
    pub hooks: Arc<HookTable>,
    pub state: Mutex<State>,
    closing: tokio::sync::Mutex<()>,
}

#[derive(Default)]
pub struct State {
    /// None before its first turn, and once it is closed.
    pub inner: Option<Arc<dyn AgentSession>>,
    pub busy: bool,
    pub closed: bool,
    /// What one closed had spent.
    spent: Usage,
    /// The first a hook of it failed with, which the turn under way raises.
    pub failed: Option<Failure>,
    /// The session its first turn forks, and how many turns that one had taken by then.
    parent: Option<(Arc<Session>, u64)>,
    carry_on: Option<harness::Kept>,
    pub turns: u64,
    /// Where its last turn worked.
    at: Option<Placement>,
    /// The machine its first turn asked for its harness on, where it did.
    harness: Option<String>,
}

impl Session {
    pub fn role(&self) -> &str {
        &self.agent.role
    }

    pub fn usage(&self) -> Usage {
        let state = lock(&self.state);
        state.inner.as_ref().map_or(state.spent, |one| one.usage())
    }

    /// A hook of it failed: the turn under way stops, and fails with that.
    pub fn fails(&self, why: Failure) {
        let inner = {
            let mut state = lock(&self.state);
            if state.closed {
                eprintln!("hmz-daemon: a hook of a session that is over failed: {why}");
                return;
            }
            state.failed.get_or_insert(why);
            state.inner.clone()
        };
        if let Some(inner) = inner {
            inner.interrupt();
        }
    }

    /// Closes it, or waits for whoever is.
    pub async fn closes(&self) {
        let inner = {
            let mut state = lock(&self.state);
            state.closed = true;
            state.inner.clone()
        };
        let _closing = self.closing.lock().await;
        let Some(inner) = inner.filter(|_| lock(&self.state).inner.is_some()) else {
            return;
        };
        inner.close().await;
        let mut state = lock(&self.state);
        state.spent = inner.usage();
        state.inner = None;
        state.parent = None;
    }

    /// Refuses a fork whose parent has taken a turn since it was forked.
    fn is_fresh(&self, parent: &Self, turns: u64) -> Result<(), Failure> {
        let role = self.role();
        let parent = lock(&parent.state);
        if parent.closed {
            let why = format!("{role}: the session it was forked from is over");
            return Err(failure(ErrorKind::SessionError, why));
        }
        if parent.turns == turns {
            return Ok(());
        }
        let why = format!(
            "{role}: the session it was forked from has taken a turn since; fork it again to \
             branch from where it is now"
        );
        Err(failure(ErrorKind::SessionError, why))
    }
}

#[async_trait]
impl Releasable for Session {
    async fn release(&self) -> Result<(), Failure> {
        self.closes().await;
        Ok(())
    }
}

/// Refuses carrying a session into another workdir of its machine without the grant. Another
/// machine is the harness's to refuse.
fn elsewhere(agent: &Agent, was: Option<&Placement>, to: &Placement) -> Result<(), Failure> {
    let moved = was.is_some_and(|was| {
        (&was.wire.driver, &was.wire.provider) == (&to.wire.driver, &to.wire.provider)
            && was.wire.workdir != to.wire.workdir
    });
    if !moved || agent.grant.granted.contains(mixins::FORK) {
        return Ok(());
    }
    let why = format!(
        "{}: carrying a session into another workdir needs ForkAgentMixin on the role",
        agent.role
    );
    Err(failure(ErrorKind::CapabilityNotGranted, why))
}

/// A call's record, which writes the sessions named in it into the journal too.
struct Noted {
    record: Arc<dyn Record>,
    journal: Option<Arc<Journal>>,
    id: u64,
    role: String,
    model: String,
}

impl Record for Noted {
    fn path(&self) -> &Path {
        self.record.path()
    }
    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.record.write(event, said)
    }
    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.record.keep(event, said)
    }
    fn session(&self, line: &SessionLine) -> io::Result<()> {
        if let Some(journal) = &self.journal {
            journal.notes(&json!({
                "t": "session",
                "id": self.id,
                "role": self.role,
                "harness": line.backend,
                "model": self.model,
                "session": line.ident,
            }));
        }
        self.record.session(line)
    }
    fn held(&self, line: &SessionLine) -> io::Result<()> {
        self.record.held(line)
    }
    fn called(&self, flow: &str, task: &str, resumable: bool) -> io::Result<Arc<dyn Record>> {
        self.record.called(flow, task, resumable)
    }
    fn end(&self, how: Ending) -> io::Result<()> {
        self.record.end(how)
    }
}

impl Epic {
    /// The session, where it is one of this agent's.
    pub fn session_of(&self, agent: &Agent, id: &str) -> Result<Arc<Session>, Failure> {
        let role = &agent.role;
        let other = if let Ok(session) = self.session(id) {
            if Arc::ptr_eq(&session.agent.line, &agent.line) {
                return Ok(session);
            }
            session.role().to_owned()
        } else {
            self.asking(id)?.role.clone()
        };
        let why = format!("{role}: <session of {other}> is not one of this agent's");
        Err(failure(ErrorKind::SessionError, why))
    }

    pub fn opens(&self, said: &SessionOpenParams) -> Result<String, Failure> {
        let agent = self.agent(&said.agent)?;
        let role = &agent.role;
        let mut state = State::default();
        if let Some(forked) = &said.fork_of {
            if said.kept.is_some() {
                let why = format!("{role}: a session is forked, or carried on, and not both");
                return Err(failure(ErrorKind::InvalidParams, why));
            }
            if !agent.grant.granted.contains(mixins::FORK_IN_PLACE) {
                let why = format!(
                    "{role}: fork needs ForkInPlaceAgentMixin or ForkAgentMixin on the role"
                );
                return Err(failure(ErrorKind::CapabilityNotGranted, why));
            }
            let forked = self.session_of(&agent, forked)?;
            agent.call.goes_on()?;
            let was = lock(&forked.state);
            let refused = |why| Err(failure(ErrorKind::SessionError, format!("{role}: {why}")));
            if was.closed {
                return refused("the session to fork is over");
            }
            if was.inner.is_none() {
                return refused("the session to fork has taken no turn to carry on from");
            }
            state.harness.clone_from(&was.harness);
            let turns = was.turns;
            drop(was);
            state.parent = Some((forked, turns));
        } else {
            agent.call.goes_on()?;
        }
        if let Some(kept) = &said.kept {
            if kept.role != *role {
                let why = format!(
                    "{}: no agent of this flow call carries the session on",
                    kept.role
                );
                return Err(failure(ErrorKind::SessionError, why));
            }
            state.carry_on = Some(harness::Kept {
                harness: kept.harness.clone(),
                id: kept.id.clone(),
                at: kept.at.clone(),
            });
        }
        let session = self.hands_session(|id| {
            Arc::new(Session {
                id,
                agent: agent.clone(),
                hooks: Arc::default(),
                state: Mutex::new(state),
                closing: tokio::sync::Mutex::default(),
            })
        });
        // Both at once: one hung meanwhile would hang on neither or on both.
        let hung = lock(&agent.line.hung);
        lock(&agent.line.sessions).push(Arc::downgrade(&session));
        for kind in hooks::KINDS.iter().filter(|one| hung.contains(one.1)) {
            session.hooks.set(kind.0, Some(self.hooks_on(&session)));
        }
        drop(hung);
        Ok(session.id.clone())
    }

    pub fn hangs(&self, agent: &Agent, kind: Kind, hung: bool) -> Result<(), Failure> {
        let (_, name, mixin) = hooks::about(kind);
        if let Some(mixin) = mixin {
            agent.needs(mixin, &format!("a {name} hook"))?;
        }
        let mut all = lock(&agent.line.hung);
        if hung {
            all.insert(name);
        } else {
            all.remove(name);
        }
        lock(&agent.line.sessions).retain(|one| {
            let Some(session) = one.upgrade() else {
                return false;
            };
            let hook = hung.then(|| self.hooks_on(&session));
            session.hooks.set(kind, hook);
            !lock(&session.state).closed
        });
        Ok(())
    }

    /// Where the conversations of the epic are kept.
    pub fn sessions(&self) -> PathBuf {
        let at = self.record.get().map(|one| one.path().to_owned());
        at.unwrap_or_default().join(crate::epic::SESSIONS)
    }

    /// A conversation as it stands, for the state of a call to hold.
    pub async fn keeps(&self, call: &str, id: &str) -> Result<Kept, Failure> {
        let call = self.call(call)?;
        let refused = |why: String| failure(ErrorKind::StateNotSerializable, why);
        let Ok(session) = self.session(id) else {
            self.asking(id)?;
            let why = "an outworlder's session cannot be kept in a flow's state";
            return Err(refused(why.to_owned()));
        };
        let role = session.role();
        if session.agent.call.number != call.number {
            let why = "a session is kept only in the state of the flow call it is of";
            return Err(refused(format!("{role}: {why}")));
        }
        let (inner, carried) = {
            let state = lock(&session.state);
            if state.closed {
                return Err(refused(format!("{role}: the session to keep is over")));
            }
            if state.busy {
                let why = "a turn of the session to keep is under way";
                return Err(refused(format!("{role}: {why}")));
            }
            (state.inner.clone(), state.carry_on.clone())
        };
        let kept = match (inner, carried) {
            (Some(inner), _) => {
                let kept = inner.keep(&self.sessions()).await;
                kept.map_err(|why| match why.kind.as_str() {
                    "UnsupportedOperation" | "SessionError" => refused(format!("{role}: {why}")),
                    _ => why,
                })?
            }
            (None, Some(carried)) => carried,
            (None, None) => {
                let why = "the session to keep has taken no turn to carry on from";
                return Err(refused(format!("{role}: {why}")));
            }
        };
        Ok(Kept {
            harness: kept.harness,
            id: kept.id,
            at: kept.at,
            role: role.to_owned(),
        })
    }

    /// Where a turn works, with where its harness is asked to run.
    pub fn placement(
        &self,
        agent: &Agent,
        session: &Session,
        (env, harness_env): (Option<&Arc<Env>>, Option<&Arc<Env>>),
    ) -> Result<Placement, Failure> {
        let mut placement = match env {
            Some(env) => env.view.place.driver.placement(),
            None => self.up().workspace.driver.placement(),
        };
        placement.wire.env = Some(env.map_or_else(String::new, |env| env.view.role.clone()));
        let Some(on) = harness_env else {
            return Ok(placement);
        };
        let variables = lock(&on.view.place.variables).iter().cloned().collect();
        let on = on.view.place.driver.placement();
        let settled = lock(&session.state).harness.clone();
        if settled.is_some_and(|settled| settled != machine(&on)) {
            let why = format!(
                "{}: the session's harness was settled by its first turn, and this turn asks \
                 for it elsewhere",
                agent.role
            );
            return Err(failure(ErrorKind::UnsupportedOperation, why));
        }
        placement.wire.harness = Some(PlacedHarness {
            kind: HarnessAt::Env,
            on: Some(Box::new(on.wire)),
            env_vars: Some(variables),
        });
        Ok(placement)
    }

    /// The driver's session for a turn about to work somewhere: opened there for the first, and
    /// moved there for every one after it.
    pub async fn placed(
        &self,
        agent: &Agent,
        session: &Arc<Session>,
        placement: Placement,
        harness: Option<String>,
    ) -> Result<Arc<dyn AgentSession>, Failure> {
        let (inner, at, parent, carry_on) = {
            let state = lock(&session.state);
            let parent = state.parent.clone();
            (
                state.inner.clone(),
                state.at.clone(),
                parent,
                state.carry_on.clone(),
            )
        };
        if let Some(inner) = inner {
            elsewhere(agent, at.as_ref(), &placement)?;
            inner.relocate(placement.clone()).await?;
            lock(&session.state).at = Some(placement);
            return Ok(inner);
        }
        if let Some((parent, turns)) = &parent {
            elsewhere(agent, lock(&parent.state).at.as_ref(), &placement)?;
            session.is_fresh(parent, *turns)?;
        }
        agent.call.goes_on()?;
        let owner = &session.agent;
        let fork_of = parent
            .as_ref()
            .and_then(|one| lock(&one.0.state).inner.clone());
        let opening = self.opening(session, placement.clone(), (fork_of, carry_on))?;
        let inner = owner.driver.open(opening).await?;
        if let Some((parent, turns)) = &parent {
            // Asked again: a turn of the parent begun while the fork was cut may be in it.
            if let Err(why) = session.is_fresh(parent, *turns) {
                let _ = self.reaps(async move { inner.close().await }).await;
                return Err(why);
            }
        }
        let closed = {
            let mut state = lock(&session.state);
            state.inner = Some(inner.clone());
            state.at = Some(placement);
            state.parent = None;
            if state.harness.is_none() {
                state.harness = harness;
            }
            state.closed
        };
        if closed || !agent.call.holds(session.clone()) {
            let session = session.clone();
            let _ = self.reaps(async move { session.closes().await }).await;
            agent.call.goes_on()?;
            let why = format!("{}: the session is over", agent.role);
            return Err(failure(ErrorKind::SessionError, why));
        }
        Ok(inner)
    }

    fn opening(
        &self,
        session: &Arc<Session>,
        placement: Placement,
        (fork_of, carry_on): (Option<Arc<dyn AgentSession>>, Option<harness::Kept>),
    ) -> Result<Opening, Failure> {
        let owner = &session.agent;
        let unready = |why: String| failure(ErrorKind::FlowRuntimeError, why);
        let record = self.written_in(&owner.call);
        let told = self.told.get();
        let (Some(record), Some(told)) = (record, told) else {
            return Err(unready(format!("{}: the run has not begun", owner.role)));
        };
        let sessions = self.sessions();
        let memory = if owner.grant.granted.contains(mixins::MEMORY) {
            let at = sessions.join(".memory").join(&owner.role);
            std::fs::create_dir_all(&at)
                .map_err(|why| unready(format!("{}: no memory: {why}", owner.role)))?;
            Some(at)
        } else {
            None
        };
        // A role may name one twice, or by two names of the repository it is in.
        let mut skills: Vec<Skill> = Vec::new();
        let named = owner.grant.skills.iter();
        for one in named.filter_map(|one| owner.brought.get(one)).flatten() {
            if skills.iter().all(|held| held.name != one.name) {
                skills.push(one.clone());
            }
        }
        Ok(Opening {
            role: owner.role.clone(),
            placement,
            permission: permission::driven(&owner.grant.permission),
            skills,
            hooks: session.hooks.clone(),
            tools: tools::offered(self, session),
            fork_of,
            carry_on,
            sessions,
            memory,
            watch: told.clone(),
            record: Arc::new(Noted {
                record,
                journal: self.journal.get().cloned(),
                id: owner.call.journaled,
                role: owner.role.clone(),
                model: owner.driver.model().to_owned(),
            }),
        })
    }
}
