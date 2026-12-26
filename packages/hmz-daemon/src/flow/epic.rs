//! One epic as its worker's calls reach it: its tree of calls, what each was handed, and what the
//! whole of it shares.

use std::collections::{BTreeMap, HashMap};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock, Weak};

use hmz_wire::flow::{ErrorKind, OutworlderHandle, PoolHandle};
use serde_json::{Map, json};
use tokio::sync::Notify;
use tokio_util::sync::CancellationToken;

use super::artifacts::Artifacts;
use super::budget::Capped;
use super::failing::failure;
use super::held::{Env, Held, Listed, Place, View};
use super::journal::{Journal, Past};
use super::permission;
use super::pools::PoolView;
use super::resolving::Installed;
use super::roles::Grant;
use super::sessions::{Line, Session};
use super::skills::Brought;
use super::talk::Talk;
use super::tree::{Call, Live};
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::env::EnvDriver;
use crate::seam::flow::Launch;
use crate::seam::money::{Counting, Usage};
use crate::seam::reach::Parts;
use crate::seam::record::Record;
use crate::seam::run::{Outworlder, Told};
use crate::session::lock;

/// An agent as one role of one call has it, or as derived from that.
pub struct Agent {
    pub id: String,
    /// The role, with its index where it is one of several.
    pub role: String,
    pub driver: Arc<dyn AgentDriver>,
    pub grant: Grant,
    pub call: Arc<Call>,
    pub line: Arc<Line>,
    /// The skills its role names, as they were found.
    pub brought: Arc<Brought>,
}

/// Whoever answers as an outworlder role of one call.
pub struct Outside {
    pub role: String,
    /// The role the run filled it for, which whoever answers knows it by.
    pub asked_as: String,
    pub call: Arc<Call>,
}

/// One session of an outworlder.
pub struct Asking {
    pub role: String,
    /// Whom it is a session of, as [`Outside::asked_as`].
    pub asked_as: String,
    /// `<role>/<n>`.
    pub name: String,
    /// The hash of the page its questions are answered in, or "".
    pub face: String,
}

/// What a worker names by an id.
#[derive(Clone)]
pub enum Handle {
    Agent(Arc<Agent>),
    Outside(Arc<Outside>),
    Env(Arc<Env>),
    Pool(Arc<PoolView>),
    Session(Arc<Session>),
    Asking(Arc<Asking>),
}

/// What an epic is loaded with, before it runs.
pub struct Loaded {
    /// The drivers of each agent role, in the order the roles were given.
    pub agents: Vec<(String, Vec<Arc<dyn AgentDriver>>)>,
    pub envs: Vec<(String, Arc<dyn EnvDriver>)>,
    pub workspace: Arc<dyn EnvDriver>,
    /// Where the flow runs, where that was said.
    pub flow_env: Option<Arc<dyn EnvDriver>>,
    pub past: Option<Past>,
    /// What a person should know of how it was loaded.
    pub notices: Vec<String>,
}

pub struct Epic {
    pub me: Weak<Self>,
    pub launch: Launch,
    pub loaded: Loaded,
    pub parts: Parts,
    pub installed: Installed,
    pub person: Arc<dyn Outworlder>,
    pub talk: Arc<Talk>,
    /// How well what is spent is to be known for a finite cost to hold it.
    pub strict: Counting,
    pub told: OnceLock<Arc<dyn Told>>,
    pub record: OnceLock<Arc<dyn Record>>,
    pub journal: OnceLock<Arc<Journal>>,
    pub root: OnceLock<Arc<Call>>,
    pub workspace: Arc<Place>,
    pub calls: Mutex<BTreeMap<u64, Arc<Call>>>,
    pub handles: Mutex<HashMap<String, Handle>>,
    pub held: Mutex<Held>,
    /// Every environment made from another, closed as the epic ends.
    pub derived: Mutex<Vec<Arc<dyn EnvDriver>>>,
    pub capped: Mutex<Capped>,
    pub skills: Mutex<HashMap<(String, String), super::begin::Bringing>>,
    /// How many sessions each role of an outworlder opened, which numbers the next.
    pub asked: Mutex<HashMap<String, u64>>,
    /// How many turns of agents are under way.
    pub turning: Mutex<usize>,
    /// Whether what a turn spent could not be written down: no further one is taken.
    pub unaccounted: AtomicBool,
    /// The first spend a finite cost of the epic could not count.
    pub uncounted: Mutex<Option<Failure>>,
    pub artifacts: Mutex<Artifacts>,
    /// What lets go of what ended calls made, while it goes on.
    pub reaping: Mutex<usize>,
    pub reaped: Notify,
    counted: AtomicU64,
    /// The last number a call has in the journal.
    journaled: AtomicU64,
    /// Set as the epic is asked to stop, and once nothing more of it is to go on.
    pub stopping: CancellationToken,
    pub ending: CancellationToken,
    /// Whether its record says all that was spent, and takes no more.
    pub accounted_for: AtomicBool,
}

