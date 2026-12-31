//! Black-box tests of a daemon that finds no Python to host a driver of format 0 on, as all of
//! Humanize's own are: what needs one says so, is not taken for a name nobody knows, and nothing else
//! is refused.

mod common;

use std::os::unix::fs::symlink;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{leaves, tasked};
use common::pythons::{self, answer, script, started_as};
use common::{DaemonGuard, IsolatedEnv, RpcClient, built, double};

struct Home {
    client: RpcClient,
    _daemon: DaemonGuard,
    env: IsolatedEnv,
    /// The one Python there is, which is too old.
    python: PathBuf,
}

impl Home {
    fn new(settings: &str) -> Self {
        let env = IsolatedEnv::new();
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), settings).unwrap();
        let python = env.workspace.join("bare-python");
        let old = answer(&json!({ "version": "3.12.9", "met": false }));
        script(&python, &format!("echo '{old}'"));
        // One of format 0, which is found by its manifest and runs on that Python.
        let old = env.data.join("hmz/harnessdrivers/old");
        std::fs::create_dir_all(&old).unwrap();
        let manifest = "format = \"0\"\ntype = \"harness-driver\"\nid = \"old\"\nname = \"old\"\n\
                        [driver]\nobject = \"old:Old\"\n";
        std::fs::write(old.join("hmz.toml"), manifest).unwrap();
        // And one whose program cannot be started.
        let broken = env.data.join("hmz/harnessdrivers/broken");
        std::fs::create_dir_all(&broken).unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"broken\"\n\
                        name = \"broken\"\n[exec]\ncommand = [\"/nonexistent/driver\"]\n[driver]\n";
        std::fs::write(broken.join("hmz.toml"), manifest).unwrap();
        let mut command = started_as(built().as_ref(), &env.cmd());
        command.env("HMZ_PYTHON", &python);
        let _daemon = env.spawns(command);
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        Self {
            client,
            _daemon,
            env,
            python,
        }
    }

    /// The code and words a call is refused with.
    fn refused(&mut self, method: &str, given: &Value) -> (i64, String) {
        let said = self.client.call(method, given.clone());
        let error = &said["error"];
        assert!(error.is_object(), "{method} {given}: {said}");
        let why = error["message"].as_str().unwrap().to_owned();
        (error["code"].as_i64().unwrap(), why)
    }

    /// What is said of the Pythons there are.
    fn tried(&self) -> String {
        format!(
            "There is no Python of 3.13 or later that drivers can be hosted on; tried {} (it is \
             Python 3.12.9, and not 3.13 or later).",
            self.python.display()
        )
    }

    /// Holds a call to be refused for the Python there is none of.
    fn lacks(&mut self, method: &str, given: &Value) {
        let (code, why) = self.refused(method, given);
        assert!(why.contains(&self.tried()), "{method} {given}: {why}");
        assert!(!why.contains("unknown CLI"), "{method} {given}: {why}");
        assert_eq!(code, refusing(method), "{method} {given}: {why}");
    }
}

/// The code `openrpc.json` lists for an agent a method will not have.
fn refusing(method: &str) -> i64 {
    if method == "epic.start" { 409 } else { 400 }
}

const SETTINGS: &str = "[nous.through]\ngraph = \"claude/m:high\"\n\
                        [nous.round]\ngraph = \"through\"\n\
                        [nous.mixed]\ngraph = [\"double/m\", \"claude/m\"]\n";

/// Every way an agent is named that comes to a harness of Humanize's own: by its id, by an alias,
/// as an account, and by a nous that comes to one.
const NAMED: [&str; 6] = [
    "claude/m",
    "claude-code/m:high",
    "claude@work/m",
    "cursor-agent/m",
    "through",
    "round",
];

