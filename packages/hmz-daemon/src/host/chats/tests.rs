//! A chat as its host holds it, over the real [`Chat`] and an agent whose turns are written ahead.

use std::path::Path;

use crate::wire::env::Owner;
use async_trait::async_trait;
use tokio::time::Instant;

use super::*;
use crate::backup::Backups;
use crate::chat::Chat;
use crate::envs::Environments;
use crate::epic::Making;
use crate::host::lines::doubles::Client;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, FakeAgents, FakeClock, FakeRecords};
use crate::seam::reach::Parts;
use crate::seam::record::Records;
use crate::seam::run::{EpicSpec, Outworlder, Person, Running, Runs};

mod landing;
mod naming;
mod saying;
mod turning;

/// The flows the workspace offers, beside what chats are made with.
struct Talks(Places, Parts, &'static [(&'static str, &'static str)]);

#[async_trait]
impl Runs for Talks {
    fn chat(&self, spec: ChatSpec, person: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        Ok(Chat::new(
            self.0.clone(),
            self.1.clone(),
            Backups::of(&self.0, Drivers::own()),
            None,
            spec,
            person,
        )?)
    }

    async fn flows(&self, _: &Path) -> Vec<(String, String)> {
        let flows = self.2.iter();
        flows.map(|one| (one.0.into(), one.1.into())).collect()
    }

    async fn epic(&self, _: EpicSpec, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        Err(Failure::new("InternalError", "only chats are had here"))
    }
}

/// A home whose chats are had with one agent, and the host of one of them.
struct Had {
    root: tempfile::TempDir,
    places: Places,
    agent: Arc<FakeAgent>,
    talks: Arc<Talks>,
    host: Arc<Host>,
}

/// Has a harness of a name there, as the tests' own talker is.
fn installs(places: &Places, name: &str) {
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/talker/hmz.toml");
    let at = places.harnessdrivers_dir().join(name);
    std::fs::create_dir_all(&at).unwrap();
    let said = std::fs::read_to_string(double).unwrap();
    let said = said.replace("\"talker\"", &format!("\"{name}\""));
    let said = said.replace("\"tlk\"", &format!("\"{name}-too\""));
    std::fs::write(at.join("hmz.toml"), said).unwrap();
}

impl Had {
    fn with(agent: Arc<FakeAgent>) -> Self {
        Self::over(agent, &[], None)
    }

    /// One whose records are kept in `records`, or as every chat's are.
    fn over(
        agent: Arc<FakeAgent>,
        flows: &'static [(&'static str, &'static str)],
        records: Option<Arc<dyn Records>>,
    ) -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        std::fs::write(places.settings_toml(), "chat.titles = false\n").unwrap();
        installs(&places, "talker");
        let owner = Owner {
            pid: 1,
            started: "0".to_owned(),
            run: None,
        };
        let parts = Parts {
            agents: Arc::new(FakeAgents(agent.clone())),
            envs: Arc::new(Environments::new(places.clone(), owner, None)),
            records: records.unwrap_or_else(|| Arc::new(Making(places.clone()))),
            clock: FakeClock::new(true),
        };
        let talks = Arc::new(Talks(places.clone(), parts, flows));
        let host = Self::hosts(&root, &places, &talks, "chat:0a");
        Self {
            root,
            places,
            agent,
            talks,
            host,
        }
    }

    fn hosts(
        root: &tempfile::TempDir,
        places: &Places,
        talks: &Arc<Talks>,
        slot: &str,
    ) -> Arc<Host> {
        let workspace = root.path().canonicalize().unwrap();
        let workspace = workspace.to_string_lossy();
        Host::new(places.clone(), &workspace, slot, talks.clone())
    }

    /// Another host of the same workspace.
    fn beside(&self, slot: &str) -> Arc<Host> {
        Self::hosts(&self.root, &self.places, &self.talks, slot)
    }

    fn client(&self) -> Client {
        attaches(&self.host)
    }

    /// Starts the chat, and answers its name.
    async fn starts(&self, task: &str) -> String {
        let given = json!({"do": "start", "by": "test", "agent": "talker/m", "task": task});
        let started = self.host.chatted(members(given)).await;
        let started = started.map_err(|no| no.why).unwrap();
        started["chat"].as_str().unwrap().to_owned()
    }

    /// Asks something of the chat, and answers with what it is refused, if it is.
    async fn asks(&self, said: Value) -> Result<Map<String, Value>, (Option<i64>, String)> {
        let done = self.host.chatted(members(said)).await;
        done.map_err(|no| (no.code, no.why))
    }

    async fn says(&self, text: &str) -> Result<Map<String, Value>, (Option<i64>, String)> {
        self.asks(json!({"do": "say", "by": "test", "text": text}))
            .await
    }

    /// Waits until its agent was asked for as many turns, and the last of them is open or not.
    async fn turned(&self, turns: usize, open: bool) {
        let turn = if open { "running" } else { "done" };
        until(&format!("turn {turns} is {turn}"), || {
            self.agent.asked().len() == turns && self.host.status()["turn"] == turn
        })
        .await;
    }
}

