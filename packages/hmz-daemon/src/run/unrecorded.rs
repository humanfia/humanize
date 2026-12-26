//! How a run and a chat end whose record cannot be made, told from one that is refused.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::sync::mpsc;

use super::stage::House;
use crate::backup::Backups;
use crate::chat::Chat;
use crate::envs::Environments;
use crate::epic::Making;
use crate::host::Host;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::fake::{FakeAgent, FakeAgents, FakeClock};
use crate::seam::reach::{Agents, Driving, Parts};
use crate::seam::record::{EpicBegins, Records};
use crate::seam::run::{ChatSpec, Chatting, EpicSpec, Outworlder, Person, Running, Runs};

/// A machine a file stands on in the place of the directory its records are kept in.
struct Machine {
    _root: tempfile::TempDir,
    places: Places,
    workspace: PathBuf,
}

impl Machine {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().canonicalize().unwrap();
        let (places, workspace) = (Places::under(&at), at.join("work"));
        std::fs::create_dir_all(&workspace).unwrap();
        for kept in [places.epics_dir(), places.chats_dir()] {
            std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
            std::fs::write(kept, "").unwrap();
        }
        // Known by its manifest alone: none of it is started.
        let known = places.harnessdrivers_dir().join("double");
        std::fs::create_dir_all(&known).unwrap();
        let manifest = include_str!("../../tests/doubles/harness/hmz.toml");
        std::fs::write(known.join("hmz.toml"), manifest).unwrap();
        Self {
            _root: root,
            places,
            workspace,
        }
    }

    /// How a chat of these agents answers its start, and how it is said to have ended.
    async fn chats(&self, agents: Arc<dyn Agents>) -> ((Option<i64>, String), Value) {
        let owner = hmz_wire::env::Owner {
            pid: std::process::id().into(),
            started: String::new(),
            run: None,
        };
        let parts = Parts {
            agents,
            envs: Arc::new(Environments::new(self.places.clone(), owner, None)),
            records: Arc::new(Making(self.places.clone())),
            clock: FakeClock::new(true),
        };
        let runs = Arc::new(Chats(self.places.clone(), parts));
        let at = self.workspace.to_string_lossy();
        let host = Host::new(self.places.clone(), &at, "chat:one", runs);
        let (tells, mut told) = mpsc::unbounded_channel();
        let heard = Arc::new(move |one: Value| {
            let _ = tells.send(one);
        });
        let id = host.attach("", "test", heard, false, None).unwrap();
        let said = json!({"do": "chat.start", "agent": "double/m:high", "task": "hi"});
        let no = host.asked(&id, said.as_object().unwrap().clone()).await;
        let no = no.expect_err("nothing keeps it");
        let ended = async {
            loop {
                let one: Value = told.recv().await.expect("the host is there");
                if one["type"] == "ended" {
                    return one;
                }
            }
        };
        let ended = tokio::time::timeout(Duration::from_secs(20), ended).await;
        let ended = ended.unwrap_or_else(|_| panic!("no end is said: {}", no.why));
        ((no.code, no.why), ended)
    }
}

/// Makes the chats of the host.
struct Chats(Places, Parts);

#[async_trait]
impl Runs for Chats {
    fn chat(&self, spec: ChatSpec, person: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        Ok(Chat::new(
            self.0.clone(),
            self.1.clone(),
            Backups::of(&self.0),
            None,
            spec,
            person,
        )?)
    }
    async fn epic(&self, _: EpicSpec, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        unreachable!("no epic is started here")
    }
}

/// Agents none of which can be opened.
struct Unopened(Failure);

#[async_trait]
impl Agents for Unopened {
    async fn open(&self, _: &str, _: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        Err(self.0.clone())
    }
}

/// A chat whose record cannot be made: why its start was refused, and how it ended.
pub(crate) async fn crashes() -> ((Option<i64>, String), Value) {
    let agents = Arc::new(FakeAgents(FakeAgent::new("ada", [])));
    Machine::new().chats(agents).await
}

/// REQ-DAEMON-016: a chat whose record cannot be made crashed: nobody refused it anything. Its
/// start is answered with why.
#[tokio::test]
async fn a_chat_whose_record_cannot_be_made_crashed() {
    let ((code, why), ended) = crashes().await;
    assert_eq!(ended["how"], json!("crashed"), "{ended}");
    assert!(why.starts_with("The record cannot be made: "), "{why}");
    assert_eq!((code, &ended["why"]), (Some(400), &json!(why)));
}

/// REQ-DAEMON-016: one refused its agent was refused, with the code it was refused with.
#[tokio::test]
async fn a_chat_refused_its_agent_is_refused() {
    let missing = Failure::new("HarnessNotInstalled", "no such CLI");
    let held = Failure::refused(409, "it is held");
    for (no, code) in [(missing, 400), (held, 409)] {
        let (said, ended) = Machine::new().chats(Arc::new(Unopened(no.clone()))).await;
        assert_eq!(ended["how"], json!("refused"), "{ended}");
        assert_eq!(said, (Some(code), no.message));
    }
}

/// REQ-DAEMON-028: every client is told that a run whose record cannot be made crashed.
#[tokio::test]
async fn a_run_whose_record_cannot_be_made_crashed() {
    let house = House::new("", "", true);
    let (workspace, places) = house.places();
    let mut one = house.attaches();
    one.starts(json!({})).await.unwrap();
    let _ = std::fs::remove_dir(places.epics_dir());
    std::fs::create_dir_all(places.epics_dir().parent().unwrap()).unwrap();
    std::fs::write(places.epics_dir(), "").unwrap();
    let made = Making(places).epic(EpicBegins {
        flow: "one".to_owned(),
        workspace,
        ..EpicBegins::default()
    });
    let why = made.err().expect("nothing keeps it");
    house.run(0).ends(Err(why));
    let ended = one.hears("ended").await;
    assert_eq!(ended["how"], json!("crashed"), "{ended}");
    let why = ended["why"].as_str().unwrap();
    assert!(why.contains("The record cannot be made: "), "{ended}");
}
