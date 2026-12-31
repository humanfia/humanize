//! The directory of a session's work, on the machine it is on.

use crate::envs::paths;
use crate::wire::harness::Placement;

/// What the directory is called where nothing but its machine knows its whole path.
const WORKSPACE: &str = "/workspace";

#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct Site {
    /// What the workspace it is in is called here.
    pub named: String,
    /// Where that is on its machine: absolute, or in the home there by `~`.
    pub real: String,
    /// Where it is in that workspace, or "".
    pub within: String,
}

impl Site {
    /// That of a session placed so, whose machine `target` names.
    pub fn of(placement: &Placement, target: &str) -> Self {
        let anchor = placement.anchor.as_ref();
        let workspace = anchor.and_then(|one| one.workspace.clone());
        let there = anchor.and_then(|one| one.remote_path.clone());
        // The path of a `local:` target is the directory that stands in for its machine.
        let stands = target.strip_prefix("local:").map(str::to_owned);
        let is_named = placement.workdir.starts_with('/');
        let own = workspace.or_else(|| is_named.then(|| placement.workdir.clone()));
        let named = own
            .clone()
            .map_or_else(|| WORKSPACE.to_owned(), |one| paths::normal(&one));
        let real = there
            .or(stands.filter(|one| !one.is_empty()))
            .or(own)
            .unwrap_or_else(|| placement.workdir.clone());
        let within = paths::relative(&paths::normal(&placement.workdir), &named);
        Self {
            within: within.filter(|_| is_named).unwrap_or_default(),
            named,
            real,
        }
    }

    /// The directory itself, by the name it has here.
    pub fn at(&self) -> String {
        paths::join(&self.named, &self.within)
    }

    /// The same on its machine, whose user's home this is where that is known.
    pub fn there(&self, home: Option<&str>) -> String {
        paths::join(&self.root(home), &self.within)
    }

    /// The workspace on its machine.
    pub fn root(&self, home: Option<&str>) -> String {
        let under = home.and_then(|home| {
            let within = paths::under_home(&self.real)?;
            Some(paths::join(home, &within))
        });
        under.unwrap_or_else(|| self.real.clone())
    }

    /// What `exports` of the controller has it be.
    pub fn exports(&self) -> [(&str, &str); 1] {
        [(self.named.as_str(), self.real.as_str())]
    }
}
