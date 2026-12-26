//! Black-box tests of the runners a daemon holds and of what whoever is attached to one is told,
//! over real runners and over ones a test plays itself down the link `runners.hello` states.

mod common;

use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{Map, Value, json};
use sha2::Digest;

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

const PROTOCOL: &str = "4.16.0";
const SNAPSHOTS: [&str; 11] = [
    "clients", "claims", "away", "run", "sessions", "calls", "waiting", "pending", "usage",
    "board", "envs",
];

struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let daemon = Some(env.spawn_foreground());
        Self { daemon, env }
    }

    fn with_double() -> Self {
        let home = Self::new();
        let given = json!({"source": double("harness")});
        home.client().does("harnessdrivers.install", given);
        home
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn workspace(&self) -> String {
        let at = self.env.workspace.canonicalize().unwrap();
        at.to_string_lossy().into_owned()
    }

    /// The records of the runners there are.
    fn records(&self) -> Vec<PathBuf> {
        let hosts = self.env.runtime().join("hmz/hosts");
        let there = std::fs::read_dir(hosts).into_iter().flatten().flatten();
        there
            .map(|one| one.path())
            .filter(|one| one.extension().is_some_and(|kind| kind == "json"))
            .collect()
    }

    /// The lock of the record of a runner of the workspace, whose directory is made for it.
    fn lock(&self, slot: &str) -> PathBuf {
        let hosts = self.env.runtime().join("hmz/hosts");
        let private = std::os::unix::fs::PermissionsExt::from_mode(0o700);
        std::fs::create_dir_all(&hosts).unwrap();
        std::fs::set_permissions(&hosts, private).unwrap();
        let key = sha2::Sha256::digest(format!("{}\0{slot}", self.workspace()));
        hosts.join(format!("{}.json.lock", hex::encode(&key[..8])))
    }

    /// The state each record says, every one as runner-record.schema.json has it.
    fn stated(&self) -> Vec<Value> {
        let schema = include_str!("../../../protocol/daemon/schemas/runner-record.schema.json");
        let schema: Value = serde_json::from_str(schema).unwrap();
        let schema = jsonschema::validator_for(&schema).unwrap();
        let mut stated: Vec<Value> = self
            .records()
            .iter()
            .map(|at| {
                let text = std::fs::read_to_string(at).unwrap();
                let said: Value = serde_json::from_str(&text).unwrap();
                assert!(schema.is_valid(&said), "{text}");
                let mode = std::fs::metadata(at).unwrap().permissions().mode();
                assert_eq!(mode & 0o777, 0o600);
                assert_eq!(said["workspace"], json!(self.workspace()));
                json!([said["slot"], said["pid"], said["state"], said["status"]])
            })
            .collect();
        stated.sort_by_key(ToString::to_string);
        stated
    }

    fn restarts(&mut self) {
        self.daemon.take();
        self.daemon = Some(self.env.spawn_foreground());
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        for one in self.records() {
            let said = std::fs::read_to_string(one).unwrap_or_default();
            let said: Value = serde_json::from_str(&said).unwrap_or_default();
            if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
                signals(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
        self.daemon.take();
    }
}

fn signals(pid: i64, how: nix::sys::signal::Signal) {
    let _ = nix::sys::signal::killpg(nix::unistd::Pid::from_raw(pid as i32), how);
}

fn waits(what: &str, mut until: impl FnMut() -> bool) {
    let over = Instant::now() + Duration::from_secs(20);
    while !until() {
        assert!(Instant::now() < over, "{what} did not come to be");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// A flow of another machine, which its host alone looks for: a start of any other is refused by
/// the daemon, before its host is asked, where there is no such flow.
const FETCHED: &str = "git+https://example.com/flows#a-flow";

/// The next message of one subscription.
fn message(client: &mut RpcClient, sub: &Value) -> Value {
    loop {
        let said = client.next().expect("the subscription says more");
        if said["method"] == "epic.event" && said["params"]["sub"] == *sub {
            return said["params"]["message"].clone();
        }
    }
}

/// Every message of one subscription up to one there is, that one last.
fn until(client: &mut RpcClient, sub: &Value, is: impl Fn(&Value) -> bool) -> Vec<Value> {
    let mut seen = Vec::new();
    loop {
        let said = message(client, sub);
        seen.push(said);
        if is(seen.last().unwrap()) {
            return seen;
        }
    }
}

/// The clock of the machine that the records say their `mono` by, in seconds.
fn monotonic() -> f64 {
    let mut now = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: writes the one timespec it is handed.
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut now) };
    now.tv_sec as f64
}

fn is(kind: &str) -> impl Fn(&Value) -> bool + '_ {
    move |one| one["type"] == kind
}

fn refused(answer: &Value, code: i64, why: &str) {
    assert_eq!(answer["error"]["code"], json!(code), "{answer}");
    assert_eq!(answer["error"]["message"], json!(why), "{answer}");
}

fn seqs(said: &[Value]) -> Vec<u64> {
    said.iter()
        .filter(|one| one["type"] != "live")
        .filter_map(|one| one["seq"].as_u64())
        .collect()
}

/// A runner a test plays: what it answers of each call, by the method.
#[derive(Clone)]
struct Played {
    /// What was asked of it, in order.
    asked: Arc<Mutex<Vec<(String, Value)>>>,
    writer: Arc<Mutex<UnixStream>>,
}

type Answers = Box<dyn Fn(&Played, &str, &Value) -> Option<Value> + Send>;

impl Played {
    /// Dials and says both hellos: the daemon's refusal of the second, where it refuses it.
    fn dials(home: &Home, kind: &str, hello: Value, answers: Answers) -> Result<Self, Value> {
        let stream = UnixStream::connect(home.env.sock()).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(20)))
            .unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let played = Self {
            asked: Arc::default(),
            writer: Arc::new(Mutex::new(stream)),
        };
        let client = json!({"protocol": PROTOCOL, "client": {"name": "played", "kind": kind}});
        for (id, method, params) in [(1, "session.hello", client), (2, "runners.hello", hello)] {
            played.writes(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
            let mut line = String::new();
            reader.read_line(&mut line).unwrap();
            let said: Value = serde_json::from_str(&line).unwrap();
            if said.get("error").is_some() {
                return Err(said);
            }
        }
        // It plays on however long nothing is asked of it.
        reader.get_ref().set_read_timeout(None).unwrap();
        let playing = played.clone();
        std::thread::spawn(move || {
            for line in reader.lines() {
                let Ok(line) = line else { return };
                let said: Value = serde_json::from_str(&line).unwrap();
                let Some(method) = said["method"].as_str() else {
                    continue;
                };
                let known = (method.to_owned(), said["params"].clone());
                playing.asked.lock().unwrap().push(known);
                if let Some(result) = answers(&playing, method, &said["params"])
                    && let Some(id) = said.get("id")
                {
                    playing.writes(&json!({"jsonrpc": "2.0", "id": id, "result": result}));
                }
            }
        });
        Ok(played)
    }

    fn writes(&self, said: &Value) {
        let mut writer = self.writer.lock().unwrap();
        let _ = writer.write_all(format!("{said}\n").as_bytes());
    }

    fn tells(&self, tag: &Value, message: Value) {
        let params = json!({"tag": tag, "message": message});
        self.writes(&json!({"jsonrpc": "2.0", "method": "told", "params": params}));
    }

    fn hangs_up(&self) {
        let _ = self
            .writer
            .lock()
            .unwrap()
            .shutdown(std::net::Shutdown::Both);
    }

    fn was_asked(&self, method: &str) -> Option<Value> {
        let asked = self.asked.lock().unwrap();
        let found = asked.iter().find(|one| one.0 == method);
        found.map(|one| one.1.clone())
    }
}

/// What a runner of the workspace says of itself.
fn hello(home: &Home, slot: &str, more: Value) -> Value {
    let mut said = json!({
        "workspace": home.workspace(), "slot": slot, "pid": std::process::id(),
        "started": "2026-01-02T03:04:05Z", "protocol": PROTOCOL, "version": "9999.0.0",
    });
    for (key, one) in more.as_object().unwrap() {
        said[key] = one.clone();
    }
    said
}

