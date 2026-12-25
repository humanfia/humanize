//! A round of a turn walked through its agent's nous, until some route of it answers.

use std::sync::Arc;

use hmz_wire::harness::{
    AgentCheckParams, AgentCheckResult, ErrorKind, Permission, TurnResult, TurnStartParams, method,
};
use serde_json::{Map, Value};

use super::plan::{Plan, Who};
use super::seat::{From, Seat};
use super::session::Talk;
use super::spec::AUTO;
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

/// Where a step of the walk is taken, and the rung of this turn alone.
struct At {
    seat: Arc<Seat>,
    effort: Option<String>,
}

/// Asks a harness driver whether an agent can be driven so.
pub(super) async fn admits(
    who: &Who,
    at: &Plan,
    effort: &str,
    asked: &Admission,
) -> Result<AgentCheckResult, Failure> {
    let driving = who.harnesses.driving(&at.plugin).await?;
    let asked = AgentCheckParams {
        agent: who.agent(at, &at.model, effort, None)?,
        permission: asked.permission.clone(),
        dirs: asked.dirs.iter().map(|one| super::said(one)).collect(),
        elsewhere: asked.elsewhere,
        fenceless: asked.fenceless,
        probe: asked.probe,
    };
    driving.call(method::AGENT_CHECK, &asked).await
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
        let mut walk: Box<dyn Walk> = match &self.who.nous {
            Some(nous) => nous.walk(&root)?,
            None => Box::new(Once(Some(self.current().plan.route()))),
        };
        let cut = flight.cut();
        let mut skipped = root;
        // What the last attempt failed with, by which fault, and where.
        let mut last: Option<(Failure, String, Arc<Seat>)> = None;
        let mut step = walk.next(None, false);
        loop {
            if cut.is_cancelled() {
                let gone = || Failure::new(ErrorKind::Cancelled.as_str(), "The turn was cut off.");
                return Err(last.map_or_else(gone, |one| one.0));
            }
            let fault = last.as_ref().map(|one| one.1.clone());
            let route = match step {
                Step::Spent => {
                    return Err(last.map_or_else(|| answers::nowhere(&skipped), |one| one.0));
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
            let found = tokio::select! {
                found = self.stands(&route, ask) => found,
                () = cut.cancelled() => None,
            };
            let Some(at) = found else {
                skipped = route.nous;
                let fault = fault.filter(|one| !one.is_empty());
                step = walk.next(Some(fault.as_deref().unwrap_or("missing")), true);
                continue;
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
            let Some(fault) = answers::fault_of(&why) else {
                return Err(why);
            };
            let plan = &at.seat.plan;
            let why = answers::answered(why, &fault, || {
                let models = self.who.harnesses.means.models.as_ref();
                let offered = models.and_then(|one| one.offered(&plan.harness, &plan.provider));
                Some(answers::catalogue(&at.seat.runs_at().0, offered.as_ref()))
            });
            step = walk.next(Some(&fault), false);
            last = Some((why, fault, at.seat));
        }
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
            onward: Some(flight.tries(&answers::spelled(&plan.route()))),
            effort: at.effort.clone(),
            hooks: hooks::hung(&self.opening.hooks, &plan.capabilities()),
            output_schema: ask.output_schema.clone(),
            strictly_capped: Some(strict && ask.capped),
            ..TurnStartParams::default()
        };
        at.seat.attempts(flight, turn_id, asked).await
    }

    /// The conversation a route's turns are taken in, or None where this turn cannot be taken
    /// there.
    async fn stands(&self, route: &Route, ask: &Ask) -> Option<At> {
        let who = &self.who;
        let plan = who.plan(route)?;
        let asked = ask.effort.as_deref();
        let effort = match asked {
            Some(asked) => Some(who.rung(&plan, Some(asked)).await),
            None => None,
        };
        let mut seats = self.seats().into_iter();
        let same = |one: &Arc<Seat>| {
            Arc::ptr_eq(&one.plan, &plan)
                || answers::spelled(&one.plan.route()) == answers::spelled(&plan.route())
        };
        let held = seats.find(same);
        if Arc::ptr_eq(&plan, &who.own) {
            return held.map(|seat| At { seat, effort });
        }
        if ask.goal && !plan.capabilities().contains("goal-command") {
            return None;
        }
        if !tools::takes(&plan.reflective(), &self.opening.tools) {
            return None;
        }
        if asked.is_some_and(|one| !one.is_empty() && one != AUTO) {
            let plain = plainly(self.opening.permission.clone());
            let rung = effort.as_deref().unwrap_or_default();
            admits(who, &plan, rung, &plain).await.ok()?;
        }
        let seat = match held {
            Some(seat) => seat,
            None => {
                let rung = who.rung(&plan, None).await;
                Seat::new(plan, rung, From::Nothing, self.weak())
            }
        };
        // One that cannot be opened there takes no turn; one whose driver fails at it does.
        if let Err(why) = seat.opens().await
            && why.fields.get("fault").is_none()
            && why.kind != ErrorKind::HarnessDropped.as_str()
        {
            return None;
        }
        if !self.seats().iter().any(|one| Arc::ptr_eq(one, &seat)) {
            self.holds(&seat);
        }
        Some(At { seat, effort })
    }
}
