//! Everywhere a turn of a run's agents may be taken, and what of it a cost limit cannot hold.

use std::collections::BTreeMap;

use crate::wire::harness::{AgentCheckResult, Counting, Strictness, Usage};
use serde_json::{Map, Value, json};

use super::admission::{Check, Checks};
use super::figures::general;
use super::specs::{AgentSpec, nous};
use crate::seam::Failure;
use crate::seam::reach::{Prices, Reached};

/// One of them, as an agent of the role would take a turn there.
#[derive(Debug, Clone, PartialEq)]
pub struct Route {
    /// `<nous> (via <role>[=<given>])`, with what the role was given where that is another.
    pub said: String,
    pub model: String,
    pub counting: Counting,
    /// What keeps that from holding a cost limit, or "" for nothing said.
    pub uncounted: String,
    /// What the driver said of it, or None where it could not be asked.
    pub told: Option<AgentCheckResult>,
    /// Whether it is where the agent's first turn is taken.
    pub first: bool,
}

impl Route {
    /// What would hold an agent here, as `flows.check` answers it.
    pub fn holder(&self) -> Option<Value> {
        let predicted = self.told.as_ref()?.prediction.as_ref()?;
        let mut said = json!({"route": self.said, "holder": predicted.holder});
        if !predicted.why.is_empty() {
            said["why"] = json!(predicted.why);
        }
        Some(said)
    }
}

/// By what each agent is called, in the order its walk comes to them.
#[derive(Debug, Default)]
pub struct Routes(pub Vec<(String, Vec<Route>)>);

/// What of a run a cost limit cannot hold.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Uncapped {
    /// In words, or "" for nothing.
    pub why: String,
    /// Whether that refuses a run held strictly, rather than leaving it to be asked again.
    pub refuses: bool,
}

/// Each once, in the order they come.
fn once<'a>(all: impl Iterator<Item = &'a str>) -> Vec<&'a str> {
    let mut held: Vec<&str> = Vec::new();
    for one in all {
        if !held.contains(&one) {
            held.push(one);
        }
    }
    held
}

fn holds(level: Strictness, counting: Counting) -> bool {
    match level {
        Strictness::Off => true,
        Strictness::Accounted => counting != Counting::Unknown,
        Strictness::Exact => counting == Counting::Exact,
    }
}

impl Routes {
    /// What would hold each agent at each of them, where that can be told: where its first turn is
    /// taken before the rest.
    pub fn holders(&self) -> Map<String, Value> {
        let told = |all: &[Route]| {
            let (first, rest): (Vec<_>, Vec<_>) = all.iter().partition(|one| one.first);
            let all = first.into_iter().chain(rest);
            all.filter_map(Route::holder).collect::<Vec<_>>()
        };
        let all = self.0.iter().map(|(label, all)| (label.clone(), told(all)));
        let all = all.filter(|(_, told)| !told.is_empty());
        all.map(|(label, told)| (label, Value::Array(told)))
            .collect()
    }

    /// Adds every route the walk of an agent can come to, each asked of its own driver but the
    /// first, which has been. One where no agent of the role takes a turn, which a walk passes
    /// by, is none; one whose driver cannot be asked, or has not said what it is, is not known to
    /// say what it spends.
    pub async fn add(
        &mut self,
        label: &str,
        agent: &AgentSpec,
        own: &AgentCheckResult,
        check: Check,
        reached: Vec<Reached>,
        checks: &dyn Checks,
    ) -> Result<(), Failure> {
        let given = agent.root();
        let first = nous(
            &agent.harness.cli,
            &agent.provider,
            &agent.model,
            &agent.effort,
        );
        let mut all = Vec::new();
        for Reached { route: at, unsaid } in reached {
            let told = if at.nous == first {
                Some(own.clone())
            } else if unsaid {
                None
            } else {
                let asked = Check {
                    at: at.clone(),
                    ..check.clone()
                };
                match checks.agent(asked).await {
                    Ok(told) => Some(told),
                    Err(why) if why.kind == "HarnessUnrecoverable" => continue,
                    Err(_) => None,
                }
            };
            let via = if at.nous == given {
                label.to_owned()
            } else {
                format!("{label}={given}")
            };
            all.push(Route {
                said: format!("{} (via {via})", at.nous),
                model: at.model,
                counting: told.as_ref().map_or(Counting::Unknown, |one| one.counting),
                uncounted: told
                    .as_ref()
                    .map_or_else(String::new, |one| one.uncounted.clone()),
                told,
                first: at.nous == first,
            });
        }
        self.0.push((label.to_owned(), all));
        Ok(())
    }

