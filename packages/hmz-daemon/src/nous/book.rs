//! The nous written down in the settings, checked as they are written.

use std::collections::HashSet;

use hmz_wire::pyjson::quoted;
use serde_json::{Map, Value, json};

use super::answers::{FAULTS, STRATEGIES, is_policy};
use super::graph::{ANY, DEFAULT, Graph, Node, Nous, counted};
use super::names::{bare, is_away, is_virtual, is_word, reads};
use crate::accounts::known::Known;

/// Where the settings hold them, by name.
const HELD: &str = "nous";
/// Where versions before nous wrote the chain a failed turn fell back along: read as `then`, and
/// written as that by the next write.
const WAS: &str = "fallbacks";

/// Every nous written down, in the order written.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Book {
    held: Vec<Nous>,
    /// The entries that name a harness there is none of now, as they are written: a driver taken
    /// away for a while, or that cannot be found, is no reason to lose them.
    away: Vec<(String, Value)>,
}

impl Book {
    /// The book as the settings hold it, without what cannot be read or comes round.
    pub fn read(settings: &Value, known: &Known) -> Self {
        let mut book = Self::default();
        for (name, row) in settings[HELD].as_object().into_iter().flatten() {
            if let Some(row) = row.as_object() {
                book.holds(known, name, row);
            }
        }
        for row in settings[WAS].as_array().into_iter().flatten() {
            let Some(said) = row.as_object() else {
                continue;
            };
            let mut row = said.clone();
            let to = row.remove("to").filter(Value::is_array);
            row.insert("then".into(), to.unwrap_or_default());
            row.remove("graph");
            let name = said.get("spec").and_then(Value::as_str).unwrap_or_default();
            row.remove("spec");
            book.holds(known, name, &row);
        }
        book
    }

    fn holds(&mut self, known: &Known, name: &str, row: &Map<String, Value>) {
        let Some(one) = one(known, name, row) else {
            if names_away(known, name, row) {
                self.away.push((name.to_owned(), json!(row)));
            }
            return;
        };
        if self.get(&one.name).is_some() {
            return;
        }
        let name = one.name.clone();
        self.held.push(one);
        if self.comes_round(&name).is_err() {
            self.held.pop();
        }
    }

    pub fn iter(&self) -> impl Iterator<Item = &Nous> {
        self.held.iter()
    }

    fn get(&self, name: &str) -> Option<&Nous> {
        self.held.iter().find(|one| one.name == name)
    }

    /// What is written down about a nous, under its own name, or one that says nothing. What is
    /// written against a concrete one without its effort is every effort's that has none of its own.
    pub fn ruled(&self, name: &str) -> Nous {
        let found = self.get(name);
        let found = found.or_else(|| self.get(&bare(name)?));
        let found = found.cloned().map(|one| Nous {
            name: name.to_owned(),
            ..one
        });
        found.unwrap_or_else(|| Nous::plain(name))
    }

    /// The book with a nous written in place of what was under its name, last, or with it gone
    /// where it says nothing. Refused, saying why, where it could not be walked.
    pub fn with(&self, one: Nous, known: &Known) -> Result<Self, String> {
        let shape = "expected HARNESS[@ACCOUNT]/MODEL[:EFFORT] or a name";
        let name = reads(known, &one.name);
        let name = name.ok_or_else(|| format!("{} is not a nous: {shape}", quoted(&one.name)))?;
        match (name.contains('/'), one.graph.is_some()) {
            (true, true) => return Err(format!("{name} is a concrete nous, and has no graph")),
            (false, false) => {
                return Err(format!("{name} is a virtual nous, and needs a graph"));
            }
            _ => {}
        }
        let checks =
            |graph: Option<Graph>| graph.map(|graph| checked(known, &name, graph)).transpose();
        let made = Nous {
            graph: checks(one.graph)?,
            then: checks(one.then)?,
            name: name.clone(),
            ..one
        };
        let mut book = self.without(&name);
        if made.says() {
            book.held.push(made);
        }
        book.stands()?;
        Ok(book)
    }

    fn without(&self, name: &str) -> Self {
        let others = self.held.iter().filter(|one| one.name != name);
        Self {
            held: others.cloned().collect(),
            away: self.away.clone(),
        }
    }

