//! Black-box tests of `nous.*`: the nous book in `settings.toml`, and what harnesses say they run.

mod common;

use std::os::unix::fs::PermissionsExt;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::drivers::{Driver, daemon, settings};
use common::{DaemonGuard, IsolatedEnv, RpcClient};

const FAULTS: [&str; 13] = [
    "contended",
    "spent",
    "throttled",
    "refused",
    "unlisted",
    "retired",
    "missing",
    "sandboxed",
    "unmirrored",
    "fenced",
    "killed",
    "dropped",
    "*",
];

struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
    one: Driver,
    two: Driver,
}

impl Home {
    fn new(said: &str) -> Self {
        let env = IsolatedEnv::new();
        settings(&env, said);
        let advisory = json!({"models": {"advisory": ["said"]}});
        let one = Driver::install(&env, "one", 1, &["first"], advisory);
        let two = Driver::install(&env, "two", 2, &[], json!({}));
        Self {
            daemon: Some(daemon(&env)),
            env,
            one,
            two,
        }
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn settings(&self) -> String {
        std::fs::read_to_string(self.env.settings_toml()).unwrap()
    }
}

fn named<'a>(listed: &'a Value, name: &str) -> &'a Value {
    let mut all = listed["nous"].as_array().unwrap().iter();
    all.find(|one| one["name"] == name)
        .unwrap_or_else(|| panic!("no {name} in {listed}"))
}

fn names(listed: &Value) -> Vec<&str> {
    let all = listed["nous"].as_array().unwrap().iter();
    all.map(|one| one["name"].as_str().unwrap()).collect()
}

fn refused(client: &mut RpcClient, method: &str, params: Value, code: i64, why: &str) {
    let said = client.call(method, params);
    assert_eq!(said["error"]["code"], code, "{said}");
    assert_eq!(said["error"]["message"], why);
}

/// A node as the daemon says one.
fn node(id: &str, uses: &str, on: Value) -> Value {
    json!({"id": id, "use": uses, "balance": "", "among": [], "spread": 0, "on": on})
}

/// Written whole to the settings, for this and every later daemon.
#[test]
fn a_nous_is_kept_whole_for_every_later_daemon() {
    let mut home = Home::new("");
    let mut client = home.client();
    let graph = json!({
        "start": "a",
        "nodes": [
            {"id": "a", "balance": "round-robin", "spread": 1,
             "among": [{"nous": "first/m:auto", "weight": 3}, "one@work/m:high"],
             "on": {"refused": "c"}, "next": "b"},
            {"id": "b", "use": "two/x"},
            {"id": "c", "use": "one/y"},
        ],
    });
    let asked = json!({
        "name": "smart", "tries": 2, "policy": "linear", "timeout": 90, "graph": graph,
        "then": ["two/x", "one/y"],
    });
    let listed = client.does("nous.set", asked);
    let whole = json!({
        "name": "smart", "virtual": true, "tries": 2, "policy": "linear", "timeout": 90.0,
        "graph": {
            "start": "a",
            "nodes": [
                {"id": "a", "use": "", "balance": "round-robin", "spread": 1,
                 "among": [{"nous": "one/m", "weight": 3}, {"nous": "one@work/m:high", "weight": 1}],
                 "on": {"refused": "c", "*": "b"}},
                node("b", "two/x", json!({})),
                node("c", "one/y", json!({})),
            ],
        },
        "then": {
            "start": "n1",
            "nodes": [node("n1", "two/x", json!({"*": "n2"})), node("n2", "one/y", json!({}))],
        },
    });
    assert_eq!(named(&listed, "smart"), &whole);
    let written: toml::Value = home.settings().parse().unwrap();
    let kept = &written["nous"]["smart"];
    assert_eq!(kept["then"], toml::Value::from(vec!["two/x", "one/y"]));
    let node = &kept["graph"]["nodes"]["a"];
    assert_eq!(node["among"]["one/m"].as_integer(), Some(3));
    assert_eq!(node["on"]["*"].as_str(), Some("b"));
    assert_eq!(kept["graph"]["nodes"]["b"]["use"].as_str(), Some("two/x"));
    conforms(&written);

    home.daemon.take();
    home.daemon = Some(daemon(&home.env));
    let again = home.client().does("nous.list", json!({}));
    assert_eq!(named(&again, "smart"), &whole);
}