/// REQ-DAEMON-018: an agent whose harness needs a Python there is none of is refused saying which
/// were tried, wherever it is named, and one nobody knows as it ever is.
#[test]
fn req_daemon_018_an_agent_that_needs_a_python_says_which_were_tried() {
    let mut home = Home::new(SETTINGS);
    // An account that was saved while there was a Python.
    let saved = home.env.data.join("hmz/providers/claude/work");
    std::fs::create_dir_all(&saved).unwrap();
    std::fs::write(saved.join("provider.json"), r#"{"way": "key"}"#).unwrap();
    let here = json!(home.env.workspace);
    let sub = home.client.does("epic.attach", json!({"workspace": here}))["sub"].clone();
    let starts = tasked(&home.env, &sub, "return");
    let checks = json!({"workspace": here, "flow": starts["flow"], "budget": starts["budget"]});
    let with = |of: &Value, name: &str| {
        let mut of = of.clone();
        of["agents"] = json!({ "worker": name });
        of
    };
    let chats = |name: &str| json!({"workspace": here, "agent": name, "task": "hi"});
    for name in NAMED.into_iter().chain(["old/m"]) {
        home.lacks("epic.start", &with(&starts, name));
        home.lacks("flows.check", &with(&checks, name));
        home.lacks("chat.start", &chats(name));
    }

    let unknown = |name: &str| format!("unknown CLI '{name}'; see the CLI reference");
    for (method, given) in [
        ("epic.start", with(&starts, "claud/m")),
        ("flows.check", with(&checks, "claud/m")),
        ("chat.start", chats("claud/m")),
    ] {
        let (code, why) = home.refused(method, &given);
        assert!(why.contains(&unknown("claud")), "{method}: {why}");
        assert_eq!(code, refusing(method));
    }
    // So is a machine whose driver is one of Humanize's own.
    let mut away = chats("double/m");
    away["env"] = json!("ssh@[somewhere]/w");
    home.lacks("chat.start", &away);
    let bare = home.refused("chat.start", &chats("claude")).1;
    // Its name is known all the same, so that this says what it lacks.
    assert!(bare.contains("missing model"), "{bare}");
    // One that needs no Python is driven all the same, and so is a nous that has another to go to.
    home.client.does("flows.check", with(&checks, "mixed"));
    home.client.does("epic.start", starts);
    common::flows::hears(&mut home.client, "ended");
    // A chat refused by its host leaves that waiting for another.
    let held = home.client.does("hosts.list", json!({}))["held"].clone();
    for one in held.as_array().unwrap() {
        if one["slot"] != "" {
            let given = json!({"workspace": here, "slot": one["slot"]});
            home.client.does("hosts.stop", given);
        }
    }
    leaves(&home.env, &mut home.client);
}

/// A driver that cannot be started is refused for that, and is no name nobody knows either.
#[test]
fn a_driver_that_cannot_be_started_is_not_an_unknown_one() {
    let mut home = Home::new("");
    let here = json!(home.env.workspace);
    let given = json!({"workspace": here, "agent": "broken/m", "task": "hi"});
    let (_, why) = home.refused("chat.start", &given);
    assert!(!why.contains("unknown CLI"), "{why}");
    assert!(why.contains("broken"), "{why}");
}

/// REQ-DAEMON-088: what is asked of such a harness says so, and what only names it is taken: an
/// account of it is forgotten, and it is written into a nous or as the agent of a workspace's chats.
#[test]
fn req_daemon_088_only_what_needs_a_driver_is_refused() {
    let mut home = Home::new(SETTINGS);
    let here = json!(home.env.workspace);
    let account = json!({"cli": "claude", "name": "work", "way": "key", "answers": {}});
    home.lacks("accounts.create", &account);
    let (_, why) = home.refused("accounts.remove", &json!({"cli": "claude", "name": "work"}));
    assert!(why.contains("claude has no account called work"), "{why}");
    let names = json!({"name": "claude/m", "then": "broken/m"});
    home.client.does("nous.set", names);
    home.client
        .does("nous.set", json!({"name": "v", "graph": "claude/m"}));
    let (_, why) = home.refused("nous.set", &json!({"name": "claud/m", "tries": 1}));
    assert!(why.contains("claud/m is not a nous"), "{why}");
    for of in ["chat", "ai_chan"] {
        home.client
            .does("settings.set", json!({"workspace": here, of: "claude/m"}));
        home.refused("settings.set", &json!({"workspace": here, of: "claud/m"}));
    }
}

/// REQ-DAEMON-088 (A format 1 driver): a driver that is a program loads all the same.
#[test]
fn req_daemon_088_a_format_1_driver_loads_all_the_same() {
    let mut home = Home::new("");
    let source = json!({ "source": double("harness") });
    home.client.does("harnessdrivers.install", source);
    let said = home.client.does("harnessdrivers.list", json!({}));
    let all = said["harness_drivers"].as_array().unwrap();
    let of = |id: &str| all.iter().find(|one| one["id"] == id).unwrap();
    assert_eq!(of("double")["loads"], true);
    let claude = of("claude");
    assert_eq!(
        (&claude["origin"], &claude["loads"]),
        (&json!("builtin"), &json!(false))
    );
    assert!(
        claude["error"].as_str().unwrap().contains(&home.tried()),
        "{claude}"
    );
}

/// REQ-DAEMON-091 (It fails): a fetch says which were tried too.
#[test]
fn req_daemon_091_a_fetch_that_fails_says_why() {
    let home = Home::new("");
    let mut command = started_as(built().as_ref(), &home.env.cmd());
    command.env("HMZ_PYTHON", &home.python).arg("fetch");
    let ran = command.output().unwrap();
    let why = String::from_utf8(ran.stderr).unwrap();
    assert_eq!(ran.status.code(), Some(1), "{why}");
    assert!(
        why.contains(&home.tried()) && ran.stdout.is_empty(),
        "{why}"
    );
}

/// REQ-DAEMON-018 (No usable Python), REQ-DAEMON-088 (No network): a client is served, and told of
/// each driver Humanize brings and of each of format 0 that it cannot say what it is, and which
/// Pythons were tried.
#[test]
fn req_daemon_018_the_drivers_that_need_a_python_are_listed_with_which_were_tried() {
    let mut home = Home::new("");
    let kept = home.env.data.join("hmz/envdrivers");
    for (id, rest) in [
        ("old", "[driver]\nobject = \"old:Old\"\n"),
        // One that is nearer than Humanize's own stands in its place.
        ("swarm", "[driver]\nobject = \"swarm:Swarm\"\n"),
    ] {
        std::fs::create_dir_all(kept.join(id)).unwrap();
        let manifest = format!(
            "format = \"0\"\ntype = \"env-driver\"\nid = \"{id}\"\nname = \"Mine {id}\"\n{rest}"
        );
        std::fs::write(kept.join(id).join("hmz.toml"), manifest).unwrap();
    }
    let tried = home.tried();
    for method in ["machines.drivers", "runtimes.drivers"] {
        let said = home.client.does(method, json!({}));
        let all = said["env_drivers"].as_array().unwrap();
        let row = |one: &Value| {
            (
                one["id"].clone(),
                one["source"].clone(),
                one["name"].clone(),
            )
        };
        let rows: Vec<_> = all.iter().map(row).collect();
        let wanted = [
            ("apple-container", "builtin", "Apple container"),
            ("docker", "builtin", "Docker"),
            ("old", "user", "Mine old"),
            ("slurm", "builtin", "Slurm"),
            ("ssh", "builtin", "SSH"),
            ("swarm", "user", "Mine swarm"),
        ];
        assert_eq!(
            rows,
            wanted.map(|(id, from, name)| (json!(id), json!(from), json!(name)))
        );
        for one in all {
            assert_eq!(one["schema"], Value::Null, "{one}");
            assert!(one["error"].as_str().unwrap().contains(&tried), "{one}");
        }
    }
    for driver in ["ssh", "docker", "old"] {
        let (code, why) = home.refused("machines.discover", &json!({ "driver": driver }));
        assert_eq!(code, 503, "{why}");
        assert!(why.contains(&tried), "{why}");
    }
}

/// A daemon whose one Python, a link as that of a virtual environment is, takes 2 seconds to say
/// nothing until it is mended.
struct Slow {
    _daemon: DaemonGuard,
    env: IsolatedEnv,
}

impl Slow {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let at = |name: &str| env.tmp.path().join(name);
        let does = format!(
            "echo asked >> '{}'\n\
             if [ -e '{}' ]; then exec '{}' \"$@\"; fi\n\
             sleep 2",
            at("asked").display(),
            at("mended").display(),
            at("other/python3").display(),
        );
        script(&at("base/python3"), &does);
        std::fs::create_dir(at("bin")).unwrap();
        symlink(at("base/python3"), at("bin/python3")).unwrap();
        let mut command = started_as(built().as_ref(), &env.cmd());
        command.env("HMZ_PYTHON", at("bin/python3"));
        let _daemon = env.spawns(command);
        Self { _daemon, env }
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().join(name)
    }

    /// Has the interpreter have all that hosts need from now on, with nothing of its own file changed.
    fn mends(&self) {
        pythons::python(&self.at("other"));
        std::fs::write(self.at("mended"), "").unwrap();
    }

    /// How often the interpreter was asked what it has.
    fn asked(&self) -> usize {
        let said = std::fs::read_to_string(self.at("asked")).unwrap_or_default();
        said.lines().count()
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        client.hello();
        client
    }

    /// Whether a call that needs the interpreter finds it now. Where it does not, every driver of
    /// Humanize's own is told of with no schema and with which interpreters were tried.
    fn finds(&self, client: &mut RpcClient) -> bool {
        let said = client.does("machines.drivers", json!({}));
        let all = said["env_drivers"].as_array().unwrap();
        let tried = format!("tried {}", self.at("bin/python3").display());
        let mut finds = Vec::new();
        for one in all {
            // The stand-in hosts none of them.
            assert_eq!(one["schema"], Value::Null, "{one}");
            finds.push(!one["error"].as_str().unwrap().contains(&tried));
        }
        assert!(!finds.is_empty() && finds.iter().all(|one| *one == finds[0]));
        finds[0]
    }
}