    /// The book without a nous, or None where nothing is written against it. Refused for a
    /// virtual one another still names.
    pub fn cleared(&self, said: &str, known: &Known) -> Result<Option<Self>, String> {
        let name = reads(known, said).unwrap_or_else(|| said.trim().to_owned());
        if self.get(&name).is_none() {
            return Ok(None);
        }
        let book = self.without(&name);
        let naming = book.held.iter().find(|one| one.names().contains(&*name));
        match naming {
            Some(one) if !name.contains('/') => Err(format!("{} still names {name}", one.name)),
            _ => Ok(Some(book)),
        }
    }

    /// The book with a virtual nous called something else wherever it is named.
    pub fn renamed(&self, said: &str, to: &str, known: &Known) -> Result<Self, String> {
        let (was, to) = (said.trim(), to.trim());
        if !is_virtual(known, to) {
            return Err(format!("{} cannot name a virtual nous", quoted(to)));
        }
        if was.contains('/') || self.get(was).is_none() {
            return Err(format!("{} is no virtual nous written down", quoted(was)));
        }
        if to != was && self.get(to).is_some() {
            return Err(format!("{to} is already a nous"));
        }
        let mut book = self.clone();
        let follows = |name: &mut String| {
            if name == was {
                to.clone_into(name);
            }
        };
        for one in &mut book.held {
            follows(&mut one.name);
            for node in one
                .graph
                .iter_mut()
                .chain(&mut one.then)
                .flat_map(|one| &mut one.nodes)
            {
                follows(&mut node.uses);
                node.among.iter_mut().for_each(|one| follows(&mut one.0));
            }
        }
        Ok(book)
    }

    /// Writes the book into the settings, in place of all they held of it.
    pub fn write(&self, settings: &mut Value) {
        let rows = self
            .held
            .iter()
            .map(|one| (one.name.clone(), one.written()));
        let mut rows: Map<_, _> = rows.collect();
        for (name, row) in &self.away {
            rows.entry(name).or_insert_with(|| row.clone());
        }
        if let Some(settings) = settings.as_object_mut() {
            settings.insert(HELD.to_owned(), Value::Object(rows));
            settings.shift_remove(WAS);
        }
    }

    /// Refuses nous that name one another round, and virtual ones nobody wrote down.
    fn stands(&self) -> Result<(), String> {
        for one in &self.held {
            for name in one.names() {
                if !name.contains('/') && self.get(name).is_none() {
                    let one = &one.name;
                    return Err(format!("{one} names {name}, which is no nous written down"));
                }
            }
        }
        self.held
            .iter()
            .try_for_each(|one| self.comes_round(&one.name))
    }

    /// Refuses a nous that comes round to one on its way.
    fn comes_round(&self, name: &str) -> Result<(), String> {
        let onward = |name: &str| {
            let one = self.ruled(name);
            one.names()
                .into_iter()
                .map(str::to_owned)
                .collect::<Vec<_>>()
        };
        match round(name.to_owned(), onward) {
            Some(path) => Err(format!("{} comes round", path.join(" -> "))),
            None => Ok(()),
        }
    }
}

/// The way that first comes round to one already on it, going on from `start` in order; None
/// where none does. Nothing here is deeper than the heap is.
fn round(start: String, onward: impl Fn(&str) -> Vec<String>) -> Option<Vec<String>> {
    let mut path = vec![start.clone()];
    let mut left = vec![onward(&start).into_iter()];
    let mut done = HashSet::new();
    while let Some(next) = left.last_mut() {
        let Some(name) = next.next() else {
            left.pop();
            done.extend(path.pop());
            continue;
        };
        if done.contains(&name) {
            continue;
        }
        let been = path.contains(&name);
        path.push(name.clone());
        if been {
            return Some(path);
        }
        left.push(onward(&name).into_iter());
    }
    None
}

/// Whether an entry names, itself or where a turn goes, a harness there is none of.
fn names_away(known: &Known, name: &str, row: &Map<String, Value>) -> bool {
    let graphs = ["graph", "then"].map(|of| row.get(of).map(Graph::read));
    let graphs = graphs.iter().flatten().flatten().flatten();
    let mut names = graphs.flat_map(|graph| graph.nodes.iter().flat_map(Node::names));
    is_away(known, name) || names.any(|name| is_away(known, name))
}

/// One entry as it was written, or None for one that is ignored.
fn one(known: &Known, name: &str, row: &Map<String, Value>) -> Option<Nous> {
    let name = reads(known, name)?;
    let policy = row.get("policy").and_then(Value::as_str);
    let graph = |of: &str| {
        let said = Graph::read(row.get(of).unwrap_or(&Value::Null))?;
        said.map(|graph| checked(known, &name, graph)).transpose()
    };
    let (graph, then) = (graph("graph").ok()?, graph("then").ok()?);
    let one = Nous {
        tries: row.get("tries").map_or(0, counted),
        policy: policy
            .filter(|one| is_policy(one))
            .unwrap_or(DEFAULT)
            .to_owned(),
        timeout: row.get("timeout").map_or(0.0, seconds),
        graph,
        then,
        name,
    };
    (one.name.contains('/') != one.graph.is_some() && one.says()).then_some(one)
}

