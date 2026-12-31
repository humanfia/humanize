//! Humanize's own drivers, and what hosts every driver of format 0 with them: a tree of the
//! repository at the tag of this release, or that of the checkout this was built in (REQ-DAEMON-085,
//! REQ-DAEMON-089).
//!
//! What each of them is, is known of every release from its build on: only what runs one, or its
//! host, waits for them to be there.

mod clearing;
mod fetching;
mod joined;
#[cfg(test)]
mod tests;
mod tree;

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::Duration;

use super::{Kind, PluginManifest, python};
use crate::catalog::manifest::{Manifest, loads};
use crate::catalog::scan::{self, Skipped};
use crate::lifecycle::logs;
use crate::places::Places;

use clearing::holds;
pub use clearing::{goes, left_in};
pub use joined::Joined;

/// `DIGEST`, the SHA-256 of the drivers in the sources this was built of, and `MANIFESTS`, the name
/// of the directory of each and what its `hmz.toml` says.
mod built {
    include!(concat!(env!("OUT_DIR"), "/drivers.rs"));
}

/// What the directory of what drivers share is called: no driver, as its name begins with a `_`.
pub const KIT: &str = "_kit";
/// How long after what could not be brought it is tried again.
pub const AGAIN: Duration = Duration::from_secs(10);
/// Where the drivers are in the repository.
const WITHIN: &str = "packages/hmz-drivers";

/// The release whose drivers are fetched, and where from.
#[derive(Debug, Clone)]
struct Release {
    version: String,
    digest: String,
    repository: String,
    /// The archive of the repository at a tag, but for the name of that.
    archive: String,
}

impl Release {
    /// The one this is, or None for a build of a checkout, which fetches none.
    fn own() -> Option<Self> {
        let version = env!("CARGO_PKG_VERSION");
        (version != "0.0.0").then(|| Self {
            version: version.to_owned(),
            digest: built::DIGEST.to_owned(),
            repository: "https://github.com/humanfia/humanize".to_owned(),
            archive: "https://codeload.github.com/humanfia/humanize/tar.gz/refs/tags/".to_owned(),
        })
    }

    fn at(&self, places: &Places) -> PathBuf {
        kept(places).join(&self.version)
    }
}

/// Whether this is a build of a checkout, which runs the drivers there as they are.
pub fn is_of_a_checkout() -> bool {
    Release::own().is_none()
}

/// The directory the drivers of every release are kept in.
fn kept(places: &Places) -> PathBuf {
    places.data.join("drivers")
}

/// Where this release's are, whether or not they are there yet.
pub fn at(places: &Places) -> PathBuf {
    match Release::own() {
        Some(release) => release.at(places),
        None => checkout(),
    }
}

/// The drivers of the checkout its program lies in the `target/` of, or else of the one it was built
/// in (REQ-DAEMON-089).
fn checkout() -> PathBuf {
    let program = std::env::current_exe().and_then(|one| one.canonicalize());
    program
        .ok()
        .and_then(|one| around(&one).ok().flatten())
        .unwrap_or_else(|| {
            let sources = Path::new(env!("CARGO_MANIFEST_DIR"));
            sources.parent().unwrap_or(sources).join("hmz-drivers")
        })
}

/// The drivers of the checkout whose own `target/` a program is in, None where it is in that of
/// none, or why those that are there are passed over: another than this user and root can have put
/// them there.
fn around(program: &Path) -> Result<Option<PathBuf>, String> {
    let within = program.ancestors().skip(1);
    let targets = within.filter(|one| one.file_name().is_some_and(|name| name == "target"));
    let mut passed = None;
    for one in targets.filter_map(Path::parent) {
        let own = one.join(WITHIN);
        let kit = own.join(KIT);
        if !kit.is_dir() {
            continue;
        }
        let mut parts = kit.ancestors().take(Path::new(WITHIN).iter().count() + 2);
        match parts.find_map(distrusted) {
            None => return Ok(Some(own)),
            Some(why) => passed = passed.or(Some(why)),
        }
    }
    passed.map_or(Ok(None), Err)
}

