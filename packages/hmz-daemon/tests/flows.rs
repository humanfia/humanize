//! `flows.*`: the flows of a workspace, over the socket where this daemon alone answers, and
//! with doubles in place of what loads a flow and what knows the agents and epics.

mod common;

use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use common::drivers::{self, Driver};
use common::{IsolatedEnv, RpcClient, contract, double};
use hmz_daemon::epic::Making;
use hmz_daemon::flow_names::finding::Finding;
use hmz_daemon::flow_names::known::Here;
use hmz_daemon::flow_names::serving::{Admission, Asked, Installed, Serving, Start};
use hmz_daemon::placement::{Nous, read_flow_env};
use hmz_daemon::places::Places;
use hmz_daemon::rpc::{RpcError, RpcResult};
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::flow::{Declares, Found};
use hmz_daemon::seam::record::{Ending, EpicBegins, Records};
use hmz_daemon::wire::flow::{EnvRole, FlowSpec, Mode};
use serde_json::{Map, Value, json};

fn writes(at: &Path, text: &str) {
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(at, text).unwrap();
}

/// Puts a flow in a directory: its entry points by key, each with its line.
fn flow(at: &Path, id: &str, entries: &[(&str, &str)]) {
    let mut said = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"{id}\"\ndescription = \"all of {id}\"\n"
    );
    for (key, about) in entries {
        said +=
            &format!("[entries.{key}]\nfunction = \"__init__:{key}\"\ndescription = \"{about}\"\n");
    }
    writes(&at.join("hmz.toml"), &said);
    writes(&at.join("__init__.py"), "# never run here\n");
}

fn called(client: &mut RpcClient, method: &str, params: Value) -> Result<Value, (i64, String)> {
    let answer = client.call(method, params);
    if let Some(result) = answer.get("result") {
        return Ok(result.clone());
    }
    let error = &answer["error"];
    let message = error["message"].as_str().unwrap().to_owned();
    Err((error["code"].as_i64().unwrap(), message))
}

/// A home whose workspace holds flows under `flows/`, named by the paths `./flows/<name>`, and a
/// client of a daemon in it.
struct Home {
    env: IsolatedEnv,
    data: PathBuf,
    own: PathBuf,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let data = env.data.join("hmz");
        let own = env.workspace.join("flows");
        flow(
            &own.join("many"),
            "many",
            &[("plan", "plans"), ("do", "does")],
        );
        flow(&own.join("goal"), "goal", &[("main", "")]);
        Self { env, data, own }
    }

    fn workspace(&self) -> &str {
        self.env.workspace.to_str().unwrap()
    }

    fn places(&self) -> Places {
        let root = self.env.tmp.path();
        let at = |name: &str| root.join(name).join("hmz");
        Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("runtime"),
        }
    }

    /// Installs Humanize's own env drivers, and one of somebody's.
    fn installs_envs(&self) {
        let own = Path::new(env!("CARGO_MANIFEST_DIR")).join("../hmz-drivers");
        let installed = self.data.join("envdrivers");
        for one in fs::read_dir(own).unwrap().flatten() {
            let manifest = fs::read_to_string(one.path().join("hmz.toml")).unwrap_or_default();
            if manifest.contains("type = \"env-driver\"") {
                let to = installed.join(one.file_name()).join("hmz.toml");
                writes(&to, &manifest);
                // This machine's own is opened to read a flow there, and is loaded whole.
                if one.file_name() == "local" {
                    let module = one.path().join("local_driver");
                    let cp = std::process::Command::new("cp")
                        .arg("-R")
                        .args([&module, &installed.join("local/local_driver")])
                        .status();
                    assert!(cp.unwrap().success());
                }
                if one.file_name() == "ssh" {
                    let theirs = manifest.replace("id = \"ssh\"", "id = \"another\"");
                    assert_ne!(theirs, manifest);
                    writes(&installed.join("another/hmz.toml"), &theirs);
                }
            }
        }
    }
}

/// REQ-FLOW-012: a manifest its schema refuses is no flow to run, and neither is a ref of either
/// format.
#[test]
fn manifests_are_held_to_their_schemas() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let own = &home.own;
    let base = "type = \"flow\"\n";
    let exec = "format = \"1\"\n[exec]\ncommand = [\"x\"]\n";
    let driven = "type = \"ref\"\n[ref]\nof = \"env-driver\"\n";
    let flowed = "type = \"ref\"\n[ref]\nof = \"flow\"\n";
    let odd = "is not git+<url>[@<ref>][#<dir>], an https:// archive, or a path";
    let of = "ref.of: Input should be 'flow', 'env-driver' or 'harness-driver'";
    for (name, text, why) in [
        (
            "d",
            format!("name = \"\"\n{base}{exec}"),
            "name: String should have at least 1 character".into(),
        ),
        (
            "e",
            format!("{base}{exec}shell = true\n"),
            "exec.shell: Extra inputs are not permitted".into(),
        ),
        (
            "f",
            format!("{base}{exec}setup = []\n"),
            "exec.setup: Tuple should have at least 1 item after validation, not 0".into(),
        ),
        (
            "g",
            format!("format = \"0\"\n{driven}url = \"\"\n"),
            "ref.url: a url is empty".into(),
        ),
        (
            "h",
            format!("format = \"1\"\n{driven}url = \"http://h/verse.zip\"\n"),
            format!("ref.url: 'http://h/verse.zip' {odd}"),
        ),
        (
            "i",
            format!("format = \"0\"\n{driven}url = \"git+ftp://h/r\"\n"),
            "ref.url: 'git+ftp://h/r': 'ftp://h/r' is not a URL git can fetch".into(),
        ),
        (
            "j",
            format!("format = \"0\"\n{driven}url = \"https://h/verse\"\n"),
            "ref.url: 'https://h/verse' is not an archive: .zip, .tar, .tar.gz, .tgz, .tar.xz"
                .into(),
        ),
        (
            "c",
            format!("format = \"0\"\n{driven}url = \"git+https://k:s@h/r@\"\n"),
            "ref.url: 'git+https://***@h/r@' has an @ with no ref after it".into(),
        ),
        (
            "l",
            format!("format = \"0\"\n{driven}url = \"git+https://me:TOKEN@h\u{2100}.example/o/r\"\n"),
            "ref.url: netloc '***@h\u{2100}.example' contains invalid characters under NFKC normalization"
                .into(),
        ),
        (
            "n",
            format!("format = \"0\"\n{flowed}"),
            "ref.id: Field required".into(),
        ),
        (
            "o",
            format!("format = \"0\"\n{flowed}id = \"nope\"\n"),
            "ref.id: is no id of a flow, as the rule flow-ref of hmz-run(1) has one".into(),
        ),
        (
            "p",
            "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flowverse\"\nurl = \"../verse\"\n".to_owned(),
            of.into(),
        ),
        (
            "team0",
            format!("format = \"0\"\n{flowed}id = \"h.example/o/r\"\n"),
            String::new(),
        ),
        (
            "team1",
            format!("format = \"1\"\n{driven}url = \"https://h/verse%2ezip\"\n"),
            String::new(),
        ),
    ] {
        writes(&own.join(name).join("hmz.toml"), &text);
        let asked = json!({"workspace": home.workspace(), "flow": format!("./flows/{name}")});
        let (code, said) = called(&mut client, "flows.get", asked).unwrap_err();
        assert_eq!(code, 400, "{name}: {said}");
        if why.is_empty() {
            assert!(said.ends_with("which is followed nowhere"), "{name}: {said}");
        } else {
            let kind = if text.contains("\"ref\"") {
                "ref"
            } else {
                "flow"
            };
            let expected = format!("hmz.toml ({kind}): {why}");
            assert!(said.ends_with(&expected), "{name}: {said}");
        }
        fs::remove_dir_all(own.join(name)).unwrap();
    }
}

