//! What is reported of the epics a runner holds: one that stands still, and one that crashes.

use crate::wire::harness::{Permission, Preset};
use async_trait::async_trait;
use tokio::sync::Semaphore;
use tokio_util::sync::CancellationToken;

use super::*;
use crate::run::stage::{Acting, House, Stage, bench};
use crate::seam::agent::{AgentDriver, Opening, Said};
use crate::seam::fake::{FakeAgent, FakeRecord, placed};
use crate::seam::flow::Engine;
use crate::seam::reach::Envs as _;
use crate::seam::run::{
    Ask, Checks, Derived, EpicSpec, Face, HeldEnv, LiveCall, Outcome, Outworlder, Running, mono,
};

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
    fn printed(&self, _: &str) {}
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

/// Epics of the flow `one`, run by an engine these reports watch.
struct Going {
    on: On,
    epics: crate::run::epic::Epics,
    engine: Arc<Asks>,
    slow: Arc<Slow>,
    run: Arc<Acting>,
    ended: Ended,
    root: tempfile::TempDir,
}

type Ended = tokio::task::JoinHandle<Result<Outcome, Failure>>;

impl Going {
    /// One epic, by the agent spelled so, which has just begun.
    async fn new(agent: &str) -> Self {
        let on = On::new().await;
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(&root.path().canonicalize().unwrap());
        let mut flows = Arc::into_inner(bench()).unwrap();
        let rules = json!([{"path": "/secret", "access": "none"}, {"path": "b", "access": "read"}]);
        flows.flows[0].agents[0].permission.granular = serde_json::from_value(rules).unwrap();
        let stage = Arc::new(Stage {
            loaded: Mutex::default(),
            may: Semaphore::new(Semaphore::MAX_PERMITS),
            unwinds: true,
            refuses: Mutex::default(),
        });
        let engine = Arc::new(Asks(stage, Mutex::default()));
        let epics = crate::run::epic::Epics {
            grounds: Arc::new(flows).grounds(&places),
            engine: on.reports.watches(engine.clone()),
        };
        let slow = Arc::new(Slow::default());
        let (run, ended) = begins(&epics, &engine, &slow, agent, &root).await;
        // What brings up its environments takes its time, which is none it stands still for.
        on.clock.passes(2 * HALT);
        settles().await;
        assert!(on.sent().await.is_empty(), "it has not begun");
        run.settles("epic");
        settles().await;
        Self {
            on,
            epics,
            engine,
            slow,
            run,
            ended,
            root,
        }
    }

