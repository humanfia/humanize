//! Black-box tests of an agent's sessions, over a harness driver of format 1 whose turns are
//! written ahead.

mod common;

use std::path::Path;
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::drivers::{Driver, settings};
use common::flows::tasked;
use common::pythons::{answer, checked_out, script};
use common::{DaemonGuard, IsolatedEnv, RpcClient, double, processes};

/// One chat with the double, in a home of its own.
struct Chat {
    client: RpcClient,
    slot: Value,
    sub: Value,
    env: IsolatedEnv,
    daemon: DaemonGuard,
}

fn home() -> (IsolatedEnv, DaemonGuard, RpcClient) {
    home_of(IsolatedEnv::new(), |_| {})
}

/// A home as `sets` has its daemon started.
fn home_of(
    env: IsolatedEnv,
    sets: impl FnOnce(&mut Command),
) -> (IsolatedEnv, DaemonGuard, RpcClient) {
    // A conversation of its own titles a chat, whose turn would be among those heard.
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(env.settings_toml(), "[chat]\ntitles = false\n").unwrap();
    let mut command = env.cmd();
    sets(&mut command);
    let daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    let source = json!({"source": double("harness")});
    client.does("harnessdrivers.install", source);
    // What its install asked it, in a process of its own that is over, is none of a chat's.
    let heard = env.data.join("hmz/harnessdrivers/double/heard.jsonl");
    std::fs::remove_file(heard).expect("its install asked the driver");
    (env, daemon, client)
}

impl Chat {
    fn start(task: &str) -> Self {
        Self::started(home(), task)
    }

    fn started(home: (IsolatedEnv, DaemonGuard, RpcClient), task: &str) -> Self {
        Self::started_with(home, "double/m:high", task)
    }

    fn started_with(
        (env, daemon, mut client): (IsolatedEnv, DaemonGuard, RpcClient),
        agent: &str,
        task: &str,
    ) -> Self {
        let given = json!({"workspace": env.workspace, "agent": agent, "task": task});
        let started = client.does("chat.start", given);
        let slot = json!({"workspace": env.workspace, "slot": started["slot"]});
        let sub = client.does("epic.attach", slot.clone())["sub"].clone();
        Self {
            client,
            slot,
            sub,
            env,
            daemon,
        }
    }

    /// Waits for a message, reading past every other.
    fn until(&mut self, what: &str, is: impl Fn(&Value) -> bool) -> Value {
        let until = Instant::now() + Duration::from_secs(60);
        let mut seen = Vec::new();
        while Instant::now() < until {
            let Some(said) = self.client.next() else {
                break;
            };
            if said["params"]["sub"] != self.sub {
                continue;
            }
            let said = said["params"]["message"].clone();
            if is(&said) {
                return said;
            }
            seen.push(said.to_string());
        }
        panic!("no {what} came:\n{}", seen.join("\n"));
    }

    fn hears(&mut self, kind: &str) -> String {
        let said = self.until(kind, |one| one["type"] == "event" && one["kind"] == kind);
        said["text"].as_str().unwrap().to_owned()
    }

    fn between(&mut self) {
        self.until("wait for the next line", |one| {
            one["type"] == "asked" && one["mode"] == "listen"
        });
    }

    fn say(&mut self, text: &str) {
        let mut given = self.slot.clone();
        given["text"] = json!(text);
        self.client.does("chat.say", given);
    }

    /// The parameters of every call of a method that the double's processes heard.
    fn heard(&self, method: &str) -> Vec<Value> {
        let at = "hmz/harnessdrivers/double/heard.jsonl";
        let said = std::fs::read_to_string(self.env.data.join(at)).unwrap();
        let all = said
            .lines()
            .map(|one| serde_json::from_str::<Value>(one).unwrap());
        let of = all.filter(|one| one["method"] == method);
        of.map(|one| one["params"].clone()).collect()
    }
}

impl Drop for Chat {
    fn drop(&mut self) {
        // A runner outlives its daemon: this one is ended with the test.
        let held = self.client.call("hosts.list", json!({}));
        if let Some(pid) = held["result"]["held"][0]["pid"].as_i64() {
            let pid = nix::unistd::Pid::from_raw(pid as i32);
            let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
        }
    }
}

