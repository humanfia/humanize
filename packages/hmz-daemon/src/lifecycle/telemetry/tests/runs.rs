//! What is reported of the epics a runner holds: one that stands still, and one that crashes.

use async_trait::async_trait;
use hmz_wire::harness::{Permission, Preset};
use tokio::sync::Semaphore;

use super::*;
use crate::run::stage::{Acting, House, Stage, bench};
use crate::seam::agent::{AgentDriver, Opening, Said};
use crate::seam::fake::{FakeAgent, FakeRecord, placed};
use crate::seam::flow::Engine;
use crate::seam::run::{Ask, Checks, EpicSpec, Face, Outcome, Outworlder, Running};

/// Somebody outside a flow, who answers once told to.
#[derive(Default)]
struct Slow(tokio::sync::Notify);

#[async_trait]
impl Outworlder for Slow {
    fn away_for(&self, _: &str) -> bool {
        false
    }
    async fn run(&self, _: Ask, _: &str) -> Result<Value, Failure> {
        self.0.notified().await;
        Ok(json!("yes"))
    }
    async fn checked(&self, ask: Ask, role: &str, _: Arc<dyn Checks>) -> Result<Value, Failure> {
        self.run(ask, role).await
    }
    fn show(&self, _: Vec<Value>, _: &str, _: &str) {}
    fn mount(&self, _: Face) {}
}

/// Hands on whom a run is given to ask, which a stage has no use for.
struct Asks(Arc<Stage>, Mutex<Option<Arc<dyn Outworlder>>>);

#[async_trait]
impl Engine for Asks {
    async fn load(
        &self,
        launch: crate::seam::flow::Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        *lock(&self.1) = Some(outworlder.clone());
        self.0.load(launch, outworlder).await
    }
}

/// An epic of the flow `one`, run by an engine these reports watch.
struct Going {
    on: On,
    engine: Arc<Asks>,
    slow: Arc<Slow>,
    run: Arc<Acting>,
    ended: tokio::task::JoinHandle<Result<Outcome, Failure>>,
    _root: tempfile::TempDir,
}

impl Going {
    async fn new() -> Self {
        let on = On::new().await;
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(&root.path().canonicalize().unwrap());
        let stage = Arc::new(Stage {
            loaded: Mutex::default(),
            may: Semaphore::new(Semaphore::MAX_PERMITS),
            unwinds: true,
            refuses: Mutex::default(),
        });
        let engine = Arc::new(Asks(stage, Mutex::default()));
        let epics = crate::run::epic::Epics {
            grounds: bench().grounds(&places),
            engine: on.reports.watches(engine.clone()),
        };
        let said = json!({
            "flow": "one", "task": "a secret task", "budget": {"duration": 6000},
            "agents": {"coder": "claude@work/opus:high"},
        });
        let spec = EpicSpec {
            workspace: root.path().to_owned(),
            said: said.as_object().unwrap().clone(),
            ai: false,
        };
        let slow = Arc::new(Slow::default());
        let running = epics.epic(spec, slow.clone()).await.unwrap();
        // Loaded and not run yet, it cannot stand still.
        settles().await;
        on.clock.passes(2 * HALT);
        let ended = tokio::spawn(running.run(Arc::new(Hush)));
        let run = lock(&engine.0.loaded)[0].clone();
        while lock(&run.told).is_none() {
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
        settles().await;
        Self {
            on,
            engine,
            slow,
            run,
            ended,
            _root: root,
        }
    }

    async fn passes(&self, lasting: Duration) {
        self.on.clock.passes(lasting);
        settles().await;
    }

    /// Has a session of it say something.
    async fn says(&self) {
        let told = lock(&self.run.told).clone().unwrap();
        let opening = Opening {
            role: "coder".into(),
            placement: placed("/work"),
            permission: Permission {
                preset: Preset::WorkspaceWrite,
                network: false,
                granular: None,
            },
            skills: Vec::new(),
            hooks: Arc::default(),
            tools: Vec::new(),
            fork_of: None,
            carry_on: None,
            sessions: "/run/sessions".into(),
            memory: None,
            watch: told.clone(),
            record: FakeRecord::at("/run"),
        };
        let session = FakeAgent::new("coder", []).open(opening).await.unwrap();
        told.said(&session, &Said::default());
    }
}

/// Whoever is told of a run and does nothing with it.
struct Hush;

#[async_trait]
impl crate::seam::agent::Watch for Hush {
    fn opened(
        &self,
        _: &Arc<dyn crate::seam::agent::AgentSession>,
        _: &crate::seam::agent::Opened,
    ) {
    }
    fn said(&self, _: &Arc<dyn crate::seam::agent::AgentSession>, _: &Said) {}
}

impl crate::seam::run::Told for Hush {
    fn began(&self, _: &Path) {}
    fn noticed(&self, _: &str) {}
    fn printed(&self, _: &str) {}
    fn changed(&self) {}
}

/// An epic whose agents say nothing for too long is reported once, with what it is made of by
/// name.
#[tokio::test]
async fn an_epic_that_stands_still_is_reported() {
    let going = Going::new().await;
    going.passes(HALT - Duration::from_secs(1)).await;
    going.says().await;
    going.passes(HALT - Duration::from_secs(1)).await;
    assert!(going.on.sent().await.is_empty(), "an agent spoke meanwhile");
    going.passes(Duration::from_secs(1)).await;
    going.passes(3 * HALT).await;
    let sent = going.on.sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0][2]["message"], "halt: no progress");
    assert_eq!(sent[0][2]["tags"]["doing"], "a flow");
    assert_eq!(sent[0][3]["filename"], "flow.yaml");
    let about: Value = serde_yaml_ng::from_str(sent[0][4].as_str().unwrap()).unwrap();
    assert_eq!(
        about,
        json!({
            "flow": "team/one:F", "calls": 0, "running": [],
            "agents": [{
                "flow": "team/one:F", "called": "coder", "cli": "claude", "model": "opus",
                "effort": "high", "account": "work",
                "may": "preset=workspace-write network=false rules=0", "skills": [],
            }],
        })
    );
    assert!(!sent[0][4].to_string().contains("secret"));
    going.run.ends(Ok(Outcome::Stopped));
}

