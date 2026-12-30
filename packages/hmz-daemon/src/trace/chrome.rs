//! Chrome trace rendering of an epic's sessions.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

use crate::wire::flow::Sample;
use crate::wire::harness::TraceSession;
use serde_json::{Map, Value, json};

use super::packing::stacked;
use super::profile::{Program, frames};
use super::text::{micros, stamp, summarize, thousandths};

/// What a driver joins the parts of a session's label with, the kind of a subagent first.
const DOT: &str = " · ";
/// How many session ids a trace says outright, before it says how many there are instead.
const NAMEABLE: usize = 4;
const LANE_STRIDE: usize = 100;

/// One slice of a track.
struct Slice<'a> {
    of: &'a TraceSession,
    name: String,
    category: &'a str,
    start: f64,
    end: f64,
    args: Map<String, Value>,
    spawn: Option<&'a str>,
}

/// Where in the document something is: its process, its track and when, in epoch seconds.
type Place = (usize, usize, f64);

#[derive(Default)]
struct Drawn<'a> {
    events: Vec<Value>,
    /// Where the banner of each session is, by its key.
    tracks: HashMap<&'a str, Place>,
    /// Where each session was started from, by its key.
    origins: BTreeMap<&'a str, Place>,
    label: String,
}

/// When the actions of a session begin and end. It has some.
pub(super) fn span(of: &TraceSession) -> (f64, f64) {
    let start = of.actions.iter().map(|one| one.start).reduce(f64::min);
    let end = of.actions.iter().map(|one| one.end).reduce(f64::max);
    (start.unwrap_or_default(), end.unwrap_or_default())
}

pub(super) fn agent(of: &TraceSession) -> &str {
    of.agent.as_deref().unwrap_or("")
}

/// Renders sessions as a Chrome JSON trace.
///
/// A process is one agent and everything it drove, or one program that was profiled, or the
/// flow; a track is one of the agent's subagents, or one thread. Sessions of an agent that never
/// run at the same time share a track, and actions that overlap spill into lanes of it.
pub fn build(
    sessions: &[TraceSession],
    names: &[String],
    programs: &[Program],
    sampled: &[Sample],
) -> Value {
    let mut held = Map::new();
    if !names.is_empty() {
        let said = if names.len() <= NAMEABLE {
            names.join(", ")
        } else {
            format!("{} sessions", names.len())
        };
        held.insert("selected".into(), json!(said));
    }
    let live: Vec<_> = sessions
        .iter()
        .filter(|one| !one.actions.is_empty())
        .collect();
    if live.is_empty() && programs.is_empty() && sampled.is_empty() {
        return json!({"traceEvents": [], "displayTimeUnit": "ms", "otherData": held});
    }
    let mut drawn = Drawn {
        label: held.values().filter_map(Value::as_str).collect(),
        ..Drawn::default()
    };
    let agents = by_agent(&live);
    let depths = depths(&live);
    for (at, members) in agents.iter().enumerate() {
        drawn.agent(at + 1, members, &depths);
    }
    drawn.spawns();
    drawn.programs(programs, agents.len() + 1);
    drawn.flow(sampled, agents.len() + programs.len() + 1);

    let spans: Vec<_> = live.iter().map(|one| span(one)).collect();
    let began = spans.iter().map(|one| one.0);
    let began = began.chain(programs.iter().map(|one| one.began));
    let began = began.chain(sampled.first().map(|one| one.t));
    let ended = spans.iter().map(|one| one.1);
    let ended = ended.chain(programs.iter().map(|one| one.ended));
    let ended = ended.chain(sampled.last().map(|one| one.t + one.dt));
    let every = |said: &mut dyn Iterator<Item = &str>| {
        let said: BTreeSet<&str> = said.collect();
        said.into_iter().collect::<Vec<_>>().join(", ")
    };
    let tracks = drawn.events.iter();
    let tracks = tracks.filter(|one| one["name"] == "thread_name").count();
    let slices: usize = live.iter().map(|one| one.actions.len()).sum();
    for (name, said) in [
        ("agents", every(&mut live.iter().map(|one| agent(one)))),
        (
            "backends",
            every(&mut live.iter().map(|one| one.backend.as_str())),
        ),
        ("sessions", live.len().to_string()),
        ("slices", slices.to_string()),
        ("tracks", tracks.to_string()),
        ("start", stamp(began.reduce(f64::min).unwrap_or_default())),
        ("end", stamp(ended.reduce(f64::max).unwrap_or_default())),
    ] {
        held.insert(name.into(), json!(said));
    }
    if !programs.is_empty() {
        held.insert("programs".into(), json!(programs.len().to_string()));
    }
    json!({"traceEvents": drawn.events, "displayTimeUnit": "ms", "otherData": held})
}

