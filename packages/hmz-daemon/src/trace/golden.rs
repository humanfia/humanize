//! What the Python daemon read of records made at random, and the documents it drew of sessions
//! made alike, done again. `tests/golden/record.py` made them.

use std::path::PathBuf;

use crate::wire::flow::Sample;
use crate::wire::harness::TraceSession;
use crate::wire::pyjson::{Style, dumps};
use serde_json::{Value, json};

use super::profile::{Program, Thread};
use super::{chrome, record, runs, timeline};
use crate::epic::{Agent, Called, Had, Kept, tree};
use crate::places::Places;

fn text(of: &Value, name: &str) -> String {
    of[name].as_str().unwrap().to_owned()
}

fn each<T>(of: &Value, read: impl FnMut(&Value) -> T) -> Vec<T> {
    of.as_array().unwrap().iter().map(read).collect()
}

fn session(said: &Value) -> TraceSession {
    let mut said = said.clone();
    // Where a driver says nothing, Python says null.
    let gone = |one: &mut Value, name| {
        if one[name].is_null() {
            one.as_object_mut().unwrap().shift_remove(name);
        }
    };
    gone(&mut said, "parent");
    for action in said["actions"].as_array_mut().unwrap() {
        gone(action, "spawn");
    }
    serde_json::from_value(said).unwrap()
}

fn program(said: &Value) -> Program {
    let number = |of: &Value| of.as_f64().unwrap();
    Program {
        pid: said["pid"].as_i64().unwrap(),
        ppid: said["ppid"].as_i64().unwrap(),
        name: text(said, "name"),
        argv: each(&said["argv"], |one| one.as_str().unwrap().to_owned()),
        began: number(&said["began"]),
        seen: number(&said["seen"]),
        ended: number(&said["ended"]),
        threads: each(&said["threads"], |one| Thread {
            tid: one["tid"].as_i64().unwrap(),
            began: number(&one["began"]),
            ended: number(&one["ended"]),
            cpu: number(&one["cpu"]),
        }),
    }
}

fn called(said: &Value) -> Called {
    Called {
        flow: text(said, "flow"),
        task: text(said, "task"),
        record: text(said, "record"),
        began: text(said, "began"),
        ended: text(said, "ended"),
        how: text(said, "how"),
        calls: each(&said["calls"], called),
    }
}

fn epic(said: &Value) -> Had {
    Had {
        at: PathBuf::from("/epics").join(text(said, "name")),
        flow: text(said, "flow"),
        task: text(said, "task"),
        began: text(said, "began"),
        ended: text(said, "ended"),
        how: text(said, "how"),
        agents: each(&said["agents"], |one| Agent {
            role: text(one, "agent"),
            name: text(one, "name"),
            ..Agent::default()
        }),
        sessions: each(&said["sessions"], |one| Kept {
            ident: text(one, "ident"),
            agent: text(one, "agent"),
            record: text(one, "record"),
            ..Kept::default()
        }),
        ..Had::default()
    }
}

/// Every case of a kind.
fn cases(name: &str) -> Vec<Value> {
    let at = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/golden");
    let held = std::fs::read_to_string(at.join(name)).unwrap();
    let read = |line| serde_json::from_str(line).unwrap();
    let held: Vec<Value> = held.lines().map(read).collect();
    assert!(held.len() > 20);
    held
}

/// Up to four sessions are said by their names, and more by how many they are.
#[test]
fn nothing_to_draw_is_an_empty_trace_of_what_was_asked() {
    let empty = session(&json!({
        "key": "claude:k", "backend": "claude", "ident": "k", "label": "main", "title": "t",
        "parent": null, "actions": [],
    }));
    for (names, selected) in [
        (&[][..], json!({})),
        (&["a", "b"], json!({"selected": "a, b"})),
        (&["a", "b", "c", "d"], json!({"selected": "a, b, c, d"})),
        (
            &["a", "b", "c", "d", "e"],
            json!({"selected": "5 sessions"}),
        ),
    ] {
        let names: Vec<_> = names.iter().map(|one| String::from(*one)).collect();
        let drawn = chrome::build(std::slice::from_ref(&empty), &names, &[], &[]);
        let expected = json!({"traceEvents": [], "displayTimeUnit": "ms", "otherData": selected});
        assert_eq!(drawn, expected);
    }
}

