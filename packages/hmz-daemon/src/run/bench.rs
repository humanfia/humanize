//! What an admission turns on, as a test says it: flows, agents, prices and where they come from.

use std::any::Any;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use crate::wire::flow::FlowSpec;
use crate::wire::harness::{
    Account, AgentCheckResult, Counting, Predicted, Prediction, Strictness, Usage as Tokens,
};
use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::admission::{Books, Check, Checks, Grounds, Listings};
use super::doubles::{Book, Own};
use crate::flow::{Printed, Ready};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Both, Declares, Flows, Found, NamedBy};
use crate::seam::money;
use crate::seam::reach::{Accounts, Nous, Prices, Quote};
use crate::session::lock;

/// Everything of it. What an agent says of itself goes by its model.
#[derive(Default)]
pub struct Bench {
    pub flows: Vec<FlowSpec>,
    /// Flows that are there and will not load.
    pub broken: Vec<&'static str>,
    /// The directory every flow is said to be in.
    pub at: Mutex<PathBuf>,
    pub book: Book,
    pub due: Mutex<bool>,
    /// Every question an agent was asked.
    pub asked: Mutex<Vec<Check>>,
    /// Whether what is kept of the price list cannot be read.
    pub unpriced: std::sync::atomic::AtomicBool,
    /// Whether it cannot be once it was asked to be brought up to date.
    pub spoils: std::sync::atomic::AtomicBool,
    /// Whether the price list is never brought up to date.
    pub slow: std::sync::atomic::AtomicBool,
    /// Whether bringing the price list up to date panics.
    pub breaks: std::sync::atomic::AtomicBool,
    /// What has each worker a flow was asked in stay for its epic.
    pub kept: Mutex<Vec<Box<dyn Any + Send + Sync>>>,
    /// Whether such a worker goes before its epic starts.
    pub leaves: std::sync::atomic::AtomicBool,
    /// Whether the epic each such worker was asked for was to run here.
    pub here: Mutex<Vec<bool>>,
    /// How often the price list was waited for, and how often it was only asked for.
    pub fetched: [AtomicUsize; 2],
}

/// Where a flow is found as well, a sign-in written into it, and how that is shown.
pub const SIGNED: &str = "git+https://me:TOKEN@h.test/";
pub const SHOWN: &str = "git+https://***@h.test/";

/// The flow a declaration is written down as.
pub fn flow(said: Value) -> FlowSpec {
    serde_json::from_value(said).expect("a flow's declaration")
}

impl Bench {
    pub fn grounds(self: &Arc<Self>, places: &Places) -> Grounds {
        Grounds {
            places: places.clone(),
            flows: self.clone(),
            declares: self.clone(),
            drivers: Arc::new(Own),
            accounts: self.clone(),
            books: self.clone(),
            listings: self.clone(),
            checks: self.clone(),
        }
    }
}

#[async_trait]
impl Flows for Bench {
    async fn find(&self, _: &Path, named: &str, _: NamedBy<'_>) -> Result<Found, Failure> {
        let read = ["git+file:///", SIGNED].map(|at| named.strip_prefix(at));
        let named = read.into_iter().flatten().next().unwrap_or(named);
        let broken = self.broken.contains(&named);
        if !broken && !self.flows.iter().any(|one| one.name == named) {
            let why = format!("there is no flow {named}");
            return Err(Failure::new("FlowNotFound", why));
        }
        Ok(Found {
            named: named.to_owned(),
            entry: "F".to_owned(),
            format: "0".to_owned(),
            at: lock(&self.at).clone(),
            ..Found::default()
        })
    }
    async fn offered(&self, _: &Path) -> Vec<(String, String)> {
        let all = self.flows.iter().filter(|one| !one.hidden);
        let all = all.map(|one| (one.name.clone(), one.description.clone()));
        let broken = self
            .broken
            .iter()
            .map(|one| ((*one).to_owned(), String::new()));
        all.chain(broken).collect()
    }
}

