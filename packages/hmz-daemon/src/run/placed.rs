//! Where a role nobody gave anything goes, as an epic is admitted.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::admission::{Admission, check};
use super::bench::{Bench, flow};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::Launch;

const PROD: &str = "[machines.ssh.prod]\nhost = \"prod.example\"\nworkdir = \"/srv/prod\"\n";
const SHY: &str = "[machines.ssh.shy]\nhost = \"shy.example\"\nauto = \"true\"\n";
const LAB: &str =
    "[machines.ssh.lab]\nhost = \"lab.example\"\nworkdir = \"/srv/work\"\nauto = true\n";
const MORE: &str = "[machines.ssh.more]\nhost = \"more.example\"\nauto = true\n";
const BOX: &str = "[machines.docker.box]\nendpoint = \"local\"\nauto = true\n";

fn env(name: &str, more: Value) -> Value {
    let mut said = json!({"name": name, "required": true, "local": false, "capabilities": []});
    let all = said.as_object_mut().unwrap();
    all.extend(more.as_object().unwrap().clone());
    said
}

/// Starts a flow of some environments over some machines, given what is said.
async fn starts(machines: &[&str], envs: Value, given: Value) -> Result<Launch, Failure> {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let at = places.settings_toml();
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, machines.concat()).unwrap();
    let mut spec = json!({
        "ref": "put:F", "name": "put", "description": "", "hidden": false, "resumable": false,
        "at": "/x", "params": {}, "agents": [], "envs": [], "pools": [],
    });
    let all = spec.as_object_mut().unwrap();
    all.extend(envs.as_object().unwrap().clone());
    let flows = vec![flow(spec)];
    let bench = Arc::new(Bench {
        flows,
        ..Bench::default()
    });
    let mut said = json!({"flow": "put", "budget": {"duration": 5}});
    let all = said.as_object_mut().unwrap();
    all.extend(given.as_object().unwrap().clone());
    let said: Map<String, Value> = all.clone();
    let grounds = bench.grounds(&places);
    let admission = Admission::new(grounds.clone(), root.path(), said.clone()).await;
    let launch = admission.map(|one| one.launch("t", "a", false, Vec::new()));
    let checked = check(&grounds, root.path(), &said).await;
    assert_eq!(
        checked.err().map(|why| why.message),
        launch.as_ref().err().map(|why| why.message.clone()),
        "a check says what a start does"
    );
    launch
}

fn others(launch: &Launch) -> Vec<(&str, Vec<&str>)> {
    let all = launch.admitted.others.iter();
    all.map(|(name, all)| (name.as_str(), all.iter().map(String::as_str).collect()))
        .collect()
}

/// REQ-DAEMON-012: a role given nothing goes to a machine opted in that may hold it, one the flow
/// prefers first, and the others opted in are there for where that one falls short.
#[tokio::test]
async fn a_role_given_nothing_goes_to_a_machine_opted_in() {
    let machines = [PROD, SHY, BOX, LAB, MORE];
    let gpu = json!({
        "driver": "ssh", "capabilities": ["GPUEnvMixin", "GitEnvMixin"],
        "amounts": {"gpu_count": 2},
    });
    let one = |more: Value| {
        let mut gpu = gpu.clone();
        let all = gpu.as_object_mut().unwrap();
        all.extend(more.as_object().unwrap().clone());
        json!({"envs": [env("gpu", gpu), env("spare", json!({"required": false}))]})
    };
    let launch = starts(&machines, one(json!({})), json!({})).await.unwrap();
    let gpu = |spec: &str| vec![("gpu".to_owned(), spec.to_owned())];
    assert_eq!(launch.envs, gpu("ssh@lab/srv/work"));
    assert_eq!(others(&launch), [("gpu", vec!["ssh@more/"])]);
    let prefers = one(json!({"default_env": "ssh@more/data"}));
    let launch = starts(&machines, prefers, json!({})).await.unwrap();
    assert_eq!(launch.envs, gpu("ssh@more/data"));
    assert_eq!(others(&launch), [("gpu", vec!["ssh@lab/srv/work"])]);
    let pool =
        json!({"pools": [{"name": "many", "required": true, "env": env("many", json!({}))}]});
    let launch = starts(&[PROD, BOX], pool.clone(), json!({})).await.unwrap();
    assert_eq!(launch.envs, [("many".to_owned(), "docker@box/".to_owned())]);
    assert_eq!(others(&launch), []);
    // A pool has the rest to go on to as any other role has.
    let launch = starts(&machines, pool, json!({})).await.unwrap();
    assert_eq!(launch.envs, [("many".to_owned(), "docker@box/".to_owned())]);
    let left = vec!["ssh@lab/srv/work", "ssh@more/"];
    assert_eq!(others(&launch), [("many", left)]);
}

