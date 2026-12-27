//! Black-box tests of a chat, from `chat.start` to its record, over a harness driver of format 1.

mod common;

use std::io::Read;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// A home with the double installed, and a daemon in it. What it started ends with it.
struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        // A conversation of its own titles a chat, whose prompt would be among those heard.
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), "[chat]\ntitles = false\n").unwrap();
        let daemon = Some(env.spawn_foreground());
        let home = Self { daemon, env };
        let source = double("harness");
        home.client()
            .does("harnessdrivers.install", json!({ "source": source }));
        home
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn workspace(&self) -> String {
        self.env.workspace.to_string_lossy().into_owned()
    }

    /// Everything the double's processes were told, in order.
    fn heard(&self) -> Vec<Value> {
        let at = self.env.data.join("hmz/harnessdrivers/double/heard.jsonl");
        lines(&at)
    }

    fn record(&self, chat: &str) -> PathBuf {
        let chats = self.env.data.join("hmz/chats");
        let mut under = std::fs::read_dir(chats).unwrap().flatten();
        let found = under.find_map(|one| Some(one.path().join(chat)).filter(|one| one.is_dir()));
        found.expect("the chat is recorded")
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        let hosts = self.env.runtime().join("hmz/hosts");
        for one in std::fs::read_dir(hosts).into_iter().flatten().flatten() {
            if one.path().extension().is_none_or(|kind| kind != "json") {
                continue;
            }
            let said = std::fs::read_to_string(one.path()).unwrap_or_default();
            let said: Value = serde_json::from_str(&said).unwrap_or_default();
            if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
                let pid = nix::unistd::Pid::from_raw(pid as i32);
                let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
        self.daemon.take();
    }
}

fn lines(at: &std::path::Path) -> Vec<Value> {
    let said = std::fs::read_to_string(at).unwrap();
    said.lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect()
}

/// A chat started, and followed from its beginning.
struct Chat {
    client: RpcClient,
    workspace: String,
    slot: String,
    chat: String,
    sub: String,
    /// Every message of the subscription so far.
    seen: Vec<Value>,
}

impl Chat {
    fn start(home: &Home, task: &str) -> Self {
        let mut client = home.client();
        let workspace = home.workspace();
        let given = json!({"workspace": workspace, "agent": "double/m:high", "task": task});
        let started = client.does("chat.start", given);
        let slot = started["slot"].as_str().unwrap().to_owned();
        assert!(slot.starts_with("chat:") && slot.len() > 5, "{slot}");
        let chat = started["chat"].as_str().unwrap().to_owned();
        let mut chat = Self {
            client,
            workspace,
            slot,
            chat,
            sub: String::new(),
            seen: Vec::new(),
        };
        chat.attach(json!({}));
        chat
    }

    fn attach(&mut self, more: Value) {
        let mut given = json!({"workspace": self.workspace, "slot": self.slot});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        let attached = self.client.does("epic.attach", given);
        self.sub = attached["sub"].as_str().unwrap().to_owned();
    }

    /// Waits for a message, reading past every other: for long, as the machine may be busy with
    /// everything that is tested beside this.
    fn until(&mut self, what: &str, is: impl Fn(&Value) -> bool) -> Value {
        let until = Instant::now() + Duration::from_secs(60);
        while Instant::now() < until {
            let Some(said) = self.client.next() else {
                break;
            };
            assert_eq!(said["method"], json!("epic.event"), "{said}");
            if said["params"]["sub"] != json!(self.sub) {
                continue;
            }
            let said = said["params"]["message"].clone();
            self.seen.push(said.clone());
            if is(&said) {
                return said;
            }
        }
        let seen: Vec<String> = self.seen.iter().map(Value::to_string).collect();
        panic!("no {what} came:\n{}", seen.join("\n"));
    }

    /// Waits for something the assistant said of a kind.
    fn hears(&mut self, kind: &str) -> Value {
        self.until(kind, |one| one["type"] == "event" && one["kind"] == kind)
    }

