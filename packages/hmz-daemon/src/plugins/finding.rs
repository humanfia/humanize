//! Where drivers are, and which one an id or an alias is. Read off their `hmz.toml` alone.

use std::cell::LazyCell;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use super::{DiscoveredPlugin, Kind, PluginManifest, own, there};
use crate::api::workspace::resolved;
use crate::catalog::archive::opened;
use crate::catalog::installing::RECORD;
use crate::catalog::manifest::Manifest;
use crate::catalog::manifest::requirement::runs_on;
use crate::catalog::scan::{Skipped, scan};
use crate::catalog::source::name_of;
use crate::catalog::verses::directories;
use crate::places::Places;
use crate::walking::{unwalkable, walk};

/// What one installed driver was installed from, as its record says.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Installed {
    pub id: String,
    /// The flowverse it was installed out of, or "" for one given by a path or a URL.
    #[serde(default)]
    pub verse: String,
    #[serde(default = "current")]
    pub version: String,
    /// The commit it was copied out of, or "" for what is no repository.
    #[serde(default)]
    pub commit: String,
    #[serde(default)]
    pub url: String,
    /// The directory it was copied out of, of its repository or its flowverse.
    #[serde(default)]
    pub path: String,
}

fn current() -> String {
    "current".to_owned()
}

/// One driver found.
#[derive(Debug, Clone)]
pub struct Driver {
    /// Its manifest, the directory holding it, an archive unpacked, and the place it is in:
    /// `user`, `flowverse` or `builtin`.
    pub plugin: DiscoveredPlugin,
    /// The flowverse it was installed out of, "" for any other place.
    pub verse: String,
    /// Its directory, or the archive holding it.
    pub at: PathBuf,
    /// None for one put there by hand, and for each of Humanize's own.
    pub installed: Option<Installed>,
}

impl Driver {
    pub fn id(&self) -> &str {
        &self.plugin.manifest.id
    }

    pub fn is_builtin(&self) -> bool {
        self.plugin.origin == "builtin"
    }
}

/// Every driver of a kind there is, and what could not be taken.
#[derive(Debug, Clone, Default)]
pub struct Found {
    /// The driver each id is answered by, by id.
    pub drivers: Vec<Driver>,
    /// Every one a nearer place hides, the nearest first.
    pub shadowed: Vec<Driver>,
    pub skipped: Vec<Skipped>,
}

impl Found {
    /// The driver a name is answered by: its id, or an alias of a harness.
    pub fn find(&self, name: &str) -> Option<&Driver> {
        let mut all = self.drivers.iter();
        all.find(|one| one.plugin.manifest.answers_to(name))
    }

    /// Those of its id that one hides, the nearest first.
    pub fn behind<'a>(&'a self, one: &'a Driver) -> impl Iterator<Item = &'a Driver> {
        self.shadowed.iter().filter(|each| each.id() == one.id())
    }

    /// Every one there is, or the one a name is answered by and those it hides.
    pub fn of(&self, name: Option<&str>) -> Vec<&Driver> {
        let Some(name) = name else {
            return self.drivers.iter().chain(&self.shadowed).collect();
        };
        let found = self.find(name).into_iter();
        found
            .flat_map(|one| std::iter::once(one).chain(self.behind(one)))
            .collect()
    }
}

/// Where drivers of a kind given by a path or a URL are installed.
pub fn user(places: &Places, kind: Kind) -> PathBuf {
    places.data.join(kind.dir())
}

/// The directory each flowverse's drivers of a kind are in, and the flowverse.
fn theirs(places: &Places, kind: Kind) -> Vec<(PathBuf, String)> {
    let verses = directories(&places.flowverses_dir()).into_iter();
    verses
        .map(|one| (one.join(kind.dir()), name_of(&one)))
        .collect()
}

/// The record in a directory, or None where there is none to be read.
pub fn recorded(at: &Path) -> Option<Installed> {
    serde_json::from_slice(&std::fs::read(at.join(RECORD)).ok()?).ok()
}