/// How a runner with nothing going answers, but for what `status` adds.
fn idle(status: Value) -> Answers {
    Box::new(move |played, method, params| {
        Some(match method {
            "attach" => {
                played.tells(
                    &params["tag"],
                    json!({"type": "live", "seq": 0, "elided": 0}),
                );
                json!({"client": "c1"})
            }
            "status" => {
                let mut said = json!({
                    "attached": 0, "clients": [], "slot": "", "state": "idle", "run": 0,
                    "epic_kind": "", "flow": "", "epic": "", "chat": "", "starting": [],
                    "task": "", "pending": [], "ended": null, "budget": null, "usage": null,
                    "flows": [], "calls": [],
                });
                for (key, one) in status.as_object().unwrap() {
                    said[key] = one.clone();
                }
                said
            }
            "detach_all" => json!({"let_go": 3}),
            "ask" => json!({"ok": true, "run": 1, "attempt": "played-start"}),
            _ => json!({}),
        })
    })
}

/// REQ-DAEMON-025: a runner waits for a daemon that takes a while to take it on, on one link.
#[test]
fn req_daemon_025_a_runner_waits_for_a_slow_daemon() {
    let env = IsolatedEnv::new();
    let at = env.sock();
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    let private = std::os::unix::fs::PermissionsExt::from_mode(0o700);
    std::fs::set_permissions(at.parent().unwrap(), private).unwrap();
    let listens = std::os::unix::net::UnixListener::bind(&at).unwrap();
    let mut runner = env.cmd();
    runner.args(["runner", "--workspace"]).arg(&env.workspace);
    let mut runner = runner.args(["--slot", ""]).spawn().unwrap();
    let (link, _) = listens.accept().unwrap();
    link.set_read_timeout(Some(Duration::from_secs(20)))
        .unwrap();
    let mut writer = link.try_clone().unwrap();
    let mut said = BufReader::new(link)
        .lines()
        .map(|line| serde_json::from_str::<Value>(&line.unwrap()).unwrap());
    for method in ["session.hello", "runners.hello"] {
        let asked = said.next().expect("the runner stays on its link");
        assert_eq!(asked["method"], json!(method));
        std::thread::sleep(Duration::from_millis(800));
        let answer = json!({"jsonrpc": "2.0", "id": asked["id"], "result": {}});
        writeln!(writer, "{answer}").unwrap();
    }
    writeln!(
        writer,
        "{}",
        json!({"jsonrpc": "2.0", "id": 1, "method": "status", "params": {}})
    )
    .unwrap();
    let answer = said.next().expect("the runner was taken on");
    assert_eq!(answer["result"]["pid"], json!(runner.id()));
    writeln!(
        writer,
        "{}",
        json!({"jsonrpc": "2.0", "method": "close", "params": {}})
    )
    .unwrap();
    assert!(runner.wait().unwrap().success());
}

/// REQ-DAEMON-025: however many ask at once, one runner is started, and all are answered it.
#[test]
fn req_daemon_025_one_runner_is_started_however_many_ask() {
    let home = Home::new();
    let workspace = home.workspace();
    let pids: Vec<Value> = std::thread::scope(|scope| {
        let asking: Vec<_> = (0..12)
            .map(|one| {
                let (home, workspace) = (&home, &workspace);
                scope.spawn(move || {
                    let mut client = home.client();
                    if one % 2 == 0 {
                        let said = client.does("hosts.open", json!({"workspace": workspace}));
                        return said["pid"].clone();
                    }
                    let said = client.does("epic.attach", json!({"workspace": workspace}));
                    message(&mut client, &said["sub"])["pid"].clone()
                })
            })
            .collect();
        asking.into_iter().map(|one| one.join().unwrap()).collect()
    });
    assert!(
        pids.iter().all(|pid| pid.is_u64() && *pid == pids[0]),
        "{pids:?}"
    );
    let held = home.client().does("hosts.list", json!({}))["held"].clone();
    assert_eq!(held.as_array().unwrap().len(), 1, "{held}");
    assert_eq!(home.records().len(), 1);
}

/// REQ-DAEMON-025: a host opened while the last runner there still holds its record, on its way
/// out, is answered with a runner started once that let go.
#[test]
fn req_daemon_025_a_runner_on_its_way_out_is_waited_out() {
    let home = Home::new();
    let workspace = home.workspace();
    let going = std::fs::File::create(home.lock("")).unwrap();
    going.lock().unwrap();
    let mut client = home.client();
    let opens = std::thread::spawn(move || {
        client.does("hosts.open", json!({ "workspace": workspace }))["pid"].clone()
    });
    std::thread::sleep(Duration::from_millis(600));
    assert!(!opens.is_finished(), "it is held still");
    assert!(home.records().is_empty());
    drop(going);
    assert!(opens.join().unwrap().is_u64());
    assert_eq!(home.records().len(), 1);
}

/// REQ-DAEMON-025: a runner that finds its record held, which it was not as it was started, ends;
/// whoever opened its host is answered with another, started once that let go.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_025_a_runner_that_finds_its_record_held_is_started_again() {
    let home = Home::new();
    let daemon = home.daemon.as_ref().unwrap().0.id();
    let refused = || {
        let log = home.env.runtime().join("hmz/daemon.log");
        let log = std::fs::read_to_string(log).unwrap_or_default();
        log.contains(" is held by pid ")
    };
    // The record is to be taken after the daemon looked and before its runner does: tried until
    // it once is.
    for nth in 0..50 {
        let slot = format!("exec:{nth:012x}");
        let held = std::fs::File::create(home.lock(&slot)).unwrap();
        let (mut client, workspace) = (home.client(), home.workspace());
        let opens = std::thread::spawn(move || {
            let of = json!({"workspace": workspace, "slot": slot});
            client.does("hosts.open", of)["pid"].clone()
        });
        let over = Instant::now() + Duration::from_secs(20);
        let runner = loop {
            assert!(Instant::now() < over, "no runner is started");
            if let Some(one) = runner_of(daemon, nth) {
                break one;
            }
        };
        signals(runner, nix::sys::signal::Signal::SIGSTOP);
        let took = held.try_lock().is_ok();
        signals(runner, nix::sys::signal::Signal::SIGCONT);
        if took {
            waits("a runner that finds its record held", refused);
            assert!(!opens.is_finished(), "it is held still");
        }
        drop(held);
        let pid = opens.join().unwrap();
        if took {
            assert!(pid.is_i64() && pid != json!(runner));
            return;
        }
    }
    panic!("no record was taken in time");
}

/// The runner of an `exec:` slot that a daemon started, once it is one.
#[cfg(target_os = "linux")]
fn runner_of(daemon: u32, nth: u32) -> Option<i64> {
    let slot = format!("\0exec:{nth:012x}\0");
    let tasks = std::fs::read_dir(format!("/proc/{daemon}/task")).unwrap();
    let children = tasks
        .flatten()
        .map(|one| std::fs::read_to_string(one.path().join("children")).unwrap_or_default())
        .collect::<String>();
    let mut children = children.split_whitespace();
    let found = children.find(|one| {
        let line = std::fs::read(format!("/proc/{one}/cmdline")).unwrap_or_default();
        String::from_utf8_lossy(&line).contains(&slot)
    });
    found?.parse().ok()
}

