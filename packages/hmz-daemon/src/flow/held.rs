//! The environments an epic holds: each driver once, however many calls are handed it, with what
//! was made through it and how it is let go of.

use std::sync::{Arc, Mutex};

use crate::wire::flow::{EnvHandle, ErrorKind};

use super::failing::failure;
use super::mixins::Granted;
use super::tree::{Call, Releasable};
use crate::seam::Failure;
use crate::seam::env::{EnvDriver, Placement};
use crate::seam::run::named;
use crate::session::lock;

/// One environment, whoever holds it.
pub struct Place {
    pub number: u64,
    pub driver: Arc<dyn EnvDriver>,
    /// The variables the flow gave what runs in it; None for one unset.
    pub variables: Mutex<Vec<(String, Option<String>)>>,
    letting: Mutex<Letting>,
}

/// How a flow may let go of an environment.
enum Letting {
    /// Not at all: it was handed it.
    Never,
    By(Arc<dyn Releasable>),
    Done,
}

impl Place {
    pub fn new(number: u64, driver: Arc<dyn EnvDriver>) -> Arc<Self> {
        Arc::new(Self {
            number,
            driver,
            variables: Mutex::default(),
            letting: Mutex::new(Letting::Never),
        })
    }

    pub fn is_let_go_by(&self, by: Arc<dyn Releasable>) {
        *lock(&self.letting) = Letting::By(by);
    }

    /// What lets go of it, asked for once: None where that was done already, and an error where
    /// the flow was handed it.
    pub fn lets_go(&self, role: &str) -> Result<Option<Arc<dyn Releasable>>, Failure> {
        let mut letting = lock(&self.letting);
        match &*letting {
            Letting::Done => Ok(None),
            Letting::By(by) => {
                let by = by.clone();
                *letting = Letting::Done;
                Ok(Some(by))
            }
            Letting::Never => {
                let why = format!(
                    "{role}: the environment was handed to the flow, which may let go of only \
                     what it acquired or derived"
                );
                Err(failure(ErrorKind::CapabilityNotGranted, why))
            }
        }
    }

    /// Marks it as let go of, by whoever did without being asked by the flow.
    pub fn gone(&self) {
        *lock(&self.letting) = Letting::Done;
    }

    /// How a command line names it.
    pub fn root_chain(&self) -> String {
        let one = &self.driver;
        format!("{}@{}{}", one.driver(), one.provider(), one.workdir())
    }
}

/// An environment as one role of one call has it.
#[derive(Clone)]
pub struct View {
    pub place: Arc<Place>,
    pub granted: Arc<Granted>,
    pub role: String,
    /// How it was derived, and from what.
    pub chain: String,
}

impl View {
    pub fn needs(&self, mixin: &str, what: &str) -> Result<(), Failure> {
        if self.granted.contains(mixin) {
            return Ok(());
        }
        let why = format!("{}: {what} needs {mixin} on the role", self.role);
        Err(failure(ErrorKind::CapabilityNotGranted, why))
    }

    /// The same environment, granted nothing: what one is as a call's default.
    pub fn bare(&self) -> Self {
        Self {
            granted: Arc::default(),
            role: String::new(),
            ..self.clone()
        }
    }

    pub fn handle(&self, id: String) -> EnvHandle {
        let placement = self.place.driver.placement();
        EnvHandle {
            env: id,
            role: self.role.clone(),
            workdir: self.place.driver.workdir().to_owned(),
            machine: machine(&placement),
            chain: self.chain.clone(),
            capabilities: self.granted.iter().cloned().collect(),
        }
    }
}

/// An environment handed to a call.
pub struct Env {
    pub id: String,
    pub view: View,
    pub call: Arc<Call>,
}

