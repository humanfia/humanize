//! What a flow depends on: the Python environment its worker runs in here, the requirements no flow
//! may have, and what is told of the user's sign-ins to what installs them.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::common::RpcClient;
use super::common::flows::leaves;
use super::others::{PYTHON, builds, is_told_nothing, signs_in};
use super::refs::WITHHELD;
use super::{Home, Host, NOWHERE, VERSE, double, put, script};

/// Has what installs find the packages at an index of the test's own alone, and the daemon one of
/// `python` where the user names none. Whoever runs the test may have set any of this.
fn indexed(home: &mut Home, packages: &[&str]) {
    let index = home.at("index");
    let made = Command::new(PYTHON)
        .arg(double("repositories").join("wheels.py"))
        .arg(&index)
        .args(packages)
        .output()
        .unwrap();
    assert!(made.status.success(), "{made:?}");
    // Only one that is no environment's is found by `uv`, which may fetch none.
    let asks = ["-c", "import sys; print(sys.base_prefix + '/bin', end='')"];
    let bin = Command::new(PYTHON).args(asks).output().unwrap().stdout;
    let bin = String::from_utf8(bin).unwrap();
    let path = std::env::var("PATH").unwrap();
    let given = [
        ("PATH", format!("{bin}:{path}")),
        ("UV_INDEX_URL", format!("file://{}", index.display())),
        ("UV_NO_CONFIG", "1".into()),
        ("UV_PYTHON_DOWNLOADS", "never".into()),
        ("HMZ_PYTHON", String::new()),
        ("HMZ_PYTHON_FOUND", PYTHON.into()),
    ];
    let given = given.map(|(name, value)| (name.to_owned(), value));
    home.given.extend(given);
}

/// A flow that depends on something, and what is above the one function of its module, and in it.
fn uses(at: &Path, on: &[&str], above: &str, does: &str) {
    let id = at.file_name().unwrap().to_str().unwrap();
    let text = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         dependencies = {}\n[entries.main]\nfunction = \"__init__:main\"\n",
        json!(on)
    );
    put(&at.join("hmz.toml"), &text);
    let text = format!(
        "{above}\nfrom hmz.flows import *\n\n@flow\n\
         async def main(task, *, agents: AgentCollection, envs: EnvCollection, \
         params: FlowParams, ctx):\n    {does}\n"
    );
    put(&at.join("__init__.py"), &text);
}

/// The environments made for workers here, with whatever else is beside them.
fn made(home: &Home) -> Vec<PathBuf> {
    let all = std::fs::read_dir(home.at("cache/hmz/flow-workers"));
    let all = all.into_iter().flatten().flatten();
    all.map(|one| one.path()).collect()
}

/// A client told of all that is of the workspace.
struct Watching(RpcClient, Value);

impl Watching {
    fn of(home: &Home, mut client: RpcClient) -> Self {
        let workspace = json!({ "workspace": home.env.workspace });
        let sub = client.does("epic.attach", workspace)["sub"].clone();
        Self(client, sub)
    }

    fn starts(&mut self, flow: &Path) -> Value {
        let start = json!({
            "sub": self.1, "flow": flow, "task": "it", "agents": {}, "budget": {"duration": 60},
        });
        self.0.call("epic.start", start)
    }

    /// Runs a flow to its end, and answers all that is told of it.
    fn runs(&mut self, flow: &Path) -> Vec<Value> {
        let said = self.starts(flow);
        assert!(said.get("result").is_some(), "{said}");
        self.ends()
    }

    /// What is told until the run is over.
    fn ends(&mut self) -> Vec<Value> {
        let until = Instant::now() + Duration::from_secs(60);
        let mut told = Vec::<Value>::new();
        while told.last().is_none_or(|one| one["type"] != "ended") {
            assert!(Instant::now() < until, "it does not end: {told:?}");
            let message = self.0.next().map(|said| said["params"]["message"].clone());
            told.extend(message);
        }
        told
    }
}