/// A repository's name is refused without what is signed into it.
#[test]
fn a_refusal_strikes_what_is_signed_into_a_repository() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    for named in [
        "git+https://me:TOKEN@h.example/o/r#my flow",
        "git+https://me:p@TOKEN@h.example/o/r",
        "git+ftp://me:TOKEN@h.example/o/r",
        "git+https://me:TOKEN@h.example/",
    ] {
        let mut ask = |method: &str, name: &str| {
            let asked = json!({"workspace": home.workspace(), name: named});
            called(&mut client, method, asked).unwrap_err().1
        };
        for why in [ask("flows.get", "flow"), ask("flows.params", "flow")] {
            assert!(why.contains("***@h.example/"), "{why}");
            assert!(!why.contains("TOKEN"), "{why}");
        }
    }
}

/// Where a workspace's `.hmz` is an earlier installation's home, a copy is the
/// `-a` and `-e` are read over the drivers this machine has.
#[test]
fn agents_and_environments_are_parsed() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let theirs = home.env.workspace.join(".hmz/harnessdrivers/double");
    fs::create_dir_all(&theirs).unwrap();
    fs::copy(double("harness").join("hmz.toml"), theirs.join("hmz.toml")).unwrap();
    let mut parse = |agents: Value, envs: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents, "envs": envs});
        called(&mut client, "flows.parse", asked)
    };
    let (code, why) = parse(json!(["coder=double/m"]), json!([])).unwrap_err();
    assert_eq!(code, 400);
    let install = format!(
        "double runs only from an installed copy. Install or refresh it with hmz driver harness install {}",
        theirs.display()
    );
    assert!(why.ends_with(&install), "{why}");
    client.does(
        "harnessdrivers.install",
        json!({"source": double("harness")}),
    );
    let mut parse = |agents: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents});
        called(&mut client, "flows.parse", asked)
    };
    let said = parse(json!(["coder=double@work/m/x:high, other=double/y"])).unwrap();
    let one = |role, provider, model, effort| {
        json!({"role": role, "harness": "double", "provider": provider, "model": model,
               "effort": effort, "cli": "double", "nous": ""})
    };
    let read = [
        one("coder", "work", "m/x", "high"),
        one("other", "", "y", ""),
    ];
    assert_eq!(said, json!({"agents": read, "envs": []}));
    // A virtual nous is the agent its first turn is taken by, and keeps its name.
    let smart = json!({"name": "smart", "graph": ["double@work/m:high", "double/y"]});
    client.does("nous.set", smart);
    let mut parse = |agents: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents});
        called(&mut client, "flows.parse", asked)
    };
    let mut first = one("coder", "work", "m", "high");
    first["nous"] = json!("smart");
    let said = parse(json!(["coder=smart"])).unwrap();
    assert_eq!(said["agents"], json!([first]));
    for (agents, holds) in [
        (json!(["coder=nobody/x"]), "nobody"),
        (json!(["coder"]), "coder"),
    ] {
        let (code, why) = parse(agents).unwrap_err();
        assert!(code == 400 && why.contains(holds), "{why}");
    }
}

/// What a check is given is held to its shape before any flow is looked for.
#[test]
fn a_check_is_refused_for_what_it_is_given() {
    let home = Home::new();
    home.installs_envs();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut check = |said: Value| {
        let mut asked = json!({"workspace": home.workspace(), "flow": "./flows/goal"});
        asked
            .as_object_mut()
            .unwrap()
            .extend(said.as_object().unwrap().clone());
        called(&mut client, "flows.check", asked)
    };
    let (code, why) = check(json!({"flow_env": "://invalid"})).unwrap_err();
    assert_eq!(code, 400, "{why}");
    let two = json!({"flow_env": "local/srv,gpu=local/data"});
    let why = "flow_env 'local/srv,gpu=local/data': names 2 environments, not one";
    assert_eq!(check(two), Err((400, why.to_owned())));
    let gone = home.env.tmp.path().join("gone");
    let why = format!("There is no directory {}.", gone.display());
    assert_eq!(check(json!({"workspace": gone})), Err((404, why)));
    assert!(!gone.exists());
    // What is neither a path nor an id is refused, and told how a flow is written now.
    for (named, now) in [
        ("git+https://x.example/y#z", "HOST/REPO//DIR@VERSION"),
        ("@official/goal", "hmz flow list"),
        ("nope", "no short name"),
    ] {
        let (code, why) = check(json!({"flow": named})).unwrap_err();
        assert!(code == 400 && why.contains(now), "{named}: {why}");
    }
    let none = check(json!({"flow": "nope"})).unwrap_err();
    // A workspace that is not there is made only where it is one of no folder, which whoever
    // cleans this machine may take.
    let folderless = home.env.state.join("hmz/nofolder/gone");
    for gone in [home.env.tmp.path().join("gone"), folderless.join("in")] {
        let why = format!("There is no directory {}.", gone.display());
        let said = check(json!({"workspace": gone, "flow": "nope"}));
        assert_eq!(said, Err((404, why)));
        assert!(!gone.exists());
    }
    let said = check(json!({"workspace": folderless, "flow": "nope"}));
    assert_eq!(said, Err(none));
    let made = fs::metadata(&folderless).unwrap();
    assert_eq!(made.permissions().mode() & 0o7777, 0o700);
}

/// Flows that declare what the test says, by where they are.
struct Declared {
    spec: FlowSpec,
    asked: Mutex<Vec<Found>>,
}

#[async_trait]
impl Declares for Declared {
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure> {
        self.asked.lock().unwrap().push(flow.clone());
        if flow.entry == "breaks" {
            return Err(Failure::new("FlowDefinitionError", "it will not import"));
        }
        Ok(self.spec.clone())
    }

    async fn params(
        &self,
        _flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        let errors = |path: Value| json!([{"path": path, "message": "Input should be less"}]);
        let refused = |path| Failure::new("ParamsError", "2 of them").with("errors", errors(path));
        match given.get("rounds").and_then(Value::as_i64) {
            Some(9) => Err(refused(json!(["rounds", 0]))),
            Some(8) => Err(refused(json!([]))),
            Some(7) => Err(Failure::new("FlowDefinitionError", "it is broken")),
            _ => Ok(Map::from_iter([("rounds".into(), json!(3))])),
        }
    }
}

struct Clis;

#[async_trait]
impl Installed for Clis {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        assert!(workspace.ends_with("workspace"), "{}", workspace.display());
        let one = |name: &str, reflective: &[Mode]| {
            let nous = Nous {
                spec: name.into(),
                harness: name.into(),
                reflective: reflective.to_vec(),
                ..Nous::default()
            };
            (name.to_owned(), nous)
        };
        vec![
            one("codex", &[Mode::Mcp]),
            one("claude", &[Mode::Mcp, Mode::Cli]),
            one("agy", &[]),
        ]
    }

    async fn backends(&self, _workspace: &Path) -> Map<String, Value> {
        let said = json!({"clis": {}, "installable": {}, "adding": {}, "swarms": []});
        said.as_object().unwrap().clone()
    }
}

struct Admits(Mutex<Vec<Start>>);