/// A turn whose driver process ended fails, and the conversation
/// goes on in a new process where it was.
#[test]
fn a_chat_goes_on_after_its_driver_died() {
    let mut chat = Chat::start("echo hello");
    assert_eq!(chat.hears("result"), "hello");
    chat.between();
    chat.say("die");
    chat.hears("failed");
    chat.between();
    chat.say("echo again");
    assert_eq!(chat.hears("result"), "again");
    // A turn that lost its driver is taken once more, and loses that one too.
    let turns = chat.heard("turn.start");
    let prompts: Vec<_> = turns.iter().map(|one| &one["prompt"]).collect();
    assert_eq!(prompts, ["echo hello", "die", "die", "echo again"]);
    assert_eq!(chat.heard("driver.hello").len(), 3);
    let opened = chat.heard("session.open");
    let was = opened[0]["session_id"].as_str().unwrap();
    let id = format!("conversation-{}", &was[..8]);
    assert_eq!(opened[1]["carry_on"]["id"], id);
    assert_eq!(opened[1]["carry_on"]["harness"], "double");
}

/// Has the double's processes end, so that the next answers `driver.hello` as its package says now.
fn says_hello(env: &IsolatedEnv, hello: &Value) {
    let at = env.data.join("hmz/harnessdrivers/double");
    std::fs::write(at.join("hello.json"), hello.to_string()).unwrap();
    let pid = std::fs::read_to_string(at.join("pid")).unwrap();
    let pid = nix::unistd::Pid::from_raw(pid.parse().unwrap());
    let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL);
}

/// A driver written for another protocol is said by its name not to load as it is installed, and
/// refused as a chat is begun with it and as an epic with a role on it is, with what its author is
/// to do. It hears its
/// hello and nothing more.
#[test]
fn a_driver_of_another_protocol_is_refused_by_name() {
    for (hello, why, does) in [
        (
            json!({"protocol": "1"}),
            "is written for an earlier protocol",
            "Its author is to have it answer `starts` `owner`",
        ),
        (
            json!({"protocol": "2", "starts": "owner"}),
            "speaks protocol \"2\"",
            "its author is to write it for protocol \"1\"",
        ),
    ] {
        let (env, _daemon, mut client) = home();
        let refused = |said: Value, id: &str| {
            let told = said["error"]["message"].as_str().unwrap_or_default();
            let named = told.contains(&format!("The harness driver {id} {why}"));
            assert!(named && told.contains(does), "{said}");
        };
        let source = env.tmp.path().join("earlier");
        std::fs::create_dir(&source).unwrap();
        for one in std::fs::read_dir(double("harness")).unwrap().flatten() {
            if one.path().is_file() {
                std::fs::copy(one.path(), source.join(one.file_name())).unwrap();
            }
        }
        let said = std::fs::read_to_string(source.join("hmz.toml")).unwrap();
        let said = said
            .replace("\"double\"", "\"earlier\"")
            .replace("\"dbl\"", "");
        std::fs::write(source.join("hmz.toml"), said).unwrap();
        std::fs::write(source.join("hello.json"), hello.to_string()).unwrap();
        let said = client.does("harnessdrivers.install", json!({ "source": source }));
        assert_eq!(said["touched"]["loads"], false, "{said}");
        let said = json!({"error": {"message": said["touched"]["error"]}});
        refused(said, "earlier");

        says_hello(&env, &hello);
        let given = json!({"workspace": env.workspace, "agent": "double/m", "task": "echo a"});
        refused(client.call("chat.start", given), "double");
        let slot = json!({"workspace": env.workspace, "slot": ""});
        let sub = client.does("epic.attach", slot)["sub"].clone();
        let start = tasked(&env, &sub, "echo a");
        refused(client.call("epic.start", start), "double");
        let at = env.data.join("hmz/harnessdrivers/double");
        assert!(at.join("hello.json").exists());
        let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap();
        for one in heard.lines() {
            let one: Value = serde_json::from_str(one).unwrap();
            assert_eq!(one["method"], "driver.hello", "{one}");
        }
        let slot = json!({"workspace": env.workspace, "slot": ""});
        client.call("hosts.stop", slot);
    }
}

