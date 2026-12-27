//! Black-box tests of a `LocalEnv` role somebody gives an environment, which is the flow's own
//! where nobody does.

mod common;

use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked};
use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

struct Home {
    client: RpcClient,
    sub: Value,
    _daemon: DaemonGuard,
    env: IsolatedEnv,
}

/// A role of an `EnvCollection`.
fn role(name: &str, local: bool, more: &Value) -> Value {
    let mut said = json!({"name": name, "required": true, "local": local, "capabilities": []});
    let all = said.as_object_mut().unwrap();
    all.extend(more.as_object().unwrap().clone());
    said
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        // Four whose machines are directories here: one that serves all there is of a machine, one
        // that says it serves none of it, and two that do not say, one of them as packages of
        // Python were written.
        for id in ["double", "bare", "silent", "older"] {
            let to = env.data.join("hmz/envdrivers").join(id);
            std::fs::create_dir_all(&to).unwrap();
            for one in std::fs::read_dir(double("env")).unwrap().flatten() {
                if one.path().is_file() {
                    std::fs::copy(one.path(), to.join(one.file_name())).unwrap();
                }
            }
            if id != "double" {
                let manifest = std::fs::read_to_string(to.join("hmz.toml")).unwrap();
                let manifest = manifest.replace("id = \"double\"", &format!("id = \"{id}\""));
                let serves = manifest.lines().filter_map(|one| {
                    let of_it = one.starts_with("env-mixins");
                    let none = (id == "bare").then_some("env-mixins = []");
                    if of_it { none } else { Some(one) }
                });
                let mut manifest = serves.collect::<Vec<_>>().join("\n");
                if id == "older" {
                    let (head, _) = manifest.split_once("[exec]").unwrap();
                    let head = head.replace("format = \"1\"", "format = \"0\"");
                    manifest =
                        format!("{head}[driver]\nobject = \"older:Older\"\nhere-default = true\n");
                }
                std::fs::write(to.join("hmz.toml"), manifest).unwrap();
            }
        }
        let _daemon = env.spawn_foreground();
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        let workspace = env.workspace.to_string_lossy().into_owned();
        let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
        Self {
            client,
            sub,
            _daemon,
            env,
        }
    }

    fn directory(&self, name: &str) -> PathBuf {
        let at = self.env.workspace.parent().unwrap().join(name);
        std::fs::create_dir_all(&at).unwrap();
        at.canonicalize().unwrap()
    }

    /// What `epic.start` is given for a flow of these roles, which keeps where it was put.
    fn flow(&self, envs: &[Value], given: &Value) -> Value {
        let mut start = tasked(&self.env, &self.sub, "return");
        let at = self.at();
        let spec = std::fs::read_to_string(at.join("spec.json")).unwrap();
        let mut spec: Value = serde_json::from_str(&spec).unwrap();
        spec["envs"] = json!(envs);
        std::fs::write(at.join("spec.json"), spec.to_string()).unwrap();
        std::fs::write(at.join("places"), "").unwrap();
        for one in ["placed.json", "calls.json", "called.json"] {
            let _ = std::fs::remove_file(at.join(one));
        }
        let all = start.as_object_mut().unwrap();
        all.extend(given.as_object().unwrap().clone());
        start
    }

    /// Has the flow last written down declare something else.
    fn says(&self, name: &str, what: &Value) {
        let at = self.at().join("spec.json");
        let spec = std::fs::read_to_string(&at).unwrap();
        let mut spec: Value = serde_json::from_str(&spec).unwrap();
        spec[name] = what.clone();
        std::fs::write(at, spec.to_string()).unwrap();
    }

    /// Has a start refused as a conflict, and a check of the same, in words that say all of these,
    /// and no epic made.
    fn refuses(&mut self, start: Value, says: &[&str]) {
        let checked = self.checks(&start)["error"].clone();
        let error = self.client.call("epic.start", start)["error"].clone();
        assert_eq!(error["code"], 409, "{error}");
        assert_eq!(checked["message"], error["message"]);
        let why = error["message"].as_str().unwrap();
        assert!(says.iter().all(|one| why.contains(one)), "{says:?}: {why}");
        let epics = walkdir::WalkDir::new(self.env.data.join("hmz/epics")).into_iter();
        let made = epics.flatten().any(|one| one.file_name() == "epic.jsonl");
        assert!(!made, "no epic is made");
    }

    fn at(&self) -> PathBuf {
        self.env.workspace.join("tasked")
    }

    /// The same, checked alone.
    fn checks(&mut self, start: &Value) -> Value {
        let mut asked = start.clone();
        let all = asked.as_object_mut().unwrap();
        all.retain(|name, _| !["sub", "task"].contains(&name.as_str()));
        asked["workspace"] = json!(self.env.workspace);
        self.client.call("flows.check", asked)
    }

    /// Runs an epic to its end: how it ended, and where each role and the flow itself were put.
    fn ends(&mut self, start: Value) -> (Value, Value) {
        let checked = self.checks(&start);
        assert!(checked["error"].is_null(), "{checked}");
        self.client.does("epic.start", start);
        let ended = hears(&mut self.client, "ended");
        let placed = std::fs::read_to_string(self.at().join("placed.json"));
        let placed = placed.map_or(Value::Null, |said| serde_json::from_str(&said).unwrap());
        (ended, placed)
    }

    /// Runs an epic whose flow makes these calls first: what each was answered with.
    fn hears_of<'a>(
        &mut self,
        start: Value,
        calls: impl ExactSizeIterator<Item = &'a Value>,
    ) -> Vec<Value> {
        let count = calls.len();
        let calls = json!(calls.collect::<Vec<_>>()).to_string();
        std::fs::write(self.at().join("calls.json"), calls).unwrap();
        let (ended, _) = self.ends(start);
        assert_eq!(ended["how"], "done", "{ended}");
        let heard = std::fs::read_to_string(self.at().join("called.json")).unwrap();
        let heard: Vec<Value> = serde_json::from_str(&heard).unwrap();
        assert_eq!(heard.len(), count);
        heard
    }

    /// What the record of the newest epic says of how it began.
    fn began(&self) -> Value {
        let all = walkdir::WalkDir::new(self.env.data.join("hmz/epics")).sort_by_file_name();
        let all = all.into_iter().flatten();
        let last = all.filter(|one| one.file_name() == "epic.jsonl").last();
        let said = std::fs::read_to_string(last.unwrap().path()).unwrap();
        serde_json::from_str(said.lines().next().unwrap()).unwrap()
    }
}