/// What is written is as `settings.schema.json` states.
fn conforms(written: &toml::Value) {
    let schema = include_str!("../../../protocol/daemon/schemas/settings.schema.json");
    let schema: Value = serde_json::from_str(schema).unwrap();
    let schema = jsonschema::validator_for(&schema).unwrap();
    let written = serde_json::to_value(written).unwrap();
    let whys: Vec<String> = schema
        .iter_errors(&written)
        .map(|why| format!("{}: {why}", why.instance_path()))
        .collect();
    assert!(whys.is_empty(), "{whys:#?}");
}

/// An invalid one is refused, and leaves the settings as they were.
#[test]
fn an_invalid_nous_is_refused_and_changes_nothing() {
    let home = Home::new("[nous.a]\ngraph = \"one/m\"\n");
    let mut client = home.client();
    client.does("nous.set", json!({"name": "b", "graph": ["a", "two/x"]}));
    let was = home.settings();
    let edge = |on: Value| {
        json!({"start": "x", "nodes": [
            {"id": "x", "use": "one/m", "on": on}, {"id": "y", "use": "one/m"}]})
    };
    let balance = |by: &str, among: Value| json!({"start": "x", "nodes": {"x": {"balance": by, "among": among}}});
    let shape = "say it as HARNESS[@ACCOUNT]/MODEL[:EFFORT] or a name.";
    for (asked, why) in [
        (
            json!({"name": "c", "graph": "nobody"}),
            "c names nobody, which is no nous written down",
        ),
        (
            json!({"name": "a", "graph": "b"}),
            "b -> a -> b comes round",
        ),
        (json!({"name": "c", "graph": "c"}), "c -> c comes round"),
        (
            json!({"name": "one/m", "then": "a"}),
            "a -> one/m -> a comes round",
        ),
        (
            json!({"name": "one", "graph": "one/m"}),
            &format!("one is not a nous: {shape}"),
        ),
        (
            json!({"name": "no/m", "tries": 1}),
            &format!("no/m is not a nous: {shape}"),
        ),
        (
            json!({"name": "c"}),
            "c is a virtual nous, and needs a graph",
        ),
        (
            json!({"name": "one/m", "graph": "two/x"}),
            "one/m is a concrete nous, and has no graph",
        ),
        (
            json!({"name": "c", "graph": "one/m", "policy": "x"}),
            "x is no way of waiting.",
        ),
        (
            json!({"name": "c", "graph": {}}),
            "a graph's nodes are a mapping or a list",
        ),
        (
            json!({"name": "c", "graph": {"nodes": []}}),
            "c: a graph needs a node",
        ),
        (
            json!({"name": "c", "graph": edge(json!({"nope": "y"}))}),
            "c: node x: 'nope' is no fault class",
        ),
        (
            json!({"name": "c", "graph": edge(json!({"*": "z"}))}),
            "c: node x goes to 'z', which is no node",
        ),
        (
            json!({"name": "c", "graph": edge(json!({"*": "x"}))}),
            "c: the edges come round at node x",
        ),
        (
            json!({"name": "c", "graph": edge(json!({}))}),
            "c: y cannot be reached from the start",
        ),
        (
            json!({"name": "c", "graph": balance("dice", json!({"one/m": 1}))}),
            "c: node x: 'dice' is no strategy: \
             shuffle, round-robin, least-busy, latency, usage, cost",
        ),
        (
            json!({"name": "c", "graph": balance("cost", json!({"one/m": 1, "first/m": 2}))}),
            "c: node x names one/m twice",
        ),
        (
            json!({"name": "c", "graph": balance("cost", json!({}))}),
            "c: node x balances nothing",
        ),
        (
            json!({"name": "one/m", "tries": -1}),
            "Say tries as how many more goes, 0 or more.",
        ),
        (
            json!({"name": "one/m", "timeout": -1}),
            "Say timeout in seconds, or 0 for no limit.",
        ),
    ] {
        for method in ["nous.check", "nous.set"] {
            refused(&mut client, method, asked.clone(), 400, why);
        }
    }
    assert_eq!(home.settings(), was);
}

/// One in use is not cleared.
#[test]
fn a_nous_in_use_is_not_cleared() {
    let home = Home::new("");
    let mut client = home.client();
    client.does("nous.set", json!({"name": "a", "graph": "one/m"}));
    client.does("nous.set", json!({"name": "b", "graph": "a"}));
    let was = home.settings();
    refused(
        &mut client,
        "nous.clear",
        json!({"name": "a"}),
        400,
        "b still names a",
    );
    let why = "Nothing is written down against c.";
    refused(&mut client, "nous.clear", json!({"name": "c"}), 404, why);
    assert_eq!(home.settings(), was);
    client.does("nous.clear", json!({"name": "b"}));
    let listed = client.does("nous.clear", json!({"name": "a"}));
    assert_eq!(names(&listed), Vec::<&str>::new());
}