#[async_trait]
impl Admission for Admits {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        self.0.lock().unwrap().push(start);
        let said = json!({"names": {"coder": "x"}, "budget": {}, "backup": [], "unreadable": "",
            "strict_cost_caps": {"on": false, "by": "default", "accounted": false}, "holders": {}});
        Ok(said.as_object().unwrap().clone())
    }
}

fn spec() -> FlowSpec {
    let role = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": [], "tools": [],
            "permission": {"preset": "read-only", "network": true, "granular": []}});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let env = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "local": false, "capabilities": []});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let tool = json!([{"name": "ask", "about": "", "mode": "cli"}]);
    serde_json::from_value(json!({
        "ref": "goal:main", "name": "goal", "description": "says the function",
        "hidden": false, "resumable": true, "at": "/x", "params": {"type": "object"},
        "agents": [
            role("coder", json!({"skills": ["a"]})),
            role("shell", json!({"required": false, "tools": tool})),
            role("panel", json!({"required": false, "multiple": true, "harness": "claude"})),
            role("boss", json!({"outworlder": true})),
        ],
        "envs": [
            env("home", json!({"local": true})),
            env("gpu", json!({"capabilities": ["ShellEnvMixin", "GPUEnvMixin", "GitEnvMixin",
                "CPUEnvMixin"], "driver": "ssh",
                "amounts": {"gpu_count": 2, "gpu_memory": 8, "cpu_count": 4, "memory": 16}, "image": "x"})),
        ],
        "pools": [{"name": "many", "required": false, "env": env("many", json!({})),
            "max": {"cpu_count": 2}, "total": {"memory": 64}}],
    }))
    .unwrap()
}

/// The flows of a home, as a daemon with everything in place serves them.
struct Served {
    home: Home,
    serving: Serving,
    declared: Arc<Declared>,
    admits: Arc<Admits>,
}

impl Served {
    fn new() -> Self {
        let home = Home::new();
        let places = home.places();
        let asked = Mutex::default();
        let declared = Arc::new(Declared {
            spec: spec(),
            asked,
        });
        let admits = Arc::new(Admits(Mutex::default()));
        let loads = declared.clone();
        let serving = Serving {
            flows: Arc::new(Finding::new(&places)),
            places,
            declares: Arc::new(move |_, _| loads.clone()),
            installed: Arc::new(Clis),
        };
        Self {
            home,
            serving,
            declared,
            admits,
        }
    }

    /// A call about a flow of the workspace, read on this machine.
    fn asked(&self, flow: &str) -> Asked {
        Asked {
            workspace: self.home.env.workspace.clone(),
            flow: flow.to_owned(),
            flow_env: None,
        }
    }

    async fn sets(&self, said: Value) -> RpcResult {
        let said = said.as_object().unwrap();
        answers(
            "flows.setup",
            self.serving.setup(&self.home.env.workspace, said).await,
        )
    }

    /// Has an epic of a flow stop with its progress saved, and gives its name.
    fn saves(&self, flow: &str) -> String {
        let begins = EpicBegins {
            flow: flow.to_owned(),
            git_ref: flow.to_owned(),
            workspace: self.home.env.workspace.clone(),
            params: json!({}),
            resumable: true,
            ..EpicBegins::default()
        };
        let epic = Making(self.home.places()).epic(begins).unwrap();
        let header = json!({"t": "journal", "v": 1});
        let call = json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": flow});
        writes(
            &epic.path().join("resume.jsonl"),
            &format!("{header}\n{call}\n"),
        );
        epic.end(Ending::Stopped).unwrap();
        epic.path()
            .file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .to_owned()
    }

    /// Installs the stand-in driver, so that `-a` has a CLI to name.
    fn installs(&self) {
        let at = self.home.data.join("harnessdrivers/double");
        fs::create_dir_all(&at).unwrap();
        fs::copy(double("harness").join("hmz.toml"), at.join("hmz.toml")).unwrap();
    }
}

/// An answer held to the contract of its method.
fn answers(method: &str, said: RpcResult) -> RpcResult {
    let answer = match &said {
        Ok(result) => json!({"result": result}),
        Err(why) => json!({"error": {"code": why.code, "message": why.message}}),
    };
    contract::answered(method, &answer);
    said
}

fn why(said: RpcResult) -> (i64, String) {
    let why = said.unwrap_err();
    (why.code, why.message)
}

/// What a flow declares is asked of its worker, and answered role by role.
#[tokio::test]
async fn a_flow_is_answered_as_it_declares_itself() {
    let served = Served::new();
    let epic = served.saves("goal:main");
    let said = served.serving.got(served.asked("./flows/goal"), true).await;
    let said = answers("flows.get", said).unwrap();
    let asked = served.declared.asked.lock().unwrap()[0].clone();
    let at = served.home.own.join("goal").canonicalize().unwrap();
    assert_eq!(asked.at, at, "read where the path says, from the workspace");
    assert_eq!(
        (asked.entry.as_str(), asked.named.as_str()),
        ("main", "./flows/goal")
    );
    assert_eq!(said.get("fetched"), None, "a path is fetched from nowhere");
    assert_eq!(
        (&said["name"], &said["ref"]),
        (&json!("goal"), &json!("goal:main"))
    );
    assert_eq!(
        said["description"], "all of goal",
        "its hmz.toml's over its function's"
    );
    assert_eq!(
        (&said["resumes"], &said["resumed"]),
        (&json!(true), &json!(epic))
    );
    let agent = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "auto": false, "harness": "",
            "permission": {"preset": "read-only", "network": true, "granular": []},
            "skills": [], "clis": ["agy", "claude", "codex"], "multiple": false});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    assert_eq!(
        said["agents"],
        json!([
            agent("coder", json!({"skills": ["a"]})),
            agent("shell", json!({"required": false, "clis": ["claude"]})),
            agent(
                "panel",
                json!({"required": false, "multiple": true, "harness": "claude", "clis": ["claude"]})
            ),
            agent("boss", json!({"auto": true})),
        ])
    );
    let env = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "auto": false, "cpu": 0, "memory": 0,
            "gpu": 0, "gpu_memory": 0, "capabilities": [], "image": "", "driver": "", "pool": false});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    assert_eq!(
        said["envs"],
        // What a role asks of its machine is in its amounts, and not among what it may do there.
        json!([
            env("home", json!({"auto": true})),
            env(
                "gpu",
                json!({"cpu": 4, "memory": 16, "gpu": 2, "gpu_memory": 8, "image": "x",
                "driver": "ssh", "capabilities": ["GitEnvMixin", "ShellEnvMixin"]})
            ),
            env(
                "many",
                json!({"required": false, "pool": true, "max_cpu": 2, "total_cpu": null,
                "max_memory": null, "total_memory": 64, "max_gpu": null, "total_gpu": null,
                "max_gpu_memory": null})
            ),
        ])
    );
    assert_eq!(
        said["remembered"],
        json!({"agents": {}, "envs": {}, "params": {}, "budget": {}, "profile_flow": false,
            "profile_environment": false, "backup": null})
    );
    // One whose hmz.toml says nothing about it is described as its function is.
    writes(
        &served.home.own.join("terse/hmz.toml"),
        "format = \"0\"\ntype = \"flow\"\nid = \"terse\"\nname = \"terse\"\n\
         [entries.main]\nfunction = \"__init__:main\"\n",
    );
    let terse = served
        .serving
        .got(served.asked("./flows/terse"), true)
        .await;
    let said = answers("flows.get", terse).unwrap();
    assert_eq!(said["description"], "says the function");
    flow(&served.home.own.join("bad"), "bad", &[("breaks", "")]);
    let broken = served
        .serving
        .got(served.asked("./flows/bad:breaks"), true)
        .await;
    let said = "./flows/bad:breaks: it will not import".to_owned();
    assert_eq!(why(answers("flows.get", broken)), (400, said));
}