fn attaches(host: &Arc<Host>) -> Client {
    let heard: Arc<std::sync::Mutex<Vec<Value>>> = Arc::default();
    let hears = heard.clone();
    let hears = Arc::new(move |message| lock(&hears).push(message));
    let id = host.attach("alice", "cli", hears, true, None).unwrap();
    Client {
        host: host.clone(),
        id,
        heard,
    }
}

async fn until(what: &str, holds: impl Fn() -> bool) {
    let holding = async {
        while !holds() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let held = tokio::time::timeout(Duration::from_secs(20), holding).await;
    held.unwrap_or_else(|_| panic!("not in time: {what}"));
}

/// Looks as the host does on every tick, `ago` having passed since the chat was first alone.
fn looks(host: &Host, ago: Duration) -> bool {
    let mut state = lock(&host.state);
    state.folds();
    state.alone = state.alone.map(|_| Instant::now() - ago);
    state.folds();
    state.folded
}

/// REQ-DAEMON-001: on a host of hers no chat is started but by the daemon, with her reach.
#[tokio::test]
async fn a_chat_is_started_by_nobody_on_a_host_of_ai_chans() {
    let agent = FakeAgent::new("Otter", []);
    let had = Had::with(agent.clone());
    let hers = had.beside("ai:1");
    let given = json!({"do": "start", "by": "test", "agent": "talker/m", "task": "hello"});
    let no = hers.chatted(members(given)).await.map(|_| ()).unwrap_err();
    let why = "an Ai-chan host has her own conversation";
    assert_eq!((no.code, no.why.as_str()), (Some(409), why));
    assert_eq!(hers.status()["state"], "idle");
    assert_eq!(agent.asked().len(), 0);
}

/// REQ-DAEMON-032: a chat between turns that nobody looks at folds away, and only then.
#[tokio::test]
async fn a_chat_nobody_looks_at_folds_away_after_a_minute() {
    let kept = tempfile::tempdir().unwrap();
    let records = FakeRecords {
        under: kept.path().to_owned(),
        ..FakeRecords::default()
    };
    let agent = FakeAgent::new("Otter", []);
    let had = Had::over(agent.clone(), &[], Some(Arc::new(records)));
    let host = &had.host;
    let asks = |said: Value| host.chatted(members(said));

    let given = json!({"do": "start", "by": "test", "agent": "talker/m", "task": "hello"});
    let started = asks(given).await.map_err(|no| no.why).unwrap();
    assert_eq!(started["chat"], json!("run-1"));
    while host.status()["turn"] != "done" {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    assert!(!looks(host, Duration::from_secs(55)));
    assert!(looks(host, Duration::from_secs(60)));
    let no = asks(json!({"do": "say", "by": "test", "text": "more"})).await;
    let no = no.map(|_| ()).unwrap_err();
    assert_eq!((no.code, no.why.as_str()), (Some(409), FOLDED));
    while lock(&host.state).going().is_some() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    assert_eq!(agent.asked().len(), 1);
}
