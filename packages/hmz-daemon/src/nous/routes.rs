//! Where a turn at a nous may come to be taken, and how hard it is asked to think there.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::sync::Arc;

use crate::wire::harness::{DriverInfo, Profile};
use crate::wire::pyjson::quoted;

use super::answers::FAULTS;
use super::book::Book;
use super::graph::Graph;
use super::names::{bare, parts, reads, spec};
use super::walk::DEEPEST;
use crate::accounts::known::Known;
use crate::accounts::profile::{SWARM, takes};
use crate::harness::spec::{AUTO, Spec};
use crate::places::Places;
use crate::store::settings;

/// The efforts that ask for no thinking at all.
const UNTHINKING: [&str; 2] = ["off", "none"];

/// What the drivers of some harnesses say of them, by the harness's own name.
#[derive(Debug, Clone, Default)]
pub struct Profiles {
    pub known: HashMap<String, Arc<DriverInfo>>,
    /// Those whose driver has not said, and may yet: a turn may be taken there once it does.
    pub unsaid: HashSet<String>,
}

impl Profiles {
    pub fn get(&self, harness: &str) -> Option<&Profile> {
        self.known.get(harness).map(|one| &one.profile)
    }
}

/// The concrete nous a turn at `name` is first taken at, by the first of every node.
pub fn entry(book: &Book, known: &Known, name: &str) -> Result<String, String> {
    let unwritten = |at: &str| {
        let none = || format!("{} is no nous written down", quoted(name));
        book.lacks(known, at).unwrap_or_else(none)
    };
    let mut seen = HashSet::new();
    let mut at = reads(known, name).unwrap_or_else(|| name.to_owned());
    while !at.contains('/') {
        let graph = book.ruled(&at).graph.ok_or_else(|| unwritten(&at))?;
        if !seen.insert(at.clone()) {
            return Err(unwritten(&at));
        }
        let first = graph.node(&graph.start);
        let first = first.and_then(|one| one.names().first().map(|one| (*one).to_owned()));
        at = first.ok_or_else(|| format!("{} names no nous to start at", quoted(name)))?;
    }
    Ok(at)
}

/// The virtual nous a word names in the settings as they stand, by the name it is written under,
/// and the agent it starts at, read as `-a` spells one. Refused where none is written under it.
///
/// Whoever opens the agent opens it by the name: this route is only where its first turn goes.
pub fn starts(places: &Places, said: &str) -> Result<(String, Spec), String> {
    let settings = settings::read(&places.settings_toml());
    let known = Known::of(places, &settings);
    let name = said.trim();
    let first = entry(&Book::read(&settings, &known), &known, name)?;
    let read = Spec::read(&first, &|harness| known.there(harness))?;
    Ok((name.to_owned(), read))
}

/// The effort a turn is taken at on one concrete nous, "" for the harness's own default.
///
/// `pin` is what that nous says, and `role` what the agent was given, which is asked where the
/// nous says nothing: put from the ladder of the harness `was` on the one of `now`.
pub fn level(was: Option<&Profile>, now: &Profile, pin: &str, role: &str) -> String {
    let says = |one: &str| !one.is_empty() && one != AUTO;
    match (says(pin), says(role)) {
        (true, _) => pin.to_owned(),
        (false, true) => rung(was, now, role),
        (false, false) => role.to_owned(),
    }
}

/// An effort of one harness as another has it: the same word, or as far from the top.
fn rung(was: Option<&Profile>, now: &Profile, effort: &str) -> String {
    let swarms = |one: &Profile| one.swarms == Some(true);
    let mut effort = effort;
    if was.is_some_and(swarms) && !swarms(now) {
        effort = effort.strip_prefix(SWARM).unwrap_or(effort);
    }
    if takes(now, effort) {
        return effort.to_owned();
    }
    let ladder = was.map_or(&[][..], |one| &one.efforts);
    let at = ladder.iter().position(|one| one == effort).unwrap_or(0);
    // A harness with no ladder takes every effort, so there is one here.
    let last = now.efforts.len() - 1;
    let thinks = |one: &str| !UNTHINKING.contains(&one);
    let bottom = &now.efforts[last];
    if !thinks(effort) && !thinks(bottom) {
        return bottom.clone();
    }
    let onto = &now.efforts[at.min(last)];
    if !thinks(onto) && thinks(effort) && last > 0 {
        return now.efforts[last - 1].clone();
    }
    onto.clone()
}

/// Every concrete nous a turn at `root` may be taken at, in the order a walk comes to them, each
/// at the effort it is taken at. One of a harness there is none of is none, and one of a harness
/// whose driver has not said what it is, and may yet, may be taken at the effort named.
pub fn reachable(
    book: &Book,
    known: &Known,
    profiles: &Profiles,
    root: &str,
) -> Result<Vec<String>, String> {
    let own = entry(book, known, root)?;
    let own = if root.contains('/') {
        own
    } else {
        bare(&own).unwrap_or(own)
    };
    let mut reaching = Reaching {
        book,
        known,
        profiles,
        own,
        routes: Vec::new(),
        found: HashMap::new(),
        cut: 0,
    };
    let root = reads(known, root).unwrap_or_else(|| root.to_owned());
    reaching.nous(&root, &mut Vec::new());
    Ok(reaching.routes)
}

/// What a walk may fail with, and whether it looks at the clock anywhere.
type Ends = (BTreeSet<&'static str>, bool);

struct Reaching<'a> {
    book: &'a Book,
    known: &'a Known,
    profiles: &'a Profiles,
    own: String,
    routes: Vec<String>,
    /// What a nous ends with, by how deep it is walked, kept unless one on its own way round was
    /// cut short under it, where the way it was come to has a say.
    found: HashMap<(String, usize), Ends>,
    cut: usize,
}

