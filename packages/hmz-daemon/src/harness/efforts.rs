//! An effort of one turn, asked about before anything is opened for it.

use std::pin::pin;
use std::sync::Arc;

use crate::wire::harness::{ErrorKind, Permission};
use crate::wire::pyjson::quoted;
use futures_util::stream::{self, StreamExt};

use super::answers::spelled;
use super::driver::Driver;
use super::plan::{Plan, Who, takes};
use super::rounds::objective;
use super::seat::Seat;
use super::walk::{admits, bars, plainly};
use crate::seam::Failure;
use crate::seam::agent::Rung;

/// The conversation of a route, among those a session was had in.
pub(super) fn held(who: &Who, seats: &[Arc<Seat>], at: &Arc<Plan>) -> Option<Arc<Seat>> {
    let same = |one: &&Arc<Seat>| {
        Arc::ptr_eq(&one.plan, at)
            // Its own conversation is the entry's alone, whatever rung that was opened at.
            || !Arc::ptr_eq(&one.plan, &who.own)
                && spelled(&one.plan.route()) == spelled(&at.route())
    };
    seats.iter().find(same).cloned()
}

/// Whether a route takes a turn at a rung, at the model its conversation runs at now.
pub(super) async fn is_taken(
    who: &Who,
    at: &Plan,
    (held, rung): (Option<&Arc<Seat>>, &str),
    permission: &Permission,
) -> bool {
    let model = held.map(|seat| seat.runs_at().0);
    let model = model.as_ref().unwrap_or(&at.model);
    let told = admits(who, at, (model, rung), &plainly(permission.clone())).await;
    // With nothing of a machine asked, `unheld` is the harness's own refusal of the permission,
    // which holds wherever it is opened.
    told.map_or_else(|why| !bars(&why), |told| told.unheld.is_empty())
}

impl Driver {
    /// Refuses a word the harness has none of. One nobody can ask of the harness is left to the
    /// turn.
    pub(super) async fn has_word(&self, effort: &str) -> Result<(), Failure> {
        let Some(profile) = self.who.profile(&self.who.own).await else {
            return Ok(());
        };
        if takes(&profile, effort) {
            return Ok(());
        }
        let why = format!(
            "{} cannot be asked to think at {}; expected one of {}",
            profile.name,
            quoted(effort),
            profile.efforts.join(", ")
        );
        Err(Failure::new("ValueError", why))
    }

    /// Refuses an effort no route takes, of all a turn comes to where none of them can take it.
    pub(super) async fn is_met(&self, asked: &Rung) -> Result<(), Failure> {
        let who = &self.who;
        let talk = asked.session.as_ref().and_then(|of| self.talk(of));
        let (root, seats) = match &talk {
            None => (who.root.clone(), Vec::new()),
            Some(talk) if !asked.forking => (talk.root(), talk.seats()),
            // As the fork will be: where its parent is now, from its own nous if that is there.
            Some(talk) => {
                let seat = talk.current();
                let elsewhere = (!who.has(&seat)).then(|| spelled(&seat.plan.route()));
                (elsewhere.unwrap_or_else(|| who.root.clone()), vec![seat])
            }
        };
        let nous = who.book()?;
        let begins = nous.as_deref().and_then(|nous| who.begins(nous));
        let routes = if let Some(nous) = nous {
            nous.candidates(&root)?
        } else {
            let at = talk.as_ref().map(|talk| talk.current().plan.route());
            vec![at.unwrap_or_else(|| who.own.route())]
        };
        let goal = objective(who, &asked.prompt).is_some();
        // Made out at once, so that the drivers not ready are waited for together, and none that
        // comes after a route that takes it.
        let at_once = routes.len().max(1);
        let plans = stream::iter(routes).map(async |route| {
            let plan = who.plan(&route, begins.as_deref()).await;
            plan.ok().map(|plan| (route, plan))
        });
        let mut plans = pin!(plans.buffered(at_once));
        while let Some(made) = plans.next().await {
            let Some((route, plan)) = made else {
                continue;
            };
            let own = Arc::ptr_eq(&plan, &who.own);
            let pursues = own || !goal || plan.capabilities().contains("goal-command");
            if !pursues || !asked.modes.is_subset(&plan.reflective()) {
                continue;
            }
            let pin = who.pins(&plan, &route);
            let rung = who.rung(&plan, pin, Some(&asked.effort)).await;
            let at = held(who, &seats, &plan);
            if is_taken(who, &plan, (at.as_ref(), &rung), &asked.permission).await {
                return Ok(());
            }
        }
        let why = format!(
            "{root} has no model for effort {}. Use \"Refresh models\" under the account's models to \
             refresh its catalogue.",
            quoted(&asked.effort)
        );
        Err(Failure::new(ErrorKind::HarnessMissing.as_str(), why))
    }
}
