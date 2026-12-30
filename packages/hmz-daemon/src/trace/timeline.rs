//! One epic laid out as an Exomyth timeline: compact, columnar, and drawn by any client.
//!
//! Every string is said once, in one table; every track is columns of whole microseconds since
//! the epic began, sorted by start. What each slice carried is left out, to be asked for by the
//! slice's id. Each session is a process of its own under the one that started it, the flows the
//! epic called are one at the top, and each program that was profiled is one beside them.

use std::collections::{BTreeSet, HashMap};

use crate::wire::flow::Sample;
use crate::wire::harness::TraceSession;
use serde_json::{Map, Value, json};

use super::chrome::span;
use super::digest::blake2b;
use super::packing::stacked;
use super::profile::Program;
use super::text::{micros, stamp};
use crate::epic::{Called, Had};
use parts::{FIELDS, Kind, Process, Slice, flow, program, python, session};

mod parts;

/// Which shape of document this is, raised whenever a client of an older one would misread it.
const VERSION: u32 = 1;

/// What a slice's tokens in are called, and its tokens out, across every driver's `usage`.
const IN: [&str; 7] = [
    "input_tokens",
    "input",
    "prompt_tokens",
    "promptTokens",
    "promptTokenCount",
    "inputTokens",
    "inputOther",
];
const OUT: [&str; 5] = [
    "output_tokens",
    "output",
    "completion_tokens",
    "outputTokens",
    "candidatesTokenCount",
];

/// One epic, laid out.
pub struct Timeline {
    /// What a viewer draws.
    pub document: Value,
    /// What each slice carried, by its id.
    details: Vec<Map<String, Value>>,
}

impl Timeline {
    /// What says two timelines number their slices alike.
    pub fn layout(&self) -> &str {
        self.document["layout"].as_str().unwrap_or("")
    }

    /// One slice, whole: where it is, what it is and everything it carried.
    pub fn span(&self, id: usize) -> Option<Value> {
        let args = self.details.get(id)?;
        let tracks = self.document["tracks"].as_array()?;
        let first = |one: &Value| one["first"].as_u64().unwrap_or(0) as usize;
        let index = tracks.partition_point(|one| first(one) <= id) - 1;
        let track = &tracks[index];
        let column = |name: &str| &track["spans"][name][id - first(track)];
        let string = |name: &str| {
            let at = column(name).as_u64().unwrap_or(0) as usize;
            &self.document["strings"][at]
        };
        let origin = self.document["origin"].as_f64()?;
        let start = column("start").as_i64()? as f64 / 1e6;
        Some(json!({
            "id": id,
            "process": track["process"],
            "track": index,
            "start": column("start"),
            "dur": column("dur"),
            "depth": column("depth"),
            "cat": string("cat"),
            "name": string("name"),
            "at": stamp(origin + start),
            "args": args,
        }))
    }
}

/// The table every string of a document is said once in.
struct Strings {
    held: Vec<String>,
    at: HashMap<String, usize>,
}

impl Strings {
    fn new() -> Self {
        Self {
            held: vec![String::new()],
            at: HashMap::from([(String::new(), 0)]),
        }
    }

    fn place(&mut self, text: &str) -> usize {
        if let Some(at) = self.at.get(text) {
            return *at;
        }
        self.held.push(text.to_owned());
        self.at.insert(text.to_owned(), self.held.len() - 1);
        self.held.len() - 1
    }
}

/// Lays an epic out: its sessions, the flows it called, its programs and where its flow was.
pub fn build(
    sessions: &[TraceSession],
    ran: &Had,
    calls: &[Called],
    programs: &[Program],
    sampled: &[Sample],
) -> Timeline {
    let mut live: Vec<_> = sessions
        .iter()
        .filter(|one| !one.actions.is_empty())
        .collect();
    live.sort_by(|one, other| {
        let by = span(one).0.total_cmp(&span(other).0);
        by.then_with(|| one.key.cmp(&other.key))
    });
    let mut ordered: Vec<_> = programs.iter().collect();
    ordered.sort_by(|one, other| {
        let by = one.began.total_cmp(&other.began);
        by.then(one.pid.cmp(&other.pid))
    });
    let mut held = vec![flow(ran, calls)];
    held.extend((!sampled.is_empty()).then(|| python(ran, sampled)));
    held.extend(live.into_iter().map(|one| session(one, ran)));
    held.extend(ordered.into_iter().map(program));

    let slices = held.iter().flat_map(|one| &one.slices);
    let moments = slices.flat_map(|one| [one.start, one.end]);
    let moments: Vec<f64> = moments.filter(|one| one.is_finite()).collect();
    let origin = moments.iter().copied().reduce(f64::min).unwrap_or(0.0);
    let last = moments.iter().copied().reduce(f64::max).unwrap_or(0.0);
    for one in &mut held[0].slices {
        if !one.end.is_finite() {
            one.end = last.max(one.start);
        }
    }
    laid_out(held, ran, origin, last)
}

