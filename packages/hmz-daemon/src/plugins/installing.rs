//! Installing a driver, and taking one away: a copy put in its place whole by one rename, or not.

use std::path::{Path, PathBuf};

use tokio_util::sync::CancellationToken;

use super::drivers::Drivers;
use super::finding::{
    Driver, Installed, check_place, drivers, installed, project, recorded, runs, unlinked, user,
};
use super::{DiscoveredPlugin, Kind, PluginManifest, python};
use crate::api::DaemonApp;
use crate::catalog::archive::opened;
use crate::catalog::digest::blake2b;
use crate::catalog::download::download;
use crate::catalog::git::{self, Named};
use crate::catalog::installing::{RECORD, STALE, away, setup, written};
use crate::catalog::manifest::{Manifest, read};
use crate::catalog::names::quoted;
use crate::catalog::placing::{Holding, Links, Turn, copied, keeps_private, put};
use crate::catalog::source::{Source, downloaded, is_within, located, name_of};
use crate::catalog::{Catalog, offloaded};

/// What is asked to be installed, and where what it names is looked for.
pub struct Wanted {
    pub kind: Kind,
    /// A directory or an archive, or the URL of a repository or an archive.
    pub source: String,
    pub catalog: Catalog,
}

/// The copy of a driver on its way to its place, gone where it does not get there.
struct Staged {
    plugin: DiscoveredPlugin,
    record: Installed,
    place: PathBuf,
    _holding: Holding,
}

/// Installs a driver, and what it depends on, in place of the one there is. What fails leaves that
/// as it was, and so does what is given up.
pub async fn install(
    app: &DaemonApp,
    wanted: Wanted,
    cancelled: &CancellationToken,
) -> Result<Driver, String> {
    let staged = offloaded(cancelled, move || wanted.staged()).await?;
    let manifest = &staged.plugin.manifest;
    let pool = app.part::<Drivers>();
    if manifest.format == "0" && !manifest.dependencies.is_empty() {
        pool.prepare(&staged.plugin, cancelled).await?;
    }
    let driver = offloaded(cancelled, move || staged.placed()).await?;
    pool.forget(&driver.at).await;
    Ok(driver)
}

impl Wanted {
    /// Brings what is named to this machine, and copies it beside its place.
    fn staged(&self) -> Result<Staged, String> {
        if self.source.starts_with('@') {
            return Err(format!(
                "{}: a driver is installed by the path of a directory or an archive, or by a URL",
                quoted(&self.source)
            ));
        }
        let from = self.given()?;
        let From {
            at,
            manifest,
            record,
            root,
        } = from;
        let places = &self.catalog.places;
        runs(&manifest, || python(places).ok().map(|one| one.version))?;

        check_place(&self.catalog.places, &root)?;
        let place = root.join(&manifest.id);
        let holding = Holding::beside(&place, STALE)?;
        let held = holding.0.join(&manifest.id);
        let without = [".git", ".venv", "__pycache__", RECORD];
        copied(&at, &held, &without, Links::Refused)?;
        keeps_private(&held)?;
        // Of the copy, as the source is somebody's to write into meanwhile.
        let same = match read(&held)? {
            Manifest::Package(one) => {
                serde_json::to_value(one).ok() == serde_json::to_value(&manifest).ok()
            }
            _ => false,
        };
        if !same {
            return Err(format!(
                "{}/hmz.toml changed during installation",
                at.display()
            ));
        }
        setup(&held, &manifest, &places.cache)?;
        // One that its own command leaves a link in would be installed and never found.
        unlinked(&held)?;
        Ok(Staged {
            plugin: DiscoveredPlugin {
                manifest,
                origin: "user".to_owned(),
                root: held,
            },
            record,
            place,
            _holding: holding,
        })
    }