fn seconds(said: &Value) -> f64 {
    let read = match said {
        Value::String(one) => one.trim().parse().ok(),
        Value::Bool(one) => Some(f64::from(u8::from(*one))),
        one => one.as_f64(),
    };
    read.filter(|one: &f64| one.is_finite())
        .unwrap_or(0.0)
        .max(0.0)
}

/// A graph as it is written down, every nous of it in its one spelling, refused where it does not
/// hold together.
fn checked(known: &Known, name: &str, graph: Graph) -> Result<Graph, String> {
    let ids: Vec<String> = graph.nodes.iter().map(|one| one.id.clone()).collect();
    if ids.is_empty() {
        return Err(format!("{name}: a graph needs a node"));
    }
    if ids.iter().collect::<HashSet<_>>().len() < ids.len() {
        return Err(format!("{name}: a node id is used twice"));
    }
    if !ids.contains(&graph.start) {
        return Err(format!(
            "{name}: the start {} is no node",
            quoted(&graph.start)
        ));
    }
    let nodes = graph
        .nodes
        .into_iter()
        .map(|one| node(known, name, &ids, one));
    let made = Graph {
        start: graph.start,
        nodes: nodes.collect::<Result<_, _>>()?,
    };
    let onward = |at: &str| {
        let on = made.node(at).into_iter().flat_map(|node| &node.on);
        on.map(|edge| edge.1.clone()).collect::<Vec<_>>()
    };
    if let Some(path) = round(made.start.clone(), onward) {
        let at = path.last().expect("it comes round to one");
        return Err(format!("{name}: the edges come round at node {at}"));
    }
    let reached = reached(&made);
    let lost = ids.iter().filter(|one| !reached.contains(&***one));
    let lost: Vec<&str> = lost.map(String::as_str).collect();
    if !lost.is_empty() {
        let lost = lost.join(", ");
        return Err(format!("{name}: {lost} cannot be reached from the start"));
    }
    Ok(made)
}

fn node(known: &Known, name: &str, ids: &[String], mut one: Node) -> Result<Node, String> {
    let id = &one.id;
    if !is_word(id) {
        return Err(format!("{name}: {} cannot name a node", quoted(id)));
    }
    if one.uses.is_empty() == one.balance.is_empty() {
        return Err(format!("{name}: node {id} is a use node or a balance node"));
    }
    for (fault, to) in &one.on {
        if fault != ANY && !FAULTS.contains(&&**fault) {
            let fault = quoted(fault);
            return Err(format!("{name}: node {id}: {fault} is no fault class"));
        }
        if !ids.contains(to) {
            let to = quoted(to);
            return Err(format!("{name}: node {id} goes to {to}, which is no node"));
        }
    }
    let nous = |said: &str| {
        let why = || format!("{name}: node {id}: {} is not a nous", quoted(said));
        reads(known, said).ok_or_else(why)
    };
    if !one.uses.is_empty() {
        one.uses = nous(&one.uses)?;
        return Ok(one);
    }
    if !STRATEGIES.iter().any(|made| made.0 == one.balance) {
        let all = STRATEGIES.map(|made| made.0).join(", ");
        let said = quoted(&one.balance);
        return Err(format!("{name}: node {id}: {said} is no strategy: {all}"));
    }
    let mut among: Vec<(String, i64)> = Vec::new();
    for (member, weight) in &one.among {
        let said = nous(member)?;
        if among.iter().any(|held| held.0 == said) {
            return Err(format!("{name}: node {id} names {said} twice"));
        }
        among.push((said, *weight));
    }
    if among.is_empty() {
        return Err(format!("{name}: node {id} balances nothing"));
    }
    one.among = among;
    Ok(one)
}

/// Every node an edge leads to from the start, that one among them.
fn reached(graph: &Graph) -> HashSet<&str> {
    let mut found = HashSet::new();
    let mut left = vec![&*graph.start];
    while let Some(at) = left.pop() {
        if found.insert(at) {
            let on = graph.node(at).into_iter().flat_map(|node| &node.on);
            left.extend(on.map(|edge| &*edge.1));
        }
    }
    found
}
