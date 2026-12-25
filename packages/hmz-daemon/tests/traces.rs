//! Black-box tests of an epic's trace and timeline, its sessions read by a harness driver of
//! format 1.

mod common;

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as B64;
use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

const EPIC: &str = "20260101T000000.000000Z-abcdef";
/// 2026-01-01T00:00:00Z.
const T0: f64 = 1_767_225_600.0;

/// A home with an epic in it, and a daemon.
struct Home {
    env: IsolatedEnv,
    _daemon: DaemonGuard,
}

fn action(category: &str, name: &str, (start, end): (f64, f64), args: Value) -> Value {
    let (start, end) = (T0 + start, T0 + end);
    json!({"category": category, "name": name, "start": start, "end": end, "args": args})
}

/// A log of the CLI `logged`, under its home or a place laid out as one.
fn log(home: &Path, ident: &str, parent: Option<&str>, actions: Vec<Value>) {
    let mut session = json!({
        "key": format!("logged:{ident}"), "backend": "logged", "ident": ident,
        "label": if parent.is_some() { "explore · files" } else { "main" },
        "title": ident, "args": {"model": "m"}, "actions": actions,
    });
    if let Some(parent) = parent {
        session["parent"] = json!(format!("logged:{parent}"));
    }
    fs::create_dir_all(home.join("logs")).unwrap();
    let at = home.join("logs").join(format!("{ident}.json"));
    fs::write(at, session.to_string()).unwrap();
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let home = Self {
            _daemon: env.spawn_foreground(),
            env,
        };
        home.client().does(
            "harnessdrivers.install",
            json!({"source": double("traces")}),
        );
        let epic = home.epic();
        let workspace = home.env.workspace.to_string_lossy().into_owned();
        home.records(&[
            json!({"event": "began", "at": "2026-01-01T00:00:00+00:00", "flow": "f", "kind": "flow",
                "task": "do it", "workspace": workspace,
                "agents": [{"agent": "coder", "backend": "logged", "model": "m", "effort": "auto",
                    "provider": "", "name": "ada"}]}),
            json!({"event": "opened", "at": "2026-01-01T00:00:01+00:00", "agent": "ada",
                "backend": "logged", "provider": "local", "session": "one", "name": "ada-one",
                "where": "sessions/logged"}),
            json!({"event": "ended", "at": "2026-01-01T00:10:00+00:00", "how": "done"}),
        ]);
        let mut calls = action(
            "tool",
            "Bash: make",
            (20.0, 80.0),
            json!({"command": "make"}),
        );
        calls["spawn"] = json!("logged:two");
        let usage = json!({"usage": {"input_tokens": 7, "output_tokens": 3}});
        let kept = epic.join("sessions/logged");
        log(
            &kept,
            "one",
            None,
            vec![
                action("turn", "turn 1", (10.0, 100.0), json!({"prompt": "do it"})),
                calls,
                action("llm", "m", (90.0, 95.0), usage),
            ],
        );
        log(
            &kept,
            "two",
            Some("one"),
            vec![action("turn", "turn 1", (30.0, 40.0), json!({}))],
        );
        // Of another epic, and logged where this one's never were.
        log(
            &home.env.tmp.path().join(".logged"),
            "other",
            None,
            Vec::new(),
        );
        home
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn epic(&self) -> PathBuf {
        self.env.data.join("hmz/epics/-somewhere").join(EPIC)
    }

    fn records(&self, events: &[Value]) {
        let lines: String = events.iter().map(|one| format!("{one}\n")).collect();
        fs::create_dir_all(self.epic()).unwrap();
        fs::write(self.epic().join("epic.jsonl"), lines).unwrap();
    }

    /// Every file of the epic, with what it holds.
    fn held(&self) -> BTreeMap<PathBuf, Vec<u8>> {
        let (mut held, mut waiting) = (BTreeMap::new(), vec![self.epic()]);
        while let Some(at) = waiting.pop() {
            for one in fs::read_dir(&at).unwrap().flatten() {
                if one.path().is_dir() {
                    waiting.push(one.path());
                    held.insert(one.path(), Vec::new());
                } else {
                    held.insert(one.path(), fs::read(one.path()).unwrap());
                }
            }
        }
        held
    }
}