/// REQ-DAEMON-017 (A flow with dependencies), REQ-FLOW-038: a flow imports what it lists, from an
/// environment that is made once, and nothing that it does not.
#[test]
fn req_daemon_017_a_flow_runs_with_what_it_depends_on() {
    let mut home = Home::new();
    put(&home.env.config.join("git/config"), NOWHERE);
    indexed(&mut home, &["hmz-flowrt", "hmz-sdk", "tiny"]);
    let [tiny, sdk, lacks] = ["lists", "sdk", "lacks"].map(|one| home.at("workspace").join(one));
    let runs = "print(tiny.SAID, subprocess.check_output([f'{sys.prefix}/bin/tiny'], text=True))";
    uses(&tiny, &["tiny>=1"], "import subprocess, sys, tiny", runs);
    let refuses = "raise hmz.sdk.Refused('declined')";
    uses(&sdk, &["hmz-sdk"], "import hmz.sdk", refuses);
    uses(&lacks, &["tiny>=1"], "import hmz.sdk", "pass");
    let (daemon, client) = home.starts();
    let mut watching = Watching::of(&home, client);

    let told = watching.runs(&tiny);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    let said = json!(told).to_string();
    assert!(
        said.contains("tiny is here tiny is here as a program"),
        "{told:?}"
    );
    let all = made(&home);
    let [first] = &all[..] else {
        panic!("one is made: {all:?}")
    };
    let digest = first.file_name().unwrap().to_str().unwrap();
    assert!(digest.bytes().all(|one| one.is_ascii_hexdigit()));
    assert!(first.join("bin/python").exists());

    let told = watching.runs(&sdk);
    let ended = told.last().unwrap();
    assert_eq!(ended["how"], "refused", "{told:?}");
    assert_eq!(made(&home).len(), 2);

    // The interpreter the daemon was told of has it, and that is not the one it runs on.
    let said = watching.starts(&lacks).to_string();
    assert!(said.contains("No module named 'hmz.sdk'"), "{said}");
    assert_eq!(made(&home).len(), 2);

    // Half of one, as where whoever made it was killed, is none.
    std::fs::remove_file(first.join(".hmz-ready")).unwrap();
    std::fs::remove_dir_all(first.join("lib")).unwrap();
    let told = watching.runs(&tiny);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert!(first.join(".hmz-ready").exists());
    assert_eq!(made(&home).len(), 2);
    leaves(&home.env, &mut watching.0);
    drop((daemon, watching));

    // One the user names is as they have it.
    std::fs::remove_dir_all(home.at("cache/hmz/flow-workers")).unwrap();
    home.given.insert("HMZ_PYTHON".into(), PYTHON.into());
    let (_daemon, client) = home.starts();
    let mut watching = Watching::of(&home, client);
    // It is asked by the host alone where what it was last given is known, as here.
    let mut said = watching.starts(&tiny);
    if said.get("result").is_some() {
        said = watching.ends().pop().unwrap();
    }
    assert!(
        said.to_string().contains("No module named 'tiny'"),
        "{said}"
    );
    assert_eq!(made(&home), [""; 0].map(PathBuf::from));
}

/// What a flow prints of where it runs, a line each: its environment, what that was made on, how it
/// calls back, and what of its user's it finds.
const WHERE: &str = "print(sys.prefix, sys.base_prefix, os.environ['HMZ_FLOW_CALLBACK'], \
                     os.environ['MINE'], open(os.environ['HOME'] + '/theirs').read(), sep='\\n')";

/// What a flow that says [`WHERE`] says, once it ended well.
fn says_where(told: &[Value]) -> Vec<String> {
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    let said = told.iter().filter(|one| one["type"] == "printed");
    said.map(|one| one["text"].as_str().unwrap().to_owned())
        .collect()
}