impl Epic {
    pub fn new(
        launch: Launch,
        loaded: Loaded,
        parts: Parts,
        installed: Installed,
        person: Arc<dyn Outworlder>,
    ) -> Arc<Self> {
        let workspace = Place::new(0, loaded.workspace.clone());
        let strict = if launch.strictly_capped {
            Counting::Exact
        } else {
            Counting::Unknown
        };
        let journaled = AtomicU64::new(loaded.past.as_ref().map_or(0, Past::last));
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            launch,
            loaded,
            parts,
            installed,
            person,
            talk: Talk::new(),
            strict,
            told: OnceLock::new(),
            record: OnceLock::new(),
            journal: OnceLock::new(),
            root: OnceLock::new(),
            workspace,
            calls: Mutex::default(),
            handles: Mutex::default(),
            held: Mutex::default(),
            derived: Mutex::default(),
            capped: Mutex::default(),
            skills: Mutex::default(),
            asked: Mutex::default(),
            turning: Mutex::default(),
            unaccounted: AtomicBool::new(false),
            uncounted: Mutex::default(),
            artifacts: Mutex::default(),
            reaping: Mutex::default(),
            reaped: Notify::new(),
            counted: AtomicU64::new(0),
            journaled,
            stopping: CancellationToken::new(),
            ending: CancellationToken::new(),
            accounted_for: AtomicBool::new(false),
        })
    }

    pub fn number(&self) -> u64 {
        self.counted.fetch_add(1, Ordering::Relaxed) + 1
    }

    /// This, for a task that outlives a call of it.
    pub fn own(&self) -> Arc<Self> {
        self.me.upgrade().expect("held by whoever calls it")
    }

    /// The canonical ref of the flow the epic is of.
    pub fn canonical(&self) -> &str {
        &self.launch.spec.r#ref
    }

    /// Has whoever watches the run look at its calls and environments again.
    pub fn changed(&self) {
        if let Some(told) = self.told.get() {
            told.changed();
        }
    }

    /// The number of the next call its journal does not hold.
    pub fn journals_next(&self) -> u64 {
        self.journaled.fetch_add(1, Ordering::Relaxed) + 1
    }

    pub fn usage(&self) -> Usage {
        self.root
            .get()
            .map_or_else(Usage::default, |one| one.usage())
    }

    // ---------------------------------------------------------------- what an id names

    fn hands(&self, letter: char, handle: Handle) -> String {
        let id = format!("{letter}{}", self.number());
        lock(&self.handles).insert(id.clone(), handle);
        id
    }

    fn handle(&self, id: &str) -> Option<Handle> {
        lock(&self.handles).get(id).cloned()
    }

    pub fn call(&self, id: &str) -> Result<Arc<Call>, Failure> {
        let number = id.strip_prefix('c').and_then(|one| one.parse().ok());
        let call = number.and_then(|one: u64| lock(&self.calls).get(&one).cloned());
        call.ok_or_else(|| unknown("call", id))
    }

    pub fn agent(&self, id: &str) -> Result<Arc<Agent>, Failure> {
        match self.handle(id) {
            Some(Handle::Agent(one)) => Ok(one),
            _ => Err(unknown("agent", id)),
        }
    }

    pub fn outside(&self, id: &str) -> Result<Arc<Outside>, Failure> {
        match self.handle(id) {
            Some(Handle::Outside(one)) => Ok(one),
            _ => Err(unknown("outworlder", id)),
        }
    }

    pub fn env(&self, id: &str) -> Result<Arc<Env>, Failure> {
        match self.handle(id) {
            Some(Handle::Env(one)) => Ok(one),
            _ => Err(unknown("environment", id)),
        }
    }

    pub fn pool(&self, id: &str) -> Result<Arc<PoolView>, Failure> {
        match self.handle(id) {
            Some(Handle::Pool(one)) => Ok(one),
            _ => Err(unknown("pool", id)),
        }
    }

    pub fn session(&self, id: &str) -> Result<Arc<Session>, Failure> {
        match self.handle(id) {
            Some(Handle::Session(one)) => Ok(one),
            _ => Err(unknown("session", id)),
        }
    }

    pub fn asking(&self, id: &str) -> Result<Arc<Asking>, Failure> {
        match self.handle(id) {
            Some(Handle::Asking(one)) => Ok(one),
            _ => Err(unknown("session", id)),
        }
    }

    // ---------------------------------------------------------------- what is handed

    /// Hands an agent to a call.
    pub fn hands_agent(&self, make: impl FnOnce(String) -> Agent) -> Arc<Agent> {
        let id = format!("a{}", self.number());
        let agent = Arc::new(make(id.clone()));
        lock(&self.handles).insert(id, Handle::Agent(agent.clone()));
        agent
    }

    pub fn hands_outside(&self, one: Outside) -> OutworlderHandle {
        let role = one.role.clone();
        let id = self.hands('o', Handle::Outside(Arc::new(one)));
        OutworlderHandle {
            outworlder: Some(id),
            role,
            made: false,
        }
    }

    pub fn hands_env(&self, view: &View, call: &Arc<Call>) -> hmz_wire::flow::EnvHandle {
        let id = format!("e{}", self.number());
        let env = Arc::new(Env {
            id: id.clone(),
            view: view.clone(),
            call: call.clone(),
        });
        lock(&self.handles).insert(id.clone(), Handle::Env(env));
        view.handle(id)
    }

    pub fn hands_pool(&self, view: PoolView) -> PoolHandle {
        let view = Arc::new(view);
        let id = self.hands('p', Handle::Pool(view.clone()));
        view.handle(id)
    }

    pub fn hands_session(&self, make: impl FnOnce(String) -> Arc<Session>) -> Arc<Session> {
        let id = format!("s{}", self.number());
        let session = make(id.clone());
        lock(&self.handles).insert(id, Handle::Session(session.clone()));
        session
    }

    pub fn hands_asking(&self, one: Asking) -> String {
        self.hands('w', Handle::Asking(Arc::new(one)))
    }

    // ---------------------------------------------------------------- where it works

    /// The epic's own workspace, granted all its machine can do.
    pub fn here(&self) -> View {
        let driver = &self.workspace.driver;
        let has: Vec<String> = driver.capabilities().into_iter().collect();
        View {
            place: self.workspace.clone(),
            granted: Arc::new(super::mixins::declared(&has)),
            role: String::new(),
            chain: self.workspace.root_chain(),
        }
    }

    pub fn lists(&self, view: &View, made: Option<(u64, String, String)>, named: bool) {
        lock(&self.held).lists(Listed {
            place: view.place.clone(),
            role: view.role.clone(),
            chain: view.chain.clone(),
            made,
            named,
        });
        self.changed();
    }

    // ---------------------------------------------------------------- what is written down

    /// The record of a call, or of the epic.
    pub fn written_in(&self, call: &Call) -> Option<Arc<dyn Record>> {
        let own = call.around().find_map(|one| one.record.clone());
        own.or_else(|| self.record.get().cloned())
    }

    /// Writes down that a turn begins; false where what it spends could not be told of after.
    pub fn turn_begins(&self) -> bool {
        let mut turning = lock(&self.turning);
        *turning += 1;
        *turning > 1 || self.says_spent("spending", false)
    }

    pub fn turn_ends(&self) -> bool {
        let mut turning = lock(&self.turning);
        *turning -= 1;
        self.says_spent("spending", *turning == 0)
    }

    /// Writes down what the epic spent, in dollars only where that is all of it: no turn is
    /// under way, and what each spent is known.
    pub fn says_spent(&self, event: &str, settled: bool) -> bool {
        let Some(record) = self.record.get() else {
            return true;
        };
        if self.accounted_for.load(Ordering::Relaxed) {
            return true;
        }
        let spent = self.usage();
        let mut said = Map::new();
        let known = settled && spent.counting >= Counting::Accounted;
        if known && spent.cost.is_finite() && spent.cost >= 0.0 {
            let name = if spent.counting == Counting::Exact {
                "cost"
            } else {
                "accounted_cost"
            };
            said.insert(name.to_owned(), json!(spent.cost));
        }
        said.insert("output_tokens".to_owned(), json!(spent.output_tokens));
        said.insert("seconds".to_owned(), json!(spent.duration));
        match record.keep(event, said) {
            Ok(()) => true,
            Err(why) => {
                eprintln!("hmz-daemon: what the run has spent could not be written down: {why}");
                false
            }
        }
    }

    /// Takes no further turn, and keeps no more of the epic's progress: what it spent could not
    /// be written down.
    pub fn loses_count(&self) {
        self.unaccounted.store(true, Ordering::Relaxed);
        if let Some(journal) = self.journal.get() {
            journal.stops("what the run spent could not be written down");
        }
    }

    /// Refuses a turn of an epic that could not say what an earlier one spent.
    pub fn accounted(&self, canonical: &str) -> Result<(), Failure> {
        if !self.unaccounted.load(Ordering::Relaxed) {
            return Ok(());
        }
        let why = format!(
            "{canonical}: what the run spent could not be written down, so it takes no further \
             turn"
        );
        Err(failure(ErrorKind::FlowRuntimeError, why))
    }

    /// Keeps the first spend a finite cost could not count, which the epic's end says.
    pub fn uncountable(&self, why: Failure) -> Failure {
        lock(&self.uncounted).get_or_insert_with(|| why.clone());
        why
    }
}