/// The sessions of each agent, the agent that first did anything first.
fn by_agent<'a>(live: &[&'a TraceSession]) -> Vec<Vec<&'a TraceSession>> {
    let mut held: Vec<Vec<&TraceSession>> = Vec::new();
    let mut known = HashMap::new();
    for &one in live {
        let at = *known.entry(agent(one)).or_insert(held.len());
        if at == held.len() {
            held.push(Vec::new());
        }
        held[at].push(one);
    }
    held.sort_by(|one, other| {
        let first = |of: &[&TraceSession]| of.iter().map(|one| span(one).0).reduce(f64::min);
        first(one).partial_cmp(&first(other)).expect("no NaN")
    });
    held
}

/// How far each session is under a root one, by its key: one more where what is over it did
/// nothing to be drawn by.
fn depths<'a>(live: &[&'a TraceSession]) -> HashMap<&'a str, usize> {
    let known: HashMap<&str, &TraceSession> =
        live.iter().map(|one| (one.key.as_str(), *one)).collect();
    let depth = |of: &TraceSession| {
        let (mut depth, mut at, mut seen) = (0, of, HashSet::from([of.key.as_str()]));
        while let Some(over) = at.parent.as_deref().and_then(|one| known.get(one)) {
            if !seen.insert(over.key.as_str()) {
                break;
            }
            at = over;
            depth += 1;
        }
        depth + usize::from(at.parent.is_some())
    };
    live.iter()
        .map(|one| (one.key.as_str(), depth(one)))
        .collect()
}

/// What one track of an agent is called: `main`, or the kind of subagent it holds where that is
/// one, without the number that tells two of a kind apart.
fn stem(depth: usize, row: &[&TraceSession]) -> String {
    let stem = match depth {
        0 => return "main".to_owned(),
        1 => "subagent".to_owned(),
        _ => format!("subagent {depth}"),
    };
    let labels = row.iter().map(|one| one.label.as_str());
    let labels = labels.filter(|one| !one.is_empty() && *one != "main");
    let kinds: BTreeSet<&str> = labels
        .map(|one| one.split(DOT).next().unwrap_or("").trim())
        .collect();
    match kinds.first() {
        Some(kind) if kinds.len() == 1 => format!("{stem}{DOT}{kind}"),
        _ => stem,
    }
}

fn meta(pid: usize, tid: usize, name: &str, args: Value) -> Value {
    json!({"ph": "M", "pid": pid, "tid": tid, "name": name, "args": args})
}

/// The sessions packed into one track, how deep they are, and when it is free again.
struct Row<'a> {
    of: Vec<&'a TraceSession>,
    depth: usize,
    free: f64,
}

impl<'a> Drawn<'a> {
    fn process(&mut self, pid: usize, name: &str) {
        let label = json!({"labels": self.label});
        self.events.extend([
            meta(pid, 0, "process_name", json!({"name": name})),
            meta(pid, 0, "process_sort_index", json!({"sort_index": pid})),
            meta(pid, 0, "process_labels", label),
        ]);
    }