/// openrpc.json `flows.get`: without load, a flow is answered from its hmz.toml alone, and no code
/// of it is run.
#[tokio::test]
async fn a_flow_not_loaded_is_answered_from_its_manifest() {
    let served = Served::new();
    let said = served
        .serving
        .got(served.asked("./flows/many:do"), false)
        .await;
    let said = answers("flows.get", said).unwrap();
    assert!(
        served.declared.asked.lock().unwrap().is_empty(),
        "nothing was run"
    );
    let at = served.home.own.join("many").canonicalize().unwrap();
    let reference = format!("{}:do", at.display());
    assert_eq!(
        (&said["name"], &said["description"], &said["ref"]),
        (&json!("many"), &json!("does"), &json!(reference))
    );
    assert_eq!(
        said["entries"],
        json!([{"key": "do", "name": "", "description": "does"},
            {"key": "plan", "name": "", "description": "plans"}])
    );
    for one in ["resumable", "resumes", "agents", "envs", "params"] {
        assert_eq!(said[one], Value::Null, "{one}");
    }
    assert_eq!((&said["resumed"], said.get("unknown")), (&json!(""), None));
}

/// openrpc.json `flows.get`, `flows.params`: what is neither a path nor an id is refused 400 as
/// FlowRefError, and told how such a flow is written now; a path where nothing is, 404.
#[tokio::test]
async fn what_names_no_flow_is_refused() {
    let served = Served::new();
    for (named, now) in [
        ("goal", "no short name"),
        ("goal:main", "no short name"),
        ("@official/goal", "hmz flow list"),
        ("git+https://x.example/y#z", "HOST/REPO//DIR@VERSION"),
        (":main", "a flow is started by a path"),
    ] {
        for load in [false, true] {
            let (code, why) = why(served.serving.got(served.asked(named), load).await);
            assert!(code == 400 && why.contains(now), "{named}: {why}");
        }
        let (code, why) = why(served.serving.params(served.asked(named), Map::new()).await);
        assert!(code == 400 && why.contains(now), "{named}: {why}");
    }
    fs::write(
        served.home.env.workspace.join("packed.tar.gz"),
        "not a flow",
    )
    .unwrap();
    for named in ["./flows/gone", "./packed.tar.gz"] {
        let (code, why) = why(served.serving.got(served.asked(named), true).await);
        assert!(
            code == 404 && why.contains("there is no directory"),
            "{named}: {why}"
        );
    }
    fs::create_dir_all(served.home.own.join("empty")).unwrap();
    let (code, why) = why(served
        .serving
        .got(served.asked("./flows/empty"), false)
        .await);
    assert!(code == 404 && why.contains("no hmz.toml"), "{why}");
    assert!(
        served.declared.asked.lock().unwrap().is_empty(),
        "nothing was run"
    );
}

/// openrpc.json `flows.get`: an entry is named after `:`, main where none is; one the package does
/// not have is refused 404 with those it has.
#[tokio::test]
async fn an_entry_point_is_named_after_a_colon() {
    let served = Served::new();
    let two = [("x", ""), ("y", "")];
    flow(&served.home.own.join("mine"), "mine", &two);
    let mine = served.home.own.join("mine").canonicalize().unwrap();
    let whole = format!("{}:y", mine.display());
    for (name, entry) in [
        ("./flows/mine:x", "x"),
        (whole.as_str(), "y"),
        ("./flows/goal:main", "main"),
        ("./flows/goal", "main"),
        ("./flows/../flows/goal", "main"),
    ] {
        let said = served.serving.got(served.asked(name), true).await;
        answers("flows.get", said).unwrap();
        let asked = served.declared.asked.lock().unwrap().pop().unwrap();
        assert_eq!(asked.entry, entry, "{name}");
    }
    for (name, missing) in [("./flows/mine", "main"), ("./flows/mine:z", "z")] {
        for load in [false, true] {
            let said = served.serving.got(served.asked(name), load).await;
            let refused = format!("{name}: it has no entry {missing}; its hmz.toml has x, y");
            assert_eq!(why(answers("flows.get", said)), (404, refused));
        }
    }
}

/// Params are read by the flow's own class, the first one refused said.
#[tokio::test]
async fn params_are_read_through_the_flow() {
    let served = Served::new();
    let read = async |rounds: i64| {
        let given = Map::from_iter([("rounds".to_owned(), json!(rounds))]);
        let said = served
            .serving
            .params(served.asked("./flows/goal"), given)
            .await;
        answers("flows.params", said)
    };
    assert_eq!(read(1).await.unwrap(), json!({"params": {"rounds": 3}}));
    assert_eq!(
        why(read(9).await),
        (400, "rounds.0: Input should be less".into())
    );
    assert_eq!(why(read(8).await), (400, "Input should be less".into()));
    assert_eq!(
        why(read(7).await),
        (400, "./flows/goal: it is broken".into())
    );
}