/// A track that holds subagents of two kinds is named for neither.
#[test]
fn a_track_of_two_kinds_of_subagents_is_a_subagent_s() {
    let ran = |key: &str, parent: Value, label: &str, began: f64, ended: f64| {
        let action = json!({
            "name": "a", "category": "tool", "start": began, "end": ended, "spawn": null,
        });
        session(&json!({
            "key": key, "backend": "k", "ident": key, "label": label, "title": "t",
            "parent": parent, "agent": "k", "actions": [action],
        }))
    };
    let all = [
        ran("k:r", json!(null), "main", 0.0, 10.0),
        ran("k:a", json!("k:r"), "explore · x", 1.0, 2.0),
        ran("k:b", json!("k:r"), "plan", 3.0, 4.0),
        ran("k:d", json!("k:a"), "leaf", 1.0, 2.0),
        ran("k:s", json!("k:missing"), "stray", 1.0, 2.0),
    ];
    let drawn = chrome::build(&all, &[], &[], &[]);
    let events = drawn["traceEvents"].as_array().unwrap().iter();
    let tracks = events.filter(|one| one["name"] == "thread_name");
    let mut tracks: Vec<_> = tracks.map(|one| text(&one["args"], "name")).collect();
    tracks.sort();
    let expected = [
        "main",
        "subagent",
        "subagent 2 · leaf",
        "subagent · stray #2",
    ];
    assert_eq!(tracks, expected);
}

#[test]
fn records_are_read_as_python_read_them() {
    let made = tempfile::tempdir().unwrap();
    let root = made.path().to_str().unwrap();
    let places = Places::under(made.path());
    let data = places.data.clone();
    for (number, case) in cases("records.jsonl").iter().enumerate() {
        let epic = data.join(format!("epics/w/e{number}"));
        std::fs::create_dir_all(&epic).unwrap();
        for (name, text) in case["files"].as_object().unwrap() {
            let text = text
                .as_str()
                .unwrap()
                .replace("\"/data/", &format!("\"{root}/data/"));
            std::fs::write(epic.join(name), text).unwrap();
        }
        let ran = match record::read(&places, &epic) {
            Ok(Some(ran)) => ran,
            Ok(None) => {
                assert_eq!(case["none"], true, "case {number}");
                continue;
            }
            Err(why) => {
                assert_eq!(case["unread"], why.to_string(), "case {number}");
                continue;
            }
        };
        let place = |one: PathBuf| {
            let one = one.to_str().unwrap().replace(epic.to_str().unwrap(), "");
            one.replace(root, "")
        };
        let mut kept: Vec<String> = record::kept(&ran, &data).into_iter().map(place).collect();
        kept.sort();
        let agents: Vec<_> = ran
            .agents
            .iter()
            .map(|one| [&one.role, &one.name])
            .collect();
        let sessions: Vec<_> = ran
            .sessions
            .iter()
            .map(|one| [&one.agent, &one.backend, &one.ident, &one.record])
            .collect();
        let read = json!({
            "files": case["files"], "flow": ran.flow, "task": ran.task, "began": ran.began,
            "ended": ran.ended, "how": ran.how, "agents": agents, "sessions": sessions,
            "opened": record::opened(&ran), "tree": called_by(&epic),
            "kept": kept,
        });
        assert_eq!(read, *case, "case {number}");
    }
}

fn called_by(epic: &std::path::Path) -> Vec<Value> {
    fn said(one: &Called) -> Value {
        json!({
            "flow": one.flow, "task": one.task, "record": one.record, "began": one.began,
            "ended": one.ended, "how": one.how,
            "calls": one.calls.iter().map(said).collect::<Vec<_>>(),
        })
    }
    tree(epic).iter().map(said).collect()
}

/// REQ-DAEMON-038: byte for byte.
#[test]
fn documents_are_drawn_as_python_drew_them() {
    for (at, case) in cases("traces.jsonl").iter().enumerate() {
        let same = |name: &str, drawn: &Value| {
            let (drawn, held) = (dumps(drawn, Style::TEXT), case[name].as_str().unwrap());
            if drawn != held {
                let begins = drawn.bytes().zip(held.bytes());
                let to = begins.take_while(|(one, other)| one == other).count();
                let from = to.saturating_sub(200);
                let part = |of: &str| {
                    let end = of.len().min(to + 200);
                    String::from_utf8_lossy(&of.as_bytes()[from..end]).into_owned()
                };
                panic!("case {at}, {name}:\n{}\nnot\n{}", part(&drawn), part(held));
            }
        };
        let sessions = each(&case["sessions"], session);
        let programs = each(&case["programs"], program);
        let samples: Vec<Sample> = serde_json::from_value(case["samples"].clone()).unwrap();
        let names = each(&case["names"], |one| one.as_str().unwrap().to_owned());
        let drawn = chrome::build(&sessions, &names, &programs, &samples);
        same("chrome", &drawn);
        same("transcribed", &runs::transcribed(&drawn));
        let (epic, calls) = (epic(&case["epic"]), each(&case["calls"], called));
        let laid = timeline::build(&sessions, &epic, &calls, &programs, &samples);
        same("timeline", &laid.document);
        for (at, span) in each(&case["spans"], Value::clone).iter().enumerate() {
            let drawn = dumps(&laid.span(at * 3).unwrap(), Style::TEXT);
            assert_eq!(drawn, span.as_str().unwrap());
        }
        assert!(laid.span(usize::MAX).is_none());
    }
}