/// REQ-DAEMON-025: every answer about a host with nothing going, and of one no longer there.
#[test]
fn req_daemon_025_what_is_said_of_a_host() {
    let home = Home::new();
    let workspace = home.workspace();
    let mut client = home.client();
    let at = json!({"workspace": workspace});
    let nothing = format!("no runs are held in {workspace}");
    for method in ["hosts.status", "hosts.detach", "hosts.stop"] {
        refused(&client.call(method, at.clone()), 404, &nothing);
        let slotted = json!({"workspace": workspace, "slot": "exec:0a1b"});
        let why = format!("{nothing} for exec:0a1b");
        refused(&client.call(method, slotted), 404, &why);
    }

    let opened = client.does("hosts.open", at.clone());
    let keys: Vec<_> = opened.as_object().unwrap().keys().collect();
    assert_eq!(
        keys,
        ["pid", "workspace", "started", "kind", "protocol", "slot"]
    );
    assert_eq!(opened["kind"], json!("host"));
    assert_eq!(opened["protocol"], json!(PROTOCOL));
    assert_eq!(opened["slot"], json!(""));
    let held = client.does("hosts.list", json!({}));
    let listed = json!({
        "pid": opened["pid"], "workspace": workspace, "started": opened["started"], "slot": "",
    });
    assert_eq!(held, json!({"held": [listed]}));
    assert_eq!(
        client.does("hosts.running", json!({})),
        json!({"running": []})
    );

    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    until(&mut client, &sub, is("live"));
    let status = client.does("hosts.status", at.clone());
    for (key, one) in [
        ("pid", opened["pid"].clone()),
        ("workspace", json!(workspace)),
        ("started", opened["started"].clone()),
        ("kind", json!("host")),
        ("protocol", json!(PROTOCOL)),
        ("attached", json!(1)),
        (
            "clients",
            json!([{"client": "c1", "name": "test", "kind": "cli"}]),
        ),
        ("state", json!("idle")),
        ("run", json!(0)),
        ("starting", json!([])),
        ("ended", Value::Null),
        ("usage", Value::Null),
        ("calls", json!([])),
    ] {
        assert_eq!(status[key], one, "{key}: {status}");
    }
    assert_eq!(
        client.does("hosts.detach", at.clone()),
        json!({"let_go": 1})
    );
    let gone = until(&mut client, &sub, is("gone"));
    assert_eq!(gone.last().unwrap()["why"], json!("let go"));

    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    until(&mut client, &sub, is("live"));
    assert_eq!(client.does("hosts.stop", at.clone()), json!({}));
    let gone = until(&mut client, &sub, is("gone"));
    assert_eq!(gone.last().unwrap()["why"], json!("the host was closed"));
    waits("the host's going", || {
        client.does("hosts.list", json!({})) == json!({"held": []})
    });
    refused(&client.call("hosts.status", at.clone()), 404, &nothing);
    waits("its record's removal", || home.records().is_empty());

    // The workspace's own host is started again; an exec one is over once it has gone.
    let again = client.does("hosts.open", at);
    assert_ne!(again["pid"], opened["pid"]);
    let exec = json!({"workspace": workspace, "slot": "exec:"});
    let attached = client.does("epic.attach", exec);
    let slot = json!({"workspace": workspace, "slot": attached["slot"]});
    client.does("epic.quit", json!({"sub": attached["sub"]}));
    let gone = until(&mut client, &attached["sub"], is("gone"));
    assert_eq!(gone.last().unwrap()["why"], json!("the host was closed"));
    waits("the exec host's going", || {
        client.does("hosts.list", json!({}))["held"]
            .as_array()
            .unwrap()
            .len()
            == 1
    });
    refused(
        &client.call("epic.attach", slot),
        409,
        "This epic has ended.",
    );
}

/// REQ-DAEMON-019: what a frontend is told first, in order, however it asks to be.
#[test]
fn req_daemon_019_the_order_of_attaching() {
    let home = Home::with_double();
    let mut client = home.client();
    let workspace = home.workspace();
    let given = json!({"workspace": workspace, "agent": "double/m:high", "task": "echo one"});
    let slot = client.does("chat.start", given)["slot"].clone();
    let at = |more: Value| {
        let mut said = json!({"workspace": workspace, "slot": slot});
        for (key, one) in more.as_object().unwrap() {
            said[key] = one.clone();
        }
        said
    };
    let first = client.does("epic.attach", at(json!({})))["sub"].clone();
    let listens = |one: &Value| one["type"] == "asked" && one["mode"] == "listen";
    let mut whole = until(&mut client, &first, is("live"));
    if !whole.iter().any(listens) {
        whole.extend(until(&mut client, &first, listens));
    }

    let mut other = home.client();
    let mut arrives = |more: Value| {
        let sub = other.does("epic.attach", at(more))["sub"].clone();
        let said = until(&mut other, &sub, is("live"));
        assert_eq!(said[0]["type"], json!("welcome"));
        let snaps = said.len() - 1 - SNAPSHOTS.len();
        let kinds: Vec<_> = said[snaps..said.len() - 1]
            .iter()
            .map(|one| one["type"].as_str().unwrap())
            .collect();
        assert_eq!(kinds, SNAPSHOTS, "{said:#?}");
        (
            said[0]["epoch"].clone(),
            said[1..snaps].to_vec(),
            said.last().unwrap().clone(),
        )
    };
    let (epoch, records, live) = arrives(json!({}));
    // The answer comes before anything of the subscription it names.
    for _ in 0..5 {
        let mut raw = home.client();
        let asked = json!({
            "jsonrpc": "2.0", "id": "first", "method": "epic.attach", "params": at(json!({})),
        });
        raw.send_raw(&asked.to_string());
        let said = raw.read_json();
        assert_eq!(said["id"], "first", "{said}");
        let sub = said["result"]["sub"].clone();
        let said = raw.read_json();
        assert_eq!(said["params"]["sub"], sub, "{said}");
        assert_eq!(said["params"]["message"]["type"], "welcome", "{said}");
    }
    let numbered = seqs(&records);
    assert_eq!(
        numbered,
        seqs(&whole),
        "every kept record, once and in order"
    );
    assert_eq!(live["seq"], json!(numbered.last()));
    assert_eq!(live["elided"], json!(0));
    assert_eq!(arrives(json!({"replay": false})).1, Vec::<Value>::new());
    for (since, missed) in [
        (json!({"epoch": epoch, "seq": numbered[1]}), &numbered[2..]),
        (json!({"epoch": epoch, "seq": numbered.last()}), &[][..]),
        (
            json!({"epoch": "another life", "seq": numbered[1]}),
            &numbered[..],
        ),
        (json!({"epoch": epoch, "seq": 99_999}), &numbered[..]),
    ] {
        let said = arrives(json!({"since": since, "replay": false})).1;
        assert_eq!(seqs(&said), missed, "{since}");
    }

    // What comes after is told each frontend once, in one order.
    let sub = other.does("epic.attach", at(json!({})))["sub"].clone();
    until(&mut other, &sub, is("live"));
    client.does("chat.say", at(json!({"text": "echo two"})));
    let one = seqs(&until(&mut client, &first, listens));
    assert_eq!(one, seqs(&until(&mut other, &sub, listens)));
    assert!(one.windows(2).all(|two| two[1] == two[0] + 1), "{one:?}");
    assert_eq!(Some(&(one[0] - 1)), numbered.last());
}

/// REQ-DAEMON-020: a client that reads nothing is let go of once too much waits for it, and
/// nobody else misses a message.
#[test]
fn req_daemon_020_a_client_that_stops_reading() {
    let home = Home::new();
    let tag: Arc<Mutex<Vec<Value>>> = Arc::default();
    let tags = tag.clone();
    let _runner = Played::dials(
        &home,
        "runner",
        hello(&home, "", json!({})),
        Box::new(move |played, method, params| {
            if method == "attach" {
                tags.lock().unwrap().push(params["tag"].clone());
                played.tells(
                    &params["tag"],
                    json!({"type": "live", "seq": 0, "elided": 0}),
                );
                return Some(json!({"client": params["name"]}));
            }
            Some(json!({}))
        }),
    )
    .unwrap();
    let at = json!({"workspace": home.workspace()});
    let (mut reads, mut idles, mut late) = (home.client(), home.client(), home.client());
    let attaches = |by: &mut RpcClient| by.does("epic.attach", at.clone())["sub"].clone();
    let behind = attaches(&mut late);
    let slow = [attaches(&mut idles), attaches(&mut idles)];
    let sub = attaches(&mut reads);
    let tags = tag.lock().unwrap().clone();
    // Answered all the same, however much of the rest is let go of.
    let kept = json!({"jsonrpc": "2.0", "id": "kept", "method": "rpc.discover"});
    idles.send_raw(&kept.to_string());
    let text = "x".repeat(1 << 20);
    for seq in 1..=80 {
        // What waits for `late` stays under the limit.
        for tag in &tags[usize::from(seq > 60)..] {
            let said = json!({"type": "printed", "seq": seq, "text": text});
            _runner.tells(tag, said);
        }
        // As fast as it is read by the one that does.
        let said = until(&mut reads, &sub, is("printed"));
        assert_eq!(said.last().unwrap()["seq"], json!(seq));
    }
    let said = until(&mut late, &behind, |one| {
        one["type"] == "gone" || one["seq"] == 60
    });
    let printed = said.iter().filter(|one| one["type"] == "printed");
    assert_eq!(printed.count(), 60, "it was let go of before its time");
    let (mut gone, mut answered, mut heard) = (Vec::new(), false, 0);
    while gone.len() < slow.len() || !answered {
        let mut said = idles.read_json();
        answered |= said["id"] == "kept";
        heard += 1;
        let said = said["params"].take();
        if said["message"]["type"] == "gone" {
            assert_eq!(said["message"]["why"], "too far behind; attach again");
            gone.push(said["sub"].clone());
        }
    }
    assert!(slow.iter().all(|one| gone.contains(one)), "{gone:?}");
    assert!(heard < 80, "{heard}");
    // It attaches again.
    attaches(&mut idles);
    for one in &slow {
        refused(
            &idles.call("epic.status", json!({"sub": one})),
            410,
            &format!("There is no subscription {}.", one.as_str().unwrap()),
        );
    }
}