/// Every driver in the user's place, each flowverse's and Humanize's own, the nearest first. What
/// Humanize's own are is known without them. One that does not run on all Pythons is held to the one
/// there is, where there is one: none is made to look for drivers.
pub fn drivers(places: &Places, kind: Kind) -> Found {
    let python = LazyCell::new(|| there(places).map(|one| one.version));
    let mut searched = vec![("user", user(places, kind), String::new())];
    let theirs = theirs(places, kind).into_iter();
    searched.extend(theirs.map(|(at, verse)| ("flowverse", at, verse)));
    searched.push(("builtin", PathBuf::new(), String::new()));

    let mut found = Found::default();
    for (origin, place, verse) in searched {
        let (entries, skipped) = match origin {
            "builtin" => own::manifests(places, kind),
            _ => {
                let (entries, skipped) = scan(&place, &[kind.as_str()], &[]);
                let entries = entries.into_iter().filter_map(|one| match one.manifest {
                    Manifest::Package(said) => Some((one.at, *said)),
                    Manifest::Flowverse(_) | Manifest::Ref(_) => None,
                });
                (entries.collect(), skipped)
            }
        };
        found.skipped.extend(skipped);
        // Every name taken in this place, and by what. Only one that can be used takes its own.
        let mut taken: Vec<(String, PathBuf)> = Vec::new();
        for (at, manifest) in entries {
            let names: Vec<String> = manifest.names().into_iter().map(str::to_owned).collect();
            let usable = already(&taken, &names, kind)
                .and_then(|()| runs(&manifest, || python.clone()))
                .and_then(|()| match kind {
                    Kind::Harness => claimed(&found.drivers, &manifest),
                    _ => Ok(()),
                })
                .and_then(|()| root(places, &at, origin));
            let root = match usable {
                Ok(root) => root,
                Err(why) => {
                    found.skipped.push(Skipped { at, why });
                    continue;
                }
            };
            taken.extend(names.into_iter().map(|name| (name, at.clone())));
            let installed = (origin != "builtin").then(|| recorded(&at)).flatten();
            let hidden = found.drivers.iter().any(|one| one.id() == manifest.id);
            let one = Driver {
                plugin: DiscoveredPlugin {
                    manifest,
                    origin: origin.to_owned(),
                    root,
                },
                verse: verse.clone(),
                at,
                installed,
            };
            if hidden {
                found.shadowed.push(one);
            } else {
                found.drivers.push(one);
            }
        }
    }
    found.drivers.sort_by(|one, other| one.id().cmp(other.id()));
    found
}

fn already(taken: &[(String, PathBuf)], names: &[String], kind: Kind) -> Result<(), String> {
    let mut clash = names
        .iter()
        .filter_map(|name| taken.iter().find(|one| one.0 == *name));
    let Some((name, at)) = clash.next() else {
        return Ok(());
    };
    let what = match kind {
        Kind::Harness => "a harness",
        _ => "an env driver",
    };
    let at = at.display();
    Err(format!("{at} is {what} called {name} already"))
}

/// Refuses a harness one of whose names a nearer one of another id answers to.
fn claimed(drivers: &[Driver], manifest: &PluginManifest) -> Result<(), String> {
    if drivers.iter().any(|one| one.id() == manifest.id) {
        return Ok(());
    }
    let names = manifest.names();
    let mut others = drivers.iter();
    let clash = others.find(|one| {
        let theirs = one.plugin.manifest.names();
        theirs.iter().any(|name| names.contains(name))
    });
    clash.map_or(Ok(()), |clash| {
        let (id, clash) = (&manifest.id, clash.id());
        Err(format!("a name of {id} is {clash}'s already"))
    })
}

/// Refuses a driver that does not run on the Python there is, whose version is asked for one that
/// says which it runs on alone.
pub fn runs(
    manifest: &PluginManifest,
    python: impl FnOnce() -> Option<String>,
) -> Result<(), String> {
    let Some(wanted) = &manifest.requires_python else {
        return Ok(());
    };
    let Some(python) = python() else {
        return Ok(());
    };
    if runs_on(wanted, &python) {
        return Ok(());
    }
    let id = &manifest.id;
    Err(format!(
        "{id} runs on Python {wanted}, and Humanize runs on {python}"
    ))
}