    fn agent(&mut self, pid: usize, members: &[&'a TraceSession], depths: &HashMap<&str, usize>) {
        let many = if members.len() == 1 { "" } else { "s" };
        let opened = format!("{} session{many}", members.len());
        self.process(pid, &format!("{}{DOT}{opened}", agent(members[0])));
        let mut ordered: Vec<_> = members
            .iter()
            .map(|one| (depths[one.key.as_str()], span(one), *one))
            .collect();
        ordered.sort_by(|(depth, (start, _), one), (deep, (began, _), other)| {
            let by = depth.cmp(deep).then(start.total_cmp(began));
            by.then_with(|| one.key.cmp(&other.key))
        });
        let mut rows: Vec<Row> = Vec::new();
        for (depth, (start, end), one) in ordered {
            let takes = |row: &&mut Row| row.depth == depth && row.free <= start;
            match rows.iter_mut().find(takes) {
                Some(row) => {
                    row.of.push(one);
                    row.free = end;
                }
                None => rows.push(Row {
                    of: vec![one],
                    depth,
                    free: end,
                }),
            }
        }
        for (at, row) in rows.iter().enumerate() {
            let before = rows[..at].iter().filter(|one| one.depth == row.depth);
            let mut name = stem(row.depth, &row.of);
            match before.count() {
                0 => {}
                before => name.push_str(&format!(" #{}", before + 1)),
            }
            self.track(pid, (at + 1) * LANE_STRIDE, &name, &row.of);
        }
    }

    /// Packs one track into nested lanes and draws them.
    fn track(&mut self, pid: usize, base: usize, name: &str, row: &[&'a TraceSession]) {
        let mut slices: Vec<Slice> = row.iter().flat_map(|one| slices(one)).collect();
        slices.sort_by(|one, other| {
            let by = one.start.total_cmp(&other.start);
            by.then(other.end.total_cmp(&one.end))
        });
        let placed = stacked(slices.iter().map(|one| (one.start, one.end)));
        let lanes = placed.iter().map(|one| one.0 + 1).max().unwrap_or(0);
        for (mut one, (lane, _)) in slices.into_iter().zip(placed) {
            let place = (pid, base + lane, one.start);
            if one.category == "session" {
                self.tracks.insert(&one.of.key, place);
            }
            if let Some(spawn) = one.spawn {
                self.origins.insert(spawn, place);
            }
            one.args.insert("at".into(), json!(stamp(one.start)));
            one.args.insert("session".into(), json!(one.of.key));
            self.events.push(json!({
                "ph": "X", "pid": pid, "tid": base + lane, "cat": one.category, "name": one.name,
                "ts": micros(one.start), "dur": micros(one.end - one.start).max(1),
                "args": one.args,
            }));
        }
        for lane in 0..lanes {
            let tid = base + lane;
            let name = if lane == 0 {
                name.to_owned()
            } else {
                format!("{name} ~{}", lane + 1)
            };
            self.thread(pid, tid, &name);
        }
    }

    fn thread(&mut self, pid: usize, tid: usize, name: &str) {
        self.events.extend([
            meta(pid, tid, "thread_name", json!({"name": name})),
            meta(pid, tid, "thread_sort_index", json!({"sort_index": tid})),
        ]);
    }

    /// Draws an arrow to each session from what started it.
    fn spawns(&mut self) {
        for (key, (pid, tid, at)) in std::mem::take(&mut self.origins) {
            let Some(&(to, track, start)) = self.tracks.get(key) else {
                continue;
            };
            let flow = self.events.len();
            self.events.push(json!({
                "ph": "s", "pid": pid, "tid": tid, "ts": micros(at),
                "cat": "spawn", "name": "spawn", "id": flow,
            }));
            self.events.push(json!({
                "ph": "f", "bp": "e", "pid": to, "tid": track, "ts": micros(start),
                "cat": "spawn", "name": "spawn", "id": flow,
            }));
        }
    }

    /// Draws each program as a process of a track to a thread, the first from `first`.
    fn programs(&mut self, programs: &[Program], first: usize) {
        let mut ordered: Vec<_> = programs.iter().collect();
        ordered.sort_by(|one, other| {
            let by = one.began.total_cmp(&other.began);
            by.then(one.pid.cmp(&other.pid))
        });
        for (at, one) in ordered.into_iter().enumerate() {
            let (pid, label) = (first + at, one.label());
            self.process(pid, &label);
            for (at, thread) in one.tracks().into_iter().enumerate() {
                let tid = (at + 1) * LANE_STRIDE;
                // The thread that ran `main` is the one the program is named after.
                let main = thread.tid == one.pid;
                let named = if main {
                    "main".to_owned()
                } else {
                    format!("thread {}", thread.tid)
                };
                self.thread(pid, tid, &named);
                self.events.push(json!({
                    "ph": "X", "pid": pid, "tid": tid, "cat": "process",
                    "name": if main { &label } else { &named },
                    "ts": micros(thread.began),
                    "dur": micros(thread.ended - thread.began).max(1),
                    "args": {
                        "pid": one.pid, "ppid": one.ppid, "argv": one.argv.join(" "),
                        "cpu": thousandths(thread.cpu), "at": stamp(thread.began),
                    },
                }));
            }
        }
    }

    /// Draws where the flow was, as one process of one track of nested frames.
    fn flow(&mut self, sampled: &[Sample], pid: usize) {
        if sampled.is_empty() {
            return;
        }
        self.process(pid, "python");
        let named = meta(pid, LANE_STRIDE, "thread_name", json!({"name": "flow"}));
        self.events.push(named);
        for one in frames(sampled) {
            // Both ends rounded, rather than the start and the length: a frame ending with the
            // one it is in must end on the same microsecond to be drawn inside it.
            let start = micros(one.began);
            self.events.push(json!({
                "ph": "X", "pid": pid, "tid": LANE_STRIDE, "cat": "sample", "name": one.name,
                "ts": start, "dur": micros(one.ended) - start,
                "args": {"at": stamp(one.began)},
            }));
        }
    }
}

/// Everything a session did, under a banner over all of it.
fn slices(of: &TraceSession) -> Vec<Slice<'_>> {
    let (start, end) = span(of);
    let mut args = of.args.clone().unwrap_or_default();
    args.insert("agent".into(), json!(agent(of)));
    args.insert("parent".into(), json!(of.parent));
    let banner = Slice {
        of,
        name: summarize(&format!("{}{DOT}{}", of.label, of.title), 120),
        category: "session",
        start,
        end,
        args,
        spawn: None,
    };
    let actions = of.actions.iter().map(|one| Slice {
        of,
        name: one.name.clone(),
        category: one.category.as_str(),
        start: one.start,
        end: one.end,
        args: one.args.clone().unwrap_or_default(),
        spawn: one.spawn.as_deref().filter(|one| !one.is_empty()),
    });
    std::iter::once(banner).chain(actions).collect()
}