/// REQ-DAEMON-025: a second runner is refused, and the first keeps its host.
#[test]
fn req_daemon_025_a_second_runner_is_refused() {
    let home = Home::new();
    let mut client = home.client();
    let at = json!({"workspace": home.workspace()});
    let opened = client.does("hosts.open", at.clone());
    let said = hello(&home, "", json!({}));
    let why = Played::dials(&home, "runner", said, idle(json!({})))
        .err()
        .unwrap();
    let held = format!("The runner of {}  is held here already.", home.workspace());
    refused(&why, 409, &held);
    assert_eq!(client.does("hosts.open", at)["pid"], opened["pid"]);

    let said = hello(&home, "exec:0a", json!({}));
    let why = Played::dials(&home, "cli", said, idle(json!({})))
        .err()
        .unwrap();
    let only = "Only a runner on this daemon's own socket says hello as a runner.";
    refused(&why, 403, only);
    let said = hello(&home, "exec:0a", json!({"protocol": "5.0.0"}));
    let why = Played::dials(&home, "runner", said, idle(json!({})))
        .err()
        .unwrap();
    assert_eq!(why["error"]["code"], json!(409), "{why}");
}

/// REQ-DAEMON-025: a runner of another release or protocol is attached to, and is given no start
/// it could not carry out as this daemon says it will: neither while its epic goes on, nor once
/// that has ended as it would have.
#[test]
fn req_daemon_025_an_earlier_runner_is_given_no_start() {
    let home = Home::new();
    let mut client = home.client();
    let settings = home.env.settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    let workspace = home.workspace();
    let machine = nix::unistd::gethostname().unwrap();
    let machine = machine
        .to_string_lossy()
        .split('.')
        .next()
        .unwrap()
        .to_owned();
    let older = |slot: &str| {
        format!(
            "The host (pid {}) runs an earlier release of hmz, so once its runs end, run `hmz run \
             quit -w {workspace} --slot {slot}` on the daemon's machine ({machine}) and retry.",
            std::process::id()
        )
    };
    let speaks = |protocol: &str, cannot: &str| {
        format!(
            "This host's runner speaks protocol {protocol}, which cannot {cannot}: stop the host, \
             and start the epic again."
        )
    };
    let (names, caps) = ("say what a start is called", "hold strict cost caps");
    for (slot, says, strict, why) in [
        (
            "exec:01",
            json!({"version": "0.0.0.dev1"}),
            "",
            older("exec:01"),
        ),
        (
            "exec:02",
            json!({"version": "who knows"}),
            "",
            older("exec:02"),
        ),
        ("exec:03", json!({"version": null}), "", older("exec:03")),
        (
            "exec:04",
            json!({"protocol": "4.4.9"}),
            "",
            speaks("4.4.9", names),
        ),
        (
            "exec:05",
            json!({"protocol": "4.x"}),
            "",
            speaks("4.x", names),
        ),
        (
            "exec:06",
            json!({"protocol": "4.12.0"}),
            "true",
            speaks("4.12.0", caps),
        ),
        (
            "exec:07",
            json!({"protocol": "4.12.0"}),
            "\"acounted\"",
            speaks("4.12.0", caps),
        ),
    ] {
        let strict = match strict {
            "" => String::new(),
            said => format!("strict_cost_caps = {said}\n"),
        };
        std::fs::write(&settings, strict).unwrap();
        let mut said = hello(&home, slot, says);
        said.as_object_mut()
            .unwrap()
            .retain(|_, one| !one.is_null());
        let over = Arc::new(AtomicBool::new(false));
        let is_over = over.clone();
        let going = idle(json!({"state": "running", "run": 1}));
        let done = idle(json!({"run": 1, "ended": {"how": "done", "why": ""}}));
        let answers: Answers = Box::new(move |played, method, params| {
            let as_it_is = if is_over.load(Ordering::SeqCst) {
                &done
            } else {
                &going
            };
            as_it_is(played, method, params)
        });
        let runner = Played::dials(&home, "runner", said, answers).unwrap();
        let at = json!({"workspace": workspace, "slot": slot});
        let sub = client.does("epic.attach", at.clone())["sub"].clone();
        for (state, ended) in [
            ("running", Value::Null),
            ("idle", json!({"how": "done", "why": ""})),
        ] {
            over.store(state == "idle", Ordering::SeqCst);
            let start = json!({"sub": sub, "flow": FETCHED});
            refused(&client.call("epic.start", start), 409, &why);
            if why.starts_with("The host") {
                // It would start an agent there as well.
                let aside = json!({"sub": sub, "runs": "double/m:low"});
                refused(&client.call("epic.aside", aside), 409, &why);
            }
            let status = client.does("hosts.status", at.clone());
            assert_eq!(status["state"], json!(state), "{status}");
            assert_eq!(status["ended"], ended, "{status}");
        }
        for method in ["ask", "stop"] {
            assert!(runner.was_asked(method).is_none(), "it was asked {method}");
        }
        // What the refusal says to run reaches it, whatever its release: `hmz run quit`.
        client.does("epic.quit", json!({"sub": sub}));
        let asked = runner.was_asked("ask").unwrap();
        assert_eq!(asked["said"], json!({"do": "quit"}), "{asked}");
        client.does("epic.detach", json!({"sub": sub}));
    }
}

/// REQ-DAEMON-025: a host that answers nothing is answered for, and is never said to have done
/// what it did not.
#[test]
fn req_daemon_025_a_host_that_does_not_answer() {
    let home = Home::new();
    let says = Box::new(|_: &Played, _: &str, _: &Value| None);
    let said = hello(&home, "", json!({}));
    let runner = Played::dials(&home, "runner", said, says).unwrap();
    let at = json!({"workspace": home.workspace()});
    let asks = |method: &str, params: Value| {
        let mut client = home.client();
        let patient = Some(Duration::from_secs(20));
        client.reader.get_ref().set_read_timeout(patient).unwrap();
        client.call(method, params)
    };
    let (status, detached, running) = std::thread::scope(|scope| {
        let status = scope.spawn(|| asks("hosts.status", at.clone()));
        let detached = scope.spawn(|| asks("hosts.detach", at.clone()));
        let running = asks("hosts.running", json!({}));
        (status.join().unwrap(), detached.join().unwrap(), running)
    });
    let status = &status["result"];
    assert_eq!(status["pid"], json!(std::process::id()));
    assert_eq!(status["attached"], json!(0));
    assert_eq!(status["state"], Value::Null);
    // What the daemon knows of it is said all the same.
    let known = json!({
        "workspace": home.workspace(), "started": "2026-01-02T03:04:05Z", "kind": "host",
        "protocol": PROTOCOL, "slot": "", "flows": [], "calls": [], "pending": [], "clients": [],
    });
    for (key, one) in known.as_object().unwrap() {
        assert_eq!(status[key], *one, "{key}: {status}");
    }
    assert_eq!(detached["error"]["code"], json!(-32603), "{detached}");
    assert_eq!(running["result"], json!({"running": []}));
    runner.hangs_up();
}

/// openrpc.json `Slot`: a bare `chat:` is a new conversation's, where one may be made, and no host
/// there is.
#[test]
fn a_new_conversation_is_no_host_there_is() {
    let home = Home::new();
    for method in ["hosts.status", "hosts.detach", "hosts.stop"] {
        let at = json!({"workspace": home.workspace(), "slot": "chat:"});
        let no = home.client().call(method, at);
        let why = json!({"code": 400, "message": "chat: is not a slot."});
        assert_eq!(no["error"], why, "{method}");
    }
}