    fn between(&mut self) {
        self.until("wait for the next line", |one| {
            one["type"] == "asked" && one["mode"] == "listen"
        });
    }

    /// Waits until so many of its sessions are said to be working, and answers which.
    fn working(&mut self, many: usize) -> Value {
        let is = |one: &Value| {
            one["working"]
                .as_array()
                .is_some_and(|all| all.len() == many)
        };
        let said = |one: &&Value| one["type"] == "sessions";
        let last = self.seen.iter().rfind(said).filter(|one| is(one)).cloned();
        let last =
            last.unwrap_or_else(|| self.until("sessions working", |one| said(&one) && is(one)));
        last["working"].clone()
    }

    fn slot(&self) -> Value {
        json!({"workspace": self.workspace, "slot": self.slot})
    }

    fn say(&mut self, text: &str) {
        let mut given = self.slot();
        given["text"] = json!(text);
        self.client.does("chat.say", given);
    }
}

/// REQ-DAEMON-016, REQ-DAEMON-025: a chat's turns are taken by its driver's process, everything
/// it says reaches whoever is attached, and its record says all of it.
#[test]
fn req_daemon_016_a_chat_from_start_to_end() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo hello");
    assert_eq!(chat.hears("begins")["text"], json!("echo hello"));
    assert_eq!(chat.hears("text")["text"], json!("hello"));
    let result = chat.hears("result");
    assert_eq!(result["text"], json!("hello"), "{result}");
    assert_eq!(result["spent"], json!({"input": 10.0, "output": 3.0}));
    chat.hears("ends");
    chat.between();

    let given = chat.slot();
    let commands = chat.client.does("chat.commands", given);
    assert_eq!(commands["entries"][0]["name"], json!("echo"), "{commands}");
    assert_eq!(commands["listed"], json!(true));

    chat.say("echo again");
    assert_eq!(chat.hears("result")["text"], json!("again"));
    chat.between();
    chat.say("");
    let ended = chat.until("end", |one| one["type"] == "ended");
    assert_eq!(
        (&ended["how"], &ended["why"]),
        (&json!("stopped"), &json!(""))
    );

    let kinds = |all: &[Value]| -> Vec<String> {
        let kinds = all.iter().filter_map(|one| one["type"].as_str());
        kinds.map(str::to_owned).collect()
    };
    assert_eq!(kinds(&chat.seen)[0], "welcome");
    let seqs: Vec<u64> = chat
        .seen
        .iter()
        .filter_map(|one| one["seq"].as_u64())
        .collect();
    assert!(seqs.is_sorted(), "{seqs:?}");

    let record = home.record(&chat.chat);
    let written = lines(&record.join("chat.jsonl"));
    let events: Vec<_> = written
        .iter()
        .map(|one| one["event"].as_str().unwrap())
        .collect();
    assert_eq!(events[0], "began");
    assert!(events.contains(&"opened"), "{events:?}");
    assert_eq!(
        events[events.len() - 2..],
        ["usage", "ended"],
        "{written:#?}"
    );

    let heard = home.heard();
    assert_eq!(heard[0]["method"], json!("driver.hello"));
    assert_eq!(heard[0]["params"]["plugin"]["format"], json!("1"));
    // One conversation, allowed the web, given no skill, and carrying none on.
    let opened: Vec<_> = heard
        .iter()
        .filter(|one| one["method"] == "session.open")
        .collect();
    assert_eq!(opened.len(), 1);
    let opened = &opened[0]["params"];
    assert_eq!(
        opened["permission"],
        json!({"preset": "workspace-write", "network": true})
    );
    assert_eq!(opened["skills"], json!([]));
    assert_eq!(opened["hooks"], json!(["ask_user"]));
    assert!(opened["carry_on"].is_null() && opened["fork_of"].is_null());
    let turns = heard.iter().filter(|one| one["method"] == "turn.start");
    let prompts: Vec<_> = turns.map(|one| &one["params"]["prompt"]).collect();
    assert_eq!(prompts, [&json!("echo hello"), &json!("echo again")]);
}

