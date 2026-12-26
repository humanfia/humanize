//! Where what a format 0 driver depends on is installed.

use std::path::PathBuf;

use hmz_wire::pyjson::{Style, dumps};
use serde_json::json;
use sha2::{Digest, Sha256};

use super::finding::Driver;
use super::{DiscoveredPlugin, PluginManifest, Python};
use crate::places::Places;

/// The `site` a driver's host puts on its path, whether or not it is there yet; None for one that
/// depends on nothing. What a harness driver of Humanize's own depends on is installed with it.
pub fn site(places: &Places, one: &Driver, python: &Python) -> Option<PathBuf> {
    let manifest = &one.plugin.manifest;
    let own = one.is_builtin() && manifest.kind == "harness-driver";
    if own || manifest.dependencies.is_empty() {
        return None;
    }
    let kept = match manifest.kind.as_str() {
        "harness-driver" => "harnessdrivers",
        _ => "envdrivers",
    };
    let at = places.cache.join(kept).join(&manifest.id);
    Some(at.join(digest(manifest, python)).join("site"))
}

/// Whether what a driver depends on is not there: an installation leaves it only once it is whole.
pub fn is_uninstalled(places: &Places, plugin: &DiscoveredPlugin, python: &Python) -> bool {
    let one = Driver {
        plugin: plugin.clone(),
        verse: String::new(),
        at: plugin.root.clone(),
        installed: None,
    };
    site(places, &one, python).is_some_and(|at| !at.is_dir())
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
}
