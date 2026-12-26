//! What a nous is, written down: how it is tried again, and the graphs a turn is walked through.

use serde_json::{Map, Value, json};

/// The edge a node follows for a fault no edge of its own names.
pub const ANY: &str = "*";
/// How a failed turn waits where its nous does not say.
pub const DEFAULT: &str = "exponential-jitter";

/// One node of a graph: the nous it takes a turn at, or those it balances between.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Node {
    pub id: String,
    /// The nous it takes the turn at, or "" where it balances.
    pub uses: String,
    /// The strategy it picks by, or "".
    pub balance: String,
    /// The nous it picks out of, with the weight of each.
    pub among: Vec<(String, i64)>,
    /// How many of them it tries before it fails, 0 for all.
    pub spread: i64,
    /// Where a fault goes next, by its class or [`ANY`].
    pub on: Vec<(String, String)>,
}

impl Node {
    /// The node a failure goes to, or None for one that fails the graph.
    pub fn after(&self, fault: &str) -> Option<&str> {
        let edge = |of: &str| self.on.iter().find(|one| one.0 == of);
        let edge = Some(fault).filter(|one| !one.is_empty()).and_then(edge);
        let to = edge.filter(|one| !one.1.is_empty());
        let to = to.or_else(|| self.on.iter().find(|one| one.0 == ANY));
        to.map(|one| &*one.1).filter(|to| !to.is_empty())
    }