    /// A driver given by where it is. A ref there is followed once, to what the author of what was
    /// fetched names.
    fn given(&self) -> Result<From, String> {
        let shown = &self.source;
        let source = Source::reached(shown)?;
        let here = std::env::current_dir().map_err(|why| why.to_string())?;
        let (mut at, mut commit) = self.got(Named::ByUser, &source, &here)?;
        let refers = match read(&at) {
            Ok(Manifest::Ref(one)) => Some(one),
            _ => None,
        };
        let manifest = match refers {
            Some(to) if to.of == self.kind.as_str() => {
                let named = match source {
                    Source::Path(_) => Named::ByUser,
                    _ => Named::ByAuthor,
                };
                (at, commit) = self.got(named, &to.source, &at)?;
                let said = read(&at).and_then(|said| said.followed(&to.of, &to.url));
                match said.map_err(|why| format!("{shown}: {why}"))? {
                    Manifest::Package(one) => *one,
                    _ => return Err(format!("{shown} holds no {}", self.what())),
                }
            }
            _ => self.driver(&at, shown)?,
        };
        Ok(From {
            root: user(&self.catalog.places, self.kind),
            record: Installed {
                id: manifest.id.clone(),
                version: "current".to_owned(),
                commit,
                url: shown.clone(),
                path: String::new(),
            },
            at,
            manifest,
        })
    }

    fn what(&self) -> &'static str {
        match self.kind {
            Kind::Harness => "harness",
            _ => "env driver",
        }
    }

    /// The driver a directory holds, refused where it holds none of the kind.
    fn driver(&self, at: &Path, shown: &str) -> Result<PluginManifest, String> {
        let none = |why: String| format!("{shown} holds no {}: {why}", self.what());
        match read(at).map_err(none)? {
            Manifest::Package(one) if one.kind == self.kind.as_str() => Ok(*one),
            Manifest::Ref(one) => Err(none(format!("its hmz.toml is a ref to a {}", one.of))),
            one => Err(none(format!("its hmz.toml is a {}", one.kind()))),
        }
    }

    /// The directory a source is on this machine, fetched, and its commit.
    fn got(&self, named: Named, source: &Source, base: &Path) -> Result<(PathBuf, String), String> {
        let places = &self.catalog.places;
        match source {
            Source::Git(of) => {
                let (pins, at) = (self.catalog.pins(), of.at.as_deref());
                let checkout = git::pinned(named, &pins, &of.url, at)?;
                let at = git::inside(&checkout, &of.within);
                if at.exists() && !is_within(&at, &checkout) {
                    let url = crate::catalog::names::plain(&of.url);
                    return Err(format!("{} climbs out of {url}", of.within));
                }
                Ok((opened(places, &at)?, name_of(&checkout)))
            }
            Source::Archive(url) => {
                let kept = places.cache.join(Kind::Env.dir()).join(".downloads");
                let to = kept.join(blake2b(url.as_bytes(), 8)).join(downloaded(url));
                download(url, &to)?;
                Ok((opened(places, &to)?, String::new()))
            }
            Source::Path(written) => Ok((opened(places, &located(written, base))?, String::new())),
        }
    }
}

/// What is to be installed, and the directory its place is in.
struct From {
    at: PathBuf,
    manifest: PluginManifest,
    record: Installed,
    root: PathBuf,
}

impl Staged {
    fn placed(mut self) -> Result<Driver, String> {
        written(&self.plugin.root, &self.record)?;
        let _turn = Turn::at(&self.place)?;
        put(&self.plugin.root, &self.place)?;
        self.plugin.root.clone_from(&self.place);
        Ok(Driver {
            plugin: self.plugin,
            at: self.place,
            installed: Some(self.record),
        })
    }
}

/// Takes an installed driver away: the user's copy of an id. Where it was, or None.
pub fn remove(catalog: &Catalog, kind: Kind, said: &str) -> Result<Option<PathBuf>, String> {
    let places = &catalog.places;
    let id = said;
    let copies = installed(places, kind, id);
    if let Some(at) = copies.into_iter().next() {
        let _turn = Turn::at(&at)?;
        if recorded(&at).is_none() {
            return Ok(None);
        }
        return away(&at).map(|()| Some(at));
    }
    let found = drivers(places, kind);
    let one = found.find(id);
    match one {
        None if !project(&catalog.workspace, kind, Some(id)).is_empty() => Err(format!(
            "{id} has no installed copy to remove. Project sources stay in place."
        )),
        Some(one) if one.installed.is_none() => {
            let whose = if one.is_builtin() {
                "built into Humanize".to_owned()
            } else {
                format!("put in {} by hand", one.at.display())
            };
            Err(format!(
                "{id} is {whose}, not installed: it cannot be removed here"
            ))
        }
        _ => Ok(None),
    }
}