#[async_trait]
impl Declares for Bench {
    async fn stays(
        &self,
        flow: &Found,
        given: Map<String, Value>,
        (printed, is_here): (&Arc<Printed>, bool),
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        lock(&self.here).push(is_here);
        printed.prints("loaded");
        let both = self.both(flow, given).await?;
        let (ready, asked) = Ready::new();
        if !self.leaves.load(Ordering::Relaxed) {
            lock(&self.kept).push(Box::new(asked));
        }
        Ok((both, Some(ready)))
    }
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure> {
        let found = self.flows.iter().find(|one| one.name == flow.named);
        found
            .cloned()
            .ok_or_else(|| Failure::new("FlowError", "it will not load"))
    }
    async fn params(
        &self,
        _: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        if given.contains_key("bad") {
            return Err(Failure::new("ParamsError", "bad: no"));
        }
        Ok(given)
    }
}

impl Accounts for Bench {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        let saved = (harness, name) == ("claude", "work");
        Ok(saved.then(|| serde_json::from_value(json!({"cli": harness, "name": name})).unwrap()))
    }
}

impl Books for Bench {
    fn read(&self) -> Result<Arc<dyn Nous>, Failure> {
        Ok(Arc::new(self.book.clone()))
    }
}

#[async_trait]
impl Listings for Bench {
    fn due(&self) -> bool {
        *lock(&self.due)
    }
    fn refresh(&self) {
        self.fetched[1].fetch_add(1, Ordering::Relaxed);
        if self.spoils.load(Ordering::Relaxed) {
            self.unpriced.store(true, Ordering::Relaxed);
        }
    }
    async fn ready(&self) {
        self.fetched[0].fetch_add(1, Ordering::Relaxed);
        assert!(!self.breaks.load(Ordering::Relaxed), "it is broken");
        if self.slow.load(Ordering::Relaxed) {
            std::future::pending::<()>().await;
        }
    }
    fn read(&self) -> Result<Arc<dyn Prices>, Failure> {
        if self.unpriced.load(Ordering::Relaxed) {
            let why = "the price of opus is not a number";
            return Err(Failure::new("ValueError", why));
        }
        Ok(Arc::new(Listed))
    }
}

/// A price list of a few models.
pub struct Listed;

impl Prices for Listed {
    fn quote(&self, model: &str, _: &Tokens) -> Result<Quote, Failure> {
        Ok(Quote {
            dollars: 1.0,
            complete: ["opus", "n", "m"].contains(&model),
            counting: money::Counting::Exact,
        })
    }
    fn sheet(&self) -> Value {
        json!({})
    }
}

#[async_trait]
impl Checks for Bench {
    async fn agent(&self, check: Check) -> Result<AgentCheckResult, Failure> {
        lock(&self.asked).push(check.clone());
        let model = check.at.model.as_str();
        if model == "gone" {
            let why = "there is no model gone";
            return Err(Failure::new("HarnessUnrecoverable", why));
        }
        let (counting, uncounted) = match model {
            "m" => (Counting::Unknown, ""),
            "n" => (
                Counting::Accounted,
                "counts what it spends off its own records",
            ),
            "x" => (Counting::Unknown, "is asked nothing"),
            _ => (Counting::Exact, ""),
        };
        let held = match check.strictness {
            Strictness::Off => true,
            Strictness::Accounted => counting != Counting::Unknown,
            Strictness::Exact => counting == Counting::Exact,
        };
        let (holder, why) = match model {
            "refuses" => (Predicted::Refused, "it refuses this"),
            "n" => (Predicted::Placement, ""),
            "opus" => (Predicted::Native, ""),
            _ => (Predicted::Start, ""),
        };
        Ok(AgentCheckResult {
            counting,
            uncounted: if held { "" } else { uncounted }.to_owned(),
            unheld: match model {
                "refuses" => "it refuses this",
                "unheld" if check.probe => "nothing here holds it",
                _ => "",
            }
            .to_owned(),
            prediction: (model != "odd").then(|| Prediction {
                holder,
                why: why.to_owned(),
            }),
        })
    }
}
