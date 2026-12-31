//! Black-box tests of an epic's trace and timeline, its sessions read by a harness driver of
//! format 1.

mod common;

use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as B64;
use serde_json::{Value, json};

use common::pythons::script;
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

/// A `dateparser` that keeps what it is asked, and reads three wordings.
const DATEPARSER: &str = r#"
import datetime, json, os, pathlib, sys
SAID = {"1 janvier 2026": 0, "Jan 1 2026 00:00:50 UTC": 50, "an hour ago": 9e8}
def parse(text, settings=None):
    heard = {"text": text, "settings": settings, "argv": sys.argv, "pid": os.getpid()}
    with pathlib.Path(__file__).with_name("heard.jsonl").open("a") as to:
        to.write(json.dumps(heard) + "\n")
    if text in SAID:
        at = 1_767_225_600 + SAID[text]
        return datetime.datetime.fromtimestamp(at, datetime.UTC)
"#;

/// An interpreter that has Humanize's packages, all empty, and `dateparser` where that says
/// anything. Modules of its own are in `python` beside it.
fn interpreter(env: &IsolatedEnv, dateparser: &str) -> PathBuf {
    let modules = env.tmp.path().join("python");
    for one in ["flows", "drivers", "harnessdrivers", "envdrivers"] {
        fs::create_dir_all(modules.join("hmz").join(one)).unwrap();
        fs::write(modules.join("hmz").join(one).join("__init__.py"), "").unwrap();
    }
    fs::write(modules.join("dateparser.py"), dateparser).unwrap();
    let program = env.tmp.path().join("python3");
    let says = format!("PYTHONPATH={} exec python3 \"$@\"", modules.display());
    script(&program, &says);
    program
}

impl Home {
    /// What its `dateparser` was asked.
    fn heard(&self) -> Vec<Value> {
        let heard = self.env.tmp.path().join("python/heard.jsonl");
        let heard = fs::read_to_string(heard).unwrap();
        let heard = heard.lines().map(serde_json::from_str);
        heard.collect::<Result<_, _>>().unwrap()
    }

    fn new() -> Self {
        let env = IsolatedEnv::new();
        let python = interpreter(&env, DATEPARSER);
        Self::on(env, &python)
    }