/// A set-up is written down as it is read back, and refused whole.
#[tokio::test]
async fn a_flow_is_set_up_and_remembered() {
    let served = Served::new();
    served.installs();
    flow(&served.home.own.join("chat"), "chat", &[("main", "")]);
    let at = served.home.env.settings_toml();
    writes(
        &at,
        "# mine\n[backup]\ntargets = [{name = \"far\", url = \"u\"}, {name = \"-\", url = \"u\"}]\n\
         [nous.smart]\ngraph = [\"double/m\"]\n[nous.fast]\ntries = 2\n[nous.odd]\ngraph = 3\n\
         [nous.one]\ngraph = \"other\"\n[nous.other]\ngraph = \"one\"\n\
         [workspaces.\"/before\".flows.goal.envs]\nwork = \"local@/srv\"\n",
    );
    let good = |more: Value| {
        let mut said = json!({"flow": "./flows/goal", "agents": {"coder": "double/m:high"},
            "budget": {"duration": 5400, "cost": 2}});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let before = fs::read(&at).unwrap();
    for (said, code, message) in [
        (
            json!({"flow": "./flows/gone"}),
            404,
            "./flows/gone: there is no directory ./flows/gone on this machine",
        ),
        (
            json!({"flow": "./flows/goal:other"}),
            404,
            "./flows/goal:other: it has no entry other; its hmz.toml has main",
        ),
        (
            json!({"agents": {}}),
            400,
            "./flows/goal needs an agent for coder.",
        ),
        (
            json!({"agents": {"coder": "nobody"}}),
            400,
            "coder is not given an agent as -a spells one: nobody.",
        ),
        // Nor is a virtual nous that starts nowhere: with no graph, a broken one, one come round.
        (
            json!({"agents": {"coder": "fast"}}),
            400,
            "coder is not given an agent as -a spells one: fast.",
        ),
        (
            json!({"agents": {"coder": "odd"}}),
            400,
            "coder is not given an agent as -a spells one: odd.",
        ),
        (
            json!({"agents": {"coder": "one"}}),
            400,
            "coder is not given an agent as -a spells one: one.",
        ),
        (
            json!({"agents": {"coder": ["double/m"]}}),
            400,
            "coder accepts a single agent, not a list.",
        ),
        (
            json!({"budget": {}}),
            400,
            "./flows/goal needs at least one limit on what it may spend.",
        ),
        // One a chat goes by is a flow like another.
        (
            json!({"flow": "./flows/chat", "budget": {}}),
            400,
            "./flows/chat needs at least one limit on what it may spend.",
        ),
        // Neither says how much may be spent.
        (
            json!({"budget": {"cost": null, "graceful": false}}),
            400,
            "./flows/goal needs at least one limit on what it may spend.",
        ),
        (
            json!({"backup": ["far", "-", "x"]}),
            400,
            "There is no backup target named -, x.",
        ),
    ] {
        let said = good(said);
        let refused = why(served.sets(said).await);
        assert_eq!(refused, (code, message.to_owned()));
    }
    assert_eq!(fs::read(&at).unwrap(), before, "nothing refused is written");
    let more = json!({"agents": {"coder": "double/m:high", "panel": ["double/a", "double@w/b"]},
        "envs": {"gpu": "ssh@lab/srv"}, "params": {"rounds": 3}, "profile_flow": true,
        "backup": ["far", "far"]});
    let said = served.sets(good(more)).await.unwrap();
    let kept = json!({
        "agents": {"coder": "double/m:high", "panel": ["double/a:auto", "double@w/b:auto"]},
        "envs": {"gpu": "ssh@lab/srv"}, "params": {"rounds": 3},
        "budget": {"graceful": true, "duration": "PT1H30M", "cost": 2},
        "profile_flow": true, "profile_environment": false, "backup": ["far"]});
    assert_eq!(said["remembered"], kept);
    let whole = fs::read_to_string(&at).unwrap();
    assert!(
        whole.contains("work = \"local@/srv\"") && whole.contains("spelling = 2"),
        "{whole}"
    );
    // What a set-up does not name of these is left as it was; the rest is what it says.
    let said = served.sets(good(json!({}))).await.unwrap();
    assert_eq!(said["remembered"]["envs"], kept["envs"]);
    assert_eq!(said["remembered"]["backup"], kept["backup"]);
    assert_eq!(said["remembered"]["profile_flow"], false);
    // A virtual nous is kept by its name alone.
    let more = json!({"agents": {"coder": "smart"}});
    let said = served.sets(good(more)).await.unwrap();
    assert_eq!(said["remembered"]["agents"], json!({"coder": "smart"}));
}

/// settings.schema.json: "applies one change to the file as it then is": what a file holds and no
/// answer has room for stays through a set-up, and a date where a table goes is no table.
#[tokio::test]
async fn a_set_up_keeps_what_no_answer_has_room_for() {
    let served = Served::new();
    served.installs();
    let at = served.home.env.settings_toml();
    let good = |params: Value| {
        json!({"flow": "./flows/goal", "agents": {"coder": "double/m:high"},
            "budget": {"cost": 2}, "params": params})
    };
    writes(&at, "workspaces = 1979-05-27\n");
    served.sets(good(json!({"seed": 7}))).await.unwrap();
    let kept = fs::read_to_string(&at).unwrap();
    assert!(kept.contains("seed = 7\n"), "{kept}");
    let target = "[[backup.targets]]\nname = \"far\"\nurl = \"u\"\nevery = 9223372036854775808\n";
    let kept = kept.replace("seed = 7\n", "seed = 18446744073709551616\n");
    writes(&at, &format!("{kept}\n{target}"));
    let params = json!({"seed": "18446744073709551616", "next": u64::MAX, "n": 1});
    let mut sent = good(params.clone());
    sent["backup"] = json!(["far"]);
    let said = served.sets(sent).await.unwrap();
    assert_eq!(said["remembered"]["params"], params);
    assert_eq!(said["remembered"]["backup"], json!(["far"]));
    let kept = fs::read_to_string(&at).unwrap();
    for line in [
        "seed = 18446744073709551616\n",
        "next = 18446744073709551615\n",
    ] {
        assert!(kept.contains(line), "{kept}");
    }
}

/// Settings that cannot be read are neither written over nor taken for written.
#[tokio::test]
async fn a_set_up_is_refused_over_broken_settings() {
    let served = Served::new();
    served.installs();
    let at = served.home.env.settings_toml();
    writes(&at, "[broken\n");
    let said =
        json!({"flow": "./flows/goal", "agents": {"coder": "double/m"}, "budget": {"cost": 1}});
    let (_, message) = why(served.sets(said).await);
    assert!(message.contains(at.to_str().unwrap()), "{message}");
    assert_eq!(fs::read_to_string(&at).unwrap(), "[broken\n");
}

/// A check hands everything given to what admits a start, and answers with it.
#[tokio::test]
async fn a_check_is_admitted_and_answered() {
    let served = Served::new();
    let said = json!({"flow": "./flows/goal", "flow_env": null, "agents": {"coder": "double/m"}, "resume": true});
    let workspace = &served.home.env.workspace;
    let checked = served
        .serving
        .checked(workspace, said.as_object().unwrap(), &*served.admits)
        .await;
    let checked = answers("flows.check", checked).unwrap();
    assert_eq!(
        (&checked["flow"], &checked["ref"]),
        (&json!("./flows/goal"), &json!("goal:main"))
    );
    assert_eq!(checked["declared"]["ref"], "goal:main");
    assert_eq!(
        (checked.get("fetched"), checked.get("unknown")),
        (None, None)
    );
    assert_eq!(checked["names"], json!({"coder": "x"}));
    let start = served.admits.0.lock().unwrap().remove(0);
    assert_eq!((&start.workspace, json!(start.said)), (workspace, said));
    for (said, message) in [
        (
            json!({"agents": {"coder": 1}}),
            "agents is each role's spec, as text.",
        ),
        (
            json!({"envs": {"gpu": ["a"]}}),
            "envs is each role's spec, as text.",
        ),
        (json!({"flow_env": 3}), "flow_env must be a string."),
        (
            json!({"backup": "far"}),
            "backup is a list of backup target names.",
        ),
    ] {
        let refused = served
            .serving
            .checked(workspace, said.as_object().unwrap(), &*served.admits)
            .await;
        assert_eq!(why(refused), (400, message.to_owned()));
    }
    // A name of before is refused without what signs in to its host.
    let said = json!({"flow": " git+https://me:key@x.example/y"});
    let refused = served
        .serving
        .checked(workspace, said.as_object().unwrap(), &*served.admits)
        .await;
    let (code, message) = why(refused);
    assert!(
        code == 400 && message.contains("***@x.example/y"),
        "{message}"
    );
    assert!(!message.contains("key@"), "{message}");
}

/// Goes on once what is asked beside it was asked too.
struct Beside(tokio::sync::Barrier);

impl Beside {
    async fn meets(&self) {
        let met = tokio::time::timeout(std::time::Duration::from_secs(10), self.0.wait()).await;
        met.expect("the other is asked meanwhile");
    }
}

#[async_trait]
impl Installed for Beside {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        self.meets().await;
        Clis.clis(workspace).await
    }

    async fn backends(&self, workspace: &Path) -> Map<String, Value> {
        Clis.backends(workspace).await
    }
}

#[async_trait]
impl Admission for Beside {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        self.meets().await;
        Admits(Mutex::default()).check(start).await
    }
}

/// The drivers a check asks and those that say what may be given are asked at the same time.
#[tokio::test]
async fn a_check_asks_for_what_may_be_given_meanwhile() {
    let mut served = Served::new();
    let beside = Arc::new(Beside(tokio::sync::Barrier::new(2)));
    served.serving.installed = beside.clone();
    let workspace = &served.home.env.workspace;
    let said = json!({"flow": "./flows/goal", "agents": {"coder": "double/m"}});
    let checked = served.serving;
    let checked = checked.checked(workspace, said.as_object().unwrap(), &*beside);
    let checked = answers("flows.check", checked.await).unwrap();
    assert_eq!(checked["names"], json!({"coder": "x"}));
    assert_eq!(checked["declared"]["name"], "goal");
}