/// REQ-DAEMON-038: a pid is given out again, and a program is of whichever held its parent's as it
/// was started.
#[test]
fn a_program_hangs_from_who_held_its_parents_pid_then() {
    let ran = |pid: i64, ppid: i64, name: &str, began: f64| Program {
        pid,
        ppid,
        name: name.to_owned(),
        argv: vec![name.to_owned()],
        began,
        seen: began,
        ended: began + 1.0,
        threads: Vec::new(),
    };
    let programs = [
        ran(10, 1, "first", 100.0),
        ran(11, 10, "early", 100.5),
        ran(10, 1, "second", 200.0),
        ran(12, 10, "late", 200.5),
    ];
    let laid = timeline::build(&[], &Had::default(), &[], &programs, &[]);
    let said = &laid.document;
    let strings = said["strings"].as_array().unwrap();
    let all = said["processes"].as_array().unwrap();
    let name = |one: &Value| strings[one["name"].as_u64().unwrap() as usize].clone();
    let over = |of: &str| {
        let one = all
            .iter()
            .find(|one| name(one).as_str().unwrap().contains(of));
        let over = one.unwrap()["parent"].as_u64().unwrap();
        let over = all.iter().find(|one| one["id"] == over).unwrap();
        name(over).as_str().unwrap().to_owned()
    };
    assert!(over("early").contains("first") && over("late").contains("second"));
}

const COMPACT: Style = Style {
    compact: true,
    ..Style::DEFAULT
};

/// The time this thread was at work, whatever else the machine had to do meanwhile.
fn worked() -> std::time::Duration {
    // SAFETY: a plain system call, which writes into what it is given.
    let at = unsafe {
        let mut at = std::mem::zeroed::<libc::timespec>();
        assert_eq!(
            libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, &raw mut at),
            0
        );
        at
    };
    std::time::Duration::new(at.tv_sec as u64, at.tv_nsec as u32)
}

/// REQ-DAEMON-038: an epic of many sessions is one document a client can hold, and need not wait
/// for.
#[test]
fn fifty_thousand_spans_are_laid_out_quickly_and_compactly() {
    let turn = |base: f64, turn: u32| {
        let at = base + f64::from(turn) * 10.0;
        let asked = json!({
            "name": "turn", "category": "turn", "start": at, "end": at + 9.0,
            "args": {"prompt": "p".repeat(200)},
        });
        let steps = (0..9).map(move |step| {
            let from = at + f64::from(step);
            json!({
                "name": format!("tool {step}"), "start": from, "end": from + 0.9,
                "category": if step % 2 == 1 { "llm" } else { "tool" },
                "args": {"model": "m", "usage": {"input_tokens": 9, "output_tokens": 3}},
            })
        });
        std::iter::once(asked).chain(steps)
    };
    let sessions: Vec<TraceSession> = (0..100)
        .map(|n| {
            let base = 1_767_225_600.0 + f64::from(n) * 600.0;
            let actions: Vec<Value> = (0..50).flat_map(|one| turn(base, one)).collect();
            session(&json!({
                "key": format!("claude:{n}"), "backend": "claude", "ident": n.to_string(),
                "label": "main", "title": "", "actions": actions,
            }))
        })
        .collect();
    let began = worked();
    let laid = timeline::build(&sessions, &Had::default(), &[], &[], &[]);
    let said = dumps(&laid.document, COMPACT);
    let took = worked() - began;
    assert_eq!(laid.document["summary"]["spans"], 50_100);
    assert!(said.len() < 5_000_000);
    // Many times what it takes, for a slow machine.
    assert!(took.as_secs() < 5, "it took {took:?}");
    for track in laid.document["tracks"].as_array().unwrap() {
        let count = track["count"].as_u64().unwrap() as usize;
        let mut columns = track["spans"].as_object().unwrap().values();
        assert!(columns.all(|one| one.as_array().unwrap().len() == count));
        let starts = each(&track["spans"]["start"], |one| one.as_i64().unwrap());
        assert!(starts.is_sorted());
    }
}
