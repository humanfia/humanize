//! One agent, as sessions are opened of it and as it is asked for before any is.

use std::collections::BTreeSet;
use std::sync::{Arc, Mutex, Weak};

use async_trait::async_trait;
use hmz_wire::harness::{AgentCheckResult, ErrorKind};

use super::plan::{Plan, Who};
use super::seat::{Seat, absent, ran_at, session_error};
use super::session::Talk;
use super::walk::admits;
use crate::seam::Failure;
use crate::seam::agent::{Admission, Admitted, AgentDriver, AgentSession, Opened, Opening, Rung};
use crate::seam::env::Placement;
use crate::seam::reach::Picked;
use crate::session::lock;

pub(super) struct Driver {
    pub who: Arc<Who>,
    /// The sessions opened of it; None once it is closed.
    pub open: Mutex<Option<Vec<Weak<Talk>>>>,
}

fn unserved(why: String) -> Failure {
    Failure::new(ErrorKind::UnsupportedOperation.as_str(), why)
}

/// The kinds of token the CLI of a harness of Humanize's own counts, sorted. The contract has no
/// driver say which its CLI does, so that nothing is said of any other's.
fn counts(harness: &str) -> &'static [&'static str] {
    match harness {
        "agy" => &["cache_read", "input", "output", "reasoning"],
        "mimo" | "opencode" => &["cache_read", "cache_write", "input", "output", "reasoning"],
        "claude" | "codex" | "cursor-agent" | "devin" | "dsh" | "grok" | "kimi" | "litellm"
        | "mcode" | "omp" | "pi" | "qwen" => &["cache_read", "cache_write", "input", "output"],
        _ => &[],
    }
}

/// Whether two placements are on one machine.
fn beside(one: &Placement, other: &Placement) -> bool {
    let of = |at: &Placement| {
        let wire = &at.wire;
        (
            wire.driver.clone(),
            wire.provider.clone(),
            wire.machine_id.clone(),
            wire.anchor.clone(),
        )
    };
    of(one) == of(other)
}

impl Driver {
    pub fn of(who: Who) -> Self {
        Self {
            who: Arc::new(who),
            open: Mutex::new(Some(Vec::new())),
        }
    }

    /// The sessions it may fork: its own, and for a copy those of whichever it is a copy of.
    fn sessions(&self) -> Vec<Arc<Talk>> {
        let all = |open: &Vec<Weak<Talk>>| open.iter().filter_map(Weak::upgrade).collect();
        if self.who.how.copies {
            return all(&lock(&self.who.harnesses.open));
        }
        lock(&self.open).as_ref().map(all).unwrap_or_default()
    }

    /// A session it may fork, by whoever holds it.
    pub fn talk(&self, of: &Arc<dyn AgentSession>) -> Option<Arc<Talk>> {
        let same = |one: &Arc<Talk>| std::ptr::addr_eq(Arc::as_ptr(one), Arc::as_ptr(of));
        self.sessions().into_iter().find(same)
    }

    async fn admitted(&self, at: &Plan, asked: &Admission) -> Result<AgentCheckResult, Failure> {
        let effort = self.who.rung(at, &at.effort, None).await;
        admits(&self.who, at, (&at.model, &effort), asked).await
    }

    /// The conversation a fork of a session goes on from, where there can be one there.
    fn forked(
        &self,
        of: &Arc<dyn AgentSession>,
        placement: &Placement,
    ) -> Result<(Arc<Seat>, Picked), Failure> {
        let Some(of) = self.talk(of) else {
            let why = "a session is forked only by the agent it is a session of";
            return Err(session_error(why));
        };
        let copies = self.who.how.copies;
        if of.is_closed() && !copies {
            return Err(session_error("the session to fork is closed"));
        }
        // It is a copy its own harness makes, which may be another than the agent's by now: a
        // copy of the agent asks no more of its own.
        let seat = of.current();
        let harness = seat.plan.id();
        let own = (!copies).then_some(&self.who.own);
        for one in own.into_iter().chain([&seat.plan]) {
            if !one.forks() {
                let why = format!("{} cannot fork a session", one.id());
                return Err(unserved(why));
            }
        }
        let was = of.placement();
        if !beside(&was, placement) {
            let why = format!("{harness} cannot fork a session onto another machine");
            return Err(unserved(why));
        }
        let able = seat.plan.capabilities();
        if !able.contains("fork") && was.wire.workdir != placement.wire.workdir {
            let why = format!("{harness} cannot fork a session into another workdir");
            return Err(unserved(why));
        }
        if seat.ident().is_none() {
            let why = "the session to fork has taken no turn to carry on from";
            return Err(session_error(why));
        }
        Ok((seat, of.picked.clone()))
    }
}