fn works(placed: &Value, role: &str) -> PathBuf {
    let at = placed["envs"][role]["workdir"].as_str().expect("a role");
    Path::new(at).canonicalize().unwrap()
}

fn itself(placed: &Value) -> PathBuf {
    let at = placed["default_env"]["workdir"].as_str().expect("a flow");
    Path::new(at).canonicalize().unwrap()
}

/// REQ-DAEMON-013, REQ-FLOW-009: a `LocalEnv` role given an environment works there, and the flow
/// itself and every other such role where they did.
#[test]
fn req_daemon_013_a_local_env_role_works_where_it_is_given() {
    let mut home = Home::new();
    let there = home.directory("there");
    let own = home.env.workspace.canonicalize().unwrap();
    let roles = [
        role("repo", true, &json!({})),
        role("docs", true, &json!({})),
    ];
    let start = home.flow(&roles, &json!({}));
    let (ended, placed) = home.ends(start);
    assert_eq!(ended["how"], "done", "{ended}");
    assert_eq!(
        (works(&placed, "repo"), works(&placed, "docs")),
        (own.clone(), own.clone())
    );
    let spec = format!("double{}", there.display());
    let start = home.flow(&roles, &json!({"envs": {"repo": spec}}));
    let (ended, placed) = home.ends(start);
    assert_eq!(ended["how"], "done", "{ended}");
    assert_eq!(works(&placed, "repo"), there, "{placed}");
    assert_eq!(
        (works(&placed, "docs"), itself(&placed)),
        (own.clone(), own),
        "{placed}"
    );
    assert_eq!(home.began()["envs"], json!([format!("repo={spec}")]));
    leaves(&home.env, &mut home.client);
}

