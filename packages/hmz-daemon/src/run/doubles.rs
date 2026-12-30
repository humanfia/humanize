//! What the tests here check against, in place of what other parts of the daemon find.

use std::collections::{BTreeMap, BTreeSet};

use async_trait::async_trait;
use regex::Regex;

use super::drivers::{Drivers, EnvKind, Harness};
use crate::harness::spec::Spec;
use crate::plugins::{MACHINE_MIXINS, Serves};
use crate::seam::Failure;
use crate::seam::reach::{Nous, Reached, Route, Walk};

/// Humanize's own drivers, as their manifests say them.
pub struct Own;

const CLAUDE: &[&str] = &[
    "AskUserHook",
    "BlockingPreToolUseHook",
    "Fork",
    "ForkInPlace",
    "GoalCommand",
    "LoopCommand",
    "Memory",
    "PermissionRequestHook",
    "Steering",
    "SubagentStartHook",
    "SubagentStopHook",
];

const CODEX: &[&str] = &[
    "AskUserHook",
    "Fork",
    "ForkInPlace",
    "GoalCommand",
    "Memory",
    "PermissionRequestHook",
    "Steering",
    "SubagentStartHook",
    "SubagentStopHook",
];

impl Drivers for Own {
    fn harness(&self, name: &str) -> Result<Option<Harness>, String> {
        let (capabilities, reflective): (&[&str], &[&str]) = match name {
            "claude" => (CLAUDE, &["cli", "mcp"]),
            "codex" => (CODEX, &["cli", "mcp"]),
            "opencode" => (&["ForkInPlace"], &["cli", "mcp"]),
            "agy" => (&[], &["cli", "mcp"]),
            "litellm" => (&["Fork", "ForkInPlace"], &["mcp"]),
            // One added by hand.
            "mine" => (&["ForkInPlace"], &["cli", "mcp"]),
            _ => return Ok(None),
        };
        let class = |one: &&str| format!("{one}AgentMixin");
        Ok(Some(Harness {
            id: if name == "mine" { "acp" } else { name }.to_owned(),
            cli: name.to_owned(),
            capabilities: capabilities.iter().map(class).collect(),
            reflective: reflective
                .iter()
                .map(|one| (*one).to_owned())
                .collect::<BTreeSet<_>>(),
            nowhere: name == "litellm",
        }))
    }

    fn envs(&self) -> BTreeMap<String, EnvKind> {
        let ssh = r"\A(?:(?:[A-Za-z0-9_][A-Za-z0-9._%+-]*@)?[A-Za-z0-9_][A-Za-z0-9._-]*(?::[0-9]{1,5})?)\z";
        [
            "apple-container",
            "docker",
            "local",
            "slurm",
            "ssh",
            "swarm",
        ]
        .into_iter()
        .map(|id| {
            let kind = EnvKind {
                id: id.to_owned(),
                here_default: id != "ssh",
                address: (id == "ssh").then(|| Regex::new(ssh).unwrap()),
                builtin: true,
                serves: Serves {
                    listed: MACHINE_MIXINS.map(|one| one.1.to_owned()).into(),
                    unsaid: false,
                },
            };
            (id.to_owned(), kind)
        })
        .collect()
    }
}

/// A nous book: each virtual nous by the concrete ones it comes to, in order, and what each
/// concrete one hands on to. Then the harnesses whose driver has not said what it is.
#[derive(Default, Clone)]
pub struct Book(
    pub Vec<(&'static str, Vec<&'static str>)>,
    pub Vec<&'static str>,
);

fn route(nous: &str) -> Route {
    let read = Spec::read(nous, &|_| Ok(true)).unwrap();
    Route {
        nous: nous.to_owned(),
        harness: read.harness,
        provider: read.provider,
        model: read.model,
        effort: read.effort,
    }
}

#[async_trait]
impl Nous for Book {
    fn walk(&self, _: &str) -> Result<Box<dyn Walk>, Failure> {
        unreachable!("nothing here takes a turn")
    }

    async fn routes(&self, roots: &[String]) -> Vec<Result<Vec<Reached>, Failure>> {
        let reached = |route: Route| Reached {
            unsaid: self.1.contains(&route.harness.as_str()),
            route,
        };
        let all = roots.iter().map(|root| self.all(root));
        all.map(|all| Ok(all?.into_iter().map(reached).collect()))
            .collect()
    }

    fn entry(&self, root: &str) -> Result<Route, Failure> {
        let first = self.all(root)?.into_iter().next();
        Ok(first.expect("a nous comes to one at the least"))
    }

    fn candidates(&self, root: &str) -> Result<Vec<Route>, Failure> {
        self.all(root)
    }
}

impl Book {
    fn all(&self, root: &str) -> Result<Vec<Route>, Failure> {
        let held = self.0.iter().find(|one| one.0 == root);
        match held {
            Some((_, all)) if root.contains('/') => {
                let own = std::iter::once(root).chain(all.iter().copied());
                Ok(own.map(route).collect())
            }
            Some((_, all)) => Ok(all.iter().map(|one| route(one)).collect()),
            None if root.contains('/') => Ok(vec![route(root)]),
            None => {
                let named = crate::wire::pyjson::quoted(root);
                let why = format!("{named} is no nous written down");
                Err(Failure::refused(400, why))
            }
        }
    }
}