#[async_trait]
impl AgentDriver for Driver {
    fn name(&self) -> &str {
        &self.who.name
    }

    fn harness(&self) -> &str {
        self.who.own.id()
    }

    fn cli(&self) -> &str {
        &self.who.own.harness
    }

    fn model(&self) -> &str {
        &self.who.own.model
    }

    fn effort(&self) -> &str {
        &self.who.own.effort
    }

    fn provider(&self) -> &str {
        &self.who.own.provider
    }

    fn capabilities(&self) -> BTreeSet<String> {
        self.who.own.capabilities()
    }

    fn reflective(&self) -> BTreeSet<String> {
        self.who.own.reflective()
    }

    fn needs_environment(&self) -> bool {
        self.who.own.needs_environment()
    }

    async fn efforts(&self) -> Result<Vec<String>, Failure> {
        let own = &self.who.own;
        let info = self.who.harnesses.drivers.info(&own.plugin).await?;
        let not_yet = || {
            let why = format!("The driver {} is still getting ready.", own.harness);
            Failure::new(ErrorKind::HarnessDropped.as_str(), why)
        };
        Ok(info.ok_or_else(not_yet)?.profile.efforts.clone())
    }

    async fn check(&self, asked: &Admission) -> Result<Vec<Admitted>, Failure> {
        let mut said = vec![self.starts(asked).await?];
        for (route, plan) in self.who.others().await? {
            let answer = match plan {
                Some(plan) => self.admitted(&plan, asked).await,
                None => {
                    let why = format!("nothing here can take a turn at {}", route.nous);
                    let why = Failure::new(ErrorKind::HarnessMissing.as_str(), why);
                    Err(why.with("fault", serde_json::json!("missing")))
                }
            };
            said.push(Admitted {
                route,
                said: answer,
            });
        }
        Ok(said)
    }

    async fn words(&self, effort: &str) -> Result<(), Failure> {
        self.has_word(effort).await
    }

    async fn reaches(&self, asked: &Rung) -> Result<(), Failure> {
        self.is_met(asked).await
    }

    async fn starts(&self, asked: &Admission) -> Result<Admitted, Failure> {
        let own = &self.who.own;
        Ok(Admitted {
            route: own.route(),
            said: self.admitted(own, asked).await,
        })
    }

    async fn open(&self, mut opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        let own = &self.who.own;
        let harness = own.id();
        let closed = || session_error("the agent's driver is closed");
        if lock(&self.open).is_none() {
            return Err(closed());
        }
        if opening.memory.is_some() && !own.capabilities().contains("memory") {
            let why = format!("{harness} does not support scoped memory (MemoryAgentMixin)");
            return Err(unserved(why));
        }
        let of = match &opening.fork_of {
            Some(of) => Some(self.forked(of, &opening.placement)?),
            None => None,
        };
        if let Some(kept) = &mut opening.carry_on {
            let other = &kept.harness;
            if *other != harness && *other != own.harness {
                let why = format!("{harness} cannot carry on a conversation {other} kept");
                return Err(unserved(why));
            }
            // What it goes on with is a copy: whoever kept the first may go on with it too.
            if !own.forks() {
                return Err(unserved(format!("{harness} cannot fork a session")));
            }
            // As its driver is told of the agent itself.
            kept.harness.clone_from(&own.harness);
        }
        if let Some(why) = absent(&opening.placement) {
            return Err(why);
        }
        let about = Opened {
            role: opening.role.clone(),
            agent: self.who.name.clone(),
            cli: own.harness.clone(),
            model: own.model.clone(),
            provider: own.provider.clone(),
            counts: counts(harness).iter().map(|&one| one.to_owned()).collect(),
            forks: own.forks(),
            kept: super::kept(&opening.sessions)
                .map_or(String::new(), |one| super::said(&one.join(&own.harness))),
            placement: Some(opening.placement.clone()),
            harness: ran_at(&opening.placement.wire, None),
            permission: Some(opening.permission.clone()),
        };
        let watch = opening.watch.clone();
        let talk = Talk::new(self.who.clone(), opening, of);
        talk.current().opens().await?;
        let held = lock(&self.open).as_mut().map(|open| {
            open.retain(|one| one.strong_count() > 0);
            open.push(Arc::downgrade(&talk));
        });
        if held.is_none() {
            talk.current().close().await;
            return Err(closed());
        }
        {
            let mut open = lock(&self.who.harnesses.open);
            open.retain(|one| one.strong_count() > 0);
            open.push(Arc::downgrade(&talk));
        }
        let session: Arc<dyn AgentSession> = talk;
        watch.opened(&session, &about);
        Ok(session)
    }

    async fn close(&self) {
        let open = lock(&self.open).take().unwrap_or_default();
        for one in open.iter().filter_map(Weak::upgrade) {
            one.close().await;
        }
    }
}
