//! The routes an agent's turns may take, each made out as the harness, account and model there.

use std::collections::{BTreeSet, HashMap};
use std::path::Path;
use std::sync::{Arc, Mutex};

use crate::wire::harness::{Account, Agent, Profile, Strictness};
use futures_util::future::join_all;
use serde_json::Value;

use super::Harnesses;
use super::answers::spelled;
use super::seat::Seat;
use super::spec::AUTO;
use crate::coganchor::fence::BACKENDS;
use crate::plugins::{DiscoveredPlugin, Wanted};
use crate::seam::Failure;
use crate::seam::reach::{Driving as How, Nous, Prices, Route};
use crate::session::lock;

/// What a rung taken by a fleet of agents at once is written after.
const SWARM: &str = "swarm";
/// The one rung listed for a harness no ladder is known of.
const UNSAID: &str = "as configured";

/// One route, with what takes a turn there.
#[derive(Clone)]
pub struct Plan {
    pub plugin: DiscoveredPlugin,
    /// The harness by its driver's id, or by the name it was added under.
    pub harness: String,
    /// The command of one that was added.
    pub command: Option<Vec<String>>,
    pub provider: String,
    pub account: Option<Account>,
    pub model: String,
    /// The rung the route itself names, or "".
    pub effort: String,
}

impl Plan {
    /// The harness by its driver's id, which is what a flow is told: that of the protocol for one
    /// added by hand.
    pub fn id(&self) -> &str {
        &self.plugin.manifest.id
    }

    fn words(&self, name: &str) -> Option<BTreeSet<String>> {
        let said = self.plugin.manifest.words(name)?;
        Some(said.into_iter().map(str::to_owned).collect())
    }

    /// The agent mixins its harness serves.
    pub fn capabilities(&self) -> BTreeSet<String> {
        self.words("agent-mixins").unwrap_or_default()
    }

    /// How it takes a run's tools.
    pub fn reflective(&self) -> BTreeSet<String> {
        let modes = self.plugin.manifest.reflective().into_iter();
        modes.map(str::to_owned).collect()
    }

    pub fn needs_environment(&self) -> bool {
        self.plugin.manifest.driver["environment"] != Value::Bool(false)
    }

    pub fn forks(&self) -> bool {
        let serves = self.capabilities();
        serves.contains("fork") || serves.contains("fork-in-place")
    }

    pub fn route(&self) -> Route {
        let route = Route {
            nous: String::new(),
            harness: self.harness.clone(),
            provider: self.provider.clone(),
            model: self.model.clone(),
            effort: self.effort.clone(),
        };
        Route {
            nous: spelled(&route),
            ..route
        }
    }
}

/// A route made out, or why nothing here can take a turn there, where more is known of that.
pub type Planned = Result<Arc<Plan>, Option<Failure>>;

/// One agent, as every session of it is driven.
pub struct Who {
    pub harnesses: Arc<Harnesses>,
    pub name: String,
    pub how: How,
    /// The nous its turns are walked from.
    pub root: String,
    /// Whether that is a nous somebody wrote, and not a route.
    pub written: bool,
    /// The rung it was given itself, which goes with a turn to every route that names none.
    pub effort: String,
    pub own: Arc<Plan>,
    pub nous: Option<Arc<dyn Nous>>,
    /// The price list as it stood when the agent was opened.
    pub prices: Option<Arc<dyn Prices>>,
    /// The account its turns were last taken as at each other route, which is its own to go on as
    /// even once it is removed.
    pub taken_as: Mutex<HashMap<String, Account>>,
}

/// A rung that says one.
pub(super) fn named(effort: &str) -> Option<&str> {
    Some(effort).filter(|one| !one.is_empty() && *one != AUTO)
}

impl Who {
    /// Another agent like this one, whose own conversation has got to a model and a rung: those
    /// are its own, but for one walked from a nous somebody wrote, whose entry they are not.
    pub fn copied(&self, name: &str, (model, effort): (String, String)) -> Self {
        let has_moved = (&model, &effort) != (&self.own.model, &self.own.effort);
        let own = match has_moved && !self.written {
            true => Arc::new(Plan {
                model,
                effort,
                ..(*self.own).clone()
            }),
            false => self.own.clone(),
        };
        let (root, effort) = match self.written {
            true => (self.root.clone(), self.effort.clone()),
            false => (own.route().nous, own.effort.clone()),
        };
        Self {
            harnesses: self.harnesses.clone(),
            name: name.to_owned(),
            how: How {
                name: name.to_owned(),
                copies: true,
                beside: true,
                ..self.how.clone()
            },
            root,
            effort,
            own,
            nous: self.nous.clone(),
            prices: self.prices.clone(),
            taken_as: Mutex::default(),
            ..*self
        }
    }

    /// What its sessions are priced by: the list of its run, where it is of one.
    pub fn prices(&self) -> Option<Arc<dyn Prices>> {
        let own = self.how.prices.as_ref().and_then(|one| one.get());
        own.or(self.prices.as_ref()).cloned()
    }