    /// One whose daemon runs Python on an interpreter.
    fn on(env: IsolatedEnv, python: &Path) -> Self {
        let mut command = env.cmd();
        command.env("HMZ_PYTHON", python);
        let home = Self {
            _daemon: env.spawns(command),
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
    // Written out for the one that reads it alone, it goes from the disk as its handle does.
    let written = || fs::read_dir(home.env.tmp.path().join("cache/hmz/files")).unwrap();
    assert_eq!(written().count(), 1);
    client.does("files.close", json!({"handle": traced["handle"]}));
    assert_eq!(written().count(), 0);
}

/// REQ-DAEMON-038: a session logged in its CLI's own home, as one that went on there is, is in the
/// trace with those kept in the epic, and one in both is read once.
#[test]
fn a_session_in_the_clis_own_home_is_in_the_trace() {
    let home = Home::new();
    let mut client = home.client();
    let own = home.env.tmp.path().join(".logged");
    let turn = |at: f64| action("turn", "turn 1", (at, at + 1.0), json!({}));
    log(&own, "three", None, vec![turn(110.0)]);
    log(&own, "one", None, vec![turn(10.0)]);
    let mut record = fs::OpenOptions::new()
        .append(true)
        .open(home.epic().join("epic.jsonl"))
        .unwrap();
    let opened = json!({"event": "opened", "at": "2026-01-01T00:01:50+00:00", "agent": "ada",
        "backend": "logged", "provider": "local", "session": "three", "name": "ada-two",
        "where": ""});
    writeln!(record, "{opened}").unwrap();
    let traced = client.does("runs.traced", json!({"name": EPIC, "keep": false}));
    let trace: Value = serde_json::from_slice(&whole(&mut client, &traced)).unwrap();
    let mut held = sessions(&trace);
    held.sort_unstable();
    assert_eq!(held, ["logged:one", "logged:three", "logged:two"]);
}

/// REQ-DAEMON-038: a long record is read once for whatever is drawn of its epic, and again as soon
/// as it has grown or another stands in its place, whether its run goes on or has ended.
#[cfg(target_os = "linux")]
#[test]
fn a_long_record_is_read_again_only_once_it_has_changed() {
    let home = Home::new();
    let mut client = home.client();
    let record = home.epic().join("epic.jsonl");
    let long = |said: &str| {
        let mut lines: Vec<String> = said.lines().map(str::to_owned).collect();
        let spends = |k: u32| {
            let at = "2026-01-01T00:00:02+00:00";
            json!({"event": "spending", "at": at, "cost": k, "seconds": k}).to_string()
        };
        lines.splice(2..2, (0..30_000).map(spends));
        lines.join("\n") + "\n"
    };
    let kept = home.epic().join("sessions/logged");
    for (ident, at) in [("three", 110.0), ("six", 120.0)] {
        let turn = action("turn", "turn 1", (at, at + 1.0), json!({}));
        log(&kept, ident, None, vec![turn]);
    }
    let first = long(&fs::read_to_string(&record).unwrap());
    let size = first.len() as u64;
    let started: Value =
        serde_json::from_slice(&fs::read(home.env.daemon_json()).unwrap()).unwrap();
    let reads = || {
        let said = fs::read_to_string(format!("/proc/{}/io", started["pid"])).unwrap();
        let read = said.lines().find_map(|one| one.strip_prefix("rchar: "));
        read.unwrap().parse::<u64>().unwrap()
    };
    let asked = json!({"name": EPIC});
    let traced = |client: &mut RpcClient| {
        let said = client.does("runs.trace", asked.clone());
        let keys = said["sessions"].as_array().unwrap().iter();
        let keys = keys.map(|one| one["key"].as_str().unwrap().to_owned());
        keys.collect::<Vec<_>>()
    };

    let ended = first.lines().last().unwrap().to_owned();
    let open = first.strip_suffix(&format!("{ended}\n")).unwrap();
    // One whose run goes on is drawn afresh each time, of what was read of its record.
    for first in [open, &first] {
        fs::write(&record, first).unwrap();
        assert_eq!(traced(&mut client), ["logged:one", "logged:two"]);
        client.does("runs.timeline", asked.clone());
        let before = reads();
        for _ in 0..3 {
            assert_eq!(traced(&mut client), ["logged:one", "logged:two"]);
            client.does("runs.traced", json!({"name": EPIC, "keep": false}));
        }
        let read = reads() - before;
        assert!(read < size, "{read} bytes were read, of a record of {size}");

        let opened = json!({"event": "opened", "at": "2026-01-01T00:01:50+00:00", "agent": "ada",
            "backend": "logged", "provider": "local", "session": "three", "name": "ada-two",
            "where": "sessions/logged"});
        let mut grown = fs::OpenOptions::new().append(true).open(&record).unwrap();
        writeln!(grown, "{opened}").unwrap();
        let all = ["logged:one", "logged:two", "logged:three"];
        assert_eq!(traced(&mut client), all);

        // As long as the one before it, to the byte.
        let other = fs::read_to_string(&record).unwrap();
        let other = other.replace("\"one\"", "\"six\"");
        let beside = record.with_file_name(".beside");
        fs::write(&beside, other).unwrap();
        fs::rename(&beside, &record).unwrap();
        assert_eq!(traced(&mut client), ["logged:three", "logged:six"]);
    }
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

/// REQ-DAEMON-038: a time is read by dateparser, in whichever wording that reads, as text alone.
#[test]
fn a_time_is_read_in_any_wording() {
    let home = Home::new();
    let mut client = home.client();
    let mut traced = |start: &str| {
        let asked = json!({"name": EPIC, "keep": false, "start": start});
        let traced = client.does("runs.traced", asked);
        let trace: Value = serde_json::from_slice(&whole(&mut client, &traced)).unwrap();
        sessions(&trace).len()
    };
    assert_eq!(traced("1 janvier 2026"), 2);
    assert_eq!(traced("Jan 1 2026 00:00:50 UTC"), 1);
    let odd = "'); raise SystemExit(3) #\n\"\u{e9}";
    let said = client.call("runs.traced", json!({"name": EPIC, "end": odd}));
    assert_eq!(said["error"]["code"], 400, "{said}");
    assert_eq!(
        said["error"]["message"],
        format!("Cannot parse time: {odd}.")
    );

    let heard = home.heard();
    let texts: Vec<&Value> = heard.iter().map(|one| &one["text"]).collect();
    assert_eq!(texts, ["1 janvier 2026", "Jan 1 2026 00:00:50 UTC", odd]);
    for one in heard {
        assert_eq!(one["settings"], json!({"RETURN_AS_TIMEZONE_AWARE": true}));
        assert_eq!(one["argv"], json!(["-c"]));
    }
}

/// REQ-DAEMON-038: "A time that cannot be read", and one said better at once: both are read by one
/// interpreter, which has loaded every language that dateparser knows by then.
#[test]
fn what_is_asked_next_needs_no_interpreter_of_its_own() {
    let home = Home::new();
    let mut client = home.client();
    let said = client.call("runs.traced", json!({"name": EPIC, "start": "sometime"}));
    assert_eq!(said["error"]["message"], "Cannot parse time: sometime.");
    let asked =
        json!({"name": EPIC, "keep": false, "start": "1 janvier 2026", "end": "an hour ago"});
    client.does("runs.traced", asked);
    let heard = home.heard();
    let texts: Vec<&Value> = heard.iter().map(|one| &one["text"]).collect();
    assert_eq!(texts, ["sometime", "1 janvier 2026", "an hour ago"]);
    assert!(
        heard.iter().all(|one| one["pid"] == heard[0]["pid"]),
        "{heard:?}"
    );
}

/// REQ-DAEMON-038: where no interpreter reads times, the answer says so, and not that the time is
/// none; one written out whole needs none.
#[test]
fn a_time_nothing_can_read_is_no_wrong_time() {
    let without = "raise ImportError(\"No module named 'dateparser'\")";
    let each = [
        (
            false,
            "There is no Python of 3.13 or later that drivers can be hosted on",
        ),
        (true, "does not read times: No module named 'dateparser'."),
    ];
    for (installed, why) in each {
        let env = IsolatedEnv::new();
        let mut python = env.tmp.path().join("nowhere/python3");
        if installed {
            python = interpreter(&env, without);
        }
        let home = Home::on(env, &python);
        let mut client = home.client();
        let before = home.held();
        let said = client.call("runs.traced", json!({"name": EPIC, "start": "an hour ago"}));
        assert_eq!(said["error"]["code"], -32603, "{said}");
        let told = said["error"]["message"].as_str().unwrap();
        assert!(told.contains(why), "{told}");
        assert_eq!(home.held(), before);
        let whole = json!({"name": EPIC, "keep": false, "start": "2026-01-01T00:00:00Z"});
        client.does("runs.traced", whole);
    }
}

/// REQ-DAEMON-038: a harness whose driver ends as it starts is left out of a trace and a timeline,
/// and is in both once it is repaired.
#[test]
fn a_driver_that_does_not_start_is_left_out() {
    let home = Home::new();
    let mut client = home.client();
    let record = home.epic().join("epic.jsonl");
    let opened = json!({"event": "opened", "at": "2026-01-01T00:00:02+00:00", "agent": "ada",
        "backend": "later", "provider": "local", "session": "three", "name": "ada-three",
        "where": "sessions/later"});
    let held = fs::read_to_string(&record).unwrap();
    let ended = held.rfind("{\"event\":\"ended\"").unwrap();
    let held = format!("{}{opened}\n{}", &held[..ended], &held[ended..]);
    fs::write(&record, held).unwrap();
    let driver = home.env.tmp.path().join("later");
    fs::create_dir(&driver).unwrap();
    for (name, from, to) in [
        ("hmz.toml", "\"logged\"", "\"later\""),
        ("logs_driver.py", "\"logged\"", "\"later\""),
    ] {
        let said = fs::read_to_string(double("traces").join(name)).unwrap();
        fs::write(driver.join(name), said.replace(from, to)).unwrap();
    }
    client.does("harnessdrivers.install", json!({"source": driver}));
    let session = json!({
        "key": "later:three", "backend": "later", "ident": "three", "label": "main", "title": "three",
        "args": {}, "actions": [action("turn", "turn 1", (50.0, 60.0), json!({}))],
    });
    let logs = home.epic().join("sessions/later/logs");
    fs::create_dir_all(&logs).unwrap();
    fs::write(logs.join("three.json"), session.to_string()).unwrap();

    let installed = home.env.data.join("hmz/harnessdrivers");
    let programs = fs::read_dir(installed).unwrap().flatten();
    let mut programs = programs.map(|one| one.path().join("logs_driver.py"));
    let program = programs
        .find(|one| fs::read_to_string(one).is_ok_and(|said| said.contains("\"later\"")))
        .expect("the installed driver");
    let whole = fs::read_to_string(&program).unwrap();
    let mut seen = |program_says: &str| {
        fs::write(&program, program_says).unwrap();
        let said = client.does("runs.trace", json!({"name": EPIC}));
        let said = said["sessions"].as_array().unwrap().len();
        let line = client.does("runs.timeline", json!({"name": EPIC}));
        let drawn = line["processes"].as_array().unwrap().iter();
        (said, drawn.filter(|one| one["kind"] == "session").count())
    };
    assert_eq!(seen("raise SystemExit(1)\n"), (2, 2));
    assert_eq!(seen(&whole), (3, 3));
}

/// REQ-DAEMON-035, REQ-DAEMON-038: the handle of a trace reads it, for the session that asked for
/// it and no other.
#[test]
fn a_trace_is_read_by_who_asked_for_it() {
    let home = Home::new();
    let (mut client, mut other) = (home.client(), home.client());
    let traced = client.does("runs.traced", json!({"name": EPIC, "keep": false}));
    let read = json!({"handle": traced["handle"], "offset": 0, "length": 10});
    assert!(
        other
            .call("files.read", read.clone())
            .get("error")
            .is_some()
    );
    let write = json!({"handle": traced["handle"], "offset": 0, "data": B64.encode("x")});
    assert!(client.call("files.write", write).get("error").is_some());
    assert_eq!(
        client.does("files.read", read)["data"],
        B64.encode("{\"traceEve")
    );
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
    // Longer than any file may be named, so that none of it can be there unread.
    let long = "x".repeat(300);
    for method in ["runs.trace", "runs.traced", "runs.timeline"] {
        for name in ["none", "../x", ".hidden", "", &long] {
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
