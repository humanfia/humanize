//! Which package a harness is driven by, and what that one says the harness is.

use std::fmt;
use std::sync::Arc;

use hmz_wire::harness::DriverInfo;

use super::Python;
use super::drivers::Drivers;
use super::finding::{Driver, Found};
use super::site::site;
use crate::lifecycle::logs;
use crate::places::Places;

/// Why a harness driver cannot be used.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Unusable {
    /// What it depends on is not installed.
    Unready(String),
    /// It will not load, or is not what its package says.
    Refused(String),
}

impl fmt::Display for Unusable {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let (Self::Unready(why) | Self::Refused(why)) = self;
        f.write_str(why)
    }
}

impl Drivers {
    /// The package a harness is driven by, by its id or an alias, and what that says it is or why
    /// it cannot be used; None where no package answers to the name.
    pub async fn driven<'a>(
        &self,
        places: &Places,
        found: &'a Found,
        name: &str,
        python: &Result<Python, String>,
    ) -> Option<(&'a Driver, Result<Arc<DriverInfo>, Unusable>)> {
        let nearest = found.find(name)?;
        let behind = found.behind(nearest);
        Some(self.first(places, nearest, behind, python).await)
    }

    /// The one of the packages of a harness it is driven by: the nearest, or, where that is
    /// refused, the first `behind` it that loads, or else the first there that only waits for its
    /// dependencies, which is the one to drive once they are installed, as the nearest is.
    pub async fn first<'a>(
        &self,
        places: &Places,
        nearest: &'a Driver,
        behind: impl IntoIterator<Item = &'a Driver>,
        python: &Result<Python, String>,
    ) -> (&'a Driver, Result<Arc<DriverInfo>, Unusable>) {
        let why = match self.profiled(places, nearest, python).await {
            Err(Unusable::Refused(why)) => why,
            said => return (nearest, said),
        };
        let mut waits = None;
        let mut loads = None;
        for one in behind {
            match self.profiled(places, one, python).await {
                Ok(info) => {
                    loads = Some((one, Ok(info)));
                    break;
                }
                Err(why @ Unusable::Unready(_)) => {
                    waits.get_or_insert((one, Err(why)));
                }
                Err(Unusable::Refused(_)) => {}
            }
        }
        let Some((one, said)) = loads.or(waits) else {
            return (nearest, Err(Unusable::Refused(why)));
        };
        if self.fell_back(&nearest.plugin.root, &why) {
            let (at, behind) = (nearest.at.display(), one.at.display());
            let (id, whose) = (nearest.id(), &one.plugin.origin);
            logs(format_args!(
                "the harness driver {id} ({at}) will not load, and {whose}'s of it ({behind}) is \
                 driven instead: {why}"
            ));
        }
        (one, said)
    }

    /// What a harness says it is, once it is known to be the one its package says. One whose
    /// dependencies are not installed is not loaded, which would install them.
    ///
    /// `python` is what it would run on, or why there is none.
    pub async fn profiled(
        &self,
        places: &Places,
        one: &Driver,
        python: &Result<Python, String>,
    ) -> Result<Arc<DriverInfo>, Unusable> {
        let manifest = &one.plugin.manifest;
        if let (Err(why), "0") = (python, manifest.format.as_str()) {
            return Err(Unusable::Refused(why.clone()));
        }
        let site = python
            .as_ref()
            .ok()
            .and_then(|python| site(places, one, python));
        if site.is_some_and(|at| !at.is_dir()) {
            let (id, wanted) = (&manifest.id, manifest.dependencies.join(", "));
            return Err(Unusable::Unready(format!(
                "OSError: {id} depends on {wanted}, which are not installed: install it with hmz \
                 driver harness install, or drive it once"
            )));
        }
        let said = self.info(&one.plugin).await;
        let said = said.map_err(|failed| Unusable::Refused(failed.message))?;
        let Some(info) = said else {
            let id = &manifest.id;
            let why = format!("the harness driver {id} is still getting ready to be used");
            return Err(Unusable::Unready(why));
        };
        let refused = |why: String| {
            Unusable::Refused(match manifest.object() {
                "" => format!("The driver {}: {why}", manifest.id),
                object => format!("{object}: {why}"),
            })
        };
        let (named, id) = (&info.profile.name, &manifest.id);
        if named != id {
            return Err(refused(format!(
                "its profile is called {named}, and the driver {id}"
            )));
        }
        let mut names = manifest.names();
        names.retain(|one| !info.profile.aliases.iter().any(|alias| alias == one));
        if !names.is_empty() {
            let left = names.join(", ");
            return Err(refused(format!(
                "its profile's aliases leave out {left}, which the driver is called"
            )));
        }
        Ok(info)
    }
}