/// REQ-DAEMON-001: the flows a workspace offers are among what a chat may be told to do, by the
/// names they are run by, whether or not each can be loaded.
#[test]
fn req_daemon_001_the_flows_on_offer_are_commands_of_a_chat() {
    let home = Home::new();
    for (at, about) in [
        (home.env.workspace.join(".hmz/flows/own"), "the workspace's"),
        (home.env.data.join("hmz/flows/mine"), "the user's"),
    ] {
        std::fs::create_dir_all(&at).unwrap();
        let id = at.file_name().unwrap().to_str().unwrap();
        let said = format!(
            "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"{id}\"\n\
             description = \"{about}\"\n[entries.main]\nfunction = \"__init__:main\"\n"
        );
        std::fs::write(at.join("hmz.toml"), said).unwrap();
    }
    let mut chat = Chat::start(&home, "echo hello");
    chat.between();
    let given = chat.slot();
    let commands = chat.client.does("chat.commands", given);
    let entries = commands["entries"].as_array().unwrap().iter();
    let flows: Vec<&Value> = entries.filter(|one| one["source"] == "flow").collect();
    let entry = |name: &str, about: &str| json!({"sigil": "$", "name": name, "about": about, "how": "", "source": "flow"});
    assert_eq!(
        flows,
        [
            &entry("@local/own", "the workspace's"),
            &entry("@user/mine", "the user's"),
        ]
    );
}

/// REQ-DAEMON-031: what the assistant asks mid-turn is put to whoever is attached, and the next
/// line said to the chat answers it.
#[test]
fn req_daemon_031_a_question_of_a_chat_is_answered() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "ask Which?|red|blue");
    let asked = chat.until("question", |one| one["type"] == "asked");
    assert_eq!(asked["text"], json!("Which?"), "{asked}");
    assert_eq!(asked["options"], json!(["red", "blue"]), "{asked}");
    // A chat's every line is said to it, answers too.
    let answer = json!({"sub": chat.sub, "question": asked["question"], "text": "blue"});
    let elsewhere = chat.client.call("epic.answer", answer);
    assert_eq!(elsewhere["error"]["code"], json!(409), "{elsewhere}");
    chat.say("blue");
    assert_eq!(chat.hears("result")["text"], json!("answered blue"));
}

/// REQ-DAEMON-031: what the assistant asked goes with the turn it asked in: once that is stopped
/// nobody is left to answer, and the next line said starts a turn.
#[test]
fn req_daemon_031_a_question_goes_with_its_turn() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "ask Which?|red|blue");
    let asked = chat.until("question", |one| one["type"] == "asked");
    let given = chat.slot();
    chat.client.does("chat.stop", given);
    let back = chat.until("question taken back", |one| one["type"] == "withdrawn");
    assert_eq!(back["question"], asked["question"], "{back}");
    assert_eq!(back["why"], json!("over"), "{back}");
    chat.between();
    chat.say("echo on with it");
    assert_eq!(chat.hears("result")["text"], json!("on with it"));
}

/// REQ-DAEMON-032: a line said during a turn is given to it where its harness takes lines, and a
/// turn stopped leaves the chat between turns.
#[test]
fn req_daemon_032_a_turn_is_steered_and_stopped() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    let said = chat.hears("text");
    assert_eq!(chat.working(1), json!([said["key"]]));
    chat.say("a word");
    assert_eq!(chat.hears("result")["text"], json!("heard a word"));
    chat.between();
    chat.working(0);
    let given = chat.slot();
    let nothing = chat.client.call("chat.stop", given.clone());
    assert_eq!(nothing["error"]["code"], json!(409), "{nothing}");

    chat.say("wait");
    chat.hears("text");
    chat.client.does("chat.stop", given);
    chat.between();
    chat.say("echo still here");
    assert_eq!(chat.hears("result")["text"], json!("still here"));
}