/// `nous.rename`: every graph that names it follows.
#[test]
fn a_nous_renamed_is_renamed_wherever_it_is_named() {
    let home = Home::new("");
    let mut client = home.client();
    client.does("nous.set", json!({"name": "a", "graph": "one/m"}));
    client.does(
        "nous.set",
        json!({"name": "b", "graph": "a", "then": ["a"]}),
    );
    let listed = client.does("nous.rename", json!({"name": "a", "to": "z"}));
    assert_eq!(named(&listed, "z")["graph"]["nodes"][0]["use"], "one/m");
    let b = named(&listed, "b");
    let uses = |of: &str| b[of]["nodes"][0]["use"].clone();
    assert_eq!((uses("graph"), uses("then")), (json!("z"), json!("z")));
    let was = home.settings();
    for (name, to, why) in [
        ("a", "c", "'a' is no virtual nous written down"),
        ("z", "b", "b is already a nous"),
        ("z", "one", "'one' cannot name a virtual nous"),
        ("z", "no way", "'no way' cannot name a virtual nous"),
    ] {
        let asked = json!({"name": name, "to": to});
        refused(&mut client, "nous.rename", asked, 400, why);
    }
    assert_eq!(home.settings(), was);
}

/// `nous.check`: answers as `nous.list` would once it was written, and writes nothing.
#[test]
fn a_nous_is_checked_without_writing_it() {
    let home = Home::new("");
    let mut client = home.client();
    client.does("nous.set", json!({"name": "a", "graph": "one/m"}));
    client.does("nous.set", json!({"name": "b", "graph": "a"}));
    let was = home.settings();
    let listed = client.does("nous.check", json!({"name": "a", "graph": "first/n:auto"}));
    assert_eq!(names(&listed), ["b", "a"]);
    assert_eq!(named(&listed, "a")["graph"]["nodes"][0]["use"], "one/n");
    // One that says nothing would not be kept.
    let listed = client.does("nous.check", json!({"name": "one/m"}));
    assert_eq!(names(&listed), ["a", "b"]);
    assert_eq!(home.settings(), was);
}

/// `nous.list`: an entry that is no nous is ignored, and an effort is the harness's own word.
/// settings.schema.json names no `fallbacks`, which 0.3 wrote: it is not read, and a write of the
/// nous leaves it in the file as it stands.
#[test]
fn what_cannot_be_read_is_ignored() {
    let old = "[[fallbacks]]\nspec = \"two/x\"   # of old\ntries = 2\nto = [\"one/m\"]\n";
    let home = Home::new(&format!(
        "[nous.\"nope/m\"]\ntries = 1\n[nous.round]\ngraph = \"round\"\n[nous.\"one/m:high\"]\n\
         tries = 1\npolicy = \"nope\"\n{old}"
    ));
    let mut client = home.client();
    let listed = client.does("nous.list", json!({}));
    assert_eq!(names(&listed), ["one/m:high"]);
    assert_eq!(named(&listed, "one/m:high")["policy"], "exponential-jitter");
    assert_eq!(listed["default"], "exponential-jitter");
    assert_eq!(listed["faults"], json!(FAULTS));
    let said = |of: &str| -> Vec<String> {
        let all = listed[of].as_array().unwrap().iter();
        all.map(|one| one["name"].as_str().unwrap().to_owned())
            .collect()
    };
    let policies = [
        "none",
        "constant",
        "linear",
        "exponential",
        "exponential-jitter",
        "fibonacci",
    ];
    assert_eq!(said("policies"), policies);
    let strategies = [
        "shuffle",
        "round-robin",
        "least-busy",
        "latency",
        "usage",
        "cost",
    ];
    assert_eq!(said("strategies"), strategies);
    client.does("nous.set", json!({"name": "a", "graph": "one/m"}));
    let kept = home.settings();
    assert!(kept.contains(old), "{kept}");
    assert!(!kept.contains("round"), "{kept}");
}