    /// What of these a cost cannot stop. `stale` where the start reads another price list than
    /// this one, which then says nothing yet.
    pub fn uncapped(
        &self,
        listing: &dyn Prices,
        cost: f64,
        level: Strictness,
        stale: bool,
    ) -> Result<Uncapped, Failure> {
        let cost = general(cost);
        let all: Vec<&Route> = self.0.iter().flat_map(|one| &one.1).collect();
        let blind: Vec<&Route> = all
            .iter()
            .copied()
            .filter(|one| !holds(level, one.counting))
            .collect();
        let stale = stale && !all.is_empty();
        if stale && blind.is_empty() {
            return Ok(Uncapped {
                why: format!("the price list needs refreshing before cost={cost} can be checked"),
                refuses: false,
            });
        }
        // A turn is charged for some of each at the least.
        let one = |name: &str| (name.to_owned(), 1.0);
        let least = Usage {
            kinds: BTreeMap::from([one("input"), one("output")]),
            ..Usage::default()
        };
        let mut unpriced = Vec::new();
        for one in all.iter().filter(|_| !stale) {
            if !listing.quote(&one.model, &least)?.complete {
                unpriced.push(one.said.as_str());
            }
        }
        let mut said = Vec::new();
        let unpriced = once(unpriced.into_iter());
        if !unpriced.is_empty() {
            said.push(format!("nobody lists a price for {}", unpriced.join(", ")));
        }
        let plain = blind.iter().filter(|one| one.uncounted.is_empty());
        let plain = once(plain.map(|one| one.said.as_str()));
        if !plain.is_empty() {
            let runs = if plain.len() == 1 {
                "it runs"
            } else {
                "they run"
            };
            said.push(format!(
                "{} cannot say what each model {runs} spends",
                plain.join(", ")
            ));
        }
        let reasoned = blind.iter().filter(|one| !one.uncounted.is_empty());
        for route in once(reasoned.map(|one| one.said.as_str())) {
            let why = blind
                .iter()
                .find(|one| one.said == route && !one.uncounted.is_empty());
            let why = why.map_or("", |one| &one.uncounted);
            said.push(format!("{route} {why}"));
        }
        if said.is_empty() {
            return Ok(Uncapped::default());
        }
        Ok(Uncapped {
            why: format!(
                "{}, so cost={cost} cannot stop what it spends",
                said.join(", and ")
            ),
            refuses: true,
        })
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use crate::wire::harness::{Permission, Preset};

    use super::super::bench::{Bench, Listed};
    use super::super::doubles::{Book, Own};
    use super::super::holding::Reach;
    use super::super::specs::parse_agents;
    use super::*;
    use crate::seam::reach::Nous;
    use crate::session::lock;

    /// One whose driver has not said what it is is a route all the same, is not asked, and is told
    /// with every other that cannot say what it spends.
    #[tokio::test]
    async fn a_route_whose_driver_has_not_said_what_it_is_cannot_hold_a_cost() {
        let (first, behind) = ("claude/opus:high", "codex/n:low");
        let nous = vec![("fast", vec![first, behind, "agy/n:low"])];
        let book = Book(nous, vec!["codex", "agy"]);
        let agents = parse_agents(&["a=fast".to_owned()], &Own, &book).unwrap();
        let bench = Arc::new(Bench::default());
        let check = Check {
            role: "a".to_owned(),
            at: book.entry("fast").unwrap(),
            strictness: Strictness::Exact,
            permission: Permission {
                preset: Preset::WorkspaceWrite,
                network: true,
                granular: None,
            },
            reach: Reach::default(),
            probe: false,
        };
        let own = bench.agent(check.clone()).await.unwrap();
        let mut routes = Routes::default();
        let reached = book.routes(&["fast".to_owned()]).await.remove(0).unwrap();
        let added = routes.add("a", &agents[0], &own, check, reached, &*bench);
        added.await.unwrap();
        assert_eq!(lock(&bench.asked).len(), 1);
        let found = &routes.0[0].1;
        let said: Vec<_> = found.iter().map(|one| &*one.said).collect();
        assert_eq!(
            said,
            [
                format!("{first} (via a=fast)"),
                format!("{behind} (via a=fast)"),
                "agy/n:low (via a=fast)".to_owned(),
            ]
        );
        let uncapped = routes.uncapped(&Listed, 5.0, Strictness::Exact, false);
        let why = "codex/n:low (via a=fast), agy/n:low (via a=fast) cannot say what each model \
                   they run spends, so cost=5 cannot stop what it spends";
        assert_eq!(uncapped.unwrap().why, why);
    }
}