/// REQ-DAEMON-012, INV-DAEMON-005: a machine nobody opted in is never gone to, and one opted in
/// that cannot hold the role says why.
#[tokio::test]
async fn a_role_given_nothing_goes_to_no_other_machine() {
    let envs = |more: Value| json!({"envs": [env("gpu", more), env("box", json!({}))]});
    let why = starts(&[PROD, SHY], envs(json!({})), json!({}))
        .await
        .unwrap_err();
    assert_eq!((why.kind.as_str(), why.code), ("ResourceUnmet", Some(409)));
    let needs = "put needs an environment for 'gpu', 'box'; specify each with -e \
                 ROLE=DRIVER[@PROVIDER]/WORKDIR";
    assert_eq!(why.message, needs);
    let why = starts(&[PROD, BOX], envs(json!({"driver": "ssh"})), json!({}))
        .await
        .unwrap_err();
    assert_eq!(
        (why.kind.as_str(), why.code),
        ("CapabilityMissing", Some(409))
    );
    let lacks = "put: gpu: requires driver ssh, but 'docker@box/' uses docker";
    assert_eq!(why.message, lacks);
}

/// REQ-DAEMON-013: what is given is taken, opted in or not, and nothing in its place.
#[tokio::test]
async fn a_role_given_a_machine_keeps_it() {
    let envs = json!({"envs": [env("gpu", json!({"driver": "ssh"}))]});
    let given = |spec: &str| json!({"envs": {"gpu": spec}});
    let launch = starts(&[PROD, LAB], envs.clone(), given("ssh@prod/x")).await;
    let launch = launch.unwrap();
    assert_eq!(launch.envs, [("gpu".to_owned(), "ssh@prod/x".to_owned())]);
    assert_eq!(others(&launch), []);
    let why = starts(&[BOX, LAB], envs, given("docker@box/x")).await;
    let refused = "put: 'gpu' is typed as ssh's own, and cannot be given a docker environment";
    assert_eq!(why.unwrap_err().message, refused);
    // So is what the flow itself is to run in.
    let typed = json!({"flow_env": env("flow_env", json!({"local": true}))});
    let given = json!({"flow_env": "ssh@prod/x"});
    let launch = starts(&[PROD, LAB, MORE], typed, given).await.unwrap();
    assert_eq!(launch.flow_env.as_deref(), Some("ssh@prod/x"));
    assert_eq!(others(&launch), []);
}

/// REQ-DAEMON-012, REQ-FLOW-009: a flow that says what it runs in goes to a machine opted in, and
/// runs here where there is none. One that says nothing of it runs here.
#[tokio::test]
async fn a_flow_given_no_environment_goes_where_it_says() {
    let typed = json!({"flow_env": env("flow_env", json!({"local": true}))});
    let place = |launch: Launch| launch.flow_env.unwrap_or_default();
    let launch = starts(&[PROD, LAB, MORE], typed.clone(), json!({})).await;
    let launch = launch.unwrap();
    let here = launch.workspace.to_string_lossy();
    let here = format!("local/{}", here.trim_start_matches('/'));
    assert_eq!(others(&launch), [("flow_env", vec!["ssh@more/", &here])]);
    assert_eq!(place(launch), "ssh@lab/srv/work");
    let launch = starts(&[PROD, SHY], typed.clone(), json!({})).await;
    assert_eq!(place(launch.unwrap()), "");
    let here = json!({"flow_env": "local/tmp"});
    let launch = starts(&[LAB], typed, here).await;
    assert_eq!(place(launch.unwrap()), "local/tmp");
    let launch = starts(&[LAB], json!({}), json!({})).await;
    assert_eq!(place(launch.unwrap()), "");
}

/// REQ-DAEMON-013, REQ-FLOW-009: a `LocalEnv` role is where the flow runs, and is never gone from
/// there to a machine opted in; one given is taken, and held to its driver, as any other role is.
#[tokio::test]
async fn a_role_of_the_flows_own_environment_is_moved_by_who_starts_it_alone() {
    let own = |more: Value| {
        let mut said = json!({"local": true});
        let all = said.as_object_mut().unwrap();
        all.extend(more.as_object().unwrap().clone());
        json!({"envs": [env("repo", said), env("docs", json!({"local": true}))]})
    };
    let launch = starts(&[LAB, MORE], own(json!({})), json!({})).await;
    assert_eq!(launch.unwrap().envs, []);
    let given = |role: &str| json!({"envs": {role: "ssh@prod/x"}, "flow_env": "local/tmp"});
    let launch = starts(&[PROD, LAB], own(json!({})), given("repo")).await;
    let launch = launch.unwrap();
    assert_eq!(launch.envs, [("repo".to_owned(), "ssh@prod/x".to_owned())]);
    assert_eq!(launch.flow_env.as_deref(), Some("local/tmp"));
    assert_eq!(others(&launch), []);
    let bound = own(json!({"driver": "docker"}));
    let why = starts(&[PROD, BOX], bound, given("repo")).await;
    let refused = "put: 'repo' is typed as docker's own, and cannot be given a ssh environment";
    assert_eq!(why.unwrap_err().message, refused);
    let why = starts(&[PROD], own(json!({})), given("zed")).await;
    let refused = "put has no environment role 'zed'; available roles are 'repo', 'docs'";
    assert_eq!(why.unwrap_err().message, refused);
}