/// The columns of one track.
#[derive(Default)]
struct Columns {
    start: Vec<i64>,
    dur: Vec<i64>,
    depth: Vec<usize>,
    cat: Vec<usize>,
    name: Vec<usize>,
    model: Vec<usize>,
    tokens: [Vec<i64>; 2],
}

#[derive(Default)]
struct Total {
    count: u64,
    time: i64,
    tokens: [i64; 2],
}

/// The document as it is made.
struct Laying<'a> {
    origin: f64,
    strings: Strings,
    tracks: Vec<Value>,
    details: Vec<Map<String, Value>>,
    /// What says where each slice is, and of what: what `layout` is the digest of.
    placed: Vec<u8>,
    /// Each slice that started a session, with the session's key.
    spawning: Vec<(usize, &'a str)>,
    /// The slice of each call, by its record.
    records: HashMap<&'a str, usize>,
    /// By category, in the order each was first met.
    totals: Vec<(&'static str, Total)>,
}

impl<'a> Laying<'a> {
    fn micro(&self, at: f64) -> i64 {
        micros(at - self.origin)
    }

    /// Lays one lane of a process out as a track, and answers its id.
    fn track(&mut self, process: usize, name: &str, slices: Vec<(Slice<'a>, usize)>) -> usize {
        let (first, count) = (self.details.len(), slices.len());
        let depths = slices.iter().map(|one| one.1 + 1).max().unwrap_or(0);
        let mut columns = Columns::default();
        for (one, depth) in slices {
            let id = self.details.len();
            let start = self.micro(one.start);
            let dur = (self.micro(one.end) - start).max(0);
            let model = one.args.get("model").and_then(Value::as_str).unwrap_or("");
            let usage = one.args.get("usage");
            let tokens = [&IN[..], &OUT[..]].map(|names| count_of(usage, names));
            columns.start.push(start);
            columns.dur.push(dur);
            columns.depth.push(depth);
            columns.cat.push(self.strings.place(one.cat));
            columns.name.push(self.strings.place(&one.name));
            columns.model.push(self.strings.place(model));
            let known = self.totals.iter().position(|(cat, _)| *cat == one.cat);
            let at = known.unwrap_or_else(|| {
                self.totals.push((one.cat, Total::default()));
                self.totals.len() - 1
            });
            let total = &mut self.totals[at].1;
            total.count += 1;
            total.time += dur;
            for (way, tokens) in tokens.into_iter().enumerate() {
                columns.tokens[way].push(tokens);
                total.tokens[way] += tokens;
            }
            self.details.push(one.args);
            self.spawning.extend(one.spawn.map(|key| (id, key)));
            if let Some(record) = one.record {
                self.records.entry(record).or_insert(id);
            }
        }
        let cats = columns.cat.iter().map(|one| *one as i64);
        let numbers = [process as i64, count as i64].into_iter();
        let numbers = numbers.chain(columns.start.iter().copied()).chain(cats);
        self.placed.extend(numbers.flat_map(i64::to_le_bytes));
        let name = self.strings.place(name);
        let [tokens_in, tokens_out] = columns.tokens;
        self.tracks.push(json!({
            "process": process, "name": name, "first": first, "count": count, "depths": depths,
            "spans": {
                "start": columns.start, "dur": columns.dur, "depth": columns.depth,
                "cat": columns.cat, "name": columns.name, "model": columns.model,
                "in": tokens_in, "out": tokens_out,
            },
        }));
        self.tracks.len() - 1
    }
}

/// Which of two slices that start and end together holds the other: a session its turn, and a
/// turn whatever it did, which a CLI that times all three alike would leave to chance.
fn outer(cat: &str) -> u8 {
    match cat {
        "session" => 0,
        "turn" => 1,
        _ => 2,
    }
}

fn laid_out(held: Vec<Process>, ran: &Had, origin: f64, last: f64) -> Timeline {
    let owned: Vec<String> = held.iter().map(|one| one.key.clone()).collect();
    let mut owner: HashMap<&str, usize> = HashMap::new();
    let mut pids: HashMap<i64, Vec<(f64, usize)>> = HashMap::new();
    for (id, one) in held.iter().enumerate() {
        owner.entry(&owned[id]).or_insert(id);
        if one.kind == Kind::Os {
            let running = pids.entry(one.pids.0).or_default();
            running.push((one.slices[0].start, id));
        }
    }
    let mut laying = Laying {
        origin,
        strings: Strings::new(),
        tracks: Vec::new(),
        details: Vec::new(),
        placed: Vec::new(),
        spawning: Vec::new(),
        records: HashMap::new(),
        totals: Vec::new(),
    };
    let mut processes = Vec::new();
    // Of each session: its id, the key of what it is under, and the record that opened it.
    let mut sessions = Vec::new();
    for (id, mut one) in held.into_iter().enumerate() {
        let starts = one.slices.iter().map(|one| one.start).reduce(f64::min);
        let ends = one.slices.iter().map(|one| one.end).reduce(f64::max);
        let parent = match one.kind {
            // The latest program to hold its parent's pid by the time it started, a pid being
            // given out again.
            Kind::Os => {
                let running = pids.get(&one.pids.1).into_iter().flatten();
                let mut before = running.filter(|(began, _)| *began <= one.slices[0].start);
                before.next_back().map(|found| found.1)
            }
            kind => {
                let over = owner.get(one.parent.as_str()).copied();
                over.or((kind == Kind::Session).then_some(0))
            }
        };
        let parent = parent.filter(|over| *over != id);
        one.slices.sort_by(|one, other| {
            let by = one.start.total_cmp(&other.start);
            let by = by.then(other.end.total_cmp(&one.end));
            by.then(outer(one.cat).cmp(&outer(other.cat)))
        });
        let placed = stacked(one.slices.iter().map(|one| (one.start, one.end)));
        let mut lanes: Vec<Vec<_>> = Vec::new();
        for (slice, (lane, depth)) in one.slices.into_iter().zip(placed) {
            if lanes.len() <= lane {
                lanes.resize_with(lane + 1, Vec::new);
            }
            lanes[lane].push((slice, depth));
        }
        let mut tracks = Vec::new();
        for (lane, slices) in lanes.into_iter().enumerate() {
            let name = if lane == 0 {
                one.track.clone()
            } else {
                format!("{} ~{}", one.track, lane + 1)
            };
            tracks.push(laying.track(id, &name, slices));
        }
        let mut said = json!({
            "id": id,
            "kind": match one.kind {
                Kind::Flow => "flow",
                Kind::Session => "session",
                Kind::Os => "os",
            },
            "name": laying.strings.place(&one.name),
            "key": laying.strings.place(&one.key),
            "pid": one.pids.0,
            "start": starts.map_or(0, |at| laying.micro(at)),
            "end": ends.map_or(0, |at| laying.micro(at)),
            "tracks": tracks,
        });
        for (name, value) in FIELDS.iter().zip(&one.fields) {
            said[name] = json!(laying.strings.place(value));
        }
        said["parent"] = json!(parent.map_or(-1, |one| one as i64));
        processes.push(said);
        if one.kind == Kind::Session {
            let [.., record] = one.fields;
            sessions.push((id, one.parent, record));
        }
    }

    let spawning = laying.spawning.iter();
    let spawned = spawning.filter_map(|(span, key)| Some((*span, *owner.get(key)?)));
    let mut edges: BTreeSet<(usize, usize)> = spawned.collect();
    for (id, parent, record) in sessions {
        if !owner.contains_key(parent.as_str()) {
            // One the epic opened starts from the call that opened it, or from the epic.
            let records = &laying.records;
            let opened = records.get(record.as_str()).or_else(|| records.get(""));
            edges.extend(opened.map(|span| (*span, id)));
        }
    }
    let (spans, spawned): (Vec<_>, Vec<_>) = edges.into_iter().unzip();
    let categories: Map<String, Value> = laying
        .totals
        .iter()
        .map(|(cat, one)| {
            let [tokens_in, tokens_out] = one.tokens;
            let said =
                json!({"count": one.count, "time": one.time, "in": tokens_in, "out": tokens_out});
            ((*cat).to_owned(), said)
        })
        .collect();
    let summary = json!({
        "start": 0, "end": laying.micro(last), "processes": processes.len(),
        "tracks": laying.tracks.len(), "spans": laying.details.len(), "categories": categories,
    });
    let document = json!({
        "version": VERSION,
        "layout": blake2b(&laying.placed, 8),
        "epic": ran.name(),
        "origin": origin,
        "live": ran.ended.is_empty(),
        "strings": laying.strings.held,
        "processes": processes,
        "tracks": laying.tracks,
        "spawns": {"span": spans, "process": spawned},
        "summary": summary,
    });
    Timeline {
        document,
        details: laying.details,
    }
}

/// The first of some counts a usage holds, or nought.
fn count_of(usage: Option<&Value>, names: &[&str]) -> i64 {
    let held = names
        .iter()
        .filter_map(|name| usage?.as_object()?.get(*name));
    let mut held = held.filter_map(|one| one.as_i64().or_else(|| Some(one.as_f64()? as i64)));
    held.next().unwrap_or(0)
}