/// What names a harness that is not here is not listed, and is there again with its driver.
#[test]
fn what_names_a_harness_that_is_away_is_not_lost() {
    let home = Home::new(
        "[nous.\"away/m\"]\ntries = 2\n[nous.both]\ngraph = [\"away@work/m:high\", \"one/m\"]\n",
    );
    let mut client = home.client();
    let listed = client.does("nous.set", json!({"name": "a", "graph": "one/m"}));
    assert_eq!(names(&listed), ["a"]);
    client.does("nous.rename", json!({"name": "a", "to": "b"}));
    client.does("nous.clear", json!({"name": "b"}));
    let _away = Driver::install(&home.env, "away", 30, &[], json!({}));
    let listed = client.does("nous.list", json!({}));
    assert_eq!(names(&listed), ["away/m", "both"]);
    assert_eq!(named(&listed, "away/m")["tries"], 2);
    let nodes = &named(&listed, "both")["graph"]["nodes"];
    assert_eq!(nodes[0]["use"], "away@work/m:high");
}

/// An entry whose driver is away is one written down as any other: what it names
/// is not cleared under it, a rename follows into it, and its own name is taken.
#[test]
fn an_entry_that_is_away_still_names_and_is_named() {
    let home = Home::new(
        "[nous.cheap]\ngraph = \"one/m\"\n[nous.\"away/m\"]\ntries = 1\nthen = \"cheap\"\n\
         [nous.both]\ngraph = { start = \"a\", nodes = { a = { balance = \"cost\", among = { \
         \"away/m\" = 2, cheap = 3 } } } }\n[nous.over]\ngraph = \"both\"\n",
    );
    let mut client = home.client();
    let was = home.settings();
    for (method, asked, code, why) in [
        (
            "nous.clear",
            json!({"name": "cheap"}),
            400,
            "away/m still names cheap",
        ),
        (
            "nous.clear",
            json!({"name": "both"}),
            400,
            "over still names both",
        ),
        (
            "nous.rename",
            json!({"name": "cheap", "to": "both"}),
            400,
            "both is already a nous",
        ),
        (
            "nous.clear",
            json!({"name": "away/n"}),
            404,
            "Nothing is written down against away/n.",
        ),
    ] {
        refused(&mut client, method, asked, code, why);
    }
    assert_eq!(home.settings(), was);

    client.does("nous.rename", json!({"name": "cheap", "to": "frugal"}));
    // `over` names one that is away, and is no reason to refuse any other.
    client.does("nous.set", json!({"name": "a", "graph": "frugal"}));
    let asked = json!({"name": "frugal", "graph": ["one/m", "both"]});
    let why = "frugal names both, which is no nous written down";
    for method in ["nous.set", "nous.check"] {
        refused(&mut client, method, asked.clone(), 400, why);
    }

    let away = Driver::install(&home.env, "away", 30, &[], json!({}));
    let listed = client.does("nous.set", json!({"name": "b", "graph": "one/m"}));
    let mut all = names(&listed);
    all.sort_unstable();
    assert_eq!(all, ["a", "away/m", "b", "both", "frugal", "over"]);
    assert_eq!(
        named(&listed, "away/m")["then"]["nodes"][0]["use"],
        "frugal"
    );
    let among = json!([{"nous": "away/m", "weight": 2}, {"nous": "frugal", "weight": 3}]);
    assert_eq!(named(&listed, "both")["graph"]["nodes"][0]["among"], among);

    // Away again, it is cleared by its name as any other, and nothing is left of it.
    std::fs::remove_dir_all(&away.0).unwrap();
    client.does("nous.clear", json!({"name": "over"}));
    client.does("nous.clear", json!({"name": "both"}));
    client.does("nous.clear", json!({"name": "away/m:auto"}));
    let settings = home.settings();
    assert!(
        !settings.contains("away") && !settings.contains("both"),
        "{settings}"
    );
    client.does("nous.clear", json!({"name": "a"}));
    client.does("nous.clear", json!({"name": "frugal"}));
}

/// A nous that would come round once a driver is back is refused before it is, by
/// an entry written against the nous it names or against that one without its effort.
#[test]
fn what_comes_round_through_an_entry_that_is_away_is_refused() {
    let home = Home::new(
        "[nous.cheap]\ngraph = \"two/m\"\n[nous.\"one/m\"]\nthen = [\"away/m\", \"cheap\"]\n",
    );
    let mut client = home.client();
    for name in ["one/m", "one/m:high"] {
        let asked = json!({"name": "cheap", "graph": name});
        let why = format!("cheap -> {name} -> cheap comes round");
        refused(&mut client, "nous.set", asked, 400, &why);
    }
    // One with its own entry goes by that alone.
    client.does("nous.set", json!({"name": "one/m:high", "tries": 1}));
    client.does("nous.set", json!({"name": "cheap", "graph": "one/m:high"}));
}