/// REQ-DAEMON-026: the clients of a killed runner are told, and its host is no longer held.
#[test]
fn req_daemon_026_a_runner_is_killed() {
    let home = Home::new();
    let mut client = home.client();
    let at = json!({"workspace": home.workspace()});
    let pid = client.does("hosts.open", at.clone())["pid"]
        .as_i64()
        .unwrap();
    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    until(&mut client, &sub, is("live"));
    signals(pid, nix::sys::signal::Signal::SIGKILL);
    let gone = until(&mut client, &sub, is("gone"));
    assert_eq!(gone.last().unwrap()["why"], json!("the host went away"));
    let why = client.call("epic.status", json!({"sub": sub}));
    assert_eq!(why["error"]["code"], json!(410), "{why}");
    waits("its host's going", || {
        client.does("hosts.list", json!({})) == json!({"held": []})
    });
    let again = client.does("hosts.open", at);
    assert_ne!(again["pid"], json!(pid));
}

/// REQ-DAEMON-026, INV-DAEMON-002: what a runner left while no daemon ran is found by the next.
#[test]
fn req_daemon_026_a_runner_ends_while_no_daemon_runs() {
    let mut home = Home::new();
    let mut client = home.client();
    let workspace = home.workspace();
    let slots = [json!(""), json!("exec:0a1b")].map(|slot| {
        let at = json!({"workspace": workspace, "slot": slot});
        client.does("hosts.open", at)["pid"].as_i64().unwrap()
    });
    let runs = |at: usize, slot: &str| json!([slot, slots[at], "running", null]);
    assert_eq!(home.stated(), [runs(0, ""), runs(1, "exec:0a1b")]);
    home.daemon.take();
    let ended = nix::unistd::Pid::from_raw(slots[0] as i32);
    nix::sys::signal::kill(ended, nix::sys::signal::Signal::SIGTERM).unwrap();
    waits("its end", || nix::sys::signal::kill(ended, None).is_err());
    let left = json!(["", slots[0], "ended", 0]);
    assert_eq!(home.stated(), [left, runs(1, "exec:0a1b")]);
    home.restarts();
    let mut client = home.client();
    waits("the other's dialling", || {
        let held = client.does("hosts.list", json!({}))["held"].clone();
        held.as_array().unwrap().len() == 1 && held[0]["pid"] == json!(slots[1])
    });
    waits("its record's removal", || home.records().len() == 1);
}

/// REQ-DAEMON-019: a start is reserved as its starter attaches, once and by nobody else, and let
/// go of with it.
#[test]
fn req_daemon_019_a_start_is_reserved() {
    let home = Home::new();
    let mut client = home.client();
    let workspace = home.workspace();
    let at = |slot: &str, attempt: &str| json!({"workspace": workspace, "slot": slot, "attempt": attempt});
    let pattern = "attempt is 8 to 128 letters, digits, '-' or '_'.";
    for bad in [
        "",
        "seven77",
        "has a space in it",
        "dots.are.none",
        &"x".repeat(129),
    ] {
        refused(&client.call("epic.attach", at("", bad)), 400, pattern);
    }
    let flows = "a start is reserved on a host of flows";
    for slot in ["chat:", "chat:0a1b", "ai:0a1b"] {
        refused(
            &client.call("epic.attach", at(slot, "attempt-1")),
            409,
            flows,
        );
    }
    let elsewhere = "0123456789ab_attempt";
    let why = format!("{elsewhere} names another daemon (0123456789ab).");
    refused(&client.call("epic.attach", at("", elsewhere)), 409, &why);
    let none = client.does("hosts.list", json!({}));
    assert_eq!(none, json!({"held": []}), "no host is opened for a refusal");

    let sub = client.does("epic.attach", at("", "attempt-1"))["sub"].clone();
    let mut other = home.client();
    let starting = "attempt-1 is starting already.";
    refused(
        &other.call("epic.attach", at("", "attempt-1")),
        409,
        starting,
    );
    refused(
        &other.call("epic.attach", at("exec:", "attempt-1")),
        409,
        starting,
    );
    let clients = |client: &mut RpcClient| {
        client.does("hosts.status", json!({"workspace": workspace}))["attached"].clone()
    };
    waits("the refused one's going", || {
        clients(&mut client) == json!(1)
    });

    client.does("epic.detach", json!({"sub": sub}));
    waits("its being let go of", || {
        other
            .call("epic.attach", at("", "attempt-1"))
            .get("result")
            .is_some()
    });
    // A start asked is not reserved any longer, whatever became of it.
    let sub = client.does("epic.attach", at("", "attempt-2"))["sub"].clone();
    let started = client.call("epic.start", json!({"sub": sub}));
    assert!(started.get("error").is_some(), "{started}");
    client.does("epic.attach", at("", "attempt-2"));
}

/// REQ-DAEMON-019: a name another host of the workspace took, or an epic of it says, is no
/// longer to be had, nor is one on a host whose epics are kept elsewhere.
#[test]
fn req_daemon_019_a_start_taken_is_not_reserved() {
    let home = Home::new();
    let workspace = home.workspace();
    let took = idle(json!({"starting": ["attempt-took"], "slot": "exec:0a"}));
    let _took = Played::dials(&home, "runner", hello(&home, "exec:0a", json!({})), took).unwrap();
    let said = |slot: &str, attempt: &str| json!({"workspace": workspace, "slot": slot, "attempt": attempt});
    let mut client = RpcClient::connect(&home.env.sock());
    let patient = Some(Duration::from_secs(20));
    client.reader.get_ref().set_read_timeout(patient).unwrap();
    client.hello();
    let already = "attempt-took was started already.";
    refused(
        &client.call("epic.attach", said("", "attempt-took")),
        409,
        already,
    );
    // One that does not answer stands in nobody's way.
    let mute: Answers = Box::new(|_, _, _| None);
    let mute = Played::dials(&home, "runner", hello(&home, "exec:0b", json!({})), mute).unwrap();
    client.does("epic.attach", said("", "attempt-free"));
    mute.hangs_up();
    waits("its going", || {
        let held = client.does("hosts.list", json!({}))["held"].clone();
        held.as_array().unwrap().len() == 2
    });

    let another = "This host's runner keeps its epics in another store, or says not where: stop \
                   the host, and start the epic again.";
    // One that says nothing of where, as this one keeps no record.
    refused(
        &client.call("epic.attach", said("exec:0a", "attempt-here")),
        409,
        another,
    );

    let key: String = workspace
        .chars()
        .map(|one| {
            if one.is_ascii_alphanumeric() {
                one
            } else {
                '-'
            }
        })
        .collect();
    let epics = home.env.data.join("hmz/epics").join(key);
    for (name, named, where_) in [
        ("one", "attempt-made", workspace.as_str()),
        ("two", "attempt-moved", "/somewhere/else"),
        (".three", "attempt-making", workspace.as_str()),
    ] {
        let at = epics.join(name);
        std::fs::create_dir_all(&at).unwrap();
        let began = json!({"event": "began", "workspace": where_, "attempt": named});
        std::fs::write(at.join("epic.jsonl"), format!("{began}\n")).unwrap();
    }
    let made = "attempt-made was started already.";
    refused(
        &client.call("epic.attach", said("", "attempt-made")),
        409,
        made,
    );
    client.does("epic.attach", said("", "attempt-moved"));
    client.does("epic.attach", said("", "attempt-making"));

    let at = home.records().pop().unwrap();
    let mut record: Map<String, Value> =
        serde_json::from_slice(&std::fs::read(&at).unwrap()).unwrap();
    let mut says = |data: Value| {
        record.insert("data".into(), data);
        Value::Object(record.clone()).to_string()
    };
    for written in [
        says(json!("/another/store")),
        says(json!("relative")),
        says(Value::Null),
        "not a record".to_owned(),
    ] {
        std::fs::write(&at, written).unwrap();
        refused(
            &client.call("epic.attach", said("", "attempt-last")),
            409,
            another,
        );
    }
    // This store is this store, whichever way there it is said by.
    let spelt = home.env.tmp.path().join("spelt");
    std::os::unix::fs::symlink(home.env.data.join("hmz"), &spelt).unwrap();
    std::fs::write(&at, says(json!(spelt))).unwrap();
    client.does("epic.attach", said("", "attempt-last"));
}