/// REQ-DAEMON-011: a `flow_env` on another driver than the flow is typed as is refused.
#[tokio::test]
async fn a_flow_env_on_another_driver_is_refused() {
    let mut served = Served::new();
    let saved = "[machines.docker.box]\nendpoint = \"local\"\n";
    writes(&served.home.env.settings_toml(), saved);
    served.home.installs_envs();
    let mut typed = spec();
    typed.flow_env = Some(EnvRole {
        driver: Some("docker".into()),
        ..typed.envs[0].clone()
    });
    let typed = Arc::new(Declared {
        spec: typed,
        asked: Mutex::default(),
    });
    served.serving.declares = Arc::new(move |_, _| typed.clone());
    let workspace = served.home.env.workspace.clone();
    let goal = served.home.own.join("goal").canonicalize().unwrap();
    let goal = goal.to_str().unwrap();
    let check = async |given: &str| {
        let said = json!({"flow": goal, "flow_env": given});
        served
            .serving
            .checked(&workspace, said.as_object().unwrap(), &*served.admits)
            .await
    };
    let expected = format!(
        "{goal}: flow_env is typed as docker's own, and cannot be given a local environment"
    );
    let here = format!("local{}", workspace.display());
    assert_eq!(why(check(&here).await), (400, expected));
    check("").await.unwrap();
}

/// openrpc.json `flows.get`, `flows.check`, `flows.params`: a flow_env whose driver makes what it
/// opens is not opened to read the flow: nothing of it is run, what it declares is unknown, and its
/// params are refused 409.
#[tokio::test]
async fn a_flow_env_made_for_the_epic_alone_leaves_the_flow_unknown() {
    let served = Served::new();
    let saved = "[machines.docker.box]\nendpoint = \"local\"\n";
    writes(&served.home.env.settings_toml(), saved);
    served.home.installs_envs();
    let asked = Asked {
        flow_env: Some("docker@box/srv".into()),
        ..served.asked("./flows/goal")
    };
    for load in [true, false] {
        let said = served.serving.got(asked.clone(), load).await;
        let said = answers("flows.get", said).unwrap();
        assert_eq!(said["unknown"], true, "{said}");
        for one in ["resumable", "resumes", "agents", "envs", "params"] {
            assert_eq!(said[one], Value::Null, "{one}");
        }
        assert_eq!(said["name"], "goal");
    }
    let said = json!({"flow": "./flows/goal", "flow_env": "docker@box/srv",
        "agents": {"coder": "double/m"}});
    let workspace = &served.home.env.workspace;
    let checked = served
        .serving
        .checked(workspace, said.as_object().unwrap(), &*served.admits)
        .await;
    let checked = answers("flows.check", checked).unwrap();
    assert_eq!(
        (&checked["unknown"], &checked["names"], &checked["budget"]),
        (&json!(true), &json!({}), &Value::Null)
    );
    assert_eq!(checked["declared"]["unknown"], true);
    assert_eq!(checked["holders"], json!({}));
    let said = served.serving.params(asked, Map::new()).await;
    assert_eq!(answers("flows.params", said.clone()).unwrap_err().code, 409);
    assert!(
        served.declared.asked.lock().unwrap().is_empty(),
        "nothing was run"
    );
    assert!(
        served.admits.0.lock().unwrap().is_empty(),
        "nothing was admitted"
    );
}

/// An environment is `<driver>[@<machine>][/<workdir>]`, so an `@` after the first
/// `/` is the workdir's own and names no machine.
#[test]
fn an_at_sign_in_a_workdir_names_no_machine() {
    let home = Home::new();
    home.installs_envs();
    writes(
        &home.env.settings_toml(),
        "[machines.ssh.lab]\nhost = \"lab.example\"\n",
    );
    let known = Here::new(&home.places(), &home.env.workspace);
    let read = |given: &str| {
        let read = read_flow_env(&known, given).unwrap().unwrap();
        (read.driver, read.provider, read.workdir)
    };
    let as_said = |driver: &str, name: &str, workdir: &str| {
        (driver.to_owned(), name.to_owned(), workdir.to_owned())
    };
    assert_eq!(read("local/srv/a@b"), as_said("local", "", "/srv/a@b"));
    assert_eq!(read("local/@lab/x"), as_said("local", "", "/@lab/x"));
    assert_eq!(read("ssh@lab/srv/a@b"), as_said("ssh", "lab", "/srv/a@b"));
    assert_eq!(
        read("ssh@[me@far.example]/~/a@b"),
        as_said("ssh", "[me@far.example]", "~/a@b")
    );
    let why = read_flow_env(&known, "ssh/srv/a@lab").unwrap_err();
    assert!(why.contains("ssh has nothing on this machine"), "{why}");
}

/// The env drivers there are, Humanize's own in the order they are told of.
#[tokio::test]
async fn environments_are_listed_with_what_was_added_last() {
    let served = Served::new();
    served.home.installs_envs();
    let answer = served.serving.backends(&served.home.env.workspace).await;
    assert_eq!(
        answers("flows.backends", answer).unwrap()["envs"],
        json!([
            "local",
            "ssh",
            "docker",
            "swarm",
            "apple-container",
            "slurm",
            "another"
        ])
    );
}

/// Has a flow declare what it is said to by a worker of its own, `doubles/flow`.
fn works(at: &Path, spec: &Value) {
    let text = "format = \"1\"\ntype = \"flow\"\nid = \"worked\"\nname = \"worked\"\n\
                description = \"works by itself\"\n\
                [exec]\ncommand = [\"python3\", \"flow_worker.py\"]\n\
                [entries.main]\nfunction = \"worked:main\"\n";
    writes(&at.join("hmz.toml"), text);
    let worker = double("flow").join("flow_worker.py");
    fs::copy(worker, at.join("flow_worker.py")).unwrap();
    writes(&at.join("spec.json"), &spec.to_string());
}