    /// Every nous it may take a turn at.
    pub fn names(&self) -> Vec<&str> {
        if self.uses.is_empty() {
            self.among.iter().map(|one| &*one.0).collect()
        } else {
            vec![&self.uses]
        }
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Graph {
    pub start: String,
    pub nodes: Vec<Node>,
}

impl Graph {
    pub fn node(&self, id: &str) -> Option<&Node> {
        self.nodes.iter().find(|one| one.id == id)
    }

    /// Has it name a nous by another name.
    pub fn follows(&mut self, was: &str, to: &str) {
        for node in &mut self.nodes {
            let among = node.among.iter_mut().map(|one| &mut one.0);
            for name in among.chain([&mut node.uses]) {
                if name.trim() == was {
                    to.clone_into(name);
                }
            }
        }
    }

    /// The nous tried one after another, or None for none.
    pub fn chain(names: Vec<String>) -> Option<Self> {
        let whole = names.len();
        let nodes = names.into_iter().enumerate().map(|(at, uses)| {
            let next = (at + 1 < whole).then(|| (ANY.to_owned(), format!("n{}", at + 2)));
            Node {
                id: format!("n{}", at + 1),
                uses,
                on: next.into_iter().collect(),
                ..Node::default()
            }
        });
        let nodes: Vec<_> = nodes.collect();
        (!nodes.is_empty()).then(|| Self {
            start: "n1".to_owned(),
            nodes,
        })
    }

    /// The nous in order, for a graph that is one chain of them.
    fn chained(&self) -> Option<Vec<&str>> {
        let mut found = Vec::new();
        let mut at = self.node(&self.start);
        while let Some(node) = at {
            let on: Vec<&str> = node.on.iter().map(|one| &*one.0).collect();
            // One longer than the graph comes round.
            if node.uses.is_empty()
                || !(on.is_empty() || on == [ANY])
                || found.len() == self.nodes.len()
            {
                return None;
            }
            found.push(&*node.uses);
            at = node.after("").and_then(|to| self.node(to));
        }
        (found.len() == self.nodes.len()).then_some(found)
    }

    /// The graph as it was written: a nous, a list of them, or `start` and `nodes`. None for
    /// nothing written, and why where it is none of those.
    pub fn read(said: &Value) -> Result<Option<Self>, String> {
        match said {
            Value::Null => Ok(None),
            Value::String(one) if one.is_empty() => Ok(None),
            Value::String(one) => Ok(Self::chain(vec![one.clone()])),
            Value::Array(all) => Ok(Self::chain(all.iter().map(text).collect())),
            Value::Object(said) => nodes(said).map(Some),
            _ => Err("a graph is a nous, a list of them, or start and nodes".to_owned()),
        }
    }

    /// The graph as the settings hold it: a chain as a list, any other whole.
    pub fn written(&self) -> Value {
        if let Some(chained) = self.chained() {
            return match &chained[..] {
                [one] => json!(one),
                all => json!(all),
            };
        }
        let nodes = self.nodes.iter().map(|one| {
            let mut row = Map::new();
            if one.uses.is_empty() {
                let among = one
                    .among
                    .iter()
                    .map(|(name, weight)| (name.clone(), json!(weight)));
                row.insert("balance".into(), json!(one.balance));
                row.insert("among".into(), Value::Object(among.collect()));
                if one.spread != 0 {
                    row.insert("spread".into(), json!(one.spread));
                }
            } else {
                row.insert("use".into(), json!(one.uses));
            }
            match &one.on[..] {
                [] => {}
                [(fault, to)] if fault == ANY => {
                    row.insert("next".into(), json!(to));
                }
                all => {
                    let all = all.iter().map(|(fault, to)| (fault.clone(), json!(to)));
                    row.insert("on".into(), Value::Object(all.collect()));
                }
            }
            (one.id.clone(), Value::Object(row))
        });
        let nodes: Map<_, _> = nodes.collect();
        json!({"start": self.start, "nodes": nodes})
    }

    /// The graph as the daemon's methods carry it: whole, its nodes a list.
    pub fn shown(&self) -> Value {
        let nodes = self.nodes.iter().map(|one| {
            let among = one.among.iter();
            let among = among.map(|(name, weight)| json!({"nous": name, "weight": weight}));
            let on = one.on.iter().map(|(fault, to)| (fault.clone(), json!(to)));
            json!({
                "id": one.id,
                "use": one.uses,
                "balance": one.balance,
                "among": among.collect::<Vec<_>>(),
                "spread": one.spread,
                "on": on.collect::<Map<_, _>>(),
            })
        });
        json!({"start": self.start, "nodes": nodes.collect::<Vec<_>>()})
    }
}

/// What was written, as text: a name somebody left without its quotes is one all the same.
fn text(said: &Value) -> String {
    match said {
        Value::String(one) => one.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

/// A count as it was written, and 0 for what is none.
pub fn counted(said: &Value) -> i64 {
    let read = match said {
        Value::Bool(one) => Some(i64::from(*one)),
        Value::String(one) => one.trim().parse().ok(),
        // Cut to a whole one, as far as one goes.
        one => one.as_i64().or_else(|| one.as_f64().map(|one| one as i64)),
    };
    read.unwrap_or(0).max(0)
}

/// Whether something written says anything.
fn says(said: &Value) -> bool {
    match said {
        Value::Null | Value::Bool(false) => false,
        Value::String(one) => !one.is_empty(),
        Value::Number(one) => one.as_f64() != Some(0.0),
        Value::Array(all) => !all.is_empty(),
        Value::Object(all) => !all.is_empty(),
        Value::Bool(true) => true,
    }
}

fn nodes(said: &Map<String, Value>) -> Result<Graph, String> {
    let rows = match said.get("nodes") {
        Some(Value::Object(rows)) => rows.clone(),
        Some(Value::Array(rows)) => {
            let rows = rows.iter().filter(|one| one.is_object());
            rows.map(|one| (text(&one["id"]), one.clone())).collect()
        }
        _ => return Err("a graph's nodes are a mapping or a list".to_owned()),
    };
    let mut nodes = Vec::with_capacity(rows.len());
    for (id, row) in rows {
        let Value::Object(row) = row else {
            return Err("a node is a mapping".to_owned());
        };
        nodes.push(node(id, &row));
    }
    let start = said.get("start").filter(|one| says(one)).map(text);
    let first = nodes.first().map(|one| one.id.clone());
    Ok(Graph {
        start: start.or(first).unwrap_or_default(),
        nodes,
    })
}

fn node(id: String, row: &Map<String, Value>) -> Node {
    let member = |name: &str| row.get(name).filter(|one| says(one));
    let word = |name: &str| member(name).map(text).unwrap_or_default();
    let on = member("on").and_then(Value::as_object);
    let on = on.into_iter().flatten();
    let mut on: Vec<_> = on.map(|(fault, to)| (fault.clone(), text(to))).collect();
    if let Some(next) = member("next") {
        on.retain(|edge| edge.0 != ANY);
        on.push((ANY.to_owned(), text(next)));
    }
    let mut among = Map::new();
    match member("among") {
        Some(Value::Object(all)) => among.clone_from(all),
        Some(Value::Array(all)) => {
            for one in all {
                let (name, weight) = match one {
                    Value::Object(one) => (
                        one.get("nous").map(text).unwrap_or_default(),
                        one.get("weight").cloned().unwrap_or(json!(1)),
                    ),
                    one => (text(one), json!(1)),
                };
                among.insert(name, weight);
            }
        }
        _ => {}
    }
    let among = among.into_iter().map(|(name, weight)| {
        let weight = counted(&weight);
        (name, if weight == 0 { 1 } else { weight })
    });
    Node {
        id,
        uses: word("use"),
        balance: word("balance"),
        among: among.collect(),
        spread: row.get("spread").map_or(0, counted),
        on,
    }
}

/// One nous: how its body is tried again, what a virtual one's is, and where a turn goes after.
#[derive(Debug, Clone, PartialEq)]
pub struct Nous {
    /// `<harness>[@<account>]/<model>[:<effort>]`, or the name of a virtual one.
    pub name: String,
    /// How many times over its body is taken again before `then`.
    pub tries: i64,
    pub policy: String,
    /// The longest the trying again may go on for, in seconds, 0 for no limit.
    pub timeout: f64,
    /// What a virtual nous is.
    pub graph: Option<Graph>,
    /// Where a turn goes once its tries are spent.
    pub then: Option<Graph>,
}

impl Nous {
    /// One that says nothing.
    pub fn plain(name: &str) -> Self {
        Self {
            name: name.to_owned(),
            tries: 0,
            policy: DEFAULT.to_owned(),
            timeout: 0.0,
            graph: None,
            then: None,
        }
    }

    /// Whether it says anything at all, which is what keeps it written down.
    pub fn says(&self) -> bool {
        self.graph.is_some() || self.then.is_some() || self.tries > 0
    }

    /// Every nous it names, in order of their names.
    pub fn names(&self) -> std::collections::BTreeSet<&str> {
        let graphs = self.graph.iter().chain(&self.then);
        graphs
            .flat_map(|one| one.nodes.iter().flat_map(Node::names))
            .collect()
    }

    pub fn shown(&self) -> Value {
        json!({
            "name": self.name,
            "virtual": self.graph.is_some(),
            "tries": self.tries,
            "policy": self.policy,
            "timeout": self.timeout,
            "graph": self.graph.as_ref().map(Graph::shown),
            "then": self.then.as_ref().map(Graph::shown),
        })
    }

    pub fn written(&self) -> Value {
        let mut row = json!({
            "tries": self.tries, "policy": self.policy, "timeout": self.timeout,
        });
        for (name, graph) in [("graph", &self.graph), ("then", &self.then)] {
            if let Some(graph) = graph {
                row[name] = graph.written();
            }
        }
        row
    }
}
