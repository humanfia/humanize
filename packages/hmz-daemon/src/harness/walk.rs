//! A round of a turn walked through its agent's nous, until some route of it answers.

use std::sync::Arc;

use hmz_wire::harness::{
    AgentCheckParams, AgentCheckResult, ErrorKind, Permission, TurnResult, TurnStartParams, method,
};
use serde_json::{Map, Value, json};

use super::plan::{Plan, Who, named};
use super::seat::{From, Seat};
use super::session::Talk;
use super::turn::Flight;
use super::{answers, hooks, tools};
use crate::seam::Failure;
use crate::seam::agent::Admission;
use crate::seam::reach::{Route, Step, Walk};

/// What one round asks, wherever it is taken.
pub(super) struct Ask {
    pub prompt: String,
    /// The prompt is what the harness's own goal command is to achieve.
    pub goal: bool,
    pub native: bool,
    pub effort: Option<String>,
    pub output_schema: Option<Map<String, Value>>,
    /// Whether a limit on its cost is over it.
    pub capped: bool,
}

/// The walk of an agent no nous is known for: its own route, once.
struct Once(Option<Route>);

impl Walk for Once {
    fn next(&mut self, _: Option<&str>, _: bool) -> Step {
        self.0.take().map_or(Step::Spent, Step::Take)
    }
    fn landed(&mut self) {}
}

/// A conversation that is lost, and what it was refused with.
type Lost = (Failure, Arc<Seat>);

/// Where a step of the walk is taken, and the rung of this turn alone.
struct At {
    seat: Arc<Seat>,
    effort: Option<String>,
}

/// Asks a harness driver whether an agent can be driven so, at a model and a rung.
pub(super) async fn admits(
    who: &Who,
    at: &Plan,
    (model, effort): (&str, &str),
    asked: &Admission,
) -> Result<AgentCheckResult, Failure> {
    let driving = who.harnesses.driving(&at.plugin).await?;
    let asked = AgentCheckParams {
        agent: who.agent(at, model, effort, None)?,
        permission: asked.permission.clone(),
        dirs: asked.dirs.iter().map(|one| super::said(one)).collect(),
        // Whatever takes a turn of an agent works where its own harness does.
        elsewhere: asked.elsewhere && who.own.needs_environment(),
        fenceless: asked.fenceless,
        probe: asked.probe,
    };
    driving.call(method::AGENT_CHECK, &asked).await
}

/// Whether a route takes no turn for what it was refused with: one whose driver fails at it does.
fn bars(why: &Failure) -> bool {
    why.fields.get("fault").is_none() && why.kind != ErrorKind::HarnessDropped.as_str()
}

/// What is asked of a route where only the agent's own configuration is in doubt.
pub(super) fn plainly(permission: Permission) -> Admission {
    Admission {
        permission,
        dirs: Vec::new(),
        elsewhere: false,
        fenceless: false,
        probe: false,
    }
}

