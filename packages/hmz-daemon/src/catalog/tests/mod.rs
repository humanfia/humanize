//! Flowverses and flows on a disk of a test's own, out of repositories beside them.

mod flows;
mod places;
mod skills;

use std::fs;
use std::path::{Path, PathBuf};

pub use super::git::tests::Repository;
use super::*;

pub struct Fixture {
    root: tempfile::TempDir,
    pub catalog: Catalog,
}

impl Fixture {
    pub fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let workspace = root.path().join("project");
        Self {
            catalog: Catalog::new(&places, Some(workspace)),
            root,
        }
    }

    /// A path of the test's own, no link in it.
    pub fn at(&self, name: &str) -> PathBuf {
        self.root.path().canonicalize().unwrap().join(name)
    }

    pub fn mine(&self, name: &str) -> PathBuf {
        self.catalog.places.flows_dir().join(name)
    }

    pub fn local(&self, name: &str) -> PathBuf {
        self.catalog.workspace.join(".hmz/flows").join(name)
    }

    /// A flowverse in a directory, which a ref of the user's names, and the directory of its flows.
    pub fn theirs(&self) -> PathBuf {
        let root = self.at("theirs");
        verse(&root, "flows");
        refers(&self.mine("theirs"), root.to_str().unwrap(), "flowverse");
        root.join("flows")
    }

    pub fn repository(&self, name: &str) -> Repository {
        Repository::new(&self.at(name))
    }
}

pub fn put(at: &Path, text: &str) {
    fs::create_dir_all(at).unwrap();
    fs::write(at.join(manifest::FILE), text).unwrap();
}

pub fn flow_text(id: &str, keys: &[&str]) -> String {
    let entries = keys
        .iter()
        .map(|key| format!("[entries.{key}]\nfunction = \"a:b\"\n"));
    format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         description = \"About {id}\"\n{}",
        entries.collect::<String>()
    )
}

pub fn flow(at: &Path, id: &str) {
    put(at, &flow_text(id, &["main"]));
}

pub fn env_driver(at: &Path, id: &str) {
    let text = format!(
        "format = \"0\"\ntype = \"env-driver\"\nid = \"{id}\"\nname = \"{id}\"\n\
         driver.object = \"a:B\"\n"
    );
    put(at, &text);
}

pub fn verse(at: &Path, flows: &str) {
    let text =
        format!("format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \"{flows}\"\n");
    put(at, &text);
}

pub fn refers(at: &Path, url: &str, of: &str) {
    put(
        at,
        &format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"{of}\"\nurl = \"{url}\"\n"),
    );
}