/// A session is told where its CLI is started and what holds it, and its driver is not asked what
/// this machine could put up, which is its owner's to say.
#[test]
fn a_session_is_told_where_its_cli_is_started() {
    let mut chat = Chat::start("echo hello");
    assert_eq!(chat.hears("result"), "hello");
    let opened = chat.heard("session.open").pop().unwrap();
    assert_eq!(opened["runs"]["where"], "here", "{opened}");
    assert_eq!(opened["runs"]["fenced"], true, "{opened}");
    let checked = chat.heard("agent.check");
    assert!(!checked.is_empty());
    for one in &checked {
        let names = one.as_object().unwrap().keys();
        let mut names: Vec<_> = names.map(String::as_str).collect();
        names.sort_unstable();
        assert_eq!(
            names,
            ["agent", "dirs", "elsewhere", "fenceless", "permission"]
        );
    }
}

/// A line the CLI takes none of during a turn is the next turn's, and said once.
#[test]
fn a_line_that_did_not_go_in_is_kept() {
    let mut chat = Chat::start(r#"do [{"say": "busy"}, {"deaf": 1}]"#);
    chat.hears("text");
    chat.say("echo kept");
    let until = Instant::now() + Duration::from_secs(30);
    while chat.heard("turn.steer").is_empty() {
        assert!(Instant::now() < until, "it was never offered the line");
        std::thread::sleep(Duration::from_millis(20));
    }
    let given = chat.slot.clone();
    chat.client.does("chat.stop", given);
    assert_eq!(chat.hears("result"), "busy");
    assert_eq!(chat.hears("result"), "kept");
    assert_eq!(chat.heard("turn.start").len(), 2);
}

/// A turn stopped says what it had come to, and what it spent
/// counts all the same.
#[test]
fn a_turn_stopped_says_what_it_came_to() {
    let mut chat = Chat::start("echo hello");
    chat.between();
    chat.say(r#"do [{"say": "half"}, {"charge": {"m": {"output": 4}}}, {"wait": 1}]"#);
    assert_eq!(chat.hears("text"), "half");
    let given = chat.slot.clone();
    chat.client.does("chat.stop", given);
    assert_eq!(chat.hears("notice"), "turn cut off: interrupted");
    assert_eq!(chat.hears("result"), "half");
    chat.between();
    assert_eq!(chat.heard("rpc.cancel").len(), 1);
}

/// An agent its harness cannot configure is refused before a session of it is.
#[test]
fn an_agent_no_harness_takes_opens_no_session() {
    let (env, _daemon, mut client) = home();
    let given = json!({"workspace": env.workspace, "agent": "double/refused", "task": "echo a"});
    let started = client.call("chat.start", given);
    let said = if let Some(refused) = started.get("error") {
        refused["message"].as_str().unwrap().to_owned()
    } else {
        let slot = started["result"]["slot"].clone();
        let slot = json!({"workspace": env.workspace, "slot": slot});
        client.does("epic.attach", slot);
        loop {
            let said = client.next().expect("the chat ends");
            let said = &said["params"]["message"];
            if said["type"] == "ended" {
                break said["why"].as_str().unwrap().to_owned();
            }
        }
    };
    assert!(said.contains("double/refused: no such model"), "{said}");
    let at = "hmz/harnessdrivers/double/heard.jsonl";
    let heard = std::fs::read_to_string(env.data.join(at)).unwrap();
    assert!(heard.contains("agent.check"), "{heard}");
    assert!(!heard.contains("session.open"), "{heard}");
}

/// What a driver refuses the agent of a chat for names it as the chat was given it,
/// and not by the codename the driver was told.
#[test]
fn an_agent_of_a_chat_is_refused_as_it_was_given() {
    let (env, _daemon, mut client) = home();
    let agent = "double/m:wild";
    let given = json!({"workspace": env.workspace, "agent": agent, "task": "echo a"});
    let said = client.call("chat.start", given);
    let why = format!("assistant={agent}: no such effort");
    assert_eq!(said["error"]["message"], why, "{said}");
}

/// Every file a process has in its memory.
#[cfg(target_os = "linux")]
fn maps(pid: i32) -> String {
    std::fs::read_to_string(format!("/proc/{pid}/maps")).unwrap()
}

#[cfg(target_os = "macos")]
fn maps(pid: i32) -> String {
    let mut asks = std::process::Command::new("/usr/sbin/lsof");
    let asks = asks.args(["-a", "-d", "txt", "-Fn", "-p", &pid.to_string()]);
    String::from_utf8(asks.output().unwrap().stdout).unwrap()
}

/// INV-DAEMON-007: a driver's code runs in a process of its own, told that the
/// runner is its owner, and none of it is in the memory of the runner or the daemon.
#[test]
fn inv_daemon_007_no_driver_runs_in_the_daemon() {
    let mut chat = Chat::start("wait");
    chat.hears("text");
    let held = chat.client.does("hosts.list", json!({}));
    let runner = held["held"][0]["pid"].as_i64().unwrap();
    let owner = &chat.heard("driver.hello")[0]["owner"];
    assert_eq!(owner["pid"].as_i64(), Some(runner), "{owner}");
    assert_eq!(owner["started"], held["held"][0]["started"], "{owner}");
    let runner = i32::try_from(runner).unwrap();
    let daemon = i32::try_from(chat.daemon.0.id()).unwrap();
    assert_ne!(runner, daemon);
    for pid in [runner, daemon] {
        let maps = maps(pid);
        assert!(maps.contains("hmz-daemon"), "{maps}");
        for code in ["python", "harnessdrivers", ".py"] {
            assert!(!maps.contains(code), "{pid} maps {code}");
        }
    }
    let all = processes::children(runner);
    let drives = all.iter().filter(|one| one.1.contains("harness_driver.py"));
    assert_eq!(drives.count(), 1, "{all:?}");
}

/// A nous set between two turns of a chat is what the next one
/// goes by.
#[test]
fn a_nous_set_between_two_turns_is_gone_by() {
    let mut chat = Chat::start("echo hello");
    assert_eq!(chat.hears("result"), "hello");
    chat.between();
    let turns = |chat: &mut Chat, said: &str| {
        let before = chat.heard("turn.start").len();
        chat.say(said);
        chat.hears("failed");
        chat.between();
        chat.heard("turn.start").len() - before
    };
    let fails =
        "do [{\"fail\": \"HarnessRefused\", \"why\": \"no\", \"data\": {\"fault\": \"refused\"}}]";
    assert_eq!(turns(&mut chat, fails), 1);
    let set = json!({"name": "double/m:high", "tries": 0, "then": ["double/m:low"]});
    chat.client.does("nous.set", set);
    assert_eq!(turns(&mut chat, fails), 2);
    let last = chat.heard("turn.start").pop().unwrap();
    assert_ne!(
        last["session_id"],
        chat.heard("turn.start")[0]["session_id"]
    );
    chat.client
        .does("nous.clear", json!({"name": "double/m:high"}));
    assert_eq!(turns(&mut chat, fails), 1);
}

/// A chat waits for no driver it goes on without, as it starts and
/// at each turn: one that is still installing what it needs is only somewhere to go on to.
#[test]
fn a_chat_waits_for_no_driver_it_does_not_need() {
    let (env, daemon, client) = home();
    let slow = Driver::install(&env, "slow", 1000, &[], json!({}));
    slow.says("info.wait", &json!(""));
    let behind = "[chat]\ntitles = false\n[nous.\"double/m:high\"]\nthen = [\"slow/m\"]\n";
    std::fs::write(env.settings_toml(), behind).unwrap();
    let began = Instant::now();
    let mut chat = Chat::started((env, daemon, client), "echo one");
    assert_eq!(chat.hears("result"), "one");
    chat.between();
    chat.say("echo two");
    assert_eq!(chat.hears("result"), "two");
    assert!(began.elapsed() < Duration::from_secs(10));
    assert_eq!(slow.asked("driver.info").len(), 0);
}

/// A turn whose driver process dies goes on at the next member, in
/// an environment that has another harness, and the next turn is taken where that one landed.
#[test]
fn a_turn_whose_driver_dies_goes_on_elsewhere() {
    let (env, daemon, client) = home();
    let at = env.data.join("hmz/harnessdrivers/other");
    std::fs::create_dir_all(&at).unwrap();
    for one in ["harness_driver.py", "host.py"] {
        std::fs::copy(double("harness").join(one), at.join(one)).unwrap();
    }
    let manifest = std::fs::read_to_string(double("harness").join("hmz.toml")).unwrap();
    let manifest = manifest.replace("id = \"double\"", "id = \"other\"");
    std::fs::write(at.join("hmz.toml"), manifest.replace("dbl", "odd")).unwrap();
    let behind = "[chat]\ntitles = false\n[nous.\"double/m:high\"]\nthen = [\"other/n\"]\n";
    std::fs::write(env.settings_toml(), behind).unwrap();

    let steps = json!({"double": [{"die": 1}], "other": [{"answer": "there"}]});
    let mut chat = Chat::started((env, daemon, client), &format!("do {steps}"));
    assert_eq!(chat.hears("result"), "there");
    chat.between();
    // It lost its driver twice before that.
    assert_eq!(chat.heard("turn.start").len(), 2);
}

/// Why what the driver `needs` depends on cannot be installed.
const UNINSTALLED: &str = "the harness driver needs cannot be loaded: uv could not install what \
                           needs depends on: there is no toy";

/// A home with the double, and with one more driver, of format 0, whose dependencies cannot be
/// installed. The Python that would host it is a double too, which answers every call that has to
/// install them first with that.
fn uninstallable(id: &str) -> (IsolatedEnv, DaemonGuard, RpcClient) {
    let env = IsolatedEnv::new();
    let at = env.data.join("hmz/harnessdrivers").join(id);
    uninstallable_at(env, id, &at, &INSTALLING)
}

/// The same with that driver at a directory, and refusing what is asked in some calls alone.
fn uninstallable_at(
    env: IsolatedEnv,
    id: &str,
    at: &Path,
    refused: &[&str],
) -> (IsolatedEnv, DaemonGuard, RpcClient) {
    let root = env.tmp.path().canonicalize().unwrap();
    let asked = root.join("answers.json");
    std::fs::write(&asked, answer(&json!({})).to_string()).unwrap();
    let host = double("driver").join("driver.py");
    let text = format!(
        "case \"$1\" in\n-*Pc) cat '{}' ;;\n*) exec python3 '{}' ;;\nesac",
        asked.display(),
        host.display()
    );
    let python = root.join("python");
    script(&python, &text);

    std::fs::create_dir_all(at).unwrap();
    let manifest = format!(
        "format = \"0\"\ntype = \"harness-driver\"\nid = \"{id}\"\nname = \"Needs\"\n\
         dependencies = [\"toy\"]\ndriver.object = \"the_driver:Driver\"\n"
    );
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let (_, alone) = UNINSTALLED.split_once(": ").unwrap();
    let says: serde_json::Map<_, _> = refused
        .iter()
        .map(|one| {
            // Asked only to install them, a host says of itself no more than why it could not.
            let why = if *one == "driver.prepare" {
                alone
            } else {
                UNINSTALLED
            };
            let refuses = json!({ "refuse": ["HarnessUnrecoverable", why] });
            ((*one).to_owned(), refuses)
        })
        .collect();
    std::fs::write(at.join("says.json"), Value::from(says).to_string()).unwrap();
    home_of(env, |command| {
        // A checkout of its own, whose lock file that Python has all of.
        *command = checked_out(&root.join("checkout"), command).0;
        command.env("HMZ_PYTHON", &python);
    })
}

/// A harness that works in no environment has no shell, though its manifest does not say which tools
/// it then takes: a check refuses it what a start would.
#[test]
fn a_check_refuses_a_harness_with_no_shell_a_tool_run_in_one() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let start = tasked(&env, &Value::Null, "return");
    let manifest = env.data.join("hmz/harnessdrivers/double/hmz.toml");
    let said = std::fs::read_to_string(&manifest).unwrap();
    std::fs::write(&manifest, format!("{said}environment = false\n")).unwrap();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let given = json!({
        "workspace": env.workspace, "flow": start["flow"], "budget": start["budget"],
        "agents": start["agents"],
    });
    let spec = env.workspace.join("tasked/spec.json");
    let said: Value = serde_json::from_slice(&std::fs::read(&spec).unwrap()).unwrap();
    for (mode, refused) in [("mcp", false), ("cli", true)] {
        let mut said = said.clone();
        said["agents"][0]["tools"] = json!([{"name": "ask", "about": "", "mode": mode}]);
        std::fs::write(&spec, said.to_string()).unwrap();
        let said = client.call("flows.check", given.clone());
        assert_eq!(said["error"].is_object(), refused, "{mode}: {said}");
        if refused {
            assert_eq!(said["error"]["code"], 400, "{said}");
            let why = said["error"]["message"].as_str().unwrap();
            let no_shell = "declares cli-mode tools, and double has no shell to run them";
            assert!(why.contains(no_shell), "{said}");
        }
    }
}

/// What a driver installs what it depends on for, where that is not there yet.
const INSTALLING: [&str; 4] = [
    "driver.prepare",
    "driver.info",
    "agent.check",
    "session.open",
];

/// The calls that `needs` tried to install what it depends on for.
fn installs(data: &Path) -> Vec<String> {
    installs_of(data, "needs")
}

fn installs_of(data: &Path, id: &str) -> Vec<String> {
    let at = data.join("hmz/harnessdrivers").join(id).join("heard");
    let heard = std::fs::read_to_string(at).unwrap_or_default();
    let tries = heard.lines().filter_map(|one| one.split_once(' '));
    let tries = tries.filter(|one| INSTALLING.contains(&one.1));
    tries.map(|one| one.1.to_owned()).collect()
}

/// REQ-DAEMON-012: what a harness driver depends on is tried to be installed once
/// for each agent made: a start refused for it is refused as the first try fails.
#[test]
fn an_install_that_fails_is_tried_once() {
    let (env, _daemon, mut client) = uninstallable("needs");
    // Not `epic.start`, which the host of the epic makes ready for beside the check of it.
    let start = tasked(&env, &Value::Null, "return");
    let given = json!({
        "workspace": env.workspace, "flow": start["flow"], "budget": start["budget"],
        "agents": {"worker": "needs/m"},
    });
    let said = client.call("flows.check", given);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert!(why.contains(UNINSTALLED), "{said}");
    assert_eq!(installs(&env.data), ["driver.prepare"]);

    let given = json!({"workspace": env.workspace, "agent": "needs/m", "task": "echo a"});
    let said = client.call("chat.start", given);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert_eq!(why, format!("needs/m: {UNINSTALLED}"), "{said}");
    assert_eq!(installs(&env.data), ["driver.prepare"; 2]);
    // The host the chat was to have goes on without it, and outlives this daemon.
    let until = Instant::now() + Duration::from_secs(20);
    loop {
        let held = client.does("hosts.list", json!({}))["held"].clone();
        let Some(one) = held.get(0) else { break };
        assert!(Instant::now() < until, "a host did not go: {held}");
        let slot = json!({"workspace": env.workspace, "slot": one["slot"]});
        // It may have gone by now.
        client.call("hosts.stop", slot);
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// One of Humanize's own is driven without what cannot be installed for it, and says
/// itself what is missing.
#[test]
fn one_of_humanizes_own_goes_without_what_cannot_be_installed() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let at = root.join("checkout/packages/hmz-drivers/needs");
    let (env, daemon, client) = uninstallable_at(env, "needs", &at, &["driver.prepare"]);
    let says = at.join("says.json");
    let mut said: Value = serde_json::from_slice(&std::fs::read(&says).unwrap()).unwrap();
    said["agent.check"] = json!({"answer": {
        "counting": "exact", "uncounted": "", "unheld": "",
        "prediction": {"holder": "native", "why": ""},
    }});
    said["session.open"] = json!({"refuse": ["HarnessNotInstalled", "toy is not installed"]});
    std::fs::write(&says, said.to_string()).unwrap();
    let mut chat = Chat::started_with((env, daemon, client), "needs/m", "echo hello");
    let ended = chat.until("end", |one| one["type"] == "ended");
    assert_eq!(ended["why"], "HarnessNotInstalled: toy is not installed");
    let heard = std::fs::read_to_string(at.join("heard")).unwrap();
    let last = heard.lines().last().unwrap_or_default();
    assert!(heard.contains("driver.prepare"), "{heard}");
    assert!(last.ends_with("session.open"), "{heard}");
}

/// A start of an epic tries to install what its driver depends on in one process,
/// though its host makes ready for it beside the check of it.
#[test]
fn a_start_installs_what_its_driver_depends_on_once() {
    let (env, _daemon, mut client) = uninstallable("needs");
    // Held until it is let go, a second try has the time to come.
    let goes = env.data.join("goes");
    let says = json!({"driver.prepare": {
        "once": goes, "refuse": ["HarnessUnrecoverable", UNINSTALLED],
    }});
    let at = env.data.join("hmz/harnessdrivers/needs/says.json");
    std::fs::write(at, says.to_string()).unwrap();
    let sub = json!({"workspace": env.workspace, "slot": ""});
    let sub = client.does("epic.attach", sub)["sub"].clone();
    let mut start = tasked(&env, &sub, "return");
    start["agents"] = json!({"worker": "needs/m"});
    let data = env.data.clone();
    let lets = std::thread::spawn(move || {
        let until = Instant::now() + Duration::from_secs(20);
        while installs(&data).is_empty() && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(10));
        }
        std::thread::sleep(Duration::from_secs(2));
        std::fs::write(goes, "").unwrap();
    });
    let said = client.call("epic.start", start);
    lets.join().unwrap();
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert!(why.contains(UNINSTALLED), "{said}");
    assert_eq!(installs(&env.data), ["driver.prepare"]);
}