    /// What a turn picks the cheapest route by: the list of its run, or as it is kept now.
    pub fn listed(&self) -> Option<Arc<dyn Prices>> {
        if self.how.prices.is_some() {
            return self.prices();
        }
        self.harnesses.means.prices.as_ref()?().ok()
    }

    /// The book a turn is walked by: the one its run read, or as it stands now.
    pub fn book(&self) -> Result<Option<Arc<dyn Nous>>, Failure> {
        match (&self.how.nous, &self.harnesses.means.nous) {
            (None, Some(books)) => books.read().map(Some),
            _ => Ok(self.nous.clone()),
        }
    }

    pub fn strictness(&self) -> Strictness {
        self.how.strictness.unwrap_or(Strictness::Off)
    }

    /// The rung a reading of the nous somebody wrote now begins at, "" for none said, where that
    /// is still this agent's own model: its conversation goes on there, whatever rung it was
    /// opened at.
    pub fn begins(&self, nous: &dyn Nous) -> Option<String> {
        let mut entry = self.written.then(|| nous.entry(&self.root).ok())??;
        if let Some(harness) = self.called(&entry.harness) {
            entry.harness = harness;
        }
        self.runs(&entry).then_some(entry.effort)
    }

    /// What the harness of a name is called.
    fn called(&self, name: &str) -> Option<String> {
        let found = super::finds(&self.harnesses.places, name);
        Some(found.ok()??.2)
    }

    fn runs(&self, route: &Route) -> bool {
        let own = &self.own;
        own.harness == route.harness && own.provider == route.provider && own.model == route.model
    }

    /// Whether a route is this agent's own: the one a nous somebody wrote `begins` at, and no other
    /// node of it, or else at its rung or at none.
    fn owns(&self, route: &Route, begins: Option<&str>) -> bool {
        let rung = named(&route.effort);
        let at = |effort| rung == named(effort);
        let own = if self.written {
            begins.is_some_and(at)
        } else {
            rung.is_none() || at(&self.own.effort)
        };
        own && self.runs(route)
    }

    /// Whether a conversation is had at this agent's own route, by it or by one it is a copy of.
    pub fn has(&self, of: &Seat) -> bool {
        let (model, effort) = of.runs_at();
        let at = Route {
            model,
            effort,
            ..of.plan.route()
        };
        let opened = Some(&*self.own.effort);
        Arc::ptr_eq(&of.plan, &self.own) || self.how.copies && self.owns(&at, opened)
    }

    /// The route made out: this agent's own, another, or, where nothing here can take a turn
    /// there, what is known of why.
    pub async fn plan(&self, route: &Route, begins: Option<&str>) -> Planned {
        // As it was opened, whatever has become since of a CLI somebody added.
        if self.owns(route, begins) {
            return Ok(self.own.clone());
        }
        let harness = self.called(&route.harness).ok_or(None)?;
        let route = Route {
            harness,
            ..route.clone()
        };
        if self.owns(&route, begins) {
            return Ok(self.own.clone());
        }
        let found = self.harnesses.finds(&route.harness, Wanted::Driven).await;
        let (plugin, command, _) = found?.ok_or(None)?;
        let account = self.harnesses.account(&route.harness, &route.provider);
        let mut plan = Plan {
            plugin,
            harness: route.harness,
            command,
            account: None,
            provider: route.provider,
            model: route.model,
            effort: named(&route.effort).unwrap_or_default().to_owned(),
        };
        plan.account = match account {
            Ok(account) => account,
            Err(_) => Some(self.took(&plan).ok_or(None)?),
        };
        Ok(Arc::new(plan))
    }

    /// Notes the account a turn is to be taken as at a route.
    pub fn takes(&self, at: &Plan) {
        if let Some(account) = &at.account {
            lock(&self.taken_as).insert(at.route().nous, account.clone());
        }
    }

    /// The account a turn was last taken as at a route.
    fn took(&self, at: &Plan) -> Option<Account> {
        lock(&self.taken_as).get(&at.route().nous).cloned()
    }

    /// The rung a turn is pinned to by a route made out as `plan`. The entry of a nous is held to
    /// the one it now names, whatever its conversation was opened at.
    pub fn pins<'a>(&self, plan: &'a Arc<Plan>, route: &'a Route) -> &'a str {
        if self.written && Arc::ptr_eq(plan, &self.own) {
            &route.effort
        } else {
            &plan.effort
        }
    }

    /// The rung a turn at a route is taken at, "" for the harness's own: the one the route is
    /// `pinned` to, else the agent's, else the one asked for this turn, in the words of the harness
    /// there.
    pub async fn rung(&self, at: &Plan, pinned: &str, requested: Option<&str>) -> String {
        if let Some(pinned) = named(pinned) {
            return pinned.to_owned();
        }
        let level = named(&self.effort).or_else(|| requested.and_then(named));
        let Some(level) = level else {
            return String::new();
        };
        if at.harness == self.own.harness {
            return level.to_owned();
        }
        let Some(now) = self.profile(at).await else {
            return level.to_owned();
        };
        rung(self.profile(&self.own).await.as_ref(), &now, level)
    }