/// REQ-DAEMON-013, REQ-DAEMON-011: what a `LocalEnv` role declares is held to what it is given, as
/// that of any other role is: refused at the same moment and in the same words.
#[test]
fn req_daemon_013_a_local_env_role_is_held_to_what_it_declares() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let given = |driver: &str| json!({"envs": {"repo": format!("{driver}{at}")}});
    for (declares, driver, says) in [
        (
            json!({"amounts": {"gpu_count": 64}}),
            "double",
            "needs 64 GPUs",
        ),
        (
            // One nothing serves.
            json!({"capabilities": ["TapeEnvMixin"]}),
            "bare",
            "needs TapeEnvMixin",
        ),
    ] {
        let [as_own, as_any] = [true, false].map(|local| {
            let start = home.flow(&[role("repo", local, &declares)], &given(driver));
            let (ended, placed) = home.ends(start);
            assert_eq!(placed, Value::Null, "nothing of the flow ran");
            (ended["how"].clone(), ended["why"].clone())
        });
        assert_eq!(as_own, as_any);
        let why = as_own.1.as_str().unwrap();
        assert!(why.contains(says) && as_own.0 != "done", "{as_own:?}");
    }
    // What is known before anything is brought up is refused before any epic is made.
    for (declares, driver, says) in [
        (json!({"driver": "bare"}), "double", "typed as bare's own"),
        (json!({}), "nope", "'nope' is not a driver"),
    ] {
        let [as_own, as_any] = [true, false].map(|local| {
            let start = home.flow(&[role("repo", local, &declares)], &given(driver));
            let checked = home.checks(&start)["error"].clone();
            let error = home.client.call("epic.start", start)["error"].clone();
            assert_eq!(
                checked["message"], error["message"],
                "a check says the same"
            );
            error
        });
        assert_eq!(as_own, as_any);
        let why = as_own["message"].as_str().unwrap();
        assert!(why.contains(says), "{why}");
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-DAEMON-010, INV-CLI-004: a role is given one environment, of the same grammar as a
/// `flow_env`. What reads as several is refused, as a check and as a start, and none is dropped; a
/// directory whose name holds a comma is one.
#[test]
fn req_daemon_010_a_role_given_several_environments_is_refused() {
    let mut home = Home::new();
    let there = home.directory("a,b[lr,seed=3]");
    let at = there.display().to_string();
    let roles = [role("repo", false, &json!({}))];
    let two = format!("double{at},gpu=double{at}");
    let start = home.flow(&roles, &json!({"envs": {"repo": two}}));
    let why = format!("-e 'repo={two}': names 2 environments, not one");
    let checked = home.checks(&start)["error"].clone();
    assert_eq!(
        (&checked["code"], &checked["message"]),
        (&json!(400), &json!(why))
    );
    let error = home.client.call("epic.start", start)["error"].clone();
    assert_eq!(
        (&error["code"], &error["message"]),
        (&json!(409), &json!(why))
    );
    let start = home.flow(&roles, &json!({"envs": {"repo": format!("double{at}")}}));
    let (ended, placed) = home.ends(start);
    assert_eq!(ended["how"], "done", "{ended}");
    assert_eq!(works(&placed, "repo"), there, "{placed}");
    leaves(&home.env, &mut home.client);
}

/// The machine mixins a role may declare, which a driver's `env-mixins` say it serves.
const OF_A_MACHINE: [&str; 4] = [
    "CPUEnvMixin",
    "MemoryEnvMixin",
    "GPUEnvMixin",
    "ImageEnvMixin",
];

/// REQ-DAEMON-011, REQ-DAEMON-013: a machine given for a role is refused where its driver does
/// not serve a machine mixin the role declares, which its package says before anything is brought
/// up: no epic is made. The same is given to one whose driver does.
#[test]
fn req_daemon_013_a_machine_given_serves_every_machine_mixin_of_its_role() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    // One whose package does not say serves none, which is what the contract has it mean.
    for driver in ["bare", "silent"] {
        for mixin in OF_A_MACHINE {
            for local in [true, false] {
                let declares = json!({"capabilities": [mixin, "ShellEnvMixin"]});
                let roles = [role("repo", local, &declares)];
                let given = json!({"envs": {"repo": format!("{driver}{at}")}});
                let start = home.flow(&roles, &given);
                home.refuses(start, &["repo", mixin, driver]);
            }
        }
        let start = home.flow(&[], &json!({"flow_env": format!("{driver}{at}")}));
        let itself = role("flow_env", true, &json!({"capabilities": OF_A_MACHINE}));
        home.says("flow_env", &itself);
        home.refuses(start, &["flow_env", "ImageEnvMixin", driver]);
        home.says("flow_env", &Value::Null);
    }
    for local in [true, false] {
        let roles = [role("repo", local, &json!({"capabilities": OF_A_MACHINE}))];
        let start = home.flow(&roles, &json!({"envs": {"repo": format!("double{at}")}}));
        let (ended, placed) = home.ends(start);
        assert_eq!(ended["how"], "done", "{ended}");
        assert_eq!(works(&placed, "repo"), Path::new(&at));
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-ENVDRV-008 (Running an existing format 0 package unchanged), REQ-DAEMON-012: a package of
/// Python that does not say what of a machine it serves is taken where somebody names it, or the
/// flow does, and is never what a role that declares any of it comes to by itself.
#[test]
fn req_envdrv_008_a_package_of_python_that_does_not_say_is_taken_where_it_is_named() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let settings = home.env.config.join("hmz/settings.toml");
    let kept = std::fs::read_to_string(&settings).unwrap();
    let saved = format!(
        "{kept}\n[runtimes.older.b]\nworkdir = \"{at}\"\nauto = true\n\
         [runtimes.double.a]\nworkdir = \"{at}\"\ndoes = \"refuse\"\nkind = \"ResourceUnmet\"\n\
         why = \"none is left\"\nfallback = [\"older:b\"]\n"
    );
    std::fs::write(settings, saved).unwrap();
    let wants = json!({"capabilities": OF_A_MACHINE});
    let named = json!({"capabilities": OF_A_MACHINE, "default_env": "older@b"});
    let given = json!({"envs": {"repo": format!("older{at}")}});
    let nothing = json!({});
    for (declares, given, is_taken) in [
        (&wants, &given, true),
        (&named, &nothing, true),
        (&nothing, &nothing, true),
        (&wants, &nothing, false),
    ] {
        let start = home.flow(&[role("repo", false, declares)], given);
        if is_taken {
            let checked = home.checks(&start);
            assert!(checked["error"].is_null(), "{declares} {given}: {checked}");
        } else {
            home.refuses(start, &["repo", "ImageEnvMixin", "older@b"]);
        }
    }
    // The runtimes one falls back to were named by whoever saved it.
    let start = home.flow(
        &[role("repo", false, &wants)],
        &json!({"envs": {"repo": "double@a"}}),
    );
    let (ended, _) = home.ends(start);
    let why = ended["why"].as_str().unwrap();
    assert!(why.contains("older:b cannot hold 'repo'"), "{why}");
    let start = home.flow(&[], &json!({"flow_env": format!("older{at}")}));
    home.says("flow_env", &role("flow_env", true, &wants));
    let checked = home.checks(&start);
    assert!(checked["error"].is_null(), "{checked}");
    leaves(&home.env, &mut home.client);
}

/// A call of a flow of these roles, given what its caller has.
fn called(flow_env: Option<&Value>, envs: &[Value], given: &Value) -> Value {
    let mut flow = json!({
        "ref": "called:main", "name": "main", "description": "", "hidden": false,
        "resumable": false, "at": "/x", "params": {}, "agents": [], "envs": envs, "pools": [],
    });
    if let Some(role) = flow_env {
        flow["flow_env"] = role.clone();
    }
    let mut call = json!({ "flow": flow });
    let all = call.as_object_mut().unwrap();
    all.extend(given.as_object().unwrap().clone());
    call
}

/// REQ-DAEMON-011, INV-FLOW-005, REQ-FLOW-021: a flow that is called is held to the machine mixins
/// it declares as one that is started is, wherever it comes to be: nothing of it begins where the
/// driver does not serve them.
#[test]
fn inv_flow_005_a_flow_called_is_held_to_its_machine_mixins() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let own = [
        role("full", false, &json!({})),
        role("none", false, &json!({})),
    ];
    let envs = json!({"full": format!("double{at}"), "none": format!("bare{at}")});
    let wants = json!({"capabilities": ["ImageEnvMixin"]});
    let itself = role("flow_env", true, &wants);
    let docs = [role("docs", true, &wants)];
    let (full, none) = (json!({"flow_env": "full"}), json!({"flow_env": "none"}));
    let nothing = json!({});
    // Each call, and the role it is refused for: where the caller is itself on what serves none.
    let calls = [
        (called(Some(&itself), &[], &nothing), Some("flow_env")),
        (called(None, &docs, &nothing), Some("docs")),
        (called(Some(&itself), &[], &none), Some("flow_env")),
        (called(None, &docs, &none), Some("docs")),
        (
            called(None, &docs, &json!({"envs": {"docs": "none"}})),
            Some("docs"),
        ),
        (called(Some(&itself), &docs, &full), None),
        (
            called(None, &docs, &json!({"envs": {"docs": "full"}})),
            None,
        ),
        (called(None, &[role("docs", true, &nothing)], &none), None),
    ];
    let here = |role: Option<&'static str>, at: usize| role.filter(|_| at > 1);
    for (put, is_bare) in [
        (json!({"flow_env": format!("bare{at}")}), true),
        (nothing.clone(), false),
    ] {
        let mut given = json!({ "envs": envs });
        let all = given.as_object_mut().unwrap();
        all.extend(put.as_object().unwrap().clone());
        let start = home.flow(&own, &given);
        let heard = home.hears_of(start, calls.iter().map(|one| &one.0));
        for (number, (said, (call, refused))) in heard.iter().zip(&calls).enumerate() {
            // This machine serves all there is of one.
            let refused = if is_bare {
                *refused
            } else {
                here(*refused, number)
            };
            let error = &said["error"];
            let Some(role) = refused else {
                assert!(error.is_null(), "{number}: {call}: {error}");
                continue;
            };
            assert_eq!(
                error["data"]["kind"], "CapabilityMissing",
                "{number}: {said}"
            );
            let why = error["message"].as_str().unwrap();
            let names = ["called:main", role, "ImageEnvMixin", "bare"];
            assert!(names.iter().all(|one| why.contains(one)), "{number}: {why}");
        }
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-FLOW-011 (Subflow rejects incompatible explicit `flow_env` override): a machine with less
/// than a flow that is called asks for is `ResourceUnmet`, though its driver lists no such mixin.
#[test]
fn req_flow_011_a_flow_called_where_there_are_too_few_gpus_is_unmet() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let wants = json!({"capabilities": ["GPUEnvMixin"], "amounts": {"gpu_count": 64}});
    let itself = role("flow_env", true, &wants);
    let docs = [role("docs", true, &wants)];
    let (none, nothing) = (json!({"flow_env": "none"}), json!({}));
    let calls = [
        (called(Some(&itself), &[], &nothing), "flow_env"),
        (called(Some(&itself), &[], &none), "flow_env"),
        (called(None, &docs, &none), "docs"),
        (
            called(None, &docs, &json!({"envs": {"docs": "none"}})),
            "docs",
        ),
    ];
    let bare = format!("bare{at}");
    let given = json!({"flow_env": bare, "envs": {"none": bare}});
    let start = home.flow(&[role("none", false, &nothing)], &given);
    let heard = home.hears_of(start, calls.iter().map(|one| &one.0));
    for (said, (call, role)) in heard.iter().zip(&calls) {
        let error = &said["error"];
        assert_eq!(error["data"]["kind"], "ResourceUnmet", "{call}: {said}");
        let why = error["message"].as_str().unwrap();
        assert!(why.contains(role) && why.contains("64 GPUs"), "{why}");
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-DAEMON-011, REQ-FLOW-009: a `LocalEnv` role nobody gives an environment works where the
/// flow does, and so holds that to what it declares; one that is given its own does not.
#[test]
fn req_daemon_011_where_a_flow_is_put_serves_the_roles_left_to_it() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let wants = json!({"capabilities": ["ImageEnvMixin"]});
    let roles = [role("repo", true, &json!({})), role("docs", true, &wants)];
    let bare = format!("bare{at}");
    let start = home.flow(&roles, &json!({"flow_env": bare}));
    home.refuses(start, &["'docs'", "ImageEnvMixin", "bare"]);
    for given in [
        json!({"flow_env": bare, "envs": {"docs": format!("double{at}")}}),
        json!({"flow_env": format!("double{at}")}),
    ] {
        let start = home.flow(&roles, &given);
        let (ended, placed) = home.ends(start);
        assert_eq!(ended["how"], "done", "{given}: {ended}");
        assert_eq!(works(&placed, "docs"), Path::new(&at));
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-DAEMON-011: nor does the flow itself fall back to where a role left to it cannot be, or go
/// there where it is opted in: it is on this machine then.
#[test]
fn req_daemon_011_a_flow_is_moved_nowhere_a_role_left_to_it_cannot_be() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let settings = home.env.config.join("hmz/settings.toml");
    let kept = std::fs::read_to_string(&settings).unwrap();
    let saved = format!(
        "{kept}\n[runtimes.double.a]\nworkdir = \"{at}\"\ndoes = \"refuse\"\nkind = \"ResourceUnmet\"\n\
         why = \"none is left\"\nfallback = [\"bare:b\"]\n\
         [runtimes.bare.b]\nworkdir = \"{at}\"\nauto = true\n"
    );
    std::fs::write(settings, saved).unwrap();
    let own = home.env.workspace.canonicalize().unwrap();
    let there = PathBuf::from(&at);
    for (declares, how, chosen) in [
        (json!({}), "done", &there),
        (json!({"capabilities": ["ImageEnvMixin"]}), "refused", &own),
    ] {
        let roles = [role("docs", true, &declares)];
        let start = home.flow(&roles, &json!({"flow_env": "double@a"}));
        let (ended, _) = home.ends(start);
        assert_eq!(ended["how"], how, "{ended}");
        let start = home.flow(&roles, &json!({}));
        home.says("flow_env", &role("flow_env", true, &json!({})));
        let (ended, placed) = home.ends(start);
        assert_eq!(ended["how"], "done", "{ended}");
        assert_eq!(&itself(&placed), chosen, "{placed}");
    }
    leaves(&home.env, &mut home.client);
}

/// REQ-DAEMON-011, REQ-DAEMON-013: nor is one that falls back brought up on a machine whose
/// driver does not serve what the role declares: the epic ends with why the first refused.
#[test]
fn req_daemon_013_no_machine_fallen_back_to_lacks_a_mixin_of_the_role() {
    let mut home = Home::new();
    let at = home.directory("there").display().to_string();
    let settings = home.env.config.join("hmz/settings.toml");
    let kept = std::fs::read_to_string(&settings).unwrap();
    let saved = format!(
        "{kept}\n[runtimes.double.a]\nworkdir = \"{at}\"\ndoes = \"refuse\"\nkind = \"ResourceUnmet\"\n\
         why = \"none is left\"\nfallback = [\"bare:b\"]\n[runtimes.bare.b]\nworkdir = \"{at}\"\n"
    );
    std::fs::write(settings, saved).unwrap();
    let given = json!({"envs": {"repo": "double@a"}});
    for (declares, how) in [
        (json!({}), "done"),
        (json!({"capabilities": ["ImageEnvMixin"]}), "refused"),
    ] {
        let start = home.flow(&[role("repo", false, &declares)], &given);
        let (ended, placed) = home.ends(start);
        assert_eq!(ended["how"], how, "{ended}");
        assert_eq!(placed.is_null(), how == "refused", "{placed}");
        if how == "refused" {
            assert_eq!(ended["error"], "ResourceUnmet", "{ended}");
            assert!(ended["why"].as_str().unwrap().contains("none is left"));
        }
    }
    leaves(&home.env, &mut home.client);
}