/// So it is for a CLI added by hand, which is driven by a driver of another name.
#[test]
fn an_install_for_a_cli_added_by_hand_is_tried_once() {
    let (env, _daemon, mut client) = uninstallable("acp");
    settings(&env, "[clis]\nmine = [\"mine\", \"--acp\"]\n");
    let start = tasked(&env, &Value::Null, "return");
    let given = json!({
        "workspace": env.workspace, "flow": start["flow"], "budget": start["budget"],
        "agents": {"worker": "mine/m"},
    });
    let said = client.call("flows.check", given);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    let (_, alone) = UNINSTALLED.split_once(": ").unwrap();
    assert!(why.contains(alone), "{said}");
    assert_eq!(installs_of(&env.data, "acp"), ["driver.prepare"]);
}

/// A turn that comes to a harness whose dependencies cannot be
/// installed tries it once and goes on past it.
#[test]
fn a_turn_goes_past_an_install_that_fails_once() {
    let (env, daemon, client) = uninstallable("needs");
    let behind =
        "[chat]\ntitles = false\n[nous.\"double/m:high\"]\nthen = [\"needs/m\", \"double/n\"]\n";
    std::fs::write(env.settings_toml(), behind).unwrap();
    let mut chat = Chat::started((env, daemon, client), "echo hello");
    assert_eq!(chat.hears("result"), "hello");
    chat.between();
    let had = installs(&chat.env.data).len();
    let fails = json!({"fail": "HarnessRefused", "why": "no", "data": {"fault": "refused"}});
    chat.say(&format!("do {}", json!([[fails], [{"answer": "there"}]])));
    assert_eq!(chat.hears("result"), "there");
    assert_eq!(installs(&chat.env.data)[had..], ["driver.prepare"]);
}