/// Each CLI here is told of with its accounts, one that lacks what its driver
/// needs with the way to add it, and one that is not here with that alone.
#[test]
fn coding_agents_are_told_of_with_their_accounts() {
    let home = Home::new();
    drivers::settings(
        &home.env,
        "[clis]\nmine = [\"sh\", \"-c\", \"true\"]\nlost = [\"/nonexistent/lost\"]\n\
         empty = []\nbare = { command = [] }\n",
    );
    let install = |id: &str, order, also| Driver::install(&home.env, id, order, &[], also);
    let ways = json!([{"name": "key", "about": "a key",
        "asks": [{"env": "WHOLE_KEY", "about": "the key", "secret": true}]}]);
    let whole = json!({"profile": {"swarms": true, "ways": ways}, "models": {"advisory": ["big"]}});
    let whole = install("whole", 1, whole);
    let half = json!({"models": {"advisory": ["some"]}, "profile": {"swarms": true}});
    fs::write(install("half", 2, half).0.join("missing"), "").unwrap();
    let gone = json!({"install": {"programless": false}, "profile": {"swarms": true}});
    install("no-such-program", 3, gone);
    let bare = json!({"install": null});
    install("sh", 4, bare);
    // One whose driver cannot be used is no coding agent of this machine.
    install("broken", 5, json!({"profile": {"name": "another"}}));
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let made = json!({"cli": "whole", "name": "work", "way": "key", "answers": {"WHOLE_KEY": "x"}});
    called(&mut client, "accounts.create", made).unwrap();
    let asked = json!({"workspace": home.workspace()});
    let said = called(&mut client, "flows.backends", asked).unwrap();
    let models = |name: &str, efforts: &[&str]| json!([{"name": name, "efforts": efforts}]);
    let account = |name: &str, models: Value| json!({"name": name, "models": models, "asked": ""});
    let every = ["high", "low"];
    let work = account("work", models("big", &every));
    let own = account("", models("big", &every));
    assert_eq!(
        said["clis"],
        json!({
            "whole": {"accounts": [own, work], "ready": true},
            "sh": {"accounts": [account("", json!([]))], "ready": true},
            "mine": {
                "accounts": [account("", models("as configured", &["as configured"]))],
                "ready": true,
            },
        })
    );
    assert_eq!(said["installable"], json!({"half": models("some", &every)}));
    let ids = ["whole", "half", "no-such-program", "sh", "mine", "lost"];
    let adding = ids.map(|id| {
        (
            id.to_owned(),
            json!(format!("install {id}, then reopen Humanize")),
        )
    });
    let mut adding = Map::from_iter(adding);
    // What a driver lacks that the daemon installs itself is said as the driver does.
    adding.insert("half".to_owned(), json!("it"));
    assert_eq!(said["adding"], Value::Object(adding));
    // One whose driver lacks something could work in swarms as well once it is added.
    assert_eq!(said["swarms"], json!(["whole", "half"]));
    // Whether one may be chosen by nobody is asked of the very workspace.
    let at = home.env.workspace.canonicalize().unwrap();
    let asked = whole.asked("install.check").pop();
    assert_eq!(asked, Some(json!({"workspace": at})));
    // And of the home where none is named.
    called(&mut client, "flows.backends", json!({})).unwrap();
    let at = home.env.tmp.path().canonicalize().unwrap();
    let asked = whole.asked("install.check").pop();
    assert_eq!(asked, Some(json!({"workspace": at})));
}

