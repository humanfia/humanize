//! Who is working in a run, who handed on to whom, and how long each has been at it.

use serde_json::{Value, json};

use super::said::{lasting, tenths, thousands};

/// An agent a flow's own agent started, which is its harness's subagent.
#[derive(Debug, Clone, PartialEq)]
struct Under {
    /// The harness's own id for it.
    whose: String,
    about: String,
    working: bool,
}

#[derive(Debug, Default)]
struct Node {
    name: String,
    /// How many turns it has open.
    working: u64,
    turns: u64,
    opened: Option<f64>,
    rested: Option<f64>,
    used: u64,
    /// In the order they started. One that ended stays, for the shape of the turn to be seen.
    under: Vec<Under>,
}

/// The graph of a run so far. Its nodes are agents, or sessions named `<agent>/<n>`.
#[derive(Debug, Default)]
pub struct Graph {
    began: f64,
    nodes: Vec<Node>,
    handovers: Vec<((String, String), u64)>,
    latest: Option<(String, String)>,
    /// Whose turn ended last, which is who the next one is handed from.
    last: Option<String>,
}

impl Graph {
    pub fn new(began: f64) -> Self {
        Self {
            began,
            ..Self::default()
        }
    }

    fn node(&mut self, name: &str) -> &mut Node {
        let at = self.nodes.iter().position(|one| one.name == name);
        let at = at.unwrap_or_else(|| {
            self.nodes.push(Node {
                name: name.to_owned(),
                ..Node::default()
            });
            self.nodes.len() - 1
        });
        &mut self.nodes[at]
    }

    pub fn begins(&mut self, name: &str, now: f64) {
        if self.node(name).turns == 0 {
            // Listed in the order they first worked, whatever was heard of one before.
            let at = self.nodes.iter().position(|one| one.name == name);
            let one = self.nodes.remove(at.expect("made just now"));
            self.nodes.push(one);
        }
        let node = self.node(name);
        // One with two sessions going has been working since the first of them began.
        if node.working == 0 {
            node.opened = Some(now);
        }
        node.working += 1;
        node.turns += 1;
        if let Some(last) = self.last.clone().filter(|one| one != name) {
            let taken = (last, name.to_owned());
            match self.handovers.iter_mut().find(|one| one.0 == taken) {
                Some(one) => one.1 += 1,
                None => self.handovers.push((taken.clone(), 1)),
            }
            self.latest = Some(taken);
        }
    }

    pub fn ends(&mut self, name: &str, now: f64) {
        let node = self.node(name);
        node.working = node.working.saturating_sub(1);
        if node.working == 0 {
            node.opened = None;
            node.rested = Some(now);
        }
        self.last = Some(name.to_owned());
    }

    pub fn started(&mut self, name: &str, whose: &str, about: &str) {
        self.fleet(name, whose, about, true);
    }

    /// One nobody saw start is kept as ended too.
    pub fn finished(&mut self, name: &str, whose: &str, about: &str) {
        let known = self.node(name).under.iter().find(|one| one.whose == whose);
        let about = known.map_or(about, |one| &one.about).to_owned();
        self.fleet(name, whose, &about, false);
    }

    fn fleet(&mut self, name: &str, whose: &str, about: &str, working: bool) {
        let said = Under {
            whose: whose.to_owned(),
            about: about.to_owned(),
            working,
        };
        let under = &mut self.node(name).under;
        match under.iter_mut().find(|one| one.whose == whose) {
            Some(one) => *one = said,
            None => under.push(said),
        }
    }

    pub fn used(&mut self, name: &str, tokens: u64) {
        self.node(name).used += tokens;
    }

    /// Each node that has worked, as it stands at a moment.
    pub fn nodes(&self, now: f64) -> Vec<Value> {
        let worked = self.nodes.iter().filter(|one| one.turns > 0);
        let worked = worked.map(|one| {
            let from = one.opened.or(one.rested).unwrap_or(self.began);
            let since = (now - from).max(0.0);
            let under = one.under.iter();
            let under = under
                .map(|one| json!({"whose": one.whose, "about": one.about, "working": one.working}));
            json!({
                "name": one.name, "turns": one.turns, "working": one.working > 0,
                "since": tenths(since), "lasting": lasting(since),
                "used": one.used, "tokens": thousands(one.used as f64),
                "under": under.collect::<Vec<_>>(),
            })
        });
        worked.collect()
    }

    /// How often each handed on to each other, and which of them did last.
    pub fn handovers(&self) -> (Vec<Value>, Value) {
        let each = self.handovers.iter();
        let each = each.map(|((from, to), count)| json!({"from": from, "to": to, "count": count}));
        let latest = self.latest.as_ref();
        let latest = latest.map_or(Value::Null, |(from, to)| json!([from, to]));
        (each.collect(), latest)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn since(graph: &Graph, now: f64) -> Vec<(bool, f64)> {
        let nodes = graph.nodes(now);
        let each = nodes.iter();
        each.map(|one| {
            let working = one["working"].as_bool().unwrap();
            (working, one["since"].as_f64().unwrap())
        })
        .collect()
    }

    #[test]
    fn an_agent_with_two_turns_open_works_until_both_end() {
        let mut graph = Graph::new(0.0);
        graph.begins("ada", 10.0);
        graph.begins("ada", 20.0);
        graph.ends("ada", 30.0);
        assert_eq!(since(&graph, 40.0), [(true, 30.0)]);
        graph.ends("ada", 41.0);
        assert_eq!(since(&graph, 45.0), [(false, 4.0)]);
    }

    #[test]
    fn a_turn_of_another_agent_is_a_handover_and_of_the_same_none() {
        let mut graph = Graph::new(0.0);
        for name in ["ada", "ada", "bob", "ada", "bob"] {
            graph.begins(name, 1.0);
            graph.ends(name, 2.0);
        }
        let (each, latest) = graph.handovers();
        let said =
            |from: &str, to: &str, count: u64| json!({"from": from, "to": to, "count": count});
        assert_eq!(each, [said("ada", "bob", 2), said("bob", "ada", 1)]);
        assert_eq!(latest, json!(["ada", "bob"]));
    }

    #[test]
    fn a_fleet_stays_once_it_has_landed() {
        let mut graph = Graph::new(0.0);
        graph.begins("ada", 1.0);
        graph.started("ada", "t1", "look around");
        graph.started("ada", "t2", "look again");
        graph.finished("ada", "t1", "");
        graph.finished("ada", "t9", "never seen to start");
        let said = |whose: &str, about: &str, working: bool| json!({"whose": whose, "about": about, "working": working});
        assert_eq!(
            graph.nodes(2.0)[0]["under"],
            json!([
                said("t1", "look around", false),
                said("t2", "look again", true),
                said("t9", "never seen to start", false),
            ])
        );
    }
}
