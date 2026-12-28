//! The flows there are to run: what is installed out of a flowverse, and what a user keeps.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use super::Catalog;
use super::archive::opened;
use super::manifest::{FILE, Manifest, Ref, read};
use super::names::called;
use super::scan::{Skipped, children, scan};
use super::verses::Flowverse;
use crate::plugins::PluginManifest;

/// What one directory of flows holds, nothing of it run.
#[derive(Debug, Clone, Default)]
pub struct Held {
    /// Each flow, and the directory or the archive it is; the first of an id where several share it.
    pub flows: Vec<(PathBuf, PluginManifest)>,
    /// Each ref to a flowverse, which only a directory of the user's own may hold.
    pub refs: Vec<(PathBuf, Ref)>,
    pub skipped: Vec<Skipped>,
}

/// A flow, or one of its entry points, as it is offered to be run.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Offer {
    /// What `-f` takes: `ralph_loop`, `humanize1:gen-plan`, `@theirs/review`.
    pub name: String,
    /// The line it says about itself, or "".
    pub about: String,
}

impl Catalog {
    /// What a directory of flows holds, all the way down. `mine` for one of the user's own, which
    /// may hold refs to flowverses as well.
    pub fn held(&self, under: &Path, mine: bool) -> Held {
        let refs: &[&str] = if mine { &["flow", "flowverse"] } else { &[] };
        let (found, skipped) = scan(&self.places, under, &["flow"], refs);
        let mut held = Held {
            skipped,
            ..Held::default()
        };
        let mut ids = HashMap::<String, PathBuf>::new();
        for one in found {
            match one.manifest {
                Manifest::Package(flow) => match ids.get(&flow.id) {
                    Some(first) => {
                        let first = first.display();
                        let why = format!("{first} is a flow called {} already", flow.id);
                        held.skipped.push(Skipped { at: one.at, why });
                    }
                    None => {
                        ids.insert(flow.id.clone(), one.at.clone());
                        held.flows.push((one.at, *flow));
                    }
                },
                Manifest::Ref(to) if to.of == "flowverse" => held.refs.push((one.at, to)),
                _ => {
                    let why = "a ref to a flow is followed only inside a flowverse";
                    held.skipped.push(Skipped::new(&one.at, why));
                }
            }
        }
        held
    }

    /// The flows of one place that may be run, each at the directory or the archive it is.
    pub fn flows_of(&self, one: &Flowverse) -> Held {
        self.held(&self.holds(one), one.is_mine())
    }

    /// The directory of the flow of an id in one place, an archive unpacked, or None where the
    /// place has none that can be opened.
    pub fn within(&self, one: &Flowverse, id: &str) -> Option<PathBuf> {
        let held = self.flows_of(one).flows.into_iter();
        let mut named = held.filter(|(_, flow)| flow.id == id);
        opened(&self.places, &named.next()?.0).ok()
    }

    /// The directory of the flow an id means to the flow in `at`: one of the same place, or, for a
    /// flow in none, one in a directory beside it.
    pub fn beside(&self, at: &Path, id: &str) -> Option<PathBuf> {
        let real = at.canonicalize().ok()?;
        for verse in self.flowverses() {
            let root = self.holds(&verse).canonicalize();
            if root.is_ok_and(|root| real.starts_with(root)) {
                return self.within(&verse, id);
            }
        }
        let beside = real.parent()?;
        let archives = self.places.cache.join("archives").canonicalize();
        if archives.is_ok_and(|archives| beside == archives) {
            // What is beside one unpacked is other archives, nothing of its own.
            return None;
        }
        children(beside).into_iter().find(|child| {
            let said = child.join(FILE).is_file().then(|| read(child));
            matches!(said, Some(Ok(Manifest::Package(one))) if one.kind == "flow" && one.id == id)
        })
    }

    /// What one place offers to run, by name: a flow of one entry point by its id, and of several
    /// one to each, said after a colon.
    pub fn offers(&self, one: &Flowverse) -> Vec<Offer> {
        let mut all = Vec::new();
        for (_, flow) in self.flows_of(one).flows {
            for (name, about) in offered(&flow) {
                let name = called(&one.name, &name);
                all.push(Offer { name, about });
            }
        }
        all.sort();
        all
    }
}

/// What each entry point of a flow is called inside its place, and the line about it.
pub fn offered(flow: &PluginManifest) -> Vec<(String, String)> {
    let entries = flow.entry_points();
    match entries.as_slice() {
        // A format 1 flow need declare none: its program is the one there is.
        [] => vec![(flow.id.clone(), flow.description.clone())],
        [only] => {
            let own = only.description.is_empty();
            let about = if own {
                &flow.description
            } else {
                &only.description
            };
            vec![(flow.id.clone(), about.clone())]
        }
        several => {
            let each = several.iter();
            each.map(|one| (format!("{}:{}", flow.id, one.key), one.description.clone()))
                .collect()
        }
    }
}