/// Finds nothing wrong.
struct Fits;

#[async_trait]
impl Checks for Fits {
    async fn check(&self, _: &Value) -> Result<Vec<Value>, Failure> {
        Ok(Vec::new())
    }
}

/// One that waits for a person stands still for as long as they like, whatever their answer has to
/// be.
#[tokio::test]
async fn an_epic_that_waits_for_a_person_is_not_reported() {
    let going = Going::new().await;
    let asked = lock(&going.engine.1).clone().unwrap();
    for is_checked in [false, true] {
        let asked = asked.clone();
        let answer = tokio::spawn(async move {
            match is_checked {
                false => asked.run(Ask::default(), "person").await,
                true => {
                    asked
                        .checked(Ask::default(), "person", Arc::new(Fits))
                        .await
                }
            }
        });
        settles().await;
        going.passes(3 * HALT).await;
        assert!(going.on.sent().await.is_empty(), "a person may take long");
        going.slow.0.notify_one();
        assert_eq!(answer.await.unwrap().unwrap(), json!("yes"));
    }
    going.passes(HALT - Duration::from_secs(1)).await;
    assert!(going.on.sent().await.is_empty(), "it was answered just now");
    going.passes(Duration::from_secs(1)).await;
    assert_eq!(going.on.sent().await.len(), 1);
}

/// One that ended moves no more, whoever still holds what it was told by, and is what a crash
/// that ended it is reported with.
#[tokio::test]
async fn an_epic_that_ended_is_not_reported_as_standing_still() {
    let going = Going::new().await;
    going.run.ends(Ok(Outcome::Done(json!(1))));
    let On { reports, .. } = &going.on;
    let Going { ended, .. } = going;
    assert_eq!(ended.await.unwrap().unwrap(), Outcome::Done(json!(1)));
    settles().await;
    going.on.clock.passes(3 * HALT);
    settles().await;
    assert!(going.on.sent().await.is_empty());
    reports.crash(&Crash::from(&failed("x", "")), &[]);
    let sent = going.on.sent().await;
    let about: Value = serde_yaml_ng::from_str(sent[0][4].as_str().unwrap()).unwrap();
    assert_eq!(about["flow"], "team/one:F");
}

/// What a process does that holds three epics: one that fails as flows may, one whose flow raises
/// an exception of its own, and one that panics.
pub(super) async fn crashes() {
    let house = House::new("", "", true);
    let mut client = house.attaches();
    let raised = failed("no such thing", "");
    let panics = Failure::new("Panicked", "");
    for (at, why) in [Failure::new("HarnessThrottled", "wait"), raised, panics]
        .into_iter()
        .enumerate()
    {
        client.starts(json!({})).await.unwrap();
        while lock(&house.stage.loaded).len() == at {
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
        house.run(at).ends(Err(why));
        client.hears("ended").await;
    }
    panic!("the end");
}

/// `effects.yaml`, `observability.endpoints`: an epic whose flow crashed is reported, once it has
/// ended, with what was being done and of what; and one that failed as a flow may is not.
#[tokio::test]
async fn an_epic_that_crashes_is_reported() {
    let sent = process("enable_sentry = true\n", "crashes").await;
    let all = said(&sent);
    let names: Vec<_> = all.keys().map(String::as_str).collect();
    // One that panicked is reported by its panic alone.
    assert_eq!(names, ["no such thing", "the end", "the run panicked"]);
    assert_eq!(sent.len(), 3);
    let crash = |one: &&Vec<Value>| one[2]["exception"]["values"][0]["value"] == "no such thing";
    let crash = sent.iter().find(crash).unwrap();
    assert_eq!(crash[2]["exception"]["values"][0]["type"], "RuntimeError");
    assert_eq!(crash[2]["tags"], json!({"doing": "a flow"}));
    let about = &all["no such thing"];
    assert_eq!(about[1].0, "flow.yaml");
    assert!(about[1].1.contains("flow: team/one:F"), "{}", about[1].1);
    assert!(process("", "crashes").await.is_empty());
}