/// REQ-DAEMON-018 (No usable Python): however many ask at once, an interpreter that is slow to
/// say nothing is waited out once, and each is answered with it.
#[test]
fn req_daemon_018_an_interpreter_that_says_nothing_is_waited_out_once() {
    let slow = Slow::new();
    let mut clients: Vec<_> = (0..4).map(|_| slow.client()).collect();
    let since = Instant::now();
    std::thread::scope(|all| {
        for client in &mut clients {
            all.spawn(|| assert!(!slow.finds(client)));
        }
    });
    let took = since.elapsed();
    assert_eq!(slow.asked(), 1, "{took:?}");
    assert!(took < Duration::from_secs(6), "{took:?}");
}

/// REQ-DAEMON-018: an interpreter put in the place of one that hosts none is found by the
/// next call.
#[test]
fn req_daemon_018_an_interpreter_that_is_replaced_is_found_at_once() {
    let slow = Slow::new();
    let mut client = slow.client();
    assert!(!slow.finds(&mut client));
    pythons::python(&slow.at("base"));
    assert!(slow.finds(&mut client));
}

/// REQ-DAEMON-018: so is that of a virtual environment made anew, a link to the same file.
#[test]
fn req_daemon_018_an_interpreter_that_is_linked_anew_is_found_at_once() {
    let slow = Slow::new();
    let mut client = slow.client();
    assert!(!slow.finds(&mut client));
    slow.mends();
    std::fs::remove_file(slow.at("bin/python3")).unwrap();
    symlink(slow.at("base/python3"), slow.at("bin/python3")).unwrap();
    assert!(slow.finds(&mut client));
}

/// REQ-DAEMON-018: so is one that has what hosts need later, as it is installed for it, with
/// nothing of its own file changed.
#[test]
fn req_daemon_018_an_interpreter_that_is_mended_where_it_is_is_found_soon() {
    let slow = Slow::new();
    let mut client = slow.client();
    assert!(!slow.finds(&mut client));
    slow.mends();
    let since = Instant::now();
    while !slow.finds(&mut client) {
        assert!(since.elapsed() < Duration::from_secs(15), "not found yet");
        std::thread::sleep(Duration::from_millis(200));
    }
}