/// Opens a driver out of its own place alone, before it takes a name.
fn root(places: &Places, at: &Path, origin: &str) -> Result<PathBuf, String> {
    if origin == "builtin" {
        return Ok(at.to_owned());
    }
    check_place(places, at)?;
    let root = opened(places, at)?;
    unlinked(&root).map(|()| root)
}

/// Refuses a driver with a symbolic link in it.
pub fn unlinked(root: &Path) -> Result<(), String> {
    for one in walk(root) {
        let one = one.map_err(|why| unwalkable(&why))?;
        if one.path_is_symlink() {
            let one = one.path().display();
            return Err(format!("driver contains a symbolic link: {one}"));
        }
    }
    Ok(())
}

/// Refuses a path of the data directory that a link of it leads elsewhere.
pub fn check_place(places: &Places, at: &Path) -> Result<(), String> {
    let within = at.strip_prefix(&places.data).unwrap_or(at);
    let whole = PathBuf::from(resolved(&places.data)).join(within);
    if Path::new(&resolved(at)) == whole {
        return Ok(());
    }
    Err(format!(
        "{} is reached through a symbolic link",
        at.display()
    ))
}

/// The drivers in the sources of a workspace, or those of them a name is answered by: each skipped,
/// with the command that installs it.
pub fn project(workspace: &Path, kind: Kind, name: Option<&str>) -> Vec<Skipped> {
    let place = workspace.join(".hmz").join(kind.dir());
    let (found, mut skipped) = scan(&place, &[kind.as_str()], &[]);
    if name.is_some() {
        skipped.clear();
    }
    for entry in found {
        let Manifest::Package(manifest) = &entry.manifest else {
            continue;
        };
        if name.is_none_or(|name| manifest.answers_to(name)) {
            let what = kind.as_str().trim_end_matches("-driver");
            let at = shell(&entry.at.to_string_lossy());
            let why = format!(
                "{} runs only from an installed copy. Install or refresh it with hmz driver \
                 {what} install {at}",
                manifest.id
            );
            skipped.push(Skipped::new(&entry.at, why));
        }
    }
    skipped
}

/// A word as a shell reads it back, quoted where it has to be.
fn shell(said: &str) -> String {
    let plain = |one: char| one.is_ascii_alphanumeric() || "_@%+=:,./-".contains(one);
    if !said.is_empty() && said.chars().all(plain) {
        return said.to_owned();
    }
    format!("'{}'", said.replace('\'', r#"'"'"'"#))
}

/// Every directory an install put a driver of an id in, the nearest first: the user's, then each
/// flowverse's, or that of `verse` alone. Told by its record, whether or not it can be used now.
pub fn installed(places: &Places, kind: Kind, id: &str, verse: &str) -> Vec<PathBuf> {
    // An id is one name, never a way to another directory.
    let plain = |one: char| matches!(one, 'a'..='z' | '0'..='9' | '-');
    if id.is_empty() || !id.chars().all(plain) {
        return Vec::new();
    }
    let mut all = Vec::new();
    if verse.is_empty() {
        all.push(user(places, kind));
    }
    let theirs = theirs(places, kind).into_iter();
    all.extend(theirs.filter_map(|(at, name)| (verse.is_empty() || name == verse).then_some(at)));
    let all = all.into_iter().map(|place| place.join(id));
    all.filter(|at| recorded(at).is_some_and(|one| one.id == id))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::shell;

    #[test]
    fn a_path_is_quoted_as_a_shell_reads_it() {
        for (said, quoted) in [
            ("/a/b-c_d.e", "/a/b-c_d.e"),
            ("/a b", "'/a b'"),
            ("it's", r#"'it'"'"'s'"#),
            ("", "''"),
            ("\u{e9}", "'\u{e9}'"),
        ] {
            assert_eq!(shell(said), quoted);
        }
    }
}
