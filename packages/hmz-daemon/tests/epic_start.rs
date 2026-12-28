//! Black-box tests of what `epic.start` is refused with before any flow is looked for, and of
//! `epic.stop` and `epic.force` with nothing running.

mod common;

use std::time::Instant;

use serde_json::{Value, json};

use common::flows::tasked;
use common::{DaemonGuard, IsolatedEnv, RpcClient};

/// The manifest of an env driver of the user's own, which nothing here starts.
fn env_driver(id: &str, here: bool) -> String {
    format!(
        "format = \"1\"\ntype = \"env-driver\"\nid = \"{id}\"\nname = \"{id}\"\n\
         description = \"For tests.\"\n[exec]\ncommand = [\"false\"]\n[driver]\n\
         here-default = {here}\n"
    )
}

struct Home {
    client: RpcClient,
    _daemon: DaemonGuard,
    env: IsolatedEnv,
}

impl Home {
    fn new(settings: &str) -> Self {
        let env = IsolatedEnv::new();
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), settings).unwrap();
        for (id, here) in [("ssh", false), ("near", true)] {
            let at = env.data.join("hmz/envdrivers").join(id);
            std::fs::create_dir_all(&at).unwrap();
            std::fs::write(at.join("hmz.toml"), env_driver(id, here)).unwrap();
        }
        let _daemon = env.spawn_foreground();
        let mut client = RpcClient::connect(&env.sock());
        assert!(client.hello().get("result").is_some());
        Self {
            client,
            _daemon,
            env,
        }
    }

    fn attach(&mut self, slot: &str) -> Value {
        let workspace = self.env.workspace.to_string_lossy().into_owned();
        let given = json!({"workspace": workspace, "slot": slot});
        self.client.does("epic.attach", given)["sub"].clone()
    }

    /// The code and message a call is refused with.
    fn refused(&mut self, method: &str, given: Value) -> (i64, String) {
        let said = self.client.call(method, given);
        let error = &said["error"];
        assert!(error.is_object(), "{method}: {said}");
        let message = error["message"].as_str().unwrap().to_owned();
        (error["code"].as_i64().unwrap(), message)
    }

    /// Why an `epic.start` is refused with 400, asked past the check of what `openrpc.json`
    /// states, which lists no 400 of it.
    fn unread(&mut self, given: &Value) -> String {
        let asked = json!({"jsonrpc": "2.0", "id": 99, "method": "epic.start", "params": given});
        self.client.send_raw(&asked.to_string());
        let said = loop {
            let said = self.client.read_json();
            if said["id"] == 99 {
                break said;
            }
        };
        assert_eq!(said["error"]["code"], 400, "{said}");
        said["error"]["message"].as_str().unwrap().to_owned()
    }

    fn stops(&mut self, slot: &str) {
        let workspace = self.env.workspace.to_string_lossy().into_owned();
        let given = json!({"workspace": workspace, "slot": slot});
        self.client.does("hosts.stop", given);
        let began = Instant::now();
        // The runner goes with its workspace's host, and nothing is left of the test.
        while std::fs::read_dir(self.env.runtime().join("hmz/hosts"))
            .into_iter()
            .flatten()
            .flatten()
            .any(|one| one.path().extension().is_some_and(|kind| kind == "json"))
        {
            assert!(began.elapsed().as_secs() < 30, "its host did not go");
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    }
}

/// REQ-DAEMON-010: a `flow_env` that is no env spec is refused with 400, and starts nothing.
#[test]
fn a_malformed_flow_env_is_refused() {
    let mut home =
        Home::new("[machines.ssh.gpu-box]\nhost = \"gpu.example\"\nworkdir = \"/srv\"\n");
    let sub = home.attach("");
    let flow = "a-flow";
    for given in ["://invalid", "nope/x", "ssh@nobody-saved-this/x"] {
        let why = home.unread(&json!({"sub": sub, "flow": flow, "flow_env": given}));
        assert!(why.contains("flow_env="), "{why}");
    }
    // One that is, of a machine that is saved, stands in the way of nothing: a start that names
    // no flow is refused for that.
    for given in ["ssh@gpu-box/srv/work", "ssh@gpu-box", "near/tmp", ""] {
        let given = json!({"sub": sub, "flow_env": given});
        let said = home.refused("epic.start", given);
        assert_eq!(said, (409, "a flow to start is named".to_owned()));
    }
    let said = home.client.does("epic.status", json!({"sub": sub}));
    assert_eq!((&said["state"], &said["run"]), (&json!("idle"), &json!(0)));
    home.stops("");
}