fn unknown(what: &str, id: &str) -> Failure {
    let id: String = id.chars().take(80).collect();
    let why = format!("There is no {what} {id:?} in this epic.");
    failure(ErrorKind::NotFound, why)
}

impl Agent {
    pub fn handle(&self) -> hmz_wire::flow::AgentHandle {
        hmz_wire::flow::AgentHandle {
            agent: self.id.clone(),
            role: self.role.clone(),
            harness: self.driver.harness().to_owned(),
            provider: self.driver.provider().to_owned(),
            model: self.driver.model().to_owned(),
            effort: self.driver.effort().to_owned(),
            capabilities: self.grant.granted.iter().cloned().collect(),
            permission: self.grant.permission.clone(),
            skills: self.grant.skills.clone(),
        }
    }

    pub fn needs(&self, mixin: &str, what: &str) -> Result<(), Failure> {
        if self.grant.granted.contains(mixin) {
            return Ok(());
        }
        let why = format!("{}: {what} needs {mixin} on the role", self.role);
        Err(failure(ErrorKind::CapabilityNotGranted, why))
    }

    /// What an agent narrowed to less is granted.
    pub fn narrowed(
        &self,
        permission: Option<hmz_wire::flow::Permission>,
        skills: Option<Vec<String>>,
    ) -> Result<Grant, Failure> {
        let mut grant = self.grant.clone();
        if let Some(asked) = permission {
            let asked =
                permission::read(asked).map_err(|why| failure(ErrorKind::ValueError, why))?;
            if !permission::covers(&grant.permission, &asked) {
                let why = format!(
                    "{}: {} is wider than the {} this agent was granted",
                    self.role,
                    permission::said(&asked),
                    permission::said(&grant.permission)
                );
                return Err(failure(ErrorKind::CapabilityNotGranted, why));
            }
            grant.permission = asked;
        }
        if let Some(asked) = skills {
            let mut wider: Vec<&str> = asked
                .iter()
                .filter(|one| !grant.skills.contains(one))
                .map(String::as_str)
                .collect();
            if !wider.is_empty() {
                wider.sort_unstable();
                wider.dedup();
                let why = format!(
                    "{}: {} is not among the skills this agent was granted",
                    self.role,
                    wider.join(", ")
                );
                return Err(failure(ErrorKind::CapabilityNotGranted, why));
            }
            grant.skills = asked;
        }
        Ok(grant)
    }
}

/// The epic's own call, above the flow's first, which its budget is of.
pub fn above(epic: &Epic) -> Arc<Call> {
    let since = epic.parts.clock.now();
    let own = epic.launch.budget;
    Arc::new(Call {
        number: 0,
        parent: None,
        flow: None,
        depth: 0,
        deadline: own.duration.map(|one| super::budget::ends(since, one.most)),
        own: Some(own),
        since,
        began: crate::seam::run::mono(),
        flow_env: None,
        journaled: 0,
        resumed: false,
        record: None,
        live: Mutex::new(Live::new()),
        moved: Notify::new(),
    })
}
