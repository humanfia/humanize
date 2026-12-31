//! A round of a turn walked through its agent's nous, until some route of it answers.

use std::sync::Arc;

use crate::wire::harness::{
    AgentCheckParams, AgentCheckResult, ErrorKind, Permission, TurnResult, TurnStartParams, method,
};
use serde_json::{Map, Value, json};

use super::plan::{Plan, Who, named};
use super::seat::{From, Seat};
use super::session::Talk;
use super::turn::Flight;
use super::{answers, efforts, hooks, tools};
use crate::seam::Failure;
use crate::seam::agent::Admission;
use crate::seam::reach::{Again, Route, Step, Walk};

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

/// A conversation that takes no turn, and what it was refused with.
type Refused = Box<(Failure, Arc<Seat>)>;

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
        // What its owner starts is held by that, which the driver knows nothing of.
        probe: asked.probe && !driving.starts(),
    };
    driving.call(method::AGENT_CHECK, &asked).await
}

/// Whether a route takes no turn for what it was refused with: one whose driver fails at it does,
/// and one whose harness is not there fails as missing, which its nous may say what to do about.
pub(super) fn bars(why: &Failure) -> bool {
    let fails = [ErrorKind::HarnessDropped, ErrorKind::HarnessNotInstalled];
    why.fields.get("fault").is_none() && !fails.iter().any(|one| one.as_str() == why.kind)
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
        let mut lost: Option<Refused> = None;
        let mut step = walk.next(None, false);
        // Whether the step after the last wait is another try of the route that failed.
        let mut tries_again = false;
        // Whether it is the last one again, in a conversation begun anew: no step of the walk.
        let mut begins_anew = false;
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
                    let again = walk.again();
                    tries_again = !matches!(again, Some(Again::Nous { .. }));
                    if let Some((why, fault, at)) = &last {
                        let ident = at.resumes();
                        let (harness, ident) = (&at.plan.harness, ident.as_deref());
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
            let tries_again = std::mem::take(&mut tries_again);
            let begun_anew = std::mem::take(&mut begins_anew);
            let gone = lost.as_ref().map(|one| &one.1);
            let found = tokio::select! {
                found = self.stands(&route, begins.as_deref(), ask, gone) => found,
                () = cut.cancelled() => Err(None),
            };
            let at = match found {
                Ok(at) => at,
                // Refused before this turn was tried anywhere, it fails: another route would
                // answer with nothing of what was said, and none be told.
                Err(Some(refused)) if last.is_none() => {
                    return Err(flight.loses(refused.0, None));
                }
                Err(found) => {
                    lost = found.filter(|one| one.0.lost.is_some()).or(lost);
                    skipped = route.nous;
                    step = walk.next(Some(&passed), true);
                    continue;
                }
            };
            if let Some((why, fault, was)) = &last
                && !begun_anew
                && !(tries_again && Arc::ptr_eq(was, &at.seat))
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
            if let Some(gone) = &why.lost {
                if !Arc::ptr_eq(&at.seat, &self.current()) {
                    at.seat.restarts(self, &gone.why).await;
                    begins_anew = true;
                    step = Step::Take(route);
                    continue;
                }
                if last.is_none() {
                    return Err(flight.loses(why, None));
                }
                lost = Some(Box::new((why, at.seat)));
                skipped = route.nous;
                step = walk.next(Some(&passed), true);
                continue;
            }
            let Some(fault) = answers::fault_of(&why) else {
                // What an agent was asked for and failed at, before what none had.
                let had = last.filter(|_| flight.is_asked() && !flight.attempted(&turn_id));
                return Err(had.map_or(why, |one| one.0));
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
        let strict = self.who.strictness() != crate::wire::harness::Strictness::Off;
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
    /// turn cannot be taken there, the one the session is had in, if that was refused.
    async fn stands(
        &self,
        route: &Route,
        begins: Option<&str>,
        ask: &Ask,
        gone: Option<&Arc<Seat>>,
    ) -> Result<At, Option<Refused>> {
        let who = &self.who;
        let plan = who.plan(route, begins).await.map_err(|_| None)?;
        let own = Arc::ptr_eq(&plan, &who.own);
        let pin = who.pins(&plan, route);
        let asked = ask.effort.as_deref();
        let effort = match asked {
            Some(asked) => Some(who.rung(&plan, pin, Some(asked)).await),
            None => None,
        };
        let held = efforts::held(who, &self.seats(), &plan);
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
            let at = (held.as_ref(), effort.as_deref().unwrap_or_default());
            if !efforts::is_taken(who, &plan, at, &self.opening.permission).await {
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
            let is_had = Arc::ptr_eq(&seat, &self.current());
            return Err(is_had.then(|| Box::new((why, seat))));
        }
        if !self.seats().iter().any(|one| Arc::ptr_eq(one, &seat)) {
            who.takes(&seat.plan);
            self.holds(&seat);
        }
        Ok(At { seat, effort })
    }
}