/// REQ-DAEMON-025: whoever is attached as the daemon stops loses the connection, and is not told
/// that the host has gone, which goes on.
#[test]
fn req_daemon_025_a_daemon_that_stops_ends_no_subscription() {
    let mut home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let mut clients: Vec<_> = (0..8).map(|_| home.client()).collect();
    for client in &mut clients {
        for nth in 0..8 {
            let call = json!({"jsonrpc": "2.0", "id": format!("a{nth}"), "method": "epic.attach", "params": chat.slot()});
            client.send_raw(&call.to_string());
        }
        let mut attached = 0;
        while attached < 8 {
            attached += u32::from(client.read_json().get("result").is_some());
        }
    }
    let mut daemon = home.daemon.take().unwrap();
    let pid = nix::unistd::Pid::from_raw(i32::try_from(daemon.0.id()).unwrap());
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
    for client in &mut clients {
        let mut said = String::new();
        client.reader.read_to_string(&mut said).unwrap();
        assert!(!said.contains("\"gone\""), "{said}");
    }
    assert!(daemon.0.wait().unwrap().success());
}

/// REQ-DAEMON-025: a chat goes on while no daemon runs, and the next takes it over.
#[test]
fn req_daemon_025_a_chat_outlives_its_daemon() {
    let mut home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let held = chat.client.does("hosts.list", json!({}))["held"].clone();
    assert_eq!(held.as_array().unwrap().len(), 1, "{held}");
    let epoch = chat.seen[0]["epoch"].clone();
    let last = chat.seen.iter().filter_map(|one| one["seq"].as_u64()).max();

    home.daemon.take();
    home.daemon = Some(home.env.spawn_foreground());
    chat.client = home.client();
    let until = Instant::now() + Duration::from_secs(5);
    loop {
        let again = chat.client.does("hosts.list", json!({}))["held"].clone();
        if again[0]["pid"] == held[0]["pid"] {
            break;
        }
        assert!(
            Instant::now() < until,
            "the runner did not come back: {again}"
        );
        std::thread::sleep(Duration::from_millis(50));
    }
    chat.seen.clear();
    chat.attach(json!({"since": {"epoch": epoch, "seq": last}}));
    chat.say("a word");
    assert_eq!(chat.hears("result")["text"], json!("heard a word"));
    let records = chat.seen.iter().filter(|one| one["type"] != "live");
    let again: Vec<_> = records
        .filter(|one| one["seq"].as_u64().is_some_and(|seq| Some(seq) <= last))
        .collect();
    assert!(again.is_empty(), "{again:#?}");
}

/// REQ-DAEMON-016: a turn its driver fails is said to have failed, and the first turn of a chat
/// failing ends it; an answer longer than a line comes whole.
#[test]
fn req_daemon_016_failures_and_long_answers() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "fail HarnessUnrecoverable The CLI said no.");
    let ended = chat.until("end", |one| one["type"] == "ended");
    assert_eq!(ended["how"], json!("failed"), "{ended}");
    assert!(
        ended["why"].as_str().unwrap().contains("The CLI said no."),
        "{ended}"
    );

    let mut chat = Chat::start(&home, "echo hello");
    chat.hears("ends");
    chat.between();
    chat.say("fail HarnessUnrecoverable Not this time.");
    chat.between();
    chat.say("big 9000000");
    let said = chat.hears("result")["text"].as_str().unwrap().to_owned();
    assert!(said.starts_with("xxx") && said.ends_with(" more characters)"));
}

/// Has the installed double do this as its standard input ends, before it goes, and gives the file
/// that is there once it has: one the double itself never writes.
fn ends_by(home: &Home, does: &str) -> PathBuf {
    let at = home.env.data.join("hmz/harnessdrivers/double");
    let program = at.join("harness_driver.py");
    let mut said = std::fs::read_to_string(&program).unwrap();
    said.push_str(does);
    said.push_str("    Path(__file__).with_name('took_down').touch()\n");
    std::fs::write(program, said).unwrap();
    at.join("took_down")
}

