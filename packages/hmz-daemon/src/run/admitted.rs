//! What an epic is given, against what the Python daemon said of the same; but that daemon left the
//! `flow_env` out of where its sessions may work.

use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};

use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::admission::Admission;
use super::bench::{Bench, flow};
use super::doubles::Book;
use crate::epic::under;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::{Books, Nous, Reached, Route, Walk};
use crate::session::lock;

const SETTINGS: &str = r#"
[machines.ssh.gpu-box]
host = "gpu.example"
workdir = "/srv/work"
fallback = ["docker:local", "ssh:far", "ghost:x"]
[machines.ssh.far]
host = "far.example"
[machines.docker.gpubox]
endpoint = "local"
workdir = "/opt/x"
[machines.docker]
odd = 3
[backup]
targets = [
    {name = "b1", url = "x"}, {name = "b2", url = "y", policies = ["end"]},
    {name = "bad one", url = "z"}, {name = "nourl"},
    {name = "b3", url = "z", policies = ["never"]}, {name = "b4", url = "z", every = 0},
]
defaults = ["b2", "ghost", "b1", "b2"]
"#;

/// The book of the table, each nous by where the walks of it go.
fn book() -> Book {
    Book(
        vec![
            ("fast", vec!["claude/opus:high", "codex/m"]),
            (
                "slow",
                vec![
                    "codex/n:low",
                    "claude/gone",
                    "claude/opus:high",
                    "codex/refuses",
                ],
            ),
            ("claude/n", vec!["codex/m", "claude/opus"]),
        ],
        Vec::new(),
    )
}

fn refusal(why: &Failure) -> Value {
    json!({
        // A refusal of the host's own is a conflict.
        "why": why.message, "code": why.code.filter(|one| *one != 409).unwrap_or(0),
        "data": *why.fields,
    })
}

fn told<T: Into<Value>>(said: Result<T, Failure>) -> Value {
    match said {
        Ok(said) => json!({"ok": said.into()}),
        Err(why) => json!({"no": refusal(&why)}),
    }
}

/// What is said instead where the table refuses to give a role of the flow's own environment
/// another, which REQ-DAEMON-013 has a start take; None where nothing is meant to differ.
fn meant(given: &Value, was: &Value, work: &str) -> Option<Value> {
    let why = was["refused"]["why"].as_str()?;
    let refused = |why: String| Some(json!({"refused": {"why": why, "code": 0, "data": {}}}));
    // It is among those that may be given.
    let without = "put has no environment role 'zed'; available roles are ";
    if let Some(others) = why.strip_prefix(without) {
        return refused(format!("{without}'here', {others}"));
    }
    if why != "put: 'here' is the workspace the run started in and cannot be set with -e" {
        return None;
    }
    // Held to what holds for any role: a directory of this machine has to be there.
    if given["envs"]["here"] == json!(format!("local{work}/ghost")) {
        return refused(format!(
            "there is no directory {work}/ghost on this machine"
        ));
    }
    assert_eq!(given["envs"]["here"], "ssh@[h.example]/~");
    Some(json!({
        "agents": {"a": "codex/n:low"},
        "envs": {
            "far": "ssh@gpu-box/srv/work", "here": "ssh@[h.example]/~",
            "spool": "docker@gpubox/opt/x", "pool": "ssh@[h.example]/~",
            "box": "docker@gpubox/opt/x",
        },
        "budget": {"duration": "PT5S", "cost": null, "output_tokens": null, "graceful": true},
        "backup": ["b2", "b1"],
        "flow_env": null,
        "holders": {"a": [
            ["codex/n:low (via a=slow)", "placement", ""],
            ["claude/opus:high (via a=slow)", "native", ""],
            ["codex/refuses (via a=slow)", "refused", "it refuses this"],
        ]},
        "reach": [[work, "/"], true, false],
        "check_unheld": {"ok": null}, "unheld": {"ok": null},
        "check": {"ok": ""}, "start": {"ok": ""}, "admit": {"ok": null},
    }))
}

