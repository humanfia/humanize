//! Black-box tests of a daemon that finds no Python with Humanize's own packages: what needs a
//! driver of that says so, and is not taken for a name nobody knows.

mod common;

use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;

use serde_json::{Value, json};

use common::flows::{leaves, tasked};
use common::{DaemonGuard, IsolatedEnv, RpcClient};

struct Home {
    client: RpcClient,
    _daemon: DaemonGuard,
    env: IsolatedEnv,
    /// The one interpreter there is, which has neither package.
    python: PathBuf,
}

impl Home {
    fn new(settings: &str) -> Self {
        let env = IsolatedEnv::new();
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), settings).unwrap();
        let python = env.workspace.join("bare-python");
        std::fs::write(&python, "#!/bin/sh\nexec python3 -I -S \"$@\"\n").unwrap();
        std::fs::set_permissions(&python, PermissionsExt::from_mode(0o755)).unwrap();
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
        let mut command = env.cmd();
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
        let asked = json!({"jsonrpc": "2.0", "id": 999, "method": method, "params": given});
        self.client.send_raw(&asked.to_string());
        let said = loop {
            let said = self.client.read_json();
            if said["id"] == 999 {
                break said;
            }
        };
        let error = &said["error"];
        assert!(error.is_object(), "{method} {given}: {said}");
        let why = error["message"].as_str().unwrap().to_owned();
        (error["code"].as_i64().unwrap(), why)
    }

    /// Holds a call to be refused for the Python there is none of.
    fn lacks(&mut self, method: &str, given: &Value) {
        let (code, why) = self.refused(method, given);
        let tried = format!(
            "There is no Python with hmz-flowrt and hmz-drivers; tried {} (it has no hmz-flowrt).",
            self.python.display()
        );
        assert!(why.contains(&tried), "{method} {given}: {why}");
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
const NAMED: [&str; 7] = [
    "claude/m",
    "claude-code/m:high",
    "claude@work/m",
    "cursor-agent/m",
    "through",
    "round",
    "mixed",
];

/// REQ-DAEMON-018: an agent whose harness needs a Python there is none of is refused saying which
/// interpreters were tried, wherever it is named, and one nobody knows as it ever is.
#[test]
fn req_daemon_018_an_agent_that_needs_a_python_says_which_were_tried() {
    let mut home = Home::new(SETTINGS);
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
    assert!(bare.contains("tried"), "{bare}");
    // One that needs no Python is driven all the same.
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

/// REQ-DAEMON-018: what is made for such a harness, an account, a nous or the agent of a
/// workspace's chats, is refused so too.
#[test]
fn req_daemon_018_what_is_made_for_a_harness_says_so_too() {
    let mut home = Home::new(SETTINGS);
    let here = json!(home.env.workspace);
    let account = json!({"cli": "claude", "name": "work", "way": "key", "answers": {}});
    home.lacks("accounts.create", &account);
    home.lacks("accounts.remove", &json!({"cli": "claude", "name": "work"}));
    home.lacks("accounts.models", &json!({"cli": "claude", "name": "work"}));
    home.lacks("nous.set", &json!({"name": "claude/m", "then": "broken/m"}));
    home.lacks("nous.set", &json!({"name": "v", "graph": "claude/m"}));
    let (_, why) = home.refused("nous.set", &json!({"name": "claud/m", "tries": 1}));
    assert!(why.contains("claud/m is not a nous"), "{why}");
    for of in ["chat", "ai_chan"] {
        home.lacks("settings.set", &json!({"workspace": here, of: "claude/m"}));
        let (_, why) = home.refused("settings.set", &json!({"workspace": here, of: "claud/m"}));
        assert!(!why.contains("tried"), "{why}");
    }
}

/// REQ-DAEMON-018 (No usable interpreter): a client is served, and told of each driver Humanize
/// brings and of each of format 0 that it cannot say what it is, and which interpreters were tried.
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
    let tried = format!("tried {} (it has no hmz-flowrt)", home.python.display());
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
            ("apple-container", "builtin", "apple-container"),
            ("docker", "builtin", "docker"),
            ("old", "user", "Mine old"),
            ("slurm", "builtin", "slurm"),
            ("ssh", "builtin", "ssh"),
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
