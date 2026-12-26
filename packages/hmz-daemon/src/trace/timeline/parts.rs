//! What an epic's timeline is drawn of: its flows, its sessions, and the programs it ran.

use hmz_wire::flow::Sample;
use hmz_wire::harness::TraceSession;
use serde_json::{Map, Value, json};

use super::super::chrome::{agent, span};
use super::super::profile::{Program, frames};
use super::super::record::{Called, Opened, Ran};
use super::super::text::{summarize, thousandths};
use super::super::when::moment;

/// The members a process says of itself as text, each by its place in the table of strings.
pub(super) const FIELDS: [&str; 6] = ["agent", "role", "backend", "model", "label", "record"];

pub(super) struct Slice<'a> {
    pub start: f64,
    /// Infinite for a call that has not returned, until the end of the epic is known.
    pub end: f64,
    pub cat: &'static str,
    pub name: String,
    pub args: Map<String, Value>,
    pub spawn: Option<&'a str>,
    /// The record of the call it is, "" being the epic's own.
    pub record: Option<&'a str>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Kind {
    Flow,
    Session,
    Os,
}

pub(super) struct Process<'a> {
    pub kind: Kind,
    pub name: String,
    pub slices: Vec<Slice<'a>>,
    pub track: String,
    /// In the order of [`FIELDS`].
    pub fields: [String; 6],
    pub key: String,
    /// The key of the one it is under, or "".
    pub parent: String,
    /// Of a program: its own, and its parent's.
    pub pids: (i64, i64),
}

fn map(value: Value) -> Map<String, Value> {
    match value {
        Value::Object(held) => held,
        _ => Map::new(),
    }
}

pub(super) fn flow_key(ran: &Ran) -> String {
    format!("epic:{}", ran.name())
}

/// The epic and every flow it called, as one process: each call inside its caller.
pub(super) fn flow<'a>(ran: &'a Ran, calls: &'a [Called]) -> Process<'a> {
    // A chat is of no flow, and is named as what it is.
    let named = if ran.flow.is_empty() {
        "chat"
    } else {
        &ran.flow
    };
    let mut slices = Vec::new();
    let mut draws = |flow: &str, task: &str, how: &str, record: &'a str, (began, ended)| {
        let Some(start) = moment(began) else { return };
        slices.push(Slice {
            start,
            end: moment(ended).unwrap_or(f64::INFINITY),
            cat: "flow",
            name: flow.to_owned(),
            args: map(json!({"flow": flow, "task": task, "how": how, "record": record})),
            spawn: None,
            record: Some(record),
        });
    };
    draws(named, &ran.task, &ran.how, "", (&ran.began, &ran.ended));
    let mut waiting: Vec<&Called> = calls.iter().collect();
    while let Some(one) = waiting.pop() {
        let span = (one.began.as_str(), one.ended.as_str());
        draws(&one.flow, &one.task, &one.how, &one.record, span);
        waiting.extend(&one.calls);
    }
    Process {
        kind: Kind::Flow,
        name: named.to_owned(),
        slices,
        track: "flows".to_owned(),
        fields: labelled(&ran.how),
        key: flow_key(ran),
        parent: String::new(),
        pids: (0, 0),
    }
}

/// Where the flow was, as one process under the epic: a slice per frame it was in.
pub(super) fn python<'a>(ran: &Ran, sampled: &[Sample]) -> Process<'a> {
    let frames = frames(sampled).into_iter().map(|one| Slice {
        start: one.began,
        end: one.ended,
        cat: "sample",
        args: map(json!({"frame": one.name})),
        name: one.name,
        spawn: None,
        record: None,
    });
    let key = flow_key(ran);
    Process {
        kind: Kind::Flow,
        name: "python".to_owned(),
        slices: frames.collect(),
        track: "flow".to_owned(),
        fields: labelled("python"),
        key: format!("python:{key}"),
        parent: key,
        pids: (0, 0),
    }
}

/// One session as a process: a banner over everything it did, and each thing inside it.
pub(super) fn session<'a>(one: &'a TraceSession, ran: &'a Ran) -> Process<'a> {
    let (start, end) = span(one);
    let name = summarize(&format!("{} · {}", one.label, one.title), 120);
    let mut args = one.args.clone().unwrap_or_default();
    let model = args.get("model").and_then(Value::as_str);
    let model = model.unwrap_or("").to_owned();
    args.insert("agent".into(), json!(agent(one)));
    args.insert("parent".into(), json!(one.parent));
    args.insert("session".into(), json!(one.key));
    let banner = Slice {
        start,
        end,
        cat: "session",
        name: name.clone(),
        args,
        spawn: None,
        record: None,
    };
    let actions = one.actions.iter().map(|action| {
        let mut args = action.args.clone().unwrap_or_default();
        args.insert("session".into(), json!(one.key));
        Slice {
            start: action.start,
            end: action.end,
            cat: action.category.as_str(),
            name: action.name.clone(),
            args,
            spawn: action.spawn.as_deref().filter(|one| !one.is_empty()),
            record: None,
        }
    });
    // The last to be opened by an id is the one of it, a session opened again being one.
    let opened = ran
        .sessions
        .iter()
        .rev()
        .find(|held| held.ident == one.ident);
    let opened = opened.filter(|_| one.parent.is_none());
    let label = if one.label.is_empty() {
        "main"
    } else {
        &one.label
    };
    Process {
        kind: Kind::Session,
        name,
        slices: std::iter::once(banner).chain(actions).collect(),
        track: label.to_owned(),
        fields: [
            agent(one).to_owned(),
            opened.map_or_else(String::new, |one| role(ran, one)),
            one.backend.clone(),
            model,
            one.label.clone(),
            opened.map_or_else(String::new, |one| one.record.clone()),
        ],
        key: one.key.clone(),
        parent: one.parent.clone().unwrap_or_default(),
        pids: (0, 0),
    }
}

/// What role the agent of a session filled. An epic written before an agent had a name of its
/// own wrote its role down as its name.
pub(super) fn role(ran: &Ran, of: &Opened) -> String {
    let named = |one: &&crate::epic::Agent| {
        let name = if one.name.is_empty() {
            &one.role
        } else {
            &one.name
        };
        *name == of.agent
    };
    let found = ran.agents.iter().rev().find(named);
    found.map_or_else(String::new, |one| one.role.clone())
}

/// One program the epic ran, as a process with a lane per thread.
pub(super) fn program<'a>(one: &Program) -> Process<'a> {
    let label = one.label();
    let slices = one.tracks().into_iter().map(|thread| Slice {
        start: thread.began,
        end: thread.ended,
        cat: "process",
        name: if thread.tid == one.pid {
            label.clone()
        } else {
            format!("thread {}", thread.tid)
        },
        args: map(json!({
            "pid": one.pid, "ppid": one.ppid, "tid": thread.tid, "argv": one.argv.join(" "),
            "cpu": thousandths(thread.cpu),
        })),
        spawn: None,
        record: None,
    });
    Process {
        kind: Kind::Os,
        slices: slices.collect(),
        track: "threads".to_owned(),
        fields: labelled(&one.name),
        key: format!("pid:{}:{}", one.pid, hmz_wire::pyjson::repr(one.began)),
        parent: String::new(),
        pids: (one.pid, one.ppid),
        name: label,
    }
}

pub(super) fn labelled(label: &str) -> [String; 6] {
    FIELDS.map(|name| if name == "label" { label } else { "" }.to_owned())
}
