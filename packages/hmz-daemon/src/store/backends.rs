//! Where each harness logs its sessions, as its own driver says.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::harness::{DriverInfo, Profile};
use tokio::runtime::Handle;

use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::plugins::{Hosting, Kind, finding, waited};
use crate::store::epics::{Harness, Harnesses};

type Said = Result<Arc<DriverInfo>, String>;

/// The harnesses installed, each asked of its driver once, and again once that is another.
pub struct Backends {
    places: Places,
    drivers: Drivers,
    runtime: Handle,
}

impl Backends {
    /// The processes of `drivers` run on `runtime`, and are waited for on threads that are not its
    /// own.
    pub fn new(places: Places, drivers: Drivers, runtime: Handle) -> Self {
        Self {
            places,
            drivers,
            runtime,
        }
    }
}

impl Backends {
    /// What the driver of a harness says it is now, and what each package of its id last said here
    /// while it was usable, the nearest first; None where there is no harness of the name.
    fn asked(&self, name: &str) -> Option<(Said, Vec<Arc<DriverInfo>>)> {
        let found = waited(|| finding::drivers(&self.places, Kind::Harness));
        let nearest = found.find(name)?;
        let now = self.runtime.block_on(async {
            let python = Hosting::Brought(self.places.clone());
            let driven = self.drivers.driven(&self.places, &found, name, &python);
            let (driver, said) = driven.await?;
            let said = match said {
                Ok(said) => said,
                Err(why) => return Some(Err(why.to_string())),
            };
            // One edited into what does not load still logs where it did.
            let now = self.drivers.as_it_is(&driver.plugin, said.clone()).await;
            Some(Ok(now.unwrap_or(said)))
        })?;
        let all = std::iter::once(nearest).chain(found.behind(nearest));
        Some((now, all.filter_map(|one| self.drivers.kept(one)).collect()))
    }
}

impl Harnesses for Backends {
    fn named(&self, name: &str) -> Result<Option<Harness>, String> {
        let Some((now, kept)) = self.asked(name) else {
            return Ok(None);
        };
        // One that cannot be used any more, or not once this process ends, is what it was.
        let info = now.or_else(|why| kept.into_iter().next().ok_or(why))?;
        Ok(Some(logging(info.profile.clone())))
    }

    fn been(&self, name: &str) -> Vec<Harness> {
        let (now, kept) = self.asked(name).unzip();
        let all = now.and_then(Result::ok).into_iter();
        let all = all.chain(kept.into_iter().flatten());
        let mut been: Vec<Harness> = Vec::new();
        for one in all.map(|info| logging(info.profile.clone())) {
            if !been.contains(&one) {
                been.push(one);
            }
        }
        been
    }
}

fn logging(profile: Profile) -> Harness {
    let moved = std::env::var_os(&profile.home_var).filter(|said| !said.is_empty());
    let home = crate::places::home().unwrap_or_default();
    Harness {
        home: homed(&profile, moved.as_deref().map(Path::new), &home),
        profile,
    }
}

/// The directory a harness calls its home, its own variable naming `moved` or not.
fn homed(profile: &Profile, moved: Option<&Path>, home: &Path) -> PathBuf {
    let within = profile.home_in.as_deref().unwrap_or("");
    // One of Humanize's own moves by a whole path alone.
    let moved = moved.filter(|at| !within.starts_with("hmz/") || at.is_absolute());
    moved.map_or_else(|| home.join(&profile.home_dir), |at| at.join(within))
}

#[cfg(test)]
mod tests {
    use serde_json::{Value, json};

    use super::*;

    #[test]
    fn a_home_is_where_its_variable_says() {
        let of = |within: Value| -> Profile {
            let mut said = json!({
                "name": "a", "aliases": ["a"], "home_var": "A_HOME", "home_dir": ".a",
                "logs": [], "efforts": [],
            });
            if !within.is_null() {
                said["home_in"] = within;
            }
            serde_json::from_value(said).unwrap()
        };
        let home = Path::new("/home/me");
        let at =
            |within: Value, moved: Option<&str>| homed(&of(within), moved.map(Path::new), home);
        assert_eq!(at(Value::Null, None), Path::new("/home/me/.a"));
        assert_eq!(at(Value::Null, Some("/b")), Path::new("/b"));
        assert_eq!(at(json!("a"), Some("/b")), Path::new("/b/a"));
        assert_eq!(at(json!("hmz/a"), Some("b")), Path::new("/home/me/.a"));
    }
}