/// REQ-DAEMON-005, REQ-DAEMON-010, REQ-DAEMON-013: an epic is checked, and refused, as it was, but
/// for what is `meant` to differ.
#[tokio::test]
async fn an_epic_is_admitted_or_refused_as_it_was() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().canonicalize().unwrap();
    let work = at.join("work");
    std::fs::create_dir(&work).unwrap();
    let places = Places::under(&at);
    let settings = places.settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    let text = |at: &std::path::Path| at.to_string_lossy().into_owned();
    let slug = under(&places.epics_dir(), &work);
    let home = std::env::home_dir().unwrap();
    let kept = places.epics_dir();
    let golden = include_str!("golden/admitted.json")
        .replace("$S", &text(slug.file_name().unwrap().as_ref()))
        .replace("$W", &text(&work))
        .replace("$D/epics", &text(&kept))
        .replace("$C/settings.toml", &text(&settings))
        .replace("$H", &text(&home));
    let golden: Value = serde_json::from_str(&golden).unwrap();
    let flows = golden["flows"].as_array().unwrap();
    let bench = Arc::new(Bench {
        flows: flows.iter().map(|one| flow(one.clone())).collect(),
        book: book(),
        ..Bench::default()
    });
    let (mut wrong, mut differ) = (Vec::new(), 0);
    let cases = golden["cases"].as_array().unwrap();
    for case in cases {
        let (given, strict, expected) = (&case[0], &case[1], &case[3]);
        let strict = match (strict[0].as_str().unwrap(), strict[1].as_str().unwrap()) {
            (_, "default") => "",
            ("off", _) => "strict_cost_caps = false",
            ("exact", _) => "strict_cost_caps = true",
            _ => "strict_cost_caps = \"accounted\"",
        };
        std::fs::write(&settings, format!("{strict}\n{SETTINGS}")).unwrap();
        *lock(&bench.due) = case[2] == json!(true);
        lock(&bench.asked).clear();
        let said = given.as_object().unwrap().clone();
        let mut got = match Admission::new(bench.grounds(&places), &work, said).await {
            Err(why) => json!({"refused": refusal(&why)}),
            Ok(admission) => {
                let launch = admission.launch("do it", "t", false, Vec::new());
                let several = |name: &str| given["agents"][name].is_array();
                let agents = launch.admitted.concrete.iter().map(|(name, all)| {
                    let all = if several(name) {
                        json!(all)
                    } else {
                        json!(all[0])
                    };
                    (name.clone(), all)
                });
                let envs = launch.envs.iter().map(|one| (one.0.clone(), json!(one.1)));
                let reach = lock(&bench.asked).first().map(|one| one.reach.clone());
                json!({
                    "agents": agents.collect::<Map<_, _>>(),
                    "envs": envs.collect::<Map<_, _>>(),
                    "budget": launch.admitted.budgets[1],
                    "backup": launch.backup,
                    "flow_env": launch.flow_env.map(|one| format!("flow_env={one}")),
                    "holders": admission.holders().await.unwrap(),
                    "reach": reach.map(|one| json!([one.dirs, one.elsewhere, one.fenceless])),
                    "check_unheld": told(admission.unheld(false).await),
                    "unheld": told(admission.unheld(true).await),
                    "check": told(admission.unreadable(false).await),
                    "start": told(admission.unreadable(true).await),
                    "admit": told(admission.admit().await),
                })
            }
        };
        let instead = meant(given, expected, &text(&work));
        differ += usize::from(instead.is_some());
        let mut expected = instead.unwrap_or_else(|| expected.clone());
        if let Some(holders) = expected.get_mut("holders").and_then(Value::as_object_mut) {
            for one in holders
                .values_mut()
                .flat_map(|one| one.as_array_mut().unwrap())
            {
                *one = if one[2] == json!("") {
                    json!({"route": one[0], "holder": one[1]})
                } else {
                    json!({"route": one[0], "holder": one[1], "why": one[2]})
                };
            }
            // Of no agent, nothing was asked, where the table says nothing.
            if expected.get("reach").is_none() {
                got.as_object_mut().unwrap().shift_remove("reach");
            }
            // One given alone to a role of several was written down as a list of it.
            for (name, all) in expected["agents"].as_object_mut().unwrap() {
                if all.is_array() && !given["agents"][name].is_array() {
                    *all = all[0].clone();
                }
            }
        }
        if got != expected {
            wrong.push(format!("{given} {strict}\n  was {expected}\n  is  {got}"));
        }
    }
    let shown = &wrong[..wrong.len().min(8)];
    assert!(
        wrong.is_empty(),
        "{} of {}:\n{}",
        wrong.len(),
        cases.len(),
        shown.join("\n")
    );
    assert_eq!(differ, 4, "how many of the table are meant to differ");
}

