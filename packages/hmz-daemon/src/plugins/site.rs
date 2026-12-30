//! Where what a format 0 driver depends on is installed.

use std::path::{Path, PathBuf};
use std::str::FromStr;

use crate::wire::pyjson::{Style, dumps};
use pep440_rs::Version;
use serde_json::json;
use sha2::{Digest, Sha256};

use super::finding::Driver;
use super::{PluginManifest, Python};
use crate::catalog::manifest::requirement::specifiers;
use crate::places::Places;

/// The `site` a driver's host puts on its path, whether or not it is there yet; None for one that
/// depends on nothing, and for a harness driver of Humanize's own whose dependencies are all of that
/// Python already, as the extra of Humanize of its id has them.
pub fn site(places: &Places, one: &Driver, python: &Python) -> Option<PathBuf> {
    let manifest = &one.plugin.manifest;
    let needs = &manifest.dependencies;
    let own = one.is_builtin() && manifest.kind == "harness-driver";
    if needs.is_empty() || (own && needs.iter().all(|one| is_met(one, &python.path))) {
        return None;
    }
    let kept = match manifest.kind.as_str() {
        "harness-driver" => "harnessdrivers",
        _ => "envdrivers",
    };
    let at = places.cache.join(kept).join(&manifest.id);
    Some(at.join(digest(manifest, python)).join("site"))
}

/// Whether what is installed in some directories is what a dependency names: the first of its name,
/// as Python finds it. One that says more than a name and its versions is not known to be.
fn is_met(dependency: &str, path: &[PathBuf]) -> bool {
    let end = dependency.find(|one: char| !(one.is_ascii_alphanumeric() || "-_.".contains(one)));
    let (name, versions) = dependency.split_at(end.unwrap_or(dependency.len()));
    let Ok(versions) = specifiers(versions) else {
        return false;
    };
    let found = path.iter().find_map(|at| version(at, &normal(name)));
    found.is_some_and(|found| versions.iter().all(|one| one.contains(&found)))
}

/// The version a directory of packages has of one, by the directory its metadata is in.
fn version(at: &Path, name: &str) -> Option<Version> {
    let held = std::fs::read_dir(at).ok()?.flatten();
    let mut found = held.filter_map(|one| {
        let entry = one.file_name();
        let entry = entry.to_str()?;
        let whole = entry.strip_suffix(".dist-info");
        let whole = whole.or_else(|| entry.strip_suffix(".egg-info"))?;
        let (is, version) = whole.split_once('-')?;
        // An egg says which Python it is for after it.
        let version = version.split('-').next()?;
        (normal(is) == name).then(|| Version::from_str(version).ok())?
    });
    found.next()
}

/// The name of a package as every spelling of it comes to.
fn normal(name: &str) -> String {
    let parts = name.split(['-', '_', '.']).filter(|one| !one.is_empty());
    parts.collect::<Vec<_>>().join("-").to_ascii_lowercase()
}

/// What tells one set of requirements for one Python from every other. A patch release takes what
/// was installed for the one before it.
fn digest(manifest: &PluginManifest, python: &Python) -> String {
    let version: Vec<&str> = python.version.splitn(3, '.').take(2).collect();
    let wanted = json!({
        "dependencies": manifest.dependencies,
        "implementation": python.implementation,
        "platform": python.platform,
        "python": version.join("."),
    });
    let style = Style {
        sorted: true,
        ..Style::DEFAULT
    };
    hex::encode(Sha256::digest(dumps(&wanted, style)))[..16].to_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-ENVDRV-009: what `hashlib.sha256(json.dumps(wanted, sort_keys=True).encode())` gives.
    #[test]
    fn a_site_is_named_as_the_host_names_it() {
        let python = Python {
            program: PathBuf::new(),
            flows: PathBuf::new(),
            path: Vec::new(),
            harnessdrivers: PathBuf::new(),
            envdrivers: PathBuf::new(),
            version: "3.12.7".into(),
            implementation: "cpython".into(),
            platform: "linux-x86_64".into(),
        };
        for (dependencies, named) in [
            (vec!["e2b>=1.5"], "b8c71332ab7c1d78"),
            (
                vec!["a[x]==1; python_version < '3.13'", "\u{e9}\"b"],
                "c675f11c19bdc867",
            ),
        ] {
            let manifest: PluginManifest = serde_json::from_value(json!({
                "format": "0", "type": "env-driver", "id": "x", "dependencies": dependencies,
            }))
            .unwrap();
            assert_eq!(digest(&manifest, &python), named);
        }
    }

    /// What a Python has of the dependencies of a driver of Humanize's own is not installed again.
    #[test]
    fn what_a_python_has_already_is_told_by_its_name_and_version() {
        let root = tempfile::tempdir().unwrap();
        let (first, last) = (root.path().join("first"), root.path().join("last"));
        for at in [
            first.join("Python_Dotenv-1.2.3.dist-info"),
            first.join("dotenv"),
            last.join("python_dotenv-0.1.dist-info"),
            last.join("the_sdk-0.2.3a3.dist-info"),
            last.join("old.one-1.0-py3.13.egg-info"),
        ] {
            std::fs::create_dir_all(at).unwrap();
        }
        let path = [root.path().join("none"), first, last];
        for (dependency, met) in [
            ("python-dotenv>=1.2.3", true),
            ("python-dotenv", true),
            ("python.dotenv >= 1.2, < 2", true),
            ("python-dotenv>=1.3", false),
            ("the-sdk>=0.2.3a3,<0.2.4", true),
            ("the-sdk<0.2.3a3", false),
            ("old-one==1.0", true),
            ("dotenv", false),
            // What it names is not told by a version alone.
            ("the-sdk[all]>=0.1", false),
            (
                "the-sdk @ https://elsewhere.example/the_sdk-1-py3-none-any.whl",
                false,
            ),
            ("the-sdk>=0.1; python_version < '3'", false),
        ] {
            assert_eq!(is_met(dependency, &path), met, "{dependency}");
        }
    }
}