/// REQ-DAEMON-014 (Running a format 0 flow on this machine, What a worker on this machine may
/// reach), REQ-DAEMON-017, REQ-FLOW-013 (Worker on this machine): a flow that depends on nothing
/// runs in an environment of its release too, made once. It calls back on a socket of coganchor's,
/// has all of the daemon's environment and the files of its user, and nothing compiled is left
/// beside it.
#[test]
fn req_daemon_014_a_flow_that_depends_on_nothing_has_an_environment() {
    let mut home = Home::new();
    indexed(&mut home, &["hmz-flowrt"]);
    home.given.insert("MINE".into(), "of the daemon".into());
    let flow = home.at("workspace/where");
    uses(&flow, &[], "import os, sys", WHERE);
    let (_daemon, client) = home.starts();
    put(&home.at("theirs"), "a file of theirs");
    let mut watching = Watching::of(&home, client);
    for _ in 0..2 {
        let said = says_where(&watching.runs(&flow));
        let all = made(&home);
        let [made] = &all[..] else {
            panic!("one is made: {all:?}")
        };
        assert_eq!(said[0], made.canonicalize().unwrap().to_str().unwrap());
        let (_, at) = said[2].split_once(':').unwrap();
        assert!(!at.contains("/flow-"), "{at} is the daemon's");
        assert_eq!(said[3..], ["of the daemon", "a file of theirs"]);
    }
    let beside = std::fs::read_dir(&flow).unwrap().count();
    assert_eq!(beside, 2, "its manifest and its module are all there is");
}

/// REQ-DAEMON-014, REQ-DAEMON-017: what only the code of a flow says is asked of a worker of
/// coganchor's in the environment an epic of the flow runs in, which is made for the question where
/// there is none yet, and not on the interpreter the daemon was told of.
#[test]
fn req_daemon_014_a_flow_is_asked_where_it_runs() {
    let mut home = Home::new();
    indexed(&mut home, &["hmz-flowrt", "tiny"]);
    let mark = home.at("mark");
    let above = format!(
        "import os, pathlib, sys, tiny\npathlib.Path({mark:?}).write_text(\
         '\\n'.join([sys.prefix, os.environ['HMZ_FLOW_CALLBACK']]))"
    );
    let flow = home.at("workspace/.hmz/flows/asked");
    uses(&flow, &["tiny>=1"], &above, "pass");
    let (_daemon, mut client) = home.starts();
    let asked = json!({ "name": "@local/asked", "workspace": home.env.workspace });
    client.does("flows.get", asked);
    let all = made(&home);
    let [first] = &all[..] else {
        panic!("one is made: {all:?}")
    };
    let said = std::fs::read_to_string(&mark).unwrap();
    let [prefix, callback] = said.lines().collect::<Vec<_>>()[..] else {
        panic!("{said}")
    };
    assert_eq!(prefix, first.canonicalize().unwrap().to_str().unwrap());
    let (_, at) = callback.split_once(':').unwrap();
    assert!(!at.contains("/flow-"), "{at} is the daemon's");

    let mut watching = Watching::of(&home, client);
    let told = watching.runs(&flow);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert_eq!(made(&home), all);
}

/// REQ-DAEMON-093: a Python the user names that has `hmz-flowrt` is used as it is, and nothing is
/// made or installed; on one that has not, the environment of REQ-DAEMON-017 is made.
#[test]
fn req_daemon_093_the_python_of_the_user_is_used_as_it_is() {
    let mut home = Home::new();
    indexed(&mut home, &["hmz-flowrt"]);
    home.given.insert("MINE".into(), String::new());
    let flow = home.at("workspace/where");
    uses(&flow, &[], "import os, sys", WHERE);
    let asks = "import sys; print(sys.prefix, sys.base_prefix, sys.base_prefix + '/bin/python3', \
                sep='\\n', end='')";
    let said = Command::new(PYTHON).args(["-c", asks]).output().unwrap();
    let said = String::from_utf8(said.stdout).unwrap();
    let [has, base, lacks] = said.lines().collect::<Vec<_>>()[..] else {
        panic!("{said}")
    };
    for (named, prefix) in [(PYTHON, Some(has)), (lacks, None)] {
        home.given.insert("HMZ_PYTHON".into(), named.into());
        let (_daemon, client) = home.starts();
        put(&home.at("theirs"), "");
        let mut watching = Watching::of(&home, client);
        let said = says_where(&watching.runs(&flow));
        assert_eq!(said[1], base);
        let all = made(&home);
        if let Some(prefix) = prefix {
            assert_eq!(said[0], prefix);
            assert_eq!(all, [""; 0].map(PathBuf::from));
        } else {
            assert_eq!(all.len(), 1, "{all:?}");
            assert_eq!(said[0], all[0].canonicalize().unwrap().to_str().unwrap());
        }
        leaves(&home.env, &mut watching.0);
    }
}

