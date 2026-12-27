//! Black-box tests of what a client is told of the standard error of an agent's CLI, over a
//! harness driver of format 1 whose turns are written ahead.

mod common;

use proptest::prelude::*;
use proptest::strategy::ValueTree;
use proptest::test_runner::TestRunner;
use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked};
use common::{DaemonGuard, IsolatedEnv, RpcClient};

/// What an account of the double keeps in its variables: a key, a value of several lines, two that
/// overlap where one follows the other, one that begins a key of nobody's, and a word.
const KEPT: [(&str, &str); 6] = [
    ("DOUBLE_KEY", "my-own-gateway-key"),
    (
        "DOUBLE_PEM",
        "-----BEGIN-----\r\nMIIEpAIBAAKCAQEA7\nshort\n",
    ),
    ("DOUBLE_ONE", "alpha-bravo-charlie"),
    ("DOUBLE_TWO", "charlie-delta-echo"),
    ("DOUBLE_HALF", "ghp_begin"),
    ("DOUBLE_WORD", "true"),
];

struct Epic {
    env: IsolatedEnv,
    client: RpcClient,
    sub: Value,
    _daemon: DaemonGuard,
}

impl Epic {
    /// A workspace whose epics are watched, with an account of the double.
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let daemon = env.spawn_foreground();
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        let account = env.data.join("hmz/providers/double/work");
        std::fs::create_dir_all(&account).unwrap();
        let kept: Value = KEPT.iter().map(|(name, one)| (*name, *one)).collect();
        let said = json!({"way": "key", "env": kept, "args": [], "made": ""});
        std::fs::write(account.join("provider.json"), said.to_string()).unwrap();
        let workspace = json!({"workspace": env.workspace});
        let sub = client.does("epic.attach", workspace)["sub"].clone();
        Self {
            env,
            client,
            sub,
            _daemon: daemon,
        }
    }

    /// Starts an epic whose one turn takes these steps, as an agent.
    fn starts(&mut self, agent: &str, steps: &Value) {
        let mut start = tasked(&self.env, &self.sub, &format!("do {steps}"));
        start["agents"] = json!({"worker": agent});
        self.client.does("epic.start", start);
    }

    /// What this client was told until the epic had ended.
    fn told(&mut self) -> Vec<Value> {
        let mut told = Vec::new();
        loop {
            let one = self.client.next().expect("it goes on");
            let one = one["params"]["message"].clone();
            told.push(one);
            if told.last().unwrap()["type"] == "ended" {
                return told;
            }
        }
    }

    /// The epic whose one turn takes these steps, and what was printed of it.
    fn printed(&mut self, agent: &str, steps: &Value) -> Vec<String> {
        self.starts(agent, steps);
        let told = self.told();
        let ended = told.last().unwrap();
        assert_eq!(ended["how"], "done", "{ended}");
        texts(&told)
    }

    /// What a client that attaches now is told of what was.
    fn history(&self) -> Vec<Value> {
        let mut later = RpcClient::connect(&self.env.sock());
        later.hello();
        let workspace = json!({"workspace": self.env.workspace});
        later.does("epic.attach", workspace);
        let mut told = Vec::new();
        while told.last().is_none_or(|one: &Value| one["type"] != "live") {
            let one = later.next().expect("it goes on");
            told.push(one["params"]["message"].clone());
        }
        told
    }
}

impl Drop for Epic {
    fn drop(&mut self) {
        if !std::thread::panicking() {
            leaves(&self.env, &mut self.client);
        }
    }
}

fn texts(told: &[Value]) -> Vec<String> {
    let printed = told.iter().filter(|one| one["type"] == "printed");
    printed
        .map(|one| one["text"].as_str().unwrap().to_owned())
        .collect()
}

/// REQ-DAEMON-054: each client is told each line, of a turn or of none, in the order they came,
/// and nothing of who wrote it.
#[test]
fn req_daemon_054_a_line_of_a_cli_is_told_to_every_client() {
    let mut epic = Epic::new();
    let mut other = RpcClient::connect(&epic.env.sock());
    other.hello();
    let workspace = json!({"workspace": epic.env.workspace});
    other.does("epic.attach", workspace);
    epic.starts(
        "double/m",
        &json!([
            {"printed": "warn: no such setting"},
            {"printed": "", "of": null},
            {"printed": "  of no turn", "of": null},
            {"say": "hi"},
            {"printed": "last"},
        ]),
    );
    let told = epic.told();
    let lines = ["warn: no such setting", "", "  of no turn", "last"];
    assert_eq!(texts(&told), lines);
    for line in lines {
        let one = hears(&mut other, "printed");
        assert_eq!(one["text"], line);
        let keys: Vec<_> = one.as_object().unwrap().keys().collect();
        assert_eq!(keys.len(), 3, "{one}");
        assert!(one["seq"].is_u64());
    }
    // What it said is told as it was, and no line as something it said.
    let mut said = told.iter().filter(|one| one["type"] == "event");
    assert!(said.any(|one| one["kind"] == "text" && one["text"] == "hi"));
    let mut said = told.iter().filter(|one| one["type"] == "event");
    assert!(!said.any(|one| one["text"] == "last"));
}