impl Talk {
    /// Takes one round, at the first route of the walk that answers it, with the id it was
    /// answered under.
    pub async fn walked(
        &self,
        flight: &Flight,
        ask: &Ask,
    ) -> Result<(TurnResult, String), Failure> {
        let root = self.root();
        let nous = self.who.book()?;
        let begins = nous.as_deref().and_then(|nous| self.who.begins(nous));
        let mut walk: Box<dyn Walk> = match nous {
            Some(nous) => nous.carries(&root, &self.picked, self.who.listed())?,
            None => Box::new(Once(Some(self.current().plan.route()))),
        };
        let cut = flight.cut();
        let mut skipped = root;
        // What the last attempt failed with, by which fault, and where.
        let mut last: Option<(Failure, String, Arc<Seat>)> = None;
        // The conversation the session is had in, where it is lost: it takes no turn any more.
        let mut lost: Option<Lost> = None;
        let mut step = walk.next(None, false);
        loop {
            if cut.is_cancelled() {
                let gone = || Failure::new(ErrorKind::Cancelled.as_str(), "The turn was cut off.");
                return Err(last.map_or_else(gone, |one| one.0));
            }
            let fault = last.as_ref().map(|one| one.1.clone());
            // What a route no turn can be taken at is passed over for.
            let passed = fault.clone().filter(|one| !one.is_empty());
            let passed = passed.unwrap_or_else(|| "missing".to_owned());
            let route = match step {
                Step::Spent => {
                    let went = last.map(|one| one.0);
                    let refused = lost.map(|one| one.0);
                    let lost = refused.as_ref().and_then(|why| why.lost.clone());
                    // What an agent was asked for and failed at, before what it was not asked for.
                    let why = went.clone().or(refused);
                    let mut why = why.unwrap_or_else(|| self.nowhere(&skipped, ask));
                    why.lost = lost;
                    return Err(flight.loses(why, went));
                }
                Step::Wait(lasting) => {
                    if let Some((why, fault, at)) = &last {
                        let ident = at.ident();
                        let (harness, ident) = (&at.plan.harness, ident.as_deref());
                        let again = walk.again();
                        let said = answers::waits(harness, why, fault, ident, lasting, again);
                        self.narrates(said);
                    }
                    let clock = &self.who.harnesses.means.clock;
                    tokio::select! {
                        () = clock.sleep(lasting) => {}
                        () = cut.cancelled() => {}
                    }
                    step = walk.next(fault.as_deref(), false);
                    continue;
                }
                Step::Take(route) => route,
            };
            let gone = lost.as_ref().map(|one| &one.1);
            let found = tokio::select! {
                found = self.stands(&route, begins.as_deref(), ask, gone) => found,
                () = cut.cancelled() => Err(None),
            };
            let at = match found {
                Ok(at) => at,
                Err(found) => {
                    lost = found.or(lost);
                    skipped = route.nous;
                    step = walk.next(Some(&passed), true);
                    continue;
                }
            };
            if let Some((why, fault, was)) = &last
                && !Arc::ptr_eq(was, &at.seat)
            {
                let rung = at.effort.clone().unwrap_or_else(|| at.seat.runs_at().1);
                let to = answers::spelled(&Route {
                    effort: rung,
                    ..at.seat.plan.route()
                });
                self.narrates(answers::moves(&was.plan.harness, why, fault, &to));
            }
            let turn_id = self.numbers();
            let attempted = self.attempted(flight, ask, &at, &turn_id).await;
            walk.spent(self.meter.tokens(&turn_id));
            let why = match attempted {
                Ok(landed) => {
                    walk.landed();
                    self.answered(&at.seat);
                    return Ok((landed, turn_id));
                }
                Err(why) => why,
            };
            if cut.is_cancelled() {
                // What it did is done, and the conversation is open to the next turn.
                if at.seat.ident().is_some() {
                    self.answered(&at.seat);
                }
                return Err(why);
            }
            if why.lost.is_some() {
                lost = Some((why, at.seat));
                skipped = route.nous;
                step = walk.next(Some(&passed), true);
                continue;
            }
            let Some(fault) = answers::fault_of(&why) else {
                return Err(why);
            };
            let plan = &at.seat.plan;
            let why = answers::answered(why, &fault, || {
                Some(self.catalogue(plan, &at.seat.runs_at().0))
            });
            step = walk.next(Some(&fault), false);
            last = Some((why, fault, at.seat));
        }
    }

    /// What a person does about a model or a rung refused at a route.
    fn catalogue(&self, at: &Plan, model: &str) -> String {
        let models = self.who.harnesses.means.models.as_ref();
        let offered = models.and_then(|one| one.offered(&at.harness, &at.provider));
        answers::catalogue(model, offered.as_ref())
    }