/// What a handle reads, whole.
fn whole(client: &mut RpcClient, traced: &Value) -> Vec<u8> {
    let (mut read, mut eof) = (Vec::new(), false);
    while !eof {
        let asked = json!({"handle": traced["handle"], "offset": read.len(), "length": 700});
        let said = client.does("files.read", asked);
        read.extend(B64.decode(said["data"].as_str().unwrap()).unwrap());
        eof = said["eof"] == true;
    }
    assert_eq!(json!(read.len()), traced["size"]);
    read
}

fn sessions(trace: &Value) -> Vec<&str> {
    let events = trace["traceEvents"].as_array().unwrap().iter();
    let banners = events.filter(|one| one["cat"] == "session");
    banners
        .map(|one| one["args"]["session"].as_str().unwrap())
        .collect()
}

/// REQ-DAEMON-038: a trace looked at and not kept is read through its handle, and leaves the
/// epic's directory as it was.
#[test]
fn a_trace_looked_at_is_not_kept() {
    let home = Home::new();
    let mut client = home.client();
    let before = home.held();
    let traced = client.does("runs.traced", json!({"name": EPIC, "keep": false}));
    assert_eq!(traced["at"], "");
    assert_eq!(traced["filename"], format!("{EPIC}.trace.json"));
    let trace: Value = serde_json::from_slice(&whole(&mut client, &traced)).unwrap();
    assert_eq!(sessions(&trace), ["logged:one", "logged:two"]);
    assert_eq!(trace["displayTimeUnit"], "ms");
    let named = trace["traceEvents"][0]["args"]["name"].as_str();
    assert_eq!(named, Some("ada · m · 2 sessions"));
    assert_eq!(home.held(), before);
    client.does("files.close", json!({"handle": traced["handle"]}));
}

/// REQ-DAEMON-038: a trace kept is under `traces/` of the epic, where `at` says, and is the one
/// its handle reads.
#[test]
fn a_trace_kept_is_in_the_epic() {
    let home = Home::new();
    let mut client = home.client();
    let traced = client.does("runs.traced", json!({"name": EPIC}));
    let at = PathBuf::from(traced["at"].as_str().unwrap());
    assert_eq!(at.parent(), Some(home.epic().join("traces").as_path()));
    let name = at.file_name().unwrap().to_str().unwrap();
    assert_eq!(traced["filename"], name);
    let stamp = name.strip_suffix("Z.trace.json").unwrap();
    assert_eq!(stamp.len(), "20260101T000000".len());
    assert_eq!(whole(&mut client, &traced), fs::read(&at).unwrap());
}

/// REQ-DAEMON-038: a time that cannot be read is refused, and nothing is written.
#[test]
fn a_time_that_cannot_be_read_is_refused() {
    let home = Home::new();
    let mut client = home.client();
    let before = home.held();
    for bound in ["start", "end"] {
        let said = client.call("runs.traced", json!({"name": EPIC, bound: "sometime"}));
        assert_eq!(said["error"]["code"], 400);
        assert_eq!(said["error"]["message"], "Cannot parse time: sometime.");
    }
    assert_eq!(home.held(), before);
}

/// REQ-DAEMON-038: the trace is of the time asked for.
#[test]
fn a_trace_is_of_the_time_asked_for() {
    let home = Home::new();
    let mut client = home.client();
    let asked = json!({
        "name": EPIC, "keep": false,
        "start": "2026-01-01T00:00:25+00:00", "end": "2026-01-01T00:00:50Z",
    });
    let traced = client.does("runs.traced", asked);
    let trace: Value = serde_json::from_slice(&whole(&mut client, &traced)).unwrap();
    assert_eq!(sessions(&trace), ["logged:two"]);
    let asked = json!({"name": EPIC, "keep": false, "start": "an hour ago"});
    let traced = client.does("runs.traced", asked);
    let trace: Value = serde_json::from_slice(&whole(&mut client, &traced)).unwrap();
    assert_eq!(trace["traceEvents"], json!([]));
}