/// Settings that cannot be read are never written over.
#[test]
fn settings_that_cannot_be_read_are_left_alone() {
    let home = Home::new("");
    let mut client = home.client();
    std::fs::write(home.env.settings_toml(), "nous = [").unwrap();
    let said = client.call("nous.set", json!({"name": "a", "graph": "one/m"}));
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("settings.toml"), "{why}");
    for (method, asked) in [
        ("nous.rename", json!({"name": "a", "to": "b"})),
        ("nous.clear", json!({"name": "a"})),
    ] {
        let said = client.call(method, asked);
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains("settings.toml"), "{why}");
    }
    // What does not write them answers as though nothing were set.
    let listed = client.does("nous.list", json!({}));
    assert_eq!(
        (&listed["nous"], &listed["concrete"]),
        (&json!([]), &json!(["one/said"]))
    );
    let listed = client.does("nous.check", json!({"name": "a", "graph": "one/m"}));
    assert_eq!(names(&listed), ["a"]);
    client.does("nous.scan", json!({}));
    assert_eq!(home.settings(), "nous = [");
}

/// `nous.scan`: every installed harness, as each of its accounts, and those that would not say.
#[test]
fn a_scan_asks_every_account_of_every_harness_here() {
    let home = Home::new("");
    let mut client = home.client();
    let listed = client.does("nous.list", json!({}));
    assert_eq!(listed["concrete"], json!(["one/said"]));
    assert_eq!(listed["scanning"], false);
    let answers = json!({"KEY": "hush-hush"});
    let made = json!({"cli": "one", "name": "work", "way": "env", "answers": answers});
    client.does("accounts.create", made);
    let model = |name: &str| json!([{"name": name, "efforts": ["high"]}]);
    let why = "hush-hush is no key";
    home.one
        .says("models.json", &json!({"": model("a"), "work": why}));
    home.two.says("models.json", &json!({"": model("b:x")}));
    let found = client.does("nous.scan", json!({}));
    assert_eq!(
        found["concrete"],
        json!(["one/a", "one@work/said", "two/b:x:auto"])
    );
    let failed = found["failed"].as_array().unwrap();
    let why = failed[0]["why"].as_str().unwrap();
    assert!(why.ends_with("*** is no key"), "{why}");
    let expected = json!([{"cli": "one", "account": "work", "why": why}]);
    assert_eq!(found["failed"], expected);
    assert_eq!(found["scanning"], false);
    assert!(!found.to_string().contains("hush-hush"));

    // One whose program, or whose driver's own needs, are not here is not asked.
    std::fs::write(home.two.0.join("missing"), "").unwrap();
    let here = Home::new("");
    std::fs::write(here.two.0.join("missing"), "").unwrap();
    let found = here.client().does("nous.scan", json!({}));
    let failed = found["failed"].as_array().unwrap();
    assert!(failed.iter().all(|one| one["cli"] == "one"), "{failed:?}");
    assert!(here.two.asked("models.list").is_empty());
}

/// `nous.scan`: one asked for while another is going waits for it, and is answered what it found.
#[test]
fn scans_wait_for_the_one_going() {
    let home = Home::new("");
    std::fs::write(home.one.0.join(".wait"), "").unwrap();
    let mut client = home.client();
    let scans =
        |mut client: RpcClient| std::thread::spawn(move || client.does("nous.scan", json!({})));
    let (first, second) = (scans(home.client()), scans(home.client()));
    let until = Instant::now() + Duration::from_secs(5);
    while home.one.asked("models.list").is_empty() {
        assert!(Instant::now() < until);
        std::thread::sleep(Duration::from_millis(10));
    }
    assert_eq!(client.does("nous.list", json!({}))["scanning"], true);
    std::fs::remove_file(home.one.0.join(".wait")).unwrap();
    let (first, second) = (first.join().unwrap(), second.join().unwrap());
    assert_eq!(first["failed"], second["failed"]);
    assert_eq!(home.one.asked("models.list").len(), 1);
    assert_eq!(client.does("nous.list", json!({}))["scanning"], false);
}