/// REQ-DAEMON-019: a start is handed to its host under the name its frontend reserved, by its
/// first start alone; a chat's host is given none.
#[test]
fn req_daemon_019_a_start_is_handed_to_its_host() {
    let home = Home::new();
    let workspace = home.workspace();
    let slot = "exec:0a";
    let runner = hello(&home, slot, json!({}));
    let runner = Played::dials(&home, "runner", runner, idle(json!({}))).unwrap();
    // Where it keeps its epics, which its record says: the same store as the daemon's.
    let key = sha2::Sha256::digest(format!("{workspace}\0{slot}"));
    let key: String = key.iter().take(8).map(|one| format!("{one:02x}")).collect();
    let hosts = home.env.runtime().join("hmz/hosts");
    std::fs::create_dir_all(&hosts).unwrap();
    // Locked before it is there, as a runner's is for as long as it runs: one that nobody holds is
    // a dead runner's, which the daemon removes as it starts.
    let held = std::fs::File::create(hosts.join(format!("{key}.json.lock"))).unwrap();
    held.lock().unwrap();
    let record = json!({"data": home.env.data.join("hmz"), "workspace": workspace, "slot": slot});
    std::fs::write(hosts.join(format!("{key}.json")), record.to_string()).unwrap();

    let mut client = home.client();
    let at = json!({"workspace": workspace, "slot": slot, "attempt": "attempt-mine"});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = json!({"sub": sub, "flow": FETCHED, "task": "do it"});
    let answer = client.does("epic.start", start.clone());
    let asked = runner.was_asked("ask").unwrap();
    assert_eq!(asked["said"]["do"], json!("start"));
    assert_eq!(asked["said"]["attempt"], json!("attempt-mine"));
    assert_eq!(asked["said"]["flow"], json!(FETCHED));
    assert_eq!(asked["said"]["task"], json!("do it"));
    assert_eq!(answer["run"], json!(1));
    assert_eq!(answer["attempt"], json!("played-start"), "as its host says");
    assert_eq!(answer["slot"], json!(slot));
    assert_eq!(answer["workspace"], json!(workspace));
    // The next is one of its host's own naming.
    runner.asked.lock().unwrap().clear();
    client.does("epic.start", start);
    let asked = runner.was_asked("ask").unwrap();
    assert_eq!(asked["said"].get("attempt"), None);

    let chat = json!({"workspace": workspace, "slot": "chat:"});
    let sub = client.does("epic.attach", chat)["sub"].clone();
    let why = "a chat is started with chat.start";
    refused(
        &client.call("epic.start", json!({"sub": sub, "flow": "x"})),
        409,
        why,
    );
}

/// REQ-DAEMON-019: claims and away are the host's: each change is told everybody, one claim goes
/// with its client, and away outlives it.
#[test]
fn req_daemon_019_claims_and_away() {
    let home = Home::new();
    let at = json!({"workspace": home.workspace()});
    let (mut one, mut two) = (home.client(), home.client());
    let first = one.does("epic.attach", at.clone());
    let sub = first["sub"].clone();
    until(&mut one, &sub, is("live"));
    let second = two.does("epic.attach", at.clone())["sub"].clone();
    until(&mut two, &second, is("live"));

    let role = |sub: &Value, more: Value| {
        let mut said = json!({"sub": sub, "role": "coder"});
        for (key, one) in more.as_object().unwrap() {
            said[key] = one.clone();
        }
        said
    };
    one.does("epic.claim", role(&sub, json!({})));
    let said = until(&mut two, &second, is("claims"));
    let claims = json!({"coder": first["client"]});
    assert_eq!(said.last().unwrap()["claims"], claims);
    let why = two.call("epic.claim", role(&second, json!({})));
    assert_eq!(why["error"]["code"], json!(409), "{why}");
    let why = two.call("epic.afk", role(&second, json!({"on": true})));
    assert_eq!(why["error"]["code"], json!(409), "{why}");
    one.does("epic.afk", role(&sub, json!({"on": true})));
    let said = until(&mut two, &second, is("away"));
    assert_eq!(said.last().unwrap()["of"], json!({"coder": true}));

    one.does("epic.detach", json!({"sub": sub}));
    let said = until(&mut two, &second, is("claims"));
    assert_eq!(said.last().unwrap()["claims"], json!({}));
    let mut late = home.client();
    let third = late.does("epic.attach", at)["sub"].clone();
    let said = until(&mut late, &third, is("live"));
    let away = said.iter().find(|one| one["type"] == "away").unwrap();
    assert_eq!(away["of"], json!({"coder": true}), "{away}");
    let none = late.call("epic.face", json!({"sub": third, "hash": "abc"}));
    refused(&none, 404, "no face abc");
    let none = "no flow is running, so there is nothing to stop";
    refused(&late.call("epic.stop", json!({"sub": third})), 409, none);
    refused(&late.call("epic.force", json!({"sub": third})), 409, none);
}

/// openrpc.json, `epic.face`: a face is answered with its html and its title, as whoever holds the
/// epic has them.
#[test]
fn a_face_is_read_of_whoever_holds_the_epic() {
    let home = Home::new();
    let hash = "ab".repeat(32);
    let known = hash.clone();
    let others = idle(json!({}));
    let runner = Played::dials(
        &home,
        "runner",
        hello(&home, "", json!({})),
        Box::new(move |played, method, params| {
            if method != "ask" {
                return others(played, method, params);
            }
            let asked = json!({"do": "face", "hash": known});
            assert_eq!(params["said"], asked);
            Some(json!({"ok": true, "html": "<p>pick</p>", "title": "Pick"}))
        }),
    )
    .unwrap();
    let mut client = home.client();
    let at = json!({"workspace": home.workspace()});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let face = client.does("epic.face", json!({"sub": sub, "hash": hash}));
    assert_eq!(
        (&face["html"], &face["title"]),
        (&json!("<p>pick</p>"), &json!("Pick"))
    );
    assert!(runner.was_asked("ask").is_some());
}

/// REQ-DAEMON-019: who asked for figures is told them as they change, and nobody else is.
#[test]
fn req_daemon_019_figures_are_told_who_asked() {
    let home = Home::new();
    let tags: Arc<Mutex<Vec<Value>>> = Arc::default();
    let kept = tags.clone();
    let runner = Played::dials(
        &home,
        "runner",
        hello(&home, "", json!({})),
        Box::new(move |played, method, params| {
            if method == "attach" {
                kept.lock().unwrap().push(params["tag"].clone());
                played.tells(
                    &params["tag"],
                    json!({"type": "live", "seq": 0, "elided": 0}),
                );
                return Some(json!({"client": params["name"]}));
            }
            Some(json!({}))
        }),
    )
    .unwrap();
    let mut client = home.client();
    let at = json!({"workspace": home.workspace(), "figures": true});
    let sub = client.does("epic.attach", at)["sub"].clone();
    until(&mut client, &sub, is("live"));
    let mut plain = home.client();
    let without = plain.does("epic.attach", json!({"workspace": home.workspace()}));
    let mono = monotonic();
    let event = |kind: &str, tokens: Value, spent: Value| {
        json!({
            "type": "event", "run": 1, "key": "coder/1", "session": "coder/1", "agent": "coder",
            "cli": "double", "model": "m", "ident": "", "kind": kind, "text": "", "whose": "",
            "tokens": tokens, "spent": spent, "cost": 0, "money": "", "at": 0, "mono": mono,
        })
    };
    let records = [
        json!({"type": "started", "run": 1, "kind": "flow", "flow": "f", "task": "", "by": "t",
               "client": "c1", "budget": null, "began": mono - 60.0, "at": 0}),
        json!({"type": "opened", "run": 1, "role": "coder", "key": "coder/1", "agent": "coder",
               "cli": "double", "model": "m", "counts": ["input", "output"], "forks": false,
               "person": false, "kept": "", "env": null, "harness": "", "mono": mono, "wall": 0}),
        event("begins", json!({}), json!({})),
        event(
            "text",
            json!({"m": 1500}),
            json!({"input": 1000, "output": 500}),
        ),
    ];
    for tag in tags.lock().unwrap().iter() {
        for (seq, one) in records.iter().enumerate() {
            let mut one = one.clone();
            one["seq"] = json!(seq + 1);
            runner.tells(tag, one);
        }
    }
    let spent = |one: &Value| {
        one["type"] == "figures"
            && one["spending"]
                .as_array()
                .is_some_and(|one| !one.is_empty())
    };
    let said = until(&mut client, &sub, spent);
    let said = said.last().unwrap();
    assert_eq!(said["run"], json!(1));
    assert_eq!(said["ended"], json!(false));
    assert_eq!(said["agents"][0]["name"], json!("coder"));
    assert_eq!(said["agents"][0]["working"], json!(true));
    assert_eq!(said["sessions"][0]["name"], json!("coder/1"));
    assert_eq!(said["agents"][0]["tokens"], json!("1.5k"));
    assert_eq!(said["spending"][0]["tokens"], json!(1500));
    assert_eq!(said["spending"][0]["dollars"], Value::Null);
    assert_eq!(said["tally"][0], json!("input 1.0k · output 500"));
    assert!(said["elapsed"].as_f64().unwrap() >= 60.0, "{said}");
    let heard = until(&mut plain, &without["sub"], |one| one["seq"] == json!(4));
    assert!(heard.iter().all(|one| one["type"] != "figures"));
}