/// Why a directory may be another's than this user's and root's to write in, where it may.
fn distrusted(at: &Path) -> Option<String> {
    let me = nix::unistd::geteuid().as_raw();
    let (at, said) = (at.display(), at.metadata());
    match said {
        Err(why) => Some(format!("{at} cannot be looked at: {why}")),
        Ok(said) if ![0, me].contains(&said.uid()) => {
            Some(format!("{at} is of the user {}", said.uid()))
        }
        Ok(said) if said.mode() & 0o022 != 0 => {
            let mode = said.mode() & 0o7777;
            Some(format!(
                "{at} has the mode {mode:04o}, by which others than its user may write there"
            ))
        }
        Ok(_) => None,
    }
}

/// Why the drivers of the checkout this program lies in the `target/` of are not used, where that is
/// for whose they may be.
fn passed_over() -> Option<String> {
    let program = std::env::current_exe().and_then(|one| one.canonicalize());
    around(&program.ok()?).err()
}

/// Those of a type, each with the directory it is in, and what of them cannot be read, with why: of
/// a release none, as it was built with what each says.
pub fn manifests(places: &Places, kind: Kind) -> (Vec<(PathBuf, PluginManifest)>, Vec<Skipped>) {
    let at = at(places);
    if Release::own().is_none() {
        let (found, skipped) = scan::own(&at, kind.as_str());
        let found = found.into_iter().filter_map(|one| match one.manifest {
            Manifest::Package(said) => Some((one.at, *said)),
            Manifest::Flowverse(_) | Manifest::Ref(_) => None,
        });
        return (found.collect(), skipped);
    }
    let all = built::MANIFESTS.iter();
    let all = all.filter_map(|(name, said)| match loads(said) {
        Ok(Manifest::Package(said)) if said.kind == kind.as_str() => Some((at.join(name), *said)),
        _ => None,
    });
    (all.collect(), Vec::new())
}

/// Whether they are there as they are, for who brings none.
pub fn is_there(places: &Places) -> bool {
    let at = at(places);
    match is_of_a_checkout() {
        true => at.join(KIT).is_dir(),
        false => holds(&at),
    }
}

static FETCHES: Joined<()> = Joined::new(AGAIN);

/// Where this release's drivers are, once they are there: fetched where they are not. Or why they
/// are not, which is not tried again for a while.
pub fn brought(places: &Places) -> Result<PathBuf, String> {
    if let Some(release) = Release::own() {
        return brings(release, places);
    }
    let at = checkout();
    match at.join(KIT).is_dir() {
        true => Ok(at),
        false => Err(format!(
            "Humanize's own drivers are not at {}, where this build of a checkout has them",
            at.display()
        )),
    }
}

fn brings(release: Release, places: &Places) -> Result<PathBuf, String> {
    let (at, places) = (release.at(places), places.clone());
    let there = || holds(&at).then(|| at.clone());
    FETCHES.on(&at, &(), there, move || {
        let version = &release.version;
        fetching::fetched(&release, &places)
            .map_err(|why| format!("Humanize's own drivers of {version} are not there: {why}"))?;
        clearing::clears(&places, &release.at(&places));
        sweeps(&places);
        Ok(())
    })
}

/// Waits until what follows on a fetch of this process is done as well, for one that ends after it.
pub fn settled(places: &Places) {
    if let Some(release) = Release::own() {
        FETCHES.over(&release.at(places));
    }
}

/// Removes what those that were killed left of drivers, and of the Pythons they are hosted on.
fn sweeps(places: &Places) {
    left_in(&kept(places), fetching::PATIENCE);
    python::sweeps(places);
}

/// Has this release's fetched where they are not there, while nobody waits for them, and holds them.
pub fn ahead(places: &Places) {
    if is_of_a_checkout()
        && let Some(why) = passed_over()
    {
        logs(format_args!(
            "Humanize's own drivers are those of {}, and not of the checkout this program is in: {why}",
            checkout().display()
        ));
    }
    let places = places.clone();
    std::thread::spawn(move || {
        sweeps(&places);
        if let Some(release) = Release::own()
            && let Err(why) = brings(release, &places)
        {
            logs(format_args!("{why}"));
        }
    });
}

/// Has this release's stay while this process runs, where they are there.
pub fn stay(places: &Places) {
    if let Some(release) = Release::own() {
        holds(&release.at(places));
    }
}
