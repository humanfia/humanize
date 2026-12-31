//! Which package a harness is driven by, and what that one says the harness is.

use std::fmt;
use std::sync::Arc;

use crate::wire::harness::{DriverInfo, ErrorKind, method};
use serde_json::{Value, json};

use super::drivers::{Drivers, PREPARING};
use super::finding::{Driver, Found};
use super::site::site;
use super::{Hosting, PluginManifest, Python};
use crate::catalog::names::plain;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;

/// Why a harness driver cannot be used.
#[derive(Debug, Clone)]
pub enum Unusable {
    /// It is still getting ready to say what it is.
    Pending(String),
    /// What it depends on is not installed.
    Unready(String),
    /// What it depends on could not be installed as it was to be driven.
    Uninstalled(Failure),
    /// Its process went, or was not started, for nothing that is wrong with its package.
    Dropped(String),
    /// It will not load, or is not what its package says.
    Refused(String),
}

/// What a driver is looked for for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Wanted {
    /// To know what it is: nothing is installed for it.
    Known,
    /// To drive an agent: what one depends on is installed before the next is looked at.
    Driven,
}

impl Unusable {
    /// Whether it may be used the next time.
    pub fn passes(&self) -> bool {
        !matches!(self, Self::Refused(_))
    }
}

impl fmt::Display for Unusable {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Pending(why) | Self::Unready(why) | Self::Dropped(why) | Self::Refused(why) => {
                why
            }
            Self::Uninstalled(why) => &why.message,
        })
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
        python: &Hosting,
    ) -> Option<(&'a Driver, Result<Arc<DriverInfo>, Unusable>)> {
        let nearest = found.find(name)?;
        let behind = found.behind(nearest);
        let one = self.first(places, nearest, behind, python, Wanted::Known);
        Some(one.await)
    }

    /// The one of the packages of a harness it is driven by: the nearest, or, where that is
    /// refused, the first `behind` it that loads, or else the first there that only waits for its
    /// dependencies, which is the one to drive once they are installed, as the nearest is. One
    /// looked for to drive an agent has them installed when it is looked at.
    pub async fn first<'a>(
        &self,
        places: &Places,
        nearest: &'a Driver,
        behind: impl IntoIterator<Item = &'a Driver>,
        python: &Hosting,
        wanted: Wanted,
    ) -> (&'a Driver, Result<Arc<DriverInfo>, Unusable>) {
        let refused = match self.looked(places, nearest, python, wanted).await {
            Err(why @ (Unusable::Refused(_) | Unusable::Dropped(_))) => why,
            said => return (nearest, said),
        };
        let mut waits = None;
        let mut went = None;
        let mut loads = None;
        for one in behind {
            match self.looked(places, one, python, wanted).await {
                Ok(info) => {
                    loads = Some((one, Ok(info)));
                    break;
                }
                Err(why @ Unusable::Dropped(_)) => {
                    went.get_or_insert((one, Err(why)));
                }
                Err(Unusable::Refused(_)) => {}
                Err(why) => {
                    waits.get_or_insert((one, Err(why)));
                }
            }
        }
        // One that may load the next time is better than one that never will.
        let went = went.filter(|_| !refused.passes());
        let Some((one, said)) = loads.or(waits).or(went) else {
            return (nearest, Err(refused));
        };
        let why = refused.to_string();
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

    /// What a harness says it is, with what it depends on installed first where an agent is to be
    /// driven, which none of its code is loaded for. One of Humanize's own is driven without what
    /// cannot be installed for it, and says itself what is missing, as it does of a CLI.
    async fn looked(
        &self,
        places: &Places,
        one: &Driver,
        python: &Hosting,
        wanted: Wanted,
    ) -> Result<Arc<DriverInfo>, Unusable> {
        if wanted == Wanted::Driven && is_unprepared(places, one, &python.python(one).await) {
            let (does, nothing) = (method::DRIVER_PREPARE, json!({}));
            let done = self
                .call::<Value>(&one.plugin, does, &nothing, PREPARING)
                .await;
            if one.is_builtin() {
                if let Err(why) = done {
                    let (id, why) = (one.id(), &why.message);
                    logs(format_args!("the harness driver {id} goes without: {why}"));
                }
                return self.profiled(places, one, python).await;
            }
            done.map_err(|mut why| {
                if why.kind != ErrorKind::HarnessUnrecoverable.as_str() {
                    // Its process went, or took too long: the next that is started may install them.
                    return Unusable::Unready(why.message);
                }
                // Of an install it says why alone; here it is what the driver is not loaded for.
                let (id, failed) = (one.id(), &why.message);
                why.message = format!("the harness driver {id} cannot be loaded: {failed}");
                Unusable::Uninstalled(why)
            })?;
        }
        self.profiled(places, one, python).await
    }

    /// What a harness says it is, once it is known to be the one its package says. One whose
    /// dependencies are not installed is not loaded, which would install them: but one of
    /// Humanize's own, which says what it is without them.
    ///
    /// `python` is what it would be hosted on.
    pub async fn profiled(
        &self,
        places: &Places,
        one: &Driver,
        python: &Hosting,
    ) -> Result<Arc<DriverInfo>, Unusable> {
        let manifest = &one.plugin.manifest;
        let python = python.python(one).await;
        if let (Err(lacks), "0") = (&python, manifest.format.as_str()) {
            let why = lacks.why.clone();
            return Err(match lacks.passes {
                true => Unusable::Dropped(why),
                false => Unusable::Refused(why),
            });
        }
        if !one.is_builtin() && is_unprepared(places, one, &python) {
            let id = &manifest.id;
            let wanted: Vec<_> = manifest.dependencies.iter().map(|one| plain(one)).collect();
            let wanted = wanted.join(", ");
            return Err(Unusable::Unready(format!(
                "OSError: {id} depends on {wanted}, which are not installed: install it with hmz \
                 driver harness install, or drive it once"
            )));
        }
        let said = self.info(&one.plugin).await;
        let said = said.map_err(|failed| {
            if failed.kind == ErrorKind::HarnessUnrecoverable.as_str() {
                Unusable::Refused(failed.message)
            } else {
                Unusable::Dropped(failed.message)
            }
        })?;
        let Some(info) = said else {
            let id = &manifest.id;
            let why = format!("the harness driver {id} is still getting ready to be used");
            return Err(Unusable::Pending(why));
        };
        agrees(manifest, &info).map_err(Unusable::Refused)?;
        self.keeps(one, &info);
        Ok(info)
    }
}

/// Whether what a driver depends on is still to be installed for the Python it would run on.
pub fn is_unprepared<E>(places: &Places, one: &Driver, python: &Result<Python, E>) -> bool {
    let site = python.as_ref().ok().map(|python| site(places, one, python));
    site.flatten().is_some_and(|at| !at.is_dir())
}

/// Refuses what a driver says it is where that is not what its package says.
pub(super) fn agrees(manifest: &PluginManifest, info: &DriverInfo) -> Result<(), String> {
    let refused = |why: String| match manifest.object() {
        "" => format!("The driver {}: {why}", manifest.id),
        object => format!("{object}: {why}"),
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
    Ok(())
}
