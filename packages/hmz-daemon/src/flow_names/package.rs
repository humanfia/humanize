//! What the `hmz.toml` of a directory says of the flow it is.

use std::collections::BTreeMap;
use std::path::Path;

use crate::catalog::manifest;
use crate::plugins::PluginManifest;

/// A flow, as its `hmz.toml` says it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Package {
    pub id: String,
    pub description: String,
    pub format: String,
    /// `[exec].command` of format 1.
    pub exec: Option<Vec<String>>,
    /// What it imports beside `hmz.flows`, as PEP 508 requirements.
    pub dependencies: Vec<String>,
    /// Each entry point's own line, by key. Format 1 may declare none, and has one called "".
    pub entries: BTreeMap<String, String>,
}

/// What a directory is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Kind {
    Flow(Package),
    /// Anything that is no flow, by its type.
    Other(String),
}

/// Reads what the `hmz.toml` of a directory says it is.
pub fn read(at: &Path) -> Result<Kind, String> {
    Ok(match manifest::read(at)? {
        manifest::Manifest::Package(one) if one.kind == "flow" => Kind::Flow((*one).into()),
        other => Kind::Other(other.kind().to_owned()),
    })
}

impl From<PluginManifest> for Package {
    fn from(said: PluginManifest) -> Self {
        let entries = said.entry_points().into_iter();
        let mut entries: BTreeMap<_, _> = entries.map(|one| (one.key, one.description)).collect();
        if entries.is_empty() {
            entries.insert(String::new(), String::new());
        }
        Self {
            id: said.id,
            description: said.description,
            format: said.format,
            exec: said.exec.map(|one| one.command),
            dependencies: said.dependencies,
            entries,
        }
    }
}