/// REQ-DAEMON-038: what an epic's sessions said and did, in the order they first did.
#[test]
fn an_epics_transcripts() {
    let home = Home::new();
    let mut client = home.client();
    let before = home.held();
    let said = client.does("runs.trace", json!({"name": EPIC}));
    let sessions = said["sessions"].as_array().unwrap();
    let keys: Vec<&Value> = sessions.iter().map(|one| &one["key"]).collect();
    assert_eq!(keys, ["logged:one", "logged:two"]);
    assert_eq!(sessions[0]["agent"], "ada · m · 2 sessions");
    let first = json!({
        "category": "turn", "name": "turn 1", "at": "2026-01-01T00:00:10+00:00",
        "start": T0 + 10.0, "seconds": 90.0, "args": {"prompt": "do it"},
    });
    assert_eq!(sessions[0]["actions"][0], first);
    assert_eq!(home.held(), before);
}

/// REQ-DAEMON-038: a timeline is of the epic, its flow and its sessions; a span is read of the
/// timeline it was seen in and no other.
#[test]
fn an_epics_timeline_and_its_spans() {
    let home = Home::new();
    let mut client = home.client();
    let line = client.does("runs.timeline", json!({"name": EPIC}));
    assert_eq!(line["version"], 1);
    assert_eq!(line["epic"], EPIC);
    assert_eq!(line["live"], false);
    assert_eq!(line["origin"], json!(T0));
    let kinds: Vec<&Value> = line["processes"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| &one["kind"])
        .collect();
    assert_eq!(kinds, ["flow", "session", "session"]);
    let role = line["processes"][1]["role"].as_u64().unwrap() as usize;
    assert_eq!(line["strings"][role], "coder");
    let summed = &line["summary"]["categories"]["llm"];
    assert_eq!(
        *summed,
        json!({"count": 1, "time": 5_000_000, "in": 7, "out": 3})
    );

    let layout = &line["layout"];
    let asked = |id: Value, layout: &Value| json!({"name": EPIC, "id": id, "layout": layout});
    let span = client.does("runs.span", asked(json!(2), layout));
    assert_eq!(span["name"], "turn 1");
    assert_eq!(
        span["args"],
        json!({"prompt": "do it", "session": "logged:one"})
    );
    assert_eq!(span["at"], "2026-01-01T00:00:10+00:00");
    assert_eq!(client.does("runs.span", asked(json!("2"), layout)), span);
    let none = client.call("runs.span", asked(json!(99), layout));
    assert_eq!(none["error"]["code"], 404);
    assert_eq!(
        none["error"]["message"],
        format!("Epic {EPIC} has no span 99.")
    );
    let stale = client.call("runs.span", asked(json!(2), &json!("0123456789abcdef")));
    assert_eq!(stale["error"]["code"], 409);
    let why = format!("Epic {EPIC} has been laid out again; read it again.");
    assert_eq!(stale["error"]["message"], why);
}

/// REQ-DAEMON-038: an epic there is none of, and one whose record cannot be read.
#[test]
fn an_epic_that_cannot_be_read_is_not_traced() {
    let home = Home::new();
    let mut client = home.client();
    for method in ["runs.trace", "runs.traced", "runs.timeline"] {
        for name in ["none", "../x", ".hidden", ""] {
            let said = client.call(method, json!({"name": name}));
            assert_eq!(said["error"]["code"], 404, "{said}");
            assert_eq!(
                said["error"]["message"],
                format!("There is no epic {name}.")
            );
        }
    }
    let record = home.epic().join("epic.jsonl");
    fs::write(record, "{\"event\": \"began\"}\nnot json\n").unwrap();
    let said = client.call("runs.trace", json!({"name": EPIC}));
    assert_eq!(said["error"]["code"], 503);
    let why = format!("The record of epic {EPIC} cannot be read: it is not whole.");
    assert_eq!(said["error"]["message"], why);
    assert_eq!(said["error"]["data"], json!({"unreadable": true}));
}