/// REQ-DAEMON-010: a `flow_env` is one env spec. One that reads as several is refused with 400,
/// in the words of `flows.check`, whatever flow is named; a comma no `<role>=` follows, or one in
/// brackets, is of the directory.
#[test]
fn req_daemon_010_a_flow_env_of_several_environments_is_refused() {
    let mut home = Home::new("");
    let sub = home.attach("");
    for (given, n) in [
        ("near/srv,gpu=near/data", 2),
        ("near/srv, gpu=near/data,cpu=near/x", 3),
    ] {
        for flow in ["a-flow", "git+https://x.example/y#z", ""] {
            let why = home.unread(&json!({"sub": sub, "flow": flow, "flow_env": given}));
            let whole = format!("flow_env '{given}': names {n} environments, not one");
            assert_eq!(why, whole, "{flow}");
        }
    }
    let why = home.unread(&json!({"sub": sub, "flow_env": "near/tmp/lr,seed=3"}));
    assert!(
        why.starts_with("-e 'seed=3': '3' is not a driver; "),
        "{why}"
    );
    for given in ["near/tmp/a,b", "near/tmp/lr,3=seed", "near/tmp/[lr,seed=3]"] {
        let said = home.refused("epic.start", json!({"sub": sub, "flow_env": given}));
        assert_eq!(said, (409, "a flow to start is named".to_owned()));
    }
    let said = home.client.does("epic.status", json!({"sub": sub}));
    assert_eq!((&said["state"], &said["run"]), (&json!("idle"), &json!(0)));
    home.stops("");
}

/// REQ-DAEMON-012 (An agent role nobody filled): the refusal names the role, and the agent the
/// author of the flow meant for it, as the `-a` that takes it. No agent is started.
#[test]
fn req_daemon_012_a_role_nobody_filled_is_refused_with_the_agent_its_author_meant() {
    let mut home = Home::new("");
    let sub = home.attach("");
    let mut start = tasked(&home.env, &sub, "return");
    start["agents"] = json!({});
    let at = home.env.workspace.join("tasked/spec.json");
    let spec: Value = serde_json::from_str(&std::fs::read_to_string(&at).unwrap()).unwrap();
    let mut asks = |defaults: &[(&str, Option<&str>)]| {
        let mut spec = spec.clone();
        let role = spec["agents"][0].clone();
        let roles = defaults.iter().map(|(name, default)| {
            let mut role = role.clone();
            role["name"] = json!(name);
            if let Some(default) = default {
                role["default_agent"] = json!(default);
            }
            role
        });
        spec["agents"] = roles.collect();
        std::fs::write(&at, spec.to_string()).unwrap();
        let (code, why) = home.refused("epic.start", start.clone());
        assert_eq!(code, 409, "{why}");
        why
    };
    let needs = "needs an agent for 'coder'; specify each with -a ROLE=CLI/MODEL:EFFORT";
    let why = asks(&[("coder", Some("claude/opus:high"))]);
    let meant = format!("{needs}; its author suggests -a coder=claude/opus:high");
    assert!(why.ends_with(&meant), "{why}");
    let why = asks(&[
        ("coder", Some("double/m")),
        ("critic", None),
        ("judge", Some("$(id)/m;n")),
    ]);
    let meant = "; its author suggests -a coder=double/m -a 'judge=$(id)/m;n'";
    assert!(why.contains("'coder', 'critic', 'judge'"), "{why}");
    assert!(why.ends_with(meant), "{why}");
    for none in [None, Some("double/m\u{1b}[2J")] {
        let why = asks(&[("coder", none)]);
        assert!(why.ends_with(needs), "{why}");
    }
    let said = home.client.does("epic.status", json!({"sub": sub}));
    assert_eq!((&said["state"], &said["run"]), (&json!("idle"), &json!(0)));
    assert!(!home.env.workspace.join("tasked/waiting").exists());
    home.stops("");
}

/// REQ-DAEMON-024: a settings file nobody can read refuses only what would write it, and what is
/// wrong with a start is said as ever.
#[test]
fn a_settings_file_left_half_edited_hides_nothing() {
    let mut home = Home::new("");
    let sub = home.attach("");
    let at = home.env.settings_toml();
    let broken = "[look]\nno line of TOML\n";
    std::fs::write(&at, broken).unwrap();
    for given in ["", "near/tmp"] {
        let said = home.refused("epic.start", json!({"sub": sub, "flow_env": given}));
        assert_eq!(said, (409, "a flow to start is named".to_owned()));
    }
    let given = json!({"sub": sub, "flow": "x"});
    let (_, why) = home.refused("epic.start", given);
    assert!(!why.contains("settings.toml"), "{why}");
    assert_eq!(std::fs::read_to_string(&at).unwrap(), broken);
    home.stops("");
}

/// REQ-DAEMON-005: what is no start of this host's is refused 409, or 410 where nothing is
/// attached.
#[test]
fn a_start_that_is_none_is_refused() {
    let mut home = Home::new("");
    let (code, _) = home.refused("epic.start", json!({"sub": "s9", "flow": "x"}));
    assert_eq!(code, 410);
    let sub = home.attach("chat:abc");
    // Whatever flow it names, there or not, and whatever else is wrong with it.
    for more in [json!({}), json!({"flow": "x"}), json!({"flow_env": "://"})] {
        let mut given = json!({"sub": sub});
        let all = given.as_object_mut().unwrap();
        all.extend(more.as_object().unwrap().clone());
        let said = home.refused("epic.start", given);
        assert_eq!(said, (409, "a chat is started with chat.start".to_owned()));
    }
    home.stops("chat:abc");
}

/// REQ-DAEMON-028: with nothing running there is nothing to stop.
#[test]
fn nothing_running_is_not_stopped() {
    let mut home = Home::new("");
    let sub = home.attach("");
    for method in ["epic.stop", "epic.force"] {
        let said = home.refused(method, json!({"sub": sub}));
        let why = "no flow is running, so there is nothing to stop";
        assert_eq!(said, (409, why.to_owned()));
    }
    home.stops("");
}