/// REQ-DAEMON-017: where the package of this release cannot be had, as with no network, the start is
/// refused, and says what has to be there.
#[test]
fn req_daemon_017_a_first_use_with_no_network_says_so() {
    let mut home = Home::new();
    indexed(&mut home, &["tiny"]);
    let flow = home.at("workspace/plain");
    uses(&flow, &[], "", "pass");
    let (_daemon, client) = home.starts();
    let said = Watching::of(&home, client).starts(&flow);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(
        why.contains("HMZ_PYTHON") && why.contains("hmz-flowrt"),
        "{why}"
    );
    assert_eq!(made(&home), [""; 0].map(PathBuf::from));
}

/// REQ-DAEMON-017 (The package cannot be installed): why says which it is, the start is refused,
/// and nothing of it stays.
#[test]
fn req_daemon_017_a_dependency_that_cannot_be_installed_is_named() {
    let mut home = Home::new();
    put(&home.env.config.join("git/config"), NOWHERE);
    indexed(&mut home, &["hmz-flowrt"]);
    let flow = home.at("workspace/none");
    uses(&flow, &["no-such-package>=3"], "", "pass");
    let (_daemon, client) = home.starts();
    let said = Watching::of(&home, client).starts(&flow);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(
        why.contains("no-such-package>=3, could not be installed: "),
        "{why}"
    );
    assert_eq!(made(&home), [""; 0].map(PathBuf::from));
}

/// REQ-FLOW-039: a flow is loaded where the one its worker was started for lists all that it
/// depends on, as it is written, and none of its modules is imported where it does not.
#[test]
fn req_flow_039_a_loaded_flow_depends_on_what_its_caller_lists() {
    let mut home = Home::new();
    put(&home.env.config.join("git/config"), NOWHERE);
    indexed(&mut home, &["hmz-flowrt", "tiny"]);
    let offered = home.at("workspace/.hmz/flows");
    let mark = home.at("mark");
    let above = format!("import pathlib, tiny\npathlib.Path({mark:?}).touch()");
    uses(
        &offered.join("sub"),
        &["tiny>=1"],
        &above,
        "return tiny.SAID",
    );
    let does = "print(await load('@local/sub')(task, agents=agents, envs=envs, params=params))";
    let [same, none, other] = ["same", "none", "other"].map(|one| home.at("workspace").join(one));
    uses(&same, &["tiny>=1"], "", does);
    uses(&none, &[], "", does);
    uses(&other, &["tiny >= 1"], "", does);
    let (_daemon, client) = home.starts();
    let mut watching = Watching::of(&home, client);
    for flow in [&none, &other] {
        let told = watching.runs(flow);
        let ended = told.last().unwrap();
        assert_eq!(ended["how"], "failed", "{told:?}");
        let told = json!(told).to_string();
        assert!(told.contains("FlowDefinitionError"), "{told}");
        assert!(told.contains("tiny>=1"), "{told}");
        let named = flow.file_name().unwrap().display();
        assert!(
            told.contains(&format!("/workspace/{named}/hmz.toml")),
            "{told}"
        );
        assert!(!mark.exists(), "{}", flow.display());
    }
    let told = watching.runs(&same);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert!(json!(told).to_string().contains("tiny is here"), "{told:?}");
    assert!(mark.exists());
}