/// The process that installs what `needs` depends on dies the next time it is asked to, and only
/// then.
fn dies_once(env: &IsolatedEnv) {
    let says = env.data.join("hmz/harnessdrivers/needs/says.json");
    let mut said: Value = serde_json::from_slice(&std::fs::read(&says).unwrap()).unwrap();
    said["driver.prepare"] = json!({"die": 9, "first": env.tmp.path().join("died")});
    std::fs::write(says, said.to_string()).unwrap();
}

/// An agent whose driver died as it installed what it depends on is
/// still asked for, in a new process.
#[test]
fn a_driver_that_died_installing_is_asked_again() {
    let (env, _daemon, mut client) = uninstallable("needs");
    dies_once(&env);
    let given = json!({"workspace": env.workspace, "agent": "needs/m", "task": "echo a"});
    let said = client.call("chat.start", given);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert_eq!(why, format!("needs/m: {UNINSTALLED}"), "{said}");
    assert_eq!(installs(&env.data), ["driver.prepare", "agent.check"]);
}

/// A turn that comes to a harness whose driver died as it installed
/// what it depends on is still tried there, in a new process.
#[test]
fn a_turn_is_tried_where_a_driver_died_installing() {
    let (env, daemon, client) = uninstallable("needs");
    let behind =
        "[chat]\ntitles = false\n[nous.\"double/m:high\"]\nthen = [\"needs/m\", \"double/n\"]\n";
    std::fs::write(env.settings_toml(), behind).unwrap();
    let mut chat = Chat::started((env, daemon, client), "echo hello");
    assert_eq!(chat.hears("result"), "hello");
    chat.between();
    dies_once(&chat.env);
    let had = installs(&chat.env.data).len();
    let fails = json!({"fail": "HarnessRefused", "why": "no", "data": {"fault": "refused"}});
    chat.say(&format!("do {}", json!([[fails], [{"answer": "there"}]])));
    assert_eq!(chat.hears("result"), "there");
    let mut asked = installs(&chat.env.data).split_off(had);
    // What it says it is may be asked for on the way.
    asked.retain(|one| one != "driver.info");
    assert_eq!(asked, ["driver.prepare", "driver.prepare"]);
}
