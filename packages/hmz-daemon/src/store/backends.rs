//! Where each harness logs its sessions, as its own driver says.

use std::path::{Path, PathBuf};

use hmz_wire::harness::Profile;
use tokio::runtime::Handle;

use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::plugins::{Kind, found};
use crate::store::epics::{Harness, Harnesses};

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

impl Harnesses for Backends {
    fn named(&self, name: &str) -> Result<Option<Harness>, String> {
        let (found, python) = found(&self.places, Kind::Harness);
        let said = self.runtime.block_on(async {
            let nearest = found.find(name)?;
            let driven = self.drivers.driven(&self.places, &found, name, &python);
            let (driver, said) = driven.await?;
            // One that was usable still logs where it did, whatever its package was edited into, and
            // where no driver is started any more.
            let usable = said.is_ok() && std::ptr::eq(driver, nearest);
            if !usable && let Some(kept) = self.drivers.kept(nearest) {
                return Some(Ok(kept));
            }
            let said = match said {
                Ok(said) => said,
                Err(why) => return Some(Err(why.to_string())),
            };
            let now = self.drivers.as_it_is(&driver.plugin, said.clone()).await;
            Some(Ok(now.unwrap_or(said)))
        });
        let Some(info) = said.transpose()? else {
            return Ok(None);
        };
        Ok(Some(logging(info.profile.clone())))
    }
}

fn logging(profile: Profile) -> Harness {
    let moved = std::env::var_os(&profile.home_var).filter(|said| !said.is_empty());
    let home = std::env::home_dir().unwrap_or_default();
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