/// A chat whose driver runs, and the pid of its runner.
fn talking(home: &Home, client: &mut RpcClient) -> (Value, i32) {
    let given = json!({"workspace": home.workspace(), "agent": "double/m:high", "task": "wait"});
    let slot = client.does("chat.start", given)["slot"].clone();
    let at = json!({"workspace": home.workspace(), "slot": slot});
    client.does("epic.attach", at.clone());
    let until = Instant::now() + Duration::from_secs(20);
    let heard = home.env.data.join("hmz/harnessdrivers/double/heard.jsonl");
    while !std::fs::read_to_string(&heard).is_ok_and(|said| said.contains("turn.start")) {
        assert!(Instant::now() < until, "no turn is heard");
        std::thread::sleep(Duration::from_millis(20));
    }
    let pid = client.does("hosts.open", at.clone())["pid"].as_i64();
    (at, pid.unwrap() as i32)
}

/// REQ-DAEMON-026: a host that has closed is let go of at once, though its drivers take their
/// time to end: while it was held its slot would be answered for by it. Its runner waits for
/// them.
#[test]
fn req_daemon_026_a_closed_host_is_let_go_of_before_its_drivers_end() {
    let home = Home::new();
    let took_down = ends_by(&home, "    time.sleep(4)\n");
    let mut client = home.client();
    let (at, pid) = talking(&home, &mut client);
    client.does("hosts.stop", at);
    let until = Instant::now() + Duration::from_secs(3);
    while client.does("hosts.list", json!({})) != json!({"held": []}) {
        assert!(
            Instant::now() < until,
            "it is held for as long as its driver ends"
        );
        std::thread::sleep(Duration::from_millis(20));
    }
    assert!(!took_down.exists());
    let pid = nix::unistd::Pid::from_raw(pid);
    assert!(nix::sys::signal::kill(pid, None).is_ok());
    let until = Instant::now() + Duration::from_secs(15);
    while nix::sys::signal::kill(pid, None).is_ok() {
        assert!(Instant::now() < until, "the runner stays");
        std::thread::sleep(Duration::from_millis(20));
    }
    assert!(took_down.exists(), "it did not wait for its driver");
}

/// REQ-DAEMON-026: a driver whose runner was killed takes down what it opened, whatever it prints
/// as it does, which is in the log of the chat it was of, and in no other.
#[test]
fn req_daemon_026_a_driver_prints_though_its_runner_was_killed() {
    let home = Home::new();
    let prints = "    time.sleep(0.5)\n    print('taking it down', file=sys.stderr, flush=True)\n";
    let took_down = ends_by(&home, prints);
    let mut client = home.client();
    let (_, pid) = talking(&home, &mut client);
    let pid = nix::unistd::Pid::from_raw(pid);
    nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL).unwrap();
    let until = Instant::now() + Duration::from_secs(10);
    let waits = |what: &str| {
        assert!(Instant::now() < until, "{what}");
        std::thread::sleep(Duration::from_millis(20));
    };
    while !took_down.exists() {
        waits("it went as it printed");
    }
    let said = |at: &PathBuf| {
        let said = std::fs::read_to_string(at).unwrap_or_default();
        said.contains("taking it down")
    };
    let logs = || {
        let all = walk(&home.env.data.join("hmz/chats"));
        all.into_iter().filter(|one| one.ends_with("host.log"))
    };
    while !logs().any(|one| said(&one)) {
        waits("no chat's log has it");
    }
    assert!(!said(&home.env.runtime().join("hmz/daemon.log")));
}

/// Every file under a directory.
fn walk(at: &std::path::Path) -> Vec<PathBuf> {
    let under = std::fs::read_dir(at).into_iter().flatten().flatten();
    under
        .flat_map(|one| match one.path() {
            at if at.is_dir() => walk(&at),
            at => vec![at],
        })
        .collect()
}