/// REQ-DAEMON-094, REQ-FLOW-012 (Dependency that is no requirement): a flow with one is neither
/// installed nor started, which names it, and nothing is asked of any host nor any worker started.
#[test]
fn req_daemon_094_a_dependency_no_flow_may_have_is_refused() {
    let mut home = Home::new();
    let host = Host::of(&home);
    put(
        &home.env.config.join("git/config"),
        &format!("{NOWHERE}{}", host.stands_for("elsewhere.example")),
    );
    indexed(&mut home, &["hmz-flowrt"]);
    let asked = home.at("asked-uv");
    script(
        &home.at("programs/uv"),
        &format!("touch '{}'\nexit 1\n", asked.display()),
    );
    let path = format!("{}:{}", home.at("programs").display(), home.given["PATH"]);
    home.given.insert("PATH".into(), path);
    let theirs = home.at("theirs");
    put(&theirs.join("hmz.toml"), VERSE);
    let (_daemon, client) = home.starts();
    let mut watching = Watching::of(&home, client);
    watching.0.does("flowverses.add", json!({ "url": theirs }));
    let here = format!("dep @ {}/dep-1-py3-none-any.whl", host.at);
    let variable = here.replace("/dep-1", "/${HOME}/dep-1");
    let mark = home.at("mark");
    let above = format!("import pathlib\npathlib.Path({mark:?}).touch()");
    for (at, dependency) in [
        "dep @ https://elsewhere.example/${HOME}/dep-1-py3-none-any.whl",
        &variable,
        "dep @ git+ssh://git@elsewhere.example/dep",
        "dep @ http://elsewhere.example/dep-1-py3-none-any.whl",
        "dep @ file:///srv/dep",
        "--index-url=https://elsewhere.example",
        "./dep",
    ]
    .into_iter()
    .enumerate()
    {
        // Behind one that a host would be asked for.
        let on = ["fine @ git+https://elsewhere.example/fine", dependency];
        let id = format!("x{at}");
        // As it is shown: without whoever signs in.
        let shown = dependency.replace("git@", "***@");
        uses(&theirs.join(&id), &on, &above, "pass");
        let install = json!({ "flow": format!("@theirs/{id}") });
        let said = watching.0.call("flowverses.install", install);
        assert_eq!(said["error"]["code"], 400, "{said}");
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains(&shown), "{why}");
        let said = watching.starts(&theirs.join(&id));
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains(&shown), "{why}");
    }
    let installed = home.env.data.join("hmz/flowverses/theirs/installed");
    let installed = std::fs::read_dir(installed).into_iter().flatten();
    assert_eq!(installed.count(), 0);
    assert_eq!(host.hears(), (vec![], vec![]));
    assert!(!asked.exists() && !mark.exists());
    assert_eq!(made(&home), [""; 0].map(PathBuf::from));
}

/// REQ-DAEMON-095: the host of what a flow depends on is told no sign-in that answers any question,
/// also where the user named the flow, while one that is kept for it lets the user in.
#[test]
fn req_daemon_095_a_dependency_of_a_flow_is_not_the_users() {
    let (mut home, _team, other) = signs_in();
    indexed(&mut home, &["hmz-flowrt"]);
    builds(&home.at("elsewhere/dep"));
    let flow = home.at("workspace/needs");
    let on = ["dep @ git+https://elsewhere.example/dep"];
    uses(&flow, &on, "import dep", "pass");
    let (daemon, client) = home.starts();
    let said = Watching::of(&home, client).starts(&flow);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains(on[0]) && why.ends_with(WITHHELD), "{why}");
    is_told_nothing(&other);
    drop(daemon);

    let configured = home.env.config.join("git/config");
    let stands = std::fs::read_to_string(&configured).unwrap();
    let helper = home.at("helper");
    script(&helper, "echo username=x\necho password=token\n");
    let helps = format!("{stands}[credential]\n\thelper = {}\n", helper.display());
    put(&configured, &helps);
    let (_daemon, client) = home.starts();
    let told = Watching::of(&home, client).runs(&flow);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert!(!other.heard().is_empty());
}
