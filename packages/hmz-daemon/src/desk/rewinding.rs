//! Whether a turn is open where a rewind puts everything back, wherever in the daemon it is had.

use std::sync::Arc;

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use super::{Desk, Env, KILLING, PATIENCE, Tells, no, scripted};
use crate::seam::Failure;
use crate::seam::env::{EnvDriver, Placement};

const WITHIN: &str = concat!(
    include_str!("../envs/partial.sh"),
    include_str!("git.sh"),
    include_str!("within.sh")
);

/// The machine a session or an environment works on, as hosts tell each other of it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub(crate) struct Machine {
    driver: String,
    provider: String,
    /// What it is reached by, which tells two sandboxes of one provider apart; or None for this
    /// machine, and for one not up yet.
    target: Option<String>,
}

impl Machine {
    pub fn of(at: &Placement) -> Self {
        Self {
            driver: at.wire.driver.clone(),
            provider: at.wire.provider.clone(),
            target: at.wire.anchor.as_ref().map(|one| one.target.clone()),
        }
    }

    /// Whether the two may be one.
    pub fn is(&self, other: &Self) -> bool {
        let apart = self.target.is_some() && other.target.is_some() && self.target != other.target;
        self.driver == other.driver && self.provider == other.provider && !apart
    }
}

/// A session whose turn is open.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Working {
    /// The epic or chat it is of, as a person reads it. "" from a runner of an earlier release.
    #[serde(default)]
    pub of: String,
    pub role: String,
    pub workdir: String,
}

/// What names one rewind to the hosts that have turns wait for it.
pub(crate) fn new_hold() -> String {
    uuid::Uuid::new_v4().simple().to_string()
}

/// The turns of this host waiting to begin on a machine, until this is dropped.
pub(super) struct Holds {
    tells: Arc<dyn Tells>,
    hold: String,
}

impl Holds {
    /// Has them wait, and answers those begun already.
    pub fn takes(tells: Arc<dyn Tells>, at: Machine) -> (Self, Vec<Working>) {
        let hold = new_hold();
        let working = tells.holds(&hold, Some(at));
        (Self { tells, hold }, working)
    }
}

impl Drop for Holds {
    fn drop(&mut self) {
        self.tells.unholds(&self.hold);
    }
}

/// The turns other hosts have open on the machine, as the daemon says them beside a rewind.
pub(super) fn elsewhere(said: &Map<String, Value>) -> Result<Vec<Working>, Failure> {
    let working = said.get("working").cloned();
    let working = working.map_or(Ok(Vec::new()), serde_json::from_value);
    working.map_err(|why| no(format!("who else works there cannot be read: {why}")))
}

impl Desk {
    /// The machine an environment listed is on.
    pub fn machine(&self, env: &str) -> Result<Machine, Failure> {
        let mut said = Map::new();
        said.insert("env".into(), env.into());
        Ok(Machine::of(&self.env(&said)?.driver.placement()))
    }
}

/// Whose turn is open in what a rewind of an environment puts back, of those on its machine.
pub(crate) async fn worked_by<'a>(
    driver: &dyn EnvDriver,
    working: &'a [Working],
) -> Result<Option<&'a Working>, Failure> {
    let own = driver.placement().wire.workdir;
    let here = working.iter().find(|one| one.workdir == own);
    if here.is_some() || working.is_empty() {
        return Ok(here);
    }
    let dirs = working.iter().map(|one| one.workdir.as_str());
    let args: Vec<&str> = ["."].into_iter().chain(dirs).collect();
    let ran = driver.exec(scripted(WITHIN, &args), Some(PATIENCE), &[]);
    let ran = ran.await?;
    let said: Vec<&str> = ran.stdout.lines().collect();
    if ran.status != 0 || said.len() != working.len() {
        let why = format!(
            "whether {} is working here cannot be told, so nothing is rewound: {}",
            working[0].role,
            ran.stderr.trim()
        );
        return Err(no(why));
    }
    let mut each = working.iter().zip(said);
    Ok(each.find(|one| one.1 != "0").map(|one| one.0))
}

impl Env {
    /// The role whose turn is open in what a rewind here puts back, of those on its machine.
    pub(super) async fn worked_by<'a>(
        &self,
        working: &'a [Working],
    ) -> Result<Option<&'a str>, Failure> {
        let here = worked_by(&*self.driver, working);
        let here = self.on(here, PATIENCE + KILLING).await?;
        Ok(here.map(|one| one.role.as_str()))
    }
}