/// Every fault, and "" for one nobody classified.
fn any() -> BTreeSet<&'static str> {
    FAULTS.into_iter().chain([""]).collect()
}

fn nowhere() -> Ends {
    (BTreeSet::from(["missing"]), false)
}

impl Reaching<'_> {
    fn nous(&mut self, name: &str, above: &mut Vec<String>) -> Ends {
        if above.iter().any(|one| one == name) {
            self.cut += 1;
            return nowhere();
        }
        let key = (name.to_owned(), above.len());
        if let Some(found) = self.found.get(&key) {
            return found.clone();
        }
        let was = self.cut;
        let held = self.book.ruled(name);
        let named = !name.contains('/');
        let ends = if above.len() >= DEEPEST || (named && held.graph.is_none()) {
            nowhere()
        } else {
            above.push(name.to_owned());
            let mut ends = match &held.graph {
                None => {
                    let route = self.stands(name);
                    if let Some(route) = route.filter(|one| !self.routes.contains(one)) {
                        self.routes.push(route);
                    }
                    (any(), true)
                }
                Some(graph) => match self.graph(graph, above) {
                    (_, true) if held.timeout > 0.0 => (any(), true),
                    ends => ends,
                },
            };
            if let Some(then) = &held.then {
                let (faults, clocked) = self.graph(then, above);
                ends = (faults, clocked || ends.1);
            }
            above.pop();
            ends
        };
        if self.cut == was {
            self.found.insert(key, ends.clone());
        }
        ends
    }

    fn graph(&mut self, graph: &Graph, above: &mut Vec<String>) -> Ends {
        let (mut ended, mut clocked) = (BTreeSet::new(), false);
        let mut been = HashSet::new();
        // Depth first, the first edge as written taken first.
        let mut left = vec![&*graph.start];
        while let Some(at) = left.pop() {
            let Some(node) = graph.node(at) else { continue };
            if !been.insert(at) {
                continue;
            }
            clocked |= !node.balance.is_empty();
            let mut faults = BTreeSet::new();
            for one in node.names() {
                let (failed, looks) = self.nous(one, above);
                faults.extend(failed);
                clocked |= looks;
            }
            let onward: HashSet<_> = faults.iter().map(|one| node.after(one)).collect();
            ended.extend(faults.iter().filter(|one| node.after(one).is_none()));
            let on = node.on.iter().rev().map(|one| &*one.1);
            left.extend(on.filter(|to| onward.contains(&Some(*to))));
        }
        // One whose walk comes to no end of its own fails as what came before it did.
        (if ended.is_empty() { any() } else { ended }, clocked)
    }

    /// A concrete nous as a turn is taken there, or None where none is.
    fn stands(&self, name: &str) -> Option<String> {
        let name = reads(self.known, name)?;
        let one = parts(&name);
        let own = parts(&self.own);
        if self.profiles.unsaid.contains(one.harness) {
            let level = if matches!(one.effort, "" | AUTO) {
                own.effort
            } else {
                one.effort
            };
            return Some(spec(one.harness, one.model, one.account, level));
        }
        let now = self.profiles.get(one.harness)?;
        let was = self.profiles.get(own.harness);
        let level = level(was, now, one.effort, own.effort);
        takes(now, &level).then(|| spec(one.harness, one.model, one.account, &level))
    }
}

/// Every concrete nous a turn at `root` comes to where none of them can take it, once each, in
/// that order: no try is made again, no member of a balance node is passed over, and what each
/// node goes on to is what it does of a harness that is missing.
pub fn passed(book: &Book, known: &Known, root: &str) -> Vec<String> {
    let mut passing = Passing {
        book,
        been: HashMap::new(),
        routes: Vec::new(),
    };
    let root = reads(known, root).unwrap_or_else(|| root.to_owned());
    passing.nous(&root, 0);
    passing.routes
}

struct Passing<'a> {
    book: &'a Book,
    /// How deep each nous was come to: one come to again finds nothing new unless less deep.
    been: HashMap<String, usize>,
    routes: Vec<String>,
}

impl Passing<'_> {
    fn nous(&mut self, name: &str, depth: usize) {
        if depth >= DEEPEST || self.been.get(name).is_some_and(|had| *had <= depth) {
            return;
        }
        self.been.insert(name.to_owned(), depth);
        let held = self.book.ruled(name);
        match &held.graph {
            Some(graph) => self.graph(graph, depth + 1),
            None if !name.contains('/') => return,
            None if self.routes.iter().any(|one| one == name) => {}
            None => self.routes.push(name.to_owned()),
        }
        if let Some(then) = &held.then {
            self.graph(then, depth + 1);
        }
    }

    fn graph(&mut self, graph: &Graph, depth: usize) {
        let mut at = graph.node(&graph.start);
        // One longer than the graph comes round.
        for _ in 0..graph.nodes.len() {
            let Some(node) = at else { return };
            for one in node.names() {
                self.nous(one, depth);
            }
            at = node.after("missing").and_then(|to| graph.node(to));
        }
    }
}

/// Every harness a turn at `root` may come to.
pub fn harnesses(book: &Book, known: &Known, root: &str) -> BTreeSet<String> {
    let mut left = Vec::from_iter(reads(known, root));
    let (mut been, mut found) = (HashSet::new(), BTreeSet::new());
    while let Some(name) = left.pop() {
        if !been.insert(name.clone()) {
            continue;
        }
        if name.contains('/') {
            found.insert(parts(&name).harness.to_owned());
        }
        let one = book.ruled(&name);
        left.extend(one.names().into_iter().map(str::to_owned));
    }
    found
}