/// What a machine is told from others by: its own id and the user there, or, where those are not
/// known, how it is reached.
pub fn machine(at: &Placement) -> String {
    if let Some((id, uid)) = &at.machine {
        return format!("id {uid} {id}");
    }
    let wire = &at.spot;
    if let (Some(id), Some(uid)) = (&wire.machine_id, wire.uid) {
        return format!("id {uid} {id}");
    }
    match &wire.anchor {
        None => "local".to_owned(),
        Some(anchor) => {
            serde_json::json!(["at", wire.driver, wire.provider, anchor.target]).to_string()
        }
    }
}

/// One environment among those an epic holds, as whoever watches it is told.
pub struct Listed {
    pub place: Arc<Place>,
    pub role: String,
    pub chain: String,
    /// The chain of the one it was derived from, or None for a root.
    pub parent: Option<String>,
    /// What its role declares: nothing, for a workspace no role names.
    pub declared: Arc<Granted>,
    /// What it was made as, through which other: gone once that is destroyed there.
    pub made: Option<(u64, String, String)>,
    /// Whether a role of the flow names it, which the workspace waits for.
    pub named: bool,
}

/// Every environment an epic holds, the oldest first.
#[derive(Default)]
pub struct Held {
    all: Vec<Listed>,
    /// The roles of the epic's own flow, each with what it was handed: two may share one.
    roles: Vec<(String, Arc<dyn EnvDriver>)>,
}

impl Held {
    /// Notes what a role of the epic's own flow is handed.
    pub fn hands(&mut self, role: &str, driver: &Arc<dyn EnvDriver>) {
        self.roles.push((role.to_owned(), driver.clone()));
    }

    /// What it holds at its root, by name: the roles of its flow, then whatever else it does.
    pub fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        let roots = self.all.iter().filter(|one| one.parent.is_none());
        let roots = roots.map(|one| (one.role.clone(), one.place.driver.clone()));
        named(self.roles.iter().cloned().chain(roots))
    }

    /// Lists one, unless it is already.
    pub fn lists(&mut self, one: Listed) {
        if !self
            .all
            .iter()
            .any(|held| Arc::ptr_eq(&held.place, &one.place))
        {
            self.all.push(one);
        }
    }

    /// Names one no role named yet.
    pub fn names(&mut self, place: &Arc<Place>, role: &str, declared: &Arc<Granted>) {
        let one = self
            .all
            .iter_mut()
            .find(|one| Arc::ptr_eq(&one.place, place));
        if let Some(one) = one.filter(|one| !one.named) {
            role.clone_into(&mut one.role);
            one.declared = declared.clone();
            one.named = true;
        }
    }

    /// The environment of a driver, where it is listed already.
    pub fn of(&self, driver: &Arc<dyn EnvDriver>) -> Option<Arc<Place>> {
        let mut places = self.all.iter().map(|one| &one.place);
        let place = places.find(|one| Arc::ptr_eq(&one.driver, driver));
        place.cloned()
    }

    pub fn iter(&self) -> impl Iterator<Item = &Listed> {
        self.all.iter()
    }

    fn drops_under(&mut self, chain: &str) {
        let under = format!("{chain}#");
        self.all
            .retain(|one| one.chain != chain && !one.chain.starts_with(&under));
    }

    /// Takes one off that was let go of, with all that was derived from it.
    pub fn drops(&mut self, place: &Arc<Place>) {
        let gone = self.all.iter().find(|one| Arc::ptr_eq(&one.place, place));
        if let Some(chain) = gone.map(|one| one.chain.clone()) {
            self.drops_under(&chain);
        }
    }

    /// Takes a directory off that was made through another and destroyed there.
    pub fn forgets(&mut self, through: u64, kind: &str, id: &str) {
        let made = Some((through, kind.to_owned(), id.to_owned()));
        let gone = self.all.iter().filter(|one| one.made == made);
        let gone: Vec<String> = gone
            .map(|one| {
                one.place.gone();
                one.chain.clone()
            })
            .collect();
        for chain in gone {
            self.drops_under(&chain);
        }
    }
}