/// A flow is loaded by a worker of its own, whichever language it is written in,
/// and each role answered with the CLIs here that serve it.
#[test]
fn a_flow_is_loaded_by_the_worker_it_brings() {
    let home = Home::new();
    drivers::settings(&home.env, "");
    for (order, id) in [(1, "one"), (2, "other")] {
        Driver::install(&home.env, id, order, &[], json!({}));
    }
    let at = home.own.join("worked");
    let mut spec = json!(spec());
    spec["ref"] = json!("worked:main");
    spec["agents"][2]["harness"] = json!("other");
    works(&at, &spec);
    writes(&at.join("params.json"), "{\"rounds\": 3}");
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let there = |more: Value| {
        let mut said = json!({"workspace": home.workspace()});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let said = called(
        &mut client,
        "flows.get",
        there(json!({"flow": "./flows/worked", "load": true})),
    )
    .unwrap();
    assert_eq!(
        (&said["ref"], &said["resumes"]),
        (&json!("worked:main"), &json!(false))
    );
    let clis = said["agents"].as_array().unwrap().iter();
    let clis: Vec<&Value> = clis.map(|one| &one["clis"]).collect();
    let both = json!(["one", "other"]);
    assert_eq!(clis, [&both, &both, &json!(["other"]), &both]);
    let heard = fs::read_to_string(at.join("heard.jsonl")).unwrap();
    let heard: Value = serde_json::from_str(heard.lines().next().unwrap()).unwrap();
    let at = at.canonicalize().unwrap();
    let read = (&heard["params"]["at"], &heard["params"]["entry"]);
    assert_eq!(read, (&json!(at), &json!("main")));

    let asked = |given: Value| there(json!({"flow": "./flows/worked", "params": given}));
    let said = called(&mut client, "flows.params", asked(json!({"title": "x"})));
    assert_eq!(said, Ok(json!({"params": {"rounds": 3, "title": "x"}})));
    writes(
        &at.join("params.json"),
        "{\"refused\": [{\"path\": [\"rounds\"], \"message\": \"is to be less\"}]}",
    );
    let said = called(&mut client, "flows.params", asked(json!({})));
    assert_eq!(said, Err((400, "rounds: is to be less".into())));
    fs::remove_file(at.join("flow_worker.py")).unwrap();
    let (code, why) = called(&mut client, "flows.params", asked(json!({}))).unwrap_err();
    assert_eq!(code, 400, "one that will not load: {why}");
    assert!(why.starts_with("./flows/worked: "), "{why}");
}

/// The processes a worker of `doubles/flow` kept the pids of.
fn kept(at: &Path, name: &str) -> Vec<i32> {
    let said = fs::read_to_string(at.join(name)).unwrap_or_default();
    said.lines().map(|one| one.parse().unwrap()).collect()
}

/// Waits until this many were kept, and then until none of them runs any more.
fn all_go(at: &Path, name: &str, many: usize) {
    let until = std::time::Instant::now() + std::time::Duration::from_secs(40);
    // SAFETY: nothing is sent to it.
    let runs = |pid: &i32| unsafe { libc::kill(*pid, 0) == 0 };
    while kept(at, name).len() != many || kept(at, name).iter().any(runs) {
        let there = kept(at, name);
        assert!(std::time::Instant::now() < until, "{name}: {there:?}");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// A flow whose worker is that of `doubles/flow`, which finds these files beside it.
fn worked(home: &Home, marks: &[&str]) -> PathBuf {
    drivers::settings(&home.env, "");
    Driver::install(&home.env, "one", 1, &[], json!({}));
    let at = home.own.join("worked");
    let mut spec = json!(spec());
    spec["ref"] = json!("worked:main");
    spec["agents"] = json!([spec["agents"][0]]);
    (spec["envs"], spec["pools"]) = (json!([]), json!([]));
    works(&at, &spec);
    writes(&at.join("params.json"), "{\"rounds\": 3}");
    for mark in marks {
        writes(&at.join(mark), "");
    }
    at
}

/// As the daemon stops, the worker of a question is told to stop, and ended with
/// all it started where it is still there 20 s after.
#[test]
fn a_question_that_hangs_ends_with_the_daemon() {
    let home = Home::new();
    let at = worked(&home, &["starts", "hangs"]);
    let mut daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let asked = json!({"workspace": home.workspace(), "flow": "./flows/worked", "load": true});
    let asked = json!({"jsonrpc": "2.0", "id": 9, "method": "flows.get", "params": asked});
    client.send_raw(&asked.to_string());
    let until = std::time::Instant::now() + std::time::Duration::from_secs(40);
    while kept(&at, "workers").is_empty() {
        assert!(std::time::Instant::now() < until, "no worker was started");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    let began = std::time::Instant::now();
    stops(&mut daemon);
    assert!(began.elapsed().as_secs() >= 19, "it was not given its time");
    assert_eq!(
        (kept(&at, "workers").len(), kept(&at, "children").len()),
        (1, 1)
    );
    all_go(&at, "workers", 1);
    all_go(&at, "children", 1);
}

/// Has a daemon stop, and waits until it did.
fn stops(daemon: &mut common::DaemonGuard) {
    // SAFETY: the daemon is this test's own, and was not waited for.
    unsafe { libc::kill(daemon.0.id() as i32, libc::SIGTERM) };
    assert!(daemon.0.wait().unwrap().success());
}

/// A question is answered once its worker said, though that is slow to go, and
/// the daemon stops at once where no worker is left. What one that went by itself left running is
/// let be.
#[test]
fn a_question_is_answered_before_its_worker_goes() {
    let home = Home::new();
    let at = worked(&home, &["starts"]);
    let asked = json!({"workspace": home.workspace(), "flow": "./flows/worked", "load": true});
    let gets = || {
        let daemon = drivers::daemon(&home.env);
        let mut client = RpcClient::connect(&home.env.sock());
        client.hello();
        called(&mut client, "flows.get", asked.clone()).unwrap();
        daemon
    };
    let mut daemon = gets();
    all_go(&at, "workers", 1);
    let began = std::time::Instant::now();
    stops(&mut daemon);
    assert!(began.elapsed().as_secs() < 15);
    writes(&at.join("lingers"), "");
    // The client waits for five seconds.
    let mut daemon = gets();
    stops(&mut daemon);
    all_go(&at, "workers", 2);
    let [left, ended] = kept(&at, "children")[..] else {
        panic!("each worker started one");
    };
    // SAFETY: the first is this test's own to end.
    assert_eq!(unsafe { libc::kill(left, libc::SIGKILL) }, 0);
    // One that was ended is there until whoever takes in orphans has waited for it.
    let until = std::time::Instant::now() + std::time::Duration::from_secs(10);
    // SAFETY: nothing is sent to it.
    while unsafe { libc::kill(ended, 0) } == 0 {
        assert!(std::time::Instant::now() < until, "it was left running");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// A daemon that goes on by itself, ended where a test is over before it.
struct Detached<'a>(&'a IsolatedEnv);

impl Detached<'_> {
    fn pid(&self) -> Option<i32> {
        let record = fs::read_to_string(self.0.daemon_json()).ok()?;
        let record: Value = serde_json::from_str(&record).ok()?;
        record["pid"].as_i64()?.try_into().ok()
    }
}

impl Drop for Detached<'_> {
    fn drop(&mut self) {
        // One that still starts is there in a moment.
        let mut waits = if std::thread::panicking() { 100 } else { 0 };
        while self.pid().is_none() && waits > 0 {
            std::thread::sleep(std::time::Duration::from_millis(20));
            waits -= 1;
        }
        if let Some(pid) = self.pid().filter(|pid| *pid > 1) {
            // SAFETY: a daemon that is gone took its record away, and this test started it.
            unsafe { libc::kill(pid, libc::SIGTERM) };
        }
    }
}

/// A worker slow to go keeps the daemon there, which serves whoever comes
/// meanwhile, and goes once the worker did.
#[test]
fn a_worker_slow_to_go_keeps_the_daemon_serving() {
    let home = Home::new();
    let at = worked(&home, &["lingers"]);
    drivers::settings(&home.env, "prices = \"\"\nreleases = \"\"\n");
    let mut command = home.env.cmd();
    command
        .arg("daemon")
        .env("HMZ_PYTHON", "/nonexistent/python3");
    let detached = Detached(&home.env);
    assert!(command.status().unwrap().success());
    // One that goes on by itself is there a while after what started it is gone.
    let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
    while detached.pid().is_none() {
        assert!(std::time::Instant::now() < until, "no daemon came");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    let client = || {
        let mut client = RpcClient::connect(&home.env.sock());
        client.hello();
        client
    };
    let first = detached.pid();
    let asked = json!({"workspace": home.workspace(), "flow": "./flows/worked", "load": true});
    called(&mut client(), "flows.get", asked).unwrap();
    // The client left, longer ago than a daemon stays for nobody.
    std::thread::sleep(std::time::Duration::from_secs(5));
    called(&mut client(), "hosts.list", json!({})).unwrap();
    assert_eq!(detached.pid(), first);
    all_go(&at, "workers", 1);
    let until = std::time::Instant::now() + std::time::Duration::from_secs(10);
    while home.env.daemon_json().exists() {
        assert!(std::time::Instant::now() < until, "the daemon stayed");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// The code of a flow is run once for a call, whatever is asked of it.
#[test]
fn a_call_starts_one_worker() {
    let home = Home::new();
    let at = worked(&home, &[]);
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let there = json!({"workspace": home.workspace(), "flow": "./flows/worked",
        "agents": {"coder": "one/m"}, "budget": {"duration": 60}, "params": {}});
    let params = json!({"workspace": home.workspace(), "flow": "./flows/worked", "params": {}});
    called(&mut client, "flows.params", params).unwrap();
    assert_eq!(kept(&at, "workers").len(), 1);
    called(&mut client, "flows.check", there.clone()).unwrap();
    assert_eq!(kept(&at, "workers").len(), 2);
    let refused = "{\"refused\": [{\"path\": [\"rounds\"], \"message\": \"is to be less\"}]}";
    writes(&at.join("params.json"), refused);
    // What the params are refused for is said after what is wrong with the agents.
    let mut wrong = there.clone();
    wrong["agents"] = json!({"nobody": "one/m"});
    let (code, why) = called(&mut client, "flows.check", wrong).unwrap_err();
    assert!(code == 400 && why.contains("nobody"), "{why}");
    let refused = called(&mut client, "flows.check", there).unwrap_err();
    assert_eq!(refused, (400, "The params are refused.".to_owned()));
    assert_eq!(kept(&at, "workers").len(), 4);
}

/// REQ-DAEMON-011, REQ-DAEMON-013: a CLI somebody added is given to a role under its own name, and is what the
/// protocol it speaks is to a role that asks for that.
#[test]
fn a_check_takes_a_cli_somebody_added() {
    let home = Home::new();
    let at = worked(&home, &[]);
    drivers::settings(&home.env, "[clis]\nmine = [\"mine\", \"--acp\"]\n");
    let acp = Driver::install(&home.env, "acp", 2, &[], json!({}));
    let spec = fs::read_to_string(at.join("spec.json")).unwrap();
    let mut spec: Value = serde_json::from_str(&spec).unwrap();
    let mut typed = spec["agents"][0].clone();
    typed["name"] = json!("typed");
    typed["harness"] = json!("acp");
    spec["agents"].as_array_mut().unwrap().push(typed);
    writes(&at.join("spec.json"), &spec.to_string());
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut checks = |typed: &str| {
        let agents = json!({"coder": "mine/m", "typed": typed});
        let asked = json!({"workspace": home.workspace(), "flow": "./flows/worked",
            "agents": agents, "budget": {"duration": 60}, "params": {}});
        called(&mut client, "flows.check", asked)
    };
    checks("mine/m").unwrap();
    let asked = acp.asked("agent.check");
    // What is refused of one is said of its role.
    let names = asked.iter().map(|one| one["agent"]["name"].as_str());
    assert_eq!(
        names.collect::<BTreeSet<_>>(),
        [Some("coder"), Some("typed")].into()
    );
    for one in asked {
        let agent = &one["agent"];
        let command = json!(["mine", "--acp"]);
        assert_eq!(
            (&agent["harness"], &agent["command"]),
            (&json!("mine"), &command)
        );
    }
    let (code, why) = checks("one/m").unwrap_err();
    assert!(
        code == 400 && why.contains("'typed' requires acp, but got one"),
        "{why}"
    );
    let (code, why) = checks("nope/m").unwrap_err();
    assert!(code == 400 && why.contains("unknown CLI 'nope'"), "{why}");
    let (code, why) = checks("mine@work/m").unwrap_err();
    assert!(
        code == 400 && why.contains("'typed' names no mine account called 'work'"),
        "{why}"
    );
}