/// REQ-DAEMON-054: a client that attaches later is told it among what was, in its place, and it is
/// written nowhere beside the epic's record.
#[test]
fn req_daemon_054_a_client_that_attaches_later_is_told_it() {
    let mut epic = Epic::new();
    let steps = json!([{"printed": "warn: one"}, {"say": "hi"}, {"printed": "warn: two"}]);
    assert_eq!(epic.printed("double/m", &steps), ["warn: one", "warn: two"]);
    let history = epic.history();
    assert_eq!(texts(&history), ["warn: one", "warn: two"]);
    let at = |is: &dyn Fn(&Value) -> bool| history.iter().position(is).unwrap();
    let said = at(&|one| one["type"] == "event" && one["kind"] == "text");
    assert!(at(&|one| one["text"] == "warn: one") < said);
    assert!(said < at(&|one| one["text"] == "warn: two"));
    let kept = walkdir::WalkDir::new(epic.env.data.join("hmz/epics")).into_iter();
    for one in kept
        .map(Result::unwrap)
        .filter(|one| one.file_type().is_file())
    {
        let kept = std::fs::read(one.path()).unwrap();
        let kept = String::from_utf8_lossy(&kept);
        // Its journal has the task, which is what was asked and says these lines too.
        let kept: Vec<_> = kept.lines().filter(|line| !line.contains("do [")).collect();
        assert!(!kept.concat().contains("warn: "), "{one:?}: {kept:?}");
    }
}

/// REQ-DAEMON-054: with a driver that sends none, nothing its CLI writes is told.
#[test]
fn req_daemon_054_a_driver_that_sends_none_is_as_it_was() {
    let mut epic = Epic::new();
    let none: [&str; 0] = [];
    assert_eq!(epic.printed("double/m", &json!([{"say": "hi"}])), none);
}

/// REQ-DAEMON-054: a line of a session no epic has is told to nobody, and the turn goes on.
#[test]
fn req_daemon_054_a_line_of_a_session_nobody_has_is_told_to_nobody() {
    let mut epic = Epic::new();
    let steps = json!([
        {"printed": "whose?", "in": "nobody's"},
        {"printed": "ours"},
        {"say": "hi"},
    ]);
    assert_eq!(epic.printed("double/m", &steps), ["ours"]);
    assert_eq!(texts(&epic.history()), ["ours"]);
}

/// REQ-DAEMON-055: what a driver struck out nothing of is struck out here, as it is told and as it
/// is kept for whoever attaches later.
#[test]
fn req_daemon_055_no_credential_is_told_or_kept() {
    let mut epic = Epic::new();
    let key = format!("ghp_{}", "aBcDeF".repeat(6));
    let steps = json!([
        {"printed": "401 for my-own-gateway-key"},
        {"printed": format!("using {key}"), "of": null},
        {"printed": "MIIEpAIBAAKCAQEA7"},
    ]);
    let struck = ["401 for [redacted]", "using [redacted]", "[redacted]"];
    assert_eq!(epic.printed("double@work/m", &steps), struck);
    let history = epic.history();
    assert_eq!(texts(&history), struck);
}

/// REQ-DAEMON-055: wherever in a line a credential stands, and beside whatever.
#[test]
fn req_daemon_055_no_credential_is_told_wherever_it_stands() {
    let secrets = prop::sample::select(vec![
        "my-own-gateway-key",
        "-----BEGIN-----",
        "MIIEpAIBAAKCAQEA7",
        "alpha-bravo-charlie",
        "charlie-delta-echo",
        "alpha-bravo-charlie-delta-echo",
        "ghp_beginAndGoesOnForAWhile",
        "sk-a1B2a1B2a1B2a1B2",
    ]);
    let noise = "[abcxyz019.# \u{e9}\u{4e2d}\u{1f680}]{0,30}";
    let parts = prop::collection::vec((secrets, noise), 1..5);
    let mut runner = TestRunner::deterministic();
    let (mut steps, mut struck) = (Vec::new(), Vec::new());
    for _ in 0..200 {
        let drawn = (noise, &parts).new_tree(&mut runner).unwrap().current();
        let (mut line, mut told) = (drawn.0.clone(), drawn.0);
        for (secret, after) in drawn.1 {
            line += &format!(" {secret} {after}");
            told += &format!(" [redacted] {after}");
        }
        steps.push(json!({"printed": line}));
        struck.push(told);
    }
    let mut epic = Epic::new();
    let told = epic.printed("double@work/m", &json!(steps));
    for (told, struck) in told.iter().zip(&struck) {
        assert_eq!(told, struck);
    }
    assert_eq!(told.len(), struck.len());
    assert_eq!(texts(&epic.history()), struck);
}