    /// What a turn no route could take fails with: for the rung it asked for, where it did.
    fn nowhere(&self, skipped: &str, ask: &Ask) -> Failure {
        let why = answers::nowhere(skipped);
        if ask.effort.as_deref().and_then(named).is_none() {
            return why;
        }
        let own = &self.who.own;
        why.with("fix", json!(self.catalogue(own, &own.model)))
    }

    async fn attempted(
        &self,
        flight: &Flight,
        ask: &Ask,
        at: &At,
        turn_id: &str,
    ) -> Result<TurnResult, Failure> {
        let plan = &at.seat.plan;
        let strict = self.who.strictness() != hmz_wire::harness::Strictness::Off;
        let asked = TurnStartParams {
            turn_id: turn_id.to_owned(),
            prompt: ask.prompt.clone(),
            goal: Some(ask.goal),
            native: Some(ask.native),
            onward: Some(flight.tries(&at.seat)),
            effort: at.effort.clone(),
            hooks: hooks::hung(&self.opening.hooks, &plan.capabilities()),
            output_schema: ask.output_schema.clone(),
            strictly_capped: Some(strict && ask.capped),
            ..TurnStartParams::default()
        };
        at.seat.attempts(flight, turn_id, asked).await
    }

    /// The conversation a route's turns are taken in, but for one that is `gone`; or, where this
    /// turn cannot be taken there, the one that is lost, if it is for that.
    async fn stands(
        &self,
        route: &Route,
        begins: Option<&str>,
        ask: &Ask,
        gone: Option<&Arc<Seat>>,
    ) -> Result<At, Option<Lost>> {
        let who = &self.who;
        let plan = who.plan(route, begins).await.ok_or(None)?;
        let own = Arc::ptr_eq(&plan, &who.own);
        // The entry is held to the rung it now names, whatever its conversation was opened at.
        let pin = if own && who.written {
            &route.effort
        } else {
            &plan.effort
        };
        let asked = ask.effort.as_deref();
        let effort = match asked {
            Some(asked) => Some(who.rung(&plan, pin, Some(asked)).await),
            None => None,
        };
        let mut seats = self.seats().into_iter();
        let same = |one: &Arc<Seat>| {
            Arc::ptr_eq(&one.plan, &plan)
                // Its own conversation is the entry's alone, whatever rung that was opened at.
                || !Arc::ptr_eq(&one.plan, &who.own)
                    && answers::spelled(&one.plan.route()) == answers::spelled(&plan.route())
        };
        let held = seats.find(same);
        if held
            .as_ref()
            .zip(gone)
            .is_some_and(|(one, gone)| Arc::ptr_eq(one, gone))
        {
            return Err(None);
        }
        if !own && ask.goal && !plan.capabilities().contains("goal-command") {
            return Err(None);
        }
        if !own && !tools::takes(&plan.reflective(), &self.opening.tools) {
            return Err(None);
        }
        if asked.and_then(named).is_some() {
            let plain = plainly(self.opening.permission.clone());
            let model = held.as_ref().map(|seat| seat.runs_at().0);
            let model = model.as_ref().unwrap_or(&plan.model);
            let rung = effort.as_deref().unwrap_or_default();
            let told = admits(who, &plan, (model, rung), &plain).await;
            if told.is_err_and(|why| bars(&why)) {
                return Err(None);
            }
        }
        if own {
            return held.map(|seat| At { seat, effort }).ok_or(None);
        }
        let seat = match held {
            Some(seat) => seat,
            None => {
                let rung = who.rung(&plan, pin, None).await;
                Seat::new(plan, rung, From::Nothing, self.weak())
            }
        };
        // A fork that comes too late is refused as one, and goes on nowhere else.
        if let Err(why) = seat.opens().await
            && bars(&why)
            && !seat.is_outrun()
        {
            return Err(why.lost.is_some().then_some((why, seat)));
        }
        if !self.seats().iter().any(|one| Arc::ptr_eq(one, &seat)) {
            self.holds(&seat);
        }
        Ok(At { seat, effort })
    }
}