    /// Another epic beside the first.
    async fn also(&self, agent: &str) -> (Arc<Acting>, Ended) {
        let (run, ended) = begins(&self.epics, &self.engine, &self.slow, agent, &self.root).await;
        run.settles("epic");
        settles().await;
        (run, ended)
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

/// An epic that runs, and has yet to be told of as begun.
async fn begins(
    epics: &crate::run::epic::Epics,
    engine: &Asks,
    slow: &Arc<Slow>,
    agent: &str,
    root: &tempfile::TempDir,
) -> (Arc<Acting>, Ended) {
    let said = json!({
        "flow": "one", "task": "a secret task", "budget": {"duration": 6000},
        "agents": {"coder": agent},
    });
    let spec = EpicSpec {
        workspace: root.path().to_owned(),
        said: said.as_object().unwrap().clone(),
        ai: false,
        left: CancellationToken::new(),
    };
    let running = epics.epic(spec, slow.clone()).await.unwrap();
    let ended = tokio::spawn(running.run(Arc::new(Hush)));
    let run = lock(&engine.0.loaded).last().unwrap().clone();
    while lock(&run.told).is_none() {
        tokio::time::sleep(Duration::from_millis(1)).await;
    }
    settles().await;
    (run, ended)
}

/// What the last report says of the epics there are.
fn flow(sent: &[Vec<Value>]) -> Value {
    let said = sent.last().unwrap();
    assert_eq!(said[3]["filename"], "flow.yaml");
    crate::yaml::read(said[4].as_str().unwrap()).unwrap()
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
    fn wrote(&self, _: &Arc<dyn crate::seam::agent::AgentSession>, _: &str) {}
    fn closed(&self, _: &Arc<dyn crate::seam::agent::AgentSession>) {}
    async fn may_begin(
        &self,
        _: &Arc<dyn crate::seam::agent::AgentSession>,
        _: bool,
    ) -> Vec<String> {
        Vec::new()
    }
    fn given(&self, _: &Arc<dyn crate::seam::agent::AgentSession>) {}
}

#[async_trait::async_trait]
impl crate::seam::run::Told for Hush {
    fn began(&self, _: &Path) {}
    fn noticed(&self, _: &str) {}
    fn printed(&self, _: &str) {}
    fn changed(&self) {}
    async fn rewinds(
        &self,
        _: &crate::seam::env::Placement,
    ) -> Result<crate::seam::run::Others, Failure> {
        unreachable!()
    }
}

/// An epic whose agents say nothing for too long is reported once, with what it is made of by
/// name.
#[tokio::test]
async fn an_epic_that_stands_still_is_reported() {
    let going = Going::new("claude@work/opus:high").await;
    let call = |number: u64, name: &str| LiveCall {
        number,
        parent: number.checked_sub(1),
        canonical: format!("team/{name}:F"),
        depth: u32::try_from(number).unwrap(),
        since: mono(),
        ..LiveCall::default()
    };
    *lock(&going.run.calling) = vec![call(0, "one"), call(1, "inner")];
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
    let mut said = flow(&sent);
    for one in said["running"].as_array_mut().unwrap() {
        // As this machine counts, which is little.
        assert!(one["for"].take().as_i64().unwrap() < 60);
    }
    assert_eq!(
        said,
        json!({
            "flow": "team/one:F", "calls": 2, "running": [
                {"flow": "team/one:F", "deep": 0, "under": "", "for": null},
                {"flow": "team/inner:F", "deep": 1, "under": "team/one:F", "for": null},
            ],
            "agents": [{
                "flow": "team/one:F", "called": "coder", "cli": "claude", "model": "opus",
                "effort": "high", "account": "work",
                "may": "preset=workspace-write network=false rules=2", "skills": [],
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
    let going = Going::new("claude@work/opus:high").await;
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

/// One that ended moves no more, whoever still holds what it was told by, and is no part of what
/// is reported after it.
#[tokio::test]
async fn an_epic_that_ended_is_not_reported_any_more() {
    let going = Going::new("claude/opus").await;
    going.run.ends(Ok(Outcome::Done(json!(1))));
    assert_eq!(going.ended.await.unwrap().unwrap(), Outcome::Done(json!(1)));
    settles().await;
    going.on.clock.passes(3 * HALT);
    settles().await;
    assert!(going.on.sent().await.is_empty());
    going.on.reports.crash(&Crash::from(&failed("x", "")), &[]);
    let nothing = json!({"flow": "", "calls": 0, "running": [], "agents": []});
    assert_eq!(flow(&going.on.sent().await), nothing);
}

/// An epic whose flow crashed is reported with what it was made of itself, whatever else runs
/// beside it; an agent at the effort its harness has of itself is said to have none.
#[tokio::test]
async fn an_epic_that_crashes_is_reported_with_what_it_was_made_of() {
    let going = Going::new("claude/opus").await;
    let (_beside, _) = going.also("codex/gpt:high").await;
    let made_of = |about: &Value| {
        let agents = about["agents"].as_array().unwrap().iter();
        let agents: Vec<_> = agents
            .map(|one| format!("{}/{}:{}", one["cli"], one["model"], one["effort"]))
            .collect();
        agents.join(" ").replace('"', "")
    };
    going.run.ends(Err(failed("no such thing", "")));
    going.ended.await.unwrap().unwrap_err();
    let sent = going.on.sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0][2]["tags"], json!({"doing": "a flow"}));
    assert_eq!(made_of(&flow(&sent)), "claude/opus:");
    going.on.clock.passes(HALT);
    settles().await;
    let sent = going.on.sent().await;
    assert_eq!(sent.len(), 2);
    assert_eq!(made_of(&flow(&sent)), "codex/gpt:high");
}

/// What a process does that holds four epics, one that fails as flows may, one whose flow raises
/// an exception of its own, one that panics and one that ends with what a panic came to, and two
/// chats: one that goes wrong, and one whose first turn panics.
pub(super) async fn crashes() {
    let house = House::new("", "", true);
    let mut client = house.attaches();
    let raised = failed("no such thing", "");
    let panics = Failure::new("Panicked", "a secret");
    let told = Failure {
        told: true,
        ..Failure::new("InternalError", "told of already")
    };
    let throttled = Failure::new("HarnessThrottled", "wait");
    for (at, why) in [throttled, raised, panics, told].into_iter().enumerate() {
        client.starts(json!({})).await.unwrap();
        while lock(&house.stage.loaded).len() == at {
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
        house.run(at).ends(Err(why));
        client.hears("ended").await;
    }
    crate::run::unrecorded::crashes().await;
    crate::run::unrecorded::panics().await;
    panic!("the end");
}

/// `effects.yaml`, `observability.endpoints`: an epic whose flow crashed is reported once it has
/// ended, with what was being done and of what, and so is a chat that did; one that failed as a
/// flow may is not. One that panicked is reported by its panic alone, as is a chat whose first
/// turn did, and what a panic was put together from by nothing.
#[tokio::test]
async fn an_epic_that_crashes_is_reported() {
    let sent = process("enable_sentry = true\n", "crashes").await;
    let all = said(&sent);
    let names: Vec<_> = all.keys().map(String::as_str).collect();
    let ["", chat, "no such thing", "the end"] = names[..] else {
        panic!("{names:?}");
    };
    assert!(chat.starts_with("The record cannot be made"), "{chat}");
    // The two that panicked are both said without a word of what they panicked with.
    assert_eq!(sent.len(), 5);
    assert!(!format!("{sent:?}").contains("a secret"));
    let crash = |name: &str| {
        let is = |one: &&Vec<Value>| one[2]["exception"]["values"][0]["value"] == name;
        sent.iter().find(is).unwrap()[2].clone()
    };
    let flow = crash("no such thing");
    assert_eq!(flow["exception"]["values"][0]["type"], "RuntimeError");
    assert_eq!(flow["tags"], json!({"doing": "a flow"}));
    assert_eq!(crash(chat)["tags"], json!({"doing": "a chat"}));
    let about = |name: &str| {
        let about = all[name].iter().find(|one| one.0 == "flow.yaml");
        about.unwrap().1.clone()
    };
    assert!(about("no such thing").contains("flow: team/one:F"));
    assert!(!about("the end").contains("team/one:F"));
    assert!(process("", "crashes").await.is_empty());
}

/// The names a host answers for of an epic two of whose roles share one environment.
pub(super) async fn names() -> Vec<String> {
    let house = House::new("", "", true);
    let client = house.attaches();
    client.starts(json!({})).await.unwrap();
    let run = house.run(0);
    while lock(&run.told).is_none() {
        tokio::time::sleep(Duration::from_millis(1)).await;
    }
    let here = format!("local/{}", house.places().0.display());
    let owner = crate::wire::env::Owner {
        pid: std::process::id().into(),
        started: String::new(),
        run: None,
    };
    let envs = crate::envs::Environments::new(house.places().1, owner, None);
    let driver = envs.open(&here).await.unwrap();
    lock(&run.named).push(("docs".into(), driver.clone()));
    lock(&run.held).push(HeldEnv {
        id: "e1".into(),
        role: "code".into(),
        driver,
        derived: Derived::default(),
    });
    let asks = json!({"do": "hosts.env.list"});
    let said = house.host.env(asks.as_object().unwrap().clone()).await;
    let said = said.unwrap()["envs"].clone();
    let names = said.as_array().unwrap().iter();
    names
        .map(|one| one["name"].as_str().unwrap().to_owned())
        .collect()
}

/// `protocol/daemon/openrpc.json`, `hosts.env.list`: an environment two roles share goes by both
/// names, whether this machine reports or not.
#[tokio::test]
async fn an_epic_that_is_reported_names_what_its_roles_share() {
    assert_eq!(names().await, ["code", "docs"]);
    let sent = process("enable_sentry = true\n", "names").await;
    let said = said(&sent);
    assert_eq!(said.keys().collect::<Vec<_>>(), ["the end"]);
}