/// Has what a harness runs be known to have been asked at `asked`.
fn keeps(env: &IsolatedEnv, cli: &str, asked: &str) {
    let at = env.runtime().join("hmz/models").join(cli);
    std::fs::create_dir_all(&at).unwrap();
    std::fs::set_permissions(env.runtime().join("hmz"), PermissionsExt::from_mode(0o700)).unwrap();
    let said = json!({"asked": asked, "models": []});
    std::fs::write(at.join("_local.json"), said.to_string()).unwrap();
}

/// REQ-DAEMON-045: a daemon asks, as it starts, what was never asked or too long ago, and answers
/// its calls meanwhile.
#[test]
fn a_daemon_that_starts_asks_what_is_stale() {
    let env = IsolatedEnv::new();
    let models = json!({"": [{"name": "m", "efforts": []}]});
    let one = Driver::install(&env, "one", 1, &[], json!({}));
    let two = Driver::install(&env, "two", 2, &[], json!({}));
    let new = Driver::install(&env, "new", 3, &[], json!({}));
    for driver in [&one, &two, &new] {
        driver.says("models.json", &models);
    }
    std::fs::write(new.0.join(".wait"), "").unwrap();
    keeps(&env, "one", "2020-01-01T00:00:00Z");
    keeps(&env, "two", "2999-01-01T00:00:00Z");
    let _daemon = daemon(&env);
    let until = Instant::now() + Duration::from_secs(5);
    while new.asked("models.list").is_empty() {
        assert!(Instant::now() < until, "it was not asked");
        std::thread::sleep(Duration::from_millis(10));
    }
    assert_eq!(one.asked("models.list").len(), 1);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    // It has yet to answer, which no call waits for.
    assert_eq!(client.does("nous.list", json!({}))["scanning"], true);
    std::fs::remove_file(new.0.join(".wait")).unwrap();
    while client.does("nous.list", json!({}))["scanning"] == true {
        assert!(Instant::now() < until);
        std::thread::sleep(Duration::from_millis(10));
    }
    assert!(two.asked("models.list").is_empty());
    let listed = client.does("nous.list", json!({}));
    assert_eq!(listed["concrete"], json!(["new/m", "one/m"]));
}

/// REQ-DAEMON-045: told not to, a daemon that starts asks no harness for its models,
/// which a scan that is asked for does all the same.
#[test]
fn req_daemon_045_a_daemon_told_not_to_asks_nobody() {
    let env = IsolatedEnv::new();
    let one = Driver::install(&env, "one", 1, &[], json!({}));
    one.says("models.json", &json!({"": [{"name": "m", "efforts": []}]}));
    settings(&env, "");
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let until = Instant::now() + Duration::from_secs(1);
    while Instant::now() < until {
        assert_eq!(client.does("nous.list", json!({}))["scanning"], false);
        std::thread::sleep(Duration::from_millis(50));
    }
    assert!(one.asked("models.list").is_empty());
    let found = client.does("nous.scan", json!({}));
    assert_eq!(found["concrete"], json!(["one/m"]));
}

/// `nous.scan`: the asking of a daemon that starts is no scan of everything, which one asked for
/// meanwhile still is.
#[test]
fn a_scan_asked_for_while_the_stale_are_asks_everyone_after() {
    let env = IsolatedEnv::new();
    let one = Driver::install(&env, "one", 1, &[], json!({}));
    let two = Driver::install(&env, "two", 2, &[], json!({}));
    let models = json!({"": [{"name": "m", "efforts": []}]});
    for driver in [&one, &two] {
        driver.says("models.json", &models);
    }
    std::fs::write(one.0.join(".wait"), "").unwrap();
    // One the daemon passes over as it starts, its answer being fresh.
    keeps(&env, "two", "2999-01-01T00:00:00Z");
    let _daemon = daemon(&env);
    let until = Instant::now() + Duration::from_secs(5);
    while one.asked("models.list").is_empty() {
        assert!(Instant::now() < until, "nothing was asked");
        std::thread::sleep(Duration::from_millis(10));
    }
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let scan = std::thread::spawn(move || client.does("nous.scan", json!({})));
    std::thread::sleep(Duration::from_millis(100));
    std::fs::remove_file(one.0.join(".wait")).unwrap();
    let found = scan.join().unwrap();
    assert_eq!(
        (&found["failed"], &found["concrete"]),
        (&json!([]), &json!(["one/m", "two/m"]))
    );
    assert_eq!(found["scanning"], false);
    assert_eq!(one.asked("models.list").len(), 2);
    assert_eq!(two.asked("models.list").len(), 1);
}