    pub async fn profile(&self, of: &Plan) -> Option<Profile> {
        let info = self.harnesses.info(&of.plugin).await?;
        Some(info.profile.clone())
    }

    /// What its run has every fence of its sessions put up by, None for what the settings choose.
    pub fn pinned(&self) -> Result<Option<&str>, Failure> {
        match self.how.fence.as_str() {
            "" => Ok(None),
            one if BACKENDS.contains(&one) => Ok(Some(one)),
            one => Err(Failure::refused(400, format!("{one} puts up no fence."))),
        }
    }

    /// The agent as a harness driver is told of it, at a route, a model and a rung.
    pub fn agent(
        &self,
        at: &Plan,
        model: &str,
        effort: &str,
        memory: Option<&Path>,
    ) -> Result<Agent, Failure> {
        let models = self.harnesses.means.models.as_ref();
        let offered = models.and_then(|one| one.offered(&at.harness, &at.provider));
        Ok(Agent {
            name: self.name.clone(),
            harness: at.harness.clone(),
            command: at.command.clone(),
            model: model.to_owned(),
            effort: named(effort).unwrap_or_default().to_owned(),
            service_tier: None,
            account: at.account.clone(),
            goals: self.how.beside.then_some(false),
            memory: Some(self.how.memory),
            memory_dir: memory.map(|one| one.to_string_lossy().into_owned()),
            strictness: self.strictness(),
            offered: offered.map(|one| one.models),
        })
    }

    /// Every other route its turns may take, made out.
    pub async fn others(&self) -> Result<Vec<(Route, Planned)>, Failure> {
        let Some(nous) = self.book()? else {
            return Ok(Vec::new());
        };
        let begins = self.begins(&*nous);
        let mut all = nous.routes(std::slice::from_ref(&self.root)).await;
        let all = all.pop().expect("one for each nous")?;
        // At once, so that those that are not ready are waited for together.
        let all = all.into_iter().map(async |one| {
            let plan = self.plan(&one.route, begins.as_deref()).await;
            (one.route, plan)
        });
        let all = join_all(all).await.into_iter();
        let own = |plan: &Arc<Plan>| Arc::ptr_eq(plan, &self.own);
        Ok(all.filter(|one| !one.1.as_ref().is_ok_and(own)).collect())
    }
}

/// Whether a harness has a word for a rung.
pub(super) fn takes(at: &Profile, effort: &str) -> bool {
    let swarms = at.swarms == Some(true);
    let bare = effort.strip_prefix(SWARM).filter(|_| swarms);
    let bare = bare.unwrap_or(effort);
    let has = |all: &[String]| all.iter().any(|one| one == bare);
    named(bare).is_none()
        || at.efforts.is_empty()
        || at.efforts == [UNSAID]
        || has(&at.efforts)
        || at.beyond.as_deref().is_some_and(has)
}

/// How hard an agent goes on thinking at another harness, in that one's words.
///
/// A word it has is left alone. Else every ladder is written hardest first, and the rung is as far
/// down as it was: not thinking at all is read by what it means, at the bottom alone.
fn rung(was: Option<&Profile>, now: &Profile, effort: &str) -> String {
    let swarms = |one: &Profile| one.swarms == Some(true);
    let mut effort = effort;
    if was.is_some_and(swarms) && !swarms(now) {
        effort = effort.strip_prefix(SWARM).unwrap_or(effort);
    }
    if takes(now, effort) {
        return effort.to_owned();
    }
    let unthinking = |one: &str| matches!(one, "off" | "none");
    let bottom = now.efforts.len() - 1;
    if unthinking(effort) && unthinking(&now.efforts[bottom]) {
        return now.efforts[bottom].clone();
    }
    let ladder = was.map_or(&[][..], |one| &one.efforts);
    let at = ladder.iter().position(|one| one == effort).unwrap_or(0);
    let onto = &now.efforts[at.min(bottom)];
    if unthinking(onto) && !unthinking(effort) && bottom > 0 {
        return now.efforts[bottom - 1].clone();
    }
    onto.clone()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// What the Python `nous.rung` answered for the same ladders.
    #[test]
    fn a_rung_is_carried_to_another_ladder() {
        let profile = |said: &Value| -> Profile {
            let mut whole = json!({
                "name": "x", "aliases": ["x"], "home_var": "", "home_dir": "", "logs": [],
            });
            let said = said.as_object().unwrap().clone();
            whole.as_object_mut().unwrap().extend(said);
            serde_json::from_value(whole).unwrap()
        };
        let table: Vec<Value> = serde_json::from_str(include_str!("tests/rungs.json")).unwrap();
        for row in table {
            let was = (!row["was"].is_null()).then(|| profile(&row["was"]));
            let effort = row["effort"].as_str().unwrap();
            let now = profile(&row["now"]);
            assert_eq!(rung(was.as_ref(), &now, effort), row["is"], "{row}");
        }
    }
}