/// REQ-DAEMON-025: a daemon whose program was replaced, as an upgrade does, goes on starting
/// runners, which are of its own release. On Linux alone what runs can be started again once no
/// path leads to it: a Mac starts what stands in its place.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_025_a_replaced_program_starts_runners() {
    let env = IsolatedEnv::new();
    let program = env.tmp.path().join("hmz-daemon");
    std::fs::copy(common::daemon_bin(), &program).unwrap();
    let mut command = std::process::Command::new(&program);
    let set = env.cmd();
    command.envs(set.get_envs().filter_map(|(name, to)| Some((name, to?))));
    let daemon = Some(env.spawns(command));
    let home = Home { daemon, env };
    for replaced in [false, true] {
        let _ = std::fs::remove_file(&program);
        if replaced {
            std::fs::write(&program, "no program").unwrap();
        }
        let slot = format!("exec:{}", u8::from(replaced));
        let given = json!({"workspace": home.workspace(), "slot": slot});
        let said = home.client().call("hosts.open", given);
        assert!(said["result"]["pid"].is_number(), "{said}");
    }
}

/// REQ-DAEMON-025: a runner is told the temporary directory its daemon found, where others look
/// for this machine's files.
#[test]
fn req_daemon_025_a_runner_has_the_temporary_directory_of_its_daemon() {
    let env = IsolatedEnv::new();
    let temporary = env.tmp.path().join("temporary");
    std::fs::create_dir(&temporary).unwrap();
    let mut command = env.cmd();
    command.env("TMPDIR", "nowhere").env("TEMP", &temporary);
    let daemon = Some(env.spawns(command));
    let home = Home { daemon, env };
    let given = json!({"workspace": home.workspace(), "slot": ""});
    let pid = home.client().does("hosts.open", given)["pid"].clone();
    let environ = common::processes::environ(pid.as_i64().unwrap() as i32);
    let said = environ.iter().find(|one| one.starts_with("TMPDIR="));
    assert_eq!(said, Some(&format!("TMPDIR={}", temporary.display())));
}

/// What figures say was spent on each of `models` models, once they say so: of a run whose one
/// turn still goes, and whose session's log has these rows, by the prices this machine keeps.
fn figured(prices: Value, rows: &[Value], models: usize) -> Value {
    let home = Home::new();
    let mut client = home.client();
    client.does(
        "harnessdrivers.install",
        json!({"source": double("traces")}),
    );
    let list = json!({
        "source": "", "etag": "", "fetched": 0, "date": "2026-09-01", "models": prices,
    });
    let at = home.env.runtime().join("hmz/prices.json");
    std::fs::write(at, list.to_string()).unwrap();
    let epic = home.env.data.join("hmz/epics/-somewhere/one");
    let kept = epic.join("sessions/logged");
    std::fs::create_dir_all(kept.join("rows")).unwrap();
    let rows: String = rows.iter().map(|one| format!("{one}\n")).collect();
    std::fs::write(kept.join("rows/s1.jsonl"), rows).unwrap();

    let tags: Arc<Mutex<Vec<Value>>> = Arc::default();
    let tagged = tags.clone();
    let runner = Played::dials(
        &home,
        "runner",
        hello(&home, "", json!({})),
        Box::new(move |played, method, params| {
            if method == "attach" {
                tagged.lock().unwrap().push(params["tag"].clone());
                let live = json!({"type": "live", "seq": 0, "elided": 0});
                played.tells(&params["tag"], live);
                return Some(json!({"client": params["name"]}));
            }
            Some(json!({}))
        }),
    )
    .unwrap();
    let at = json!({"workspace": home.workspace(), "figures": true});
    let sub = client.does("epic.attach", at)["sub"].clone();
    until(&mut client, &sub, is("live"));
    let mono = monotonic();
    let records = [
        json!({"type": "started", "run": 1, "kind": "flow", "flow": "f", "task": "", "by": "t",
               "client": "c1", "budget": null, "began": mono - 60.0, "at": 0}),
        json!({"type": "opened", "run": 1, "role": "coder", "key": "coder/1", "agent": "coder",
               "cli": "logged", "model": "m", "counts": ["input", "output"], "forks": false,
               "person": false, "kept": kept, "env": null, "harness": "", "mono": mono, "wall": 0}),
        json!({"type": "event", "run": 1, "key": "coder/1", "session": "coder/1", "agent": "coder",
               "cli": "logged", "model": "m", "ident": "s1", "kind": "begins", "text": "",
               "whose": "", "tokens": {}, "spent": {}, "cost": 0, "money": "", "at": 0,
               "mono": mono}),
    ];
    let tag = tags.lock().unwrap()[0].clone();
    for (seq, mut one) in records.into_iter().enumerate() {
        one["seq"] = json!(seq + 1);
        runner.tells(&tag, one);
    }
    // Figures change each second, so that what they never come to is waited for no longer.
    let over = Instant::now() + Duration::from_secs(30);
    let said = until(&mut client, &sub, |one| {
        assert!(Instant::now() < over, "the logs are not counted: {one}");
        let spending = one["spending"].as_array();
        one["type"] == "figures" && spending.is_some_and(|one| one.len() == models)
    });
    said.last().unwrap().clone()
}

/// What figures say of one model: its tokens, dollars and money.
fn spent_on(said: &Value, at: usize) -> [Value; 4] {
    ["model", "tokens", "dollars", "money"].map(|name| said["spending"][at][name].clone())
}

/// REQ-DAEMON-019: figures count what the logs of a run's sessions say was spent while a turn
/// still goes, whichever model it went on, and price it by the list this machine keeps.
#[test]
fn req_daemon_019_figures_are_read_of_the_logs_and_priced() {
    let rates = json!({"input": 100, "output": 1000, "cache_read": 10, "cache_write": 125});
    let row = |model: Value, request: &str| {
        json!({
            "model": model, "tokens": 1500, "kinds": {"input": 1000, "output": 500},
            "request": request, "written": null, "hour": 0, "tier": "",
        })
    };
    let rows = [
        row(Value::Null, "r1"),
        row(json!("m"), "r2"),
        row(json!("unlisted"), "r3"),
    ];
    let prices = json!({"m": {"provider": "p", "name": "M", "per_million": rates}});
    let said = figured(prices, &rows, 2);
    assert_eq!(said["agents"][0]["working"], json!(true), "{said}");
    // 2000 tokens in at $100 a million, and 1000 out at $1000.
    let listed = [json!("m"), json!(3000), json!(1.2), json!("$1.20")];
    assert_eq!(spent_on(&said, 0), listed);
    let unlisted = [json!("unlisted"), json!(1500), Value::Null, json!("")];
    assert_eq!(spent_on(&said, 1), unlisted);
    let tally = said["tally"][1].as_str().unwrap();
    assert!(tally.starts_with("$1.20+ \u{b7} "), "{said}");
}