/// A book which counts how often it is asked where turns may be taken: each time may wait a
/// minute for drivers that are not ready.
#[derive(Clone)]
struct Counted(Book, Arc<AtomicUsize>);

#[async_trait]
impl Nous for Counted {
    fn walk(&self, root: &str) -> Result<Box<dyn Walk>, Failure> {
        self.0.walk(root)
    }
    async fn routes(&self, roots: &[String]) -> Vec<Result<Vec<Reached>, Failure>> {
        self.1.fetch_add(1, Ordering::Relaxed);
        self.0.routes(roots).await
    }
    fn entry(&self, root: &str) -> Result<Route, Failure> {
        self.0.entry(root)
    }
    fn candidates(&self, root: &str) -> Result<Vec<Route>, Failure> {
        self.0.candidates(root)
    }
}

impl Books for Counted {
    fn read(&self) -> Result<Arc<dyn Nous>, Failure> {
        Ok(Arc::new(self.clone()))
    }
}

/// However many agents a run has, the drivers they may come to are waited for once.
#[tokio::test]
async fn drivers_are_waited_for_once_for_all_the_agents() {
    let root = tempfile::tempdir().unwrap();
    let golden: Value = serde_json::from_str(include_str!("golden/admitted.json")).unwrap();
    let flows = golden["flows"].as_array().unwrap();
    let bench = Arc::new(Bench {
        flows: flows.iter().map(|one| flow(one.clone())).collect(),
        ..Bench::default()
    });
    let times = Arc::<AtomicUsize>::default();
    let mut book = book();
    book.1 = vec!["codex"];
    let places = Places::under(root.path());
    std::fs::create_dir_all(places.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(places.settings_toml(), "strict_cost_caps = true\n").unwrap();
    let mut grounds = bench.grounds(&places);
    grounds.books = Arc::new(Counted(book, times.clone()));
    let given = json!({
        "flow": "many",
        "agents": {"lead": "claude/n", "eye": "fast", "crew": ["fast", "slow", "fast"]},
        "budget": {"cost": 5},
    });
    let given = given.as_object().unwrap().clone();
    let admission = Admission::new(grounds, root.path(), given).await.unwrap();
    let holders = admission.holders().await.unwrap();
    let named = ["lead", "eye", "crew[0]", "crew[1]", "crew[2]"];
    assert!(named.iter().all(|one| holders.contains_key(*one)));
    let why = admission.unreadable(false).await.unwrap_err().message;
    let cannot = "codex/m (via eye=fast), codex/m (via crew[0]=fast)";
    assert!(why.contains(cannot), "{why}");
    assert_eq!(times.load(Ordering::Relaxed), 1);
}

/// REQ-HRNDRV-020: whether an agent may work on another machine is asked of its own harness, and
/// whoever takes a turn of it works where it does.
#[tokio::test]
async fn a_stand_in_is_checked_where_the_agent_works() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let golden: Value = serde_json::from_str(include_str!("golden/admitted.json")).unwrap();
    let flows = golden["flows"].as_array().unwrap();
    let bench = Arc::new(Bench {
        flows: flows.iter().map(|one| flow(one.clone())).collect(),
        book: Book(
            vec![
                ("codex/y", vec!["litellm/gpt"]),
                ("litellm/gpt", vec!["codex/y"]),
            ],
            Vec::new(),
        ),
        ..Bench::default()
    });
    for (agent, elsewhere) in [("codex/y", true), ("litellm/gpt", false)] {
        lock(&bench.asked).clear();
        let given = json!({
            "flow": "put", "agents": {"a": agent}, "budget": {"duration": 5},
            "envs": {"box": "ssh@[h.example]/x", "pool": "ssh@[h.example]/x"},
        });
        let given = given.as_object().unwrap().clone();
        let admission = Admission::new(bench.grounds(&places), root.path(), given).await;
        let admission = admission.unwrap();
        admission.holders().await.unwrap();
        admission.unheld(true).await.unwrap();
        let asked = lock(&bench.asked);
        let said = asked
            .iter()
            .map(|one| (&*one.at.harness, one.reach.elsewhere));
        let (own, other) = (agent.split_once('/').unwrap().0, ["codex", "litellm"]);
        let other = other.into_iter().find(|one| *one != own).unwrap();
        assert_eq!(
            said.collect::<Vec<_>>(),
            [(own, elsewhere), (other, elsewhere), (own, elsewhere)]
        );
    }
}