/// REQ-DAEMON-019: figures price a request past a long-context line at that line's rates, a cache
/// write kept for an hour at its own, and a request served fast at what that costs.
#[test]
fn req_daemon_019_figures_price_each_request_as_it_was_served() {
    let rates = json!({"input": 100, "output": 1000, "cache_read": 10, "cache_write": 125,
                       "cache_write_1h": 200});
    let past = json!({"input": 200, "output": 1500, "cache_read": 20, "cache_write": 250});
    let listed =
        |tiers: Value| json!({"provider": "p", "name": "", "per_million": rates, "tiers": tiers});
    let prices = json!({
        "m": listed(json!({"200000": past})),
        "claude-opus-5": listed(json!({})),
        "free": {"provider": "p", "name": "", "per_million": {"input": 0, "output": 0}},
    });
    let row = |model: &str, request: &str, kinds: Value, hour: u64, tier: &str| {
        let tokens = kinds.as_object().unwrap().values();
        let tokens: u64 = tokens.map(|one| one.as_u64().unwrap()).sum();
        json!({"model": model, "tokens": tokens, "kinds": kinds, "request": request,
               "written": null, "hour": hour, "tier": tier})
    };
    let long = json!({"input": 150_000, "cache_read": 100_000, "output": 1000});
    let hourly = json!({"input": 1000, "cache_write": 1000, "output": 100});
    let fast = json!({"input": 1000, "output": 500});
    let free = json!({"input": 70, "output": 7});
    let rows = [
        row("m", "r1", long, 0, ""),
        row("m", "r2", hourly, 400, ""),
        row("claude-opus-5", "r3", fast, 0, "fast"),
        row("free", "r4", free, 0, ""),
    ];
    let said = figured(prices, &rows, 3);
    // 30 + 2 + 1.5 past the line, and 0.1 + 0.075 + 0.08 + 0.1 before it.
    let near = |at: usize, dollars: f64| {
        let said = said["spending"][at]["dollars"].as_f64().unwrap();
        assert!((said - dollars).abs() < 1e-9, "{said} is not {dollars}");
    };
    assert_eq!(said["spending"][0]["tokens"], json!(253_100));
    near(0, 33.855);
    // Twice the 0.1 + 0.5 it costs as it is served otherwise.
    near(1, 1.2);
    // Listed as free, which is a price: the sum is the whole of it, and no floor.
    let free = [json!("free"), json!(77), json!(0.0), json!("$0.00")];
    assert_eq!(spent_on(&said, 2), free);
    let bill = said["tally"][1].as_str().unwrap();
    assert!(bill.starts_with("$35.06") && !bill.contains('+'), "{said}");
}

/// A home whose workspace is a repository, with a run in it going that nothing works in, and how
/// to ask to rewind it.
struct Rewound {
    home: Home,
    client: RpcClient,
    asks: Value,
}

impl Rewound {
    fn new() -> Self {
        let home = Home::with_double();
        let work = &home.env.workspace;
        for args in [
            &["init", "-q"][..],
            &[
                "-c",
                "user.name=A",
                "-c",
                "user.email=a@example.com",
                "commit",
                "-qm",
                "a",
                "--allow-empty",
            ],
        ] {
            let mut git = std::process::Command::new("git");
            let ran = git.args(args).current_dir(work).status();
            assert!(ran.unwrap().success(), "{args:?}");
        }
        let mut client = home.client();
        let at = json!({"workspace": home.workspace()});
        let sub = client.does("epic.attach", at)["sub"].clone();
        let given = common::flows::tasked(&home.env, &sub, "wait");
        client.does("epic.start", given);
        common::flows::waits(&home.env);
        let envs = until(&mut client, &sub, |one| {
            one["type"] == "envs" && one["envs"].as_array().is_some_and(|some| !some.is_empty())
        });
        let env = envs.last().unwrap()["envs"][0]["id"].clone();
        let asks = json!({"sub": sub, "env": env, "ref": "HEAD"});
        Self { home, client, asks }
    }

    fn asks(&mut self) -> Value {
        let patient = Some(Duration::from_secs(20));
        self.client
            .reader
            .get_ref()
            .set_read_timeout(patient)
            .unwrap();
        self.client.call("env.git.rewind", self.asks.clone())
    }
}

/// REQ-DAEMON-034: another host has its turns wait for a rewind, and is let go on after; and one
/// that does not say whether a turn of its is open there counts as one that has.
#[test]
fn req_daemon_034_every_other_host_is_asked_before_a_rewind() {
    let mut rewound = Rewound::new();
    let workspace = rewound.home.workspace();
    let pid = std::process::id();
    assert_eq!(rewound.asks()["result"], json!({}));

    let working = Arc::new(Mutex::new(json!([])));
    let says = working.clone();
    let idles = idle(json!({}));
    let answers: Answers = Box::new(move |played, method, params| match method {
        "hold" => Some(json!({ "working": *says.lock().unwrap() })),
        _ => idles(played, method, params),
    });
    let said = hello(&rewound.home, "exec:01", json!({}));
    let runner = Played::dials(&rewound.home, "runner", said, answers).unwrap();
    assert_eq!(rewound.asks()["result"], json!({}));
    let held = runner.was_asked("hold").unwrap();
    assert_eq!(
        held["on"],
        json!({"driver": "local", "provider": "", "target": null})
    );
    waits("the host let go on", || {
        runner.was_asked("unhold").is_some()
    });
    assert_eq!(runner.was_asked("unhold").unwrap()["hold"], held["hold"]);

    *working.lock().unwrap() = json!([{"role": "scribe", "workdir": workspace}]);
    let why = "scribe is working here; stop it first";
    refused(&rewound.asks(), 409, why);
    *working.lock().unwrap() = json!([{"role": "scribe", "workdir": "/"}]);
    assert_eq!(rewound.asks()["result"], json!({}));
    runner.hangs_up();

    // One that does not answer.
    let said = hello(&rewound.home, "exec:02", json!({}));
    let runner = Played::dials(&rewound.home, "runner", said, Box::new(|_, _, _| None)).unwrap();
    let why = format!(
        "The host of {workspace} (pid {pid}) does not answer, so whether a turn of its is open \
         here is not known, and nothing is rewound."
    );
    refused(&rewound.asks(), 409, &why);
    waits("the host let go on", || {
        runner.was_asked("unhold").is_some()
    });
    runner.hangs_up();
}

/// REQ-DAEMON-034: a host of an earlier release, which cannot say where its turns are, counts as
/// one with a turn open there for as long as it runs something.
#[test]
fn req_daemon_034_an_earlier_host_counts_while_it_runs_something() {
    let mut rewound = Rewound::new();
    for (n, status, is_working) in [
        (1, json!({}), false),
        (2, json!({"state": "running"}), true),
        (3, json!({"state": "stopping"}), true),
        (4, json!({"state": "running", "turn": "running"}), true),
        (5, json!({"state": "running", "turn": "done"}), false),
    ] {
        let stream = UnixStream::connect(rewound.home.env.sock()).unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let mut writer = stream.try_clone().unwrap();
        let mut says = move |said: Value| {
            let _ = writer.write_all(format!("{said}\n").as_bytes());
        };
        let client = json!({"protocol": PROTOCOL, "client": {"name": "old", "kind": "runner"}});
        let slot = format!("exec:0{n}");
        let own = hello(&rewound.home, &slot, json!({"version": "0.0.1"}));
        for (id, method, params) in [(1, "session.hello", client), (2, "runners.hello", own)] {
            says(json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
            let mut line = String::new();
            reader.read_line(&mut line).unwrap();
            assert!(!line.contains("\"error\""), "{line}");
        }
        let plays = std::thread::spawn(move || {
            for line in reader.lines() {
                let Ok(line) = line else { return };
                let said: Value = serde_json::from_str(&line).unwrap();
                let Some(id) = said.get("id").filter(|_| said["method"].is_string()) else {
                    continue;
                };
                let mut answer = json!({"jsonrpc": "2.0", "id": id});
                if said["method"] == "status" {
                    answer["result"] = json!({"state": "idle"});
                    for (key, one) in status.as_object().unwrap() {
                        answer["result"][key] = one.clone();
                    }
                } else {
                    let why = json!({"code": -32601, "message": "There is no such method."});
                    answer["error"] = why;
                }
                says(answer);
            }
        });
        if is_working {
            let why = format!(
                "The host of {} (pid {}) runs an earlier release of hmz, which cannot tell \
                 whether a turn of its is open here; rewind once what it runs has ended.",
                rewound.home.workspace(),
                std::process::id()
            );
            refused(&rewound.asks(), 409, &why);
        } else {
            assert_eq!(rewound.asks()["result"], json!({}), "{n}");
        }
        stream.shutdown(std::net::Shutdown::Both).unwrap();
        plays.join().unwrap();
    }
}
