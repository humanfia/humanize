//! How a run and a chat end whose record cannot be made, or that panic, told from one that is
//! refused.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant, SystemTime};

use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::sync::mpsc;

use super::stage::House;
use crate::backup::Backups;
use crate::chat::Chat;
use crate::envs::Environments;
use crate::epic::Making;
use crate::harness::{Harnesses, Means};
use crate::host::{Done, Host};
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::fake::{FakeAgent, FakeAgents, FakeClock};
use crate::seam::reach::{Agents, Clock, Driving, Parts};
use crate::seam::record::{EpicBegins, Records};
use crate::seam::run::{ChatSpec, Chatting, EpicSpec, Outworlder, Person, Running, Runs};

/// A machine with a workspace, and the double of a harness.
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
        std::fs::create_dir_all(&places.config).unwrap();
        // Else a chat has one more conversation, for its title.
        std::fs::write(places.settings_toml(), "[chat]\ntitles = false\n").unwrap();
        let known = places.harnessdrivers_dir().join("double");
        std::fs::create_dir_all(&known).unwrap();
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/harness");
        for one in ["hmz.toml", "harness_driver.py"] {
            std::fs::copy(double.join(one), known.join(one)).unwrap();
        }
        Self {
            _root: root,
            places,
            workspace,
        }
    }

    /// The same, a file in the place of each directory its records are kept in.
    fn unkept() -> Self {
        let me = Self::new();
        for kept in [me.places.epics_dir(), me.places.chats_dir()] {
            std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
            std::fs::write(kept, "").unwrap();
        }
        me
    }

    /// How a chat of these agents answers its start, and how it is said to have ended.
    async fn chats(&self, agents: Arc<dyn Agents>) -> (Done, Value) {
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
        let started = host.asked(&id, said.as_object().unwrap().clone()).await;
        let ended = async {
            loop {
                let one: Value = told.recv().await.expect("the host is there");
                if one["type"] == "ended" {
                    return one;
                }
            }
        };
        let ended = tokio::time::timeout(Duration::from_secs(20), ended).await;
        (started, ended.expect("its end is said"))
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
            Backups::of(&self.0, Drivers::own()),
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
    let (started, ended) = Machine::unkept().chats(agents).await;
    let no = started.expect_err("nothing keeps it");
    ((no.code, no.why), ended)
}

/// A clock that panics as it is read the second time: a session reads it once as it is opened,
/// and then as it takes its first turn.
struct Breaks {
    read: AtomicUsize,
    over: &'static str,
}

#[async_trait]
impl Clock for Breaks {
    fn now(&self) -> Instant {
        let read = self.read.fetch_add(1, Ordering::SeqCst);
        assert_ne!(read, 1, "{}", self.over);
        Instant::now()
    }
    fn wall(&self) -> SystemTime {
        SystemTime::now()
    }
    async fn sleep(&self, _: Duration) {
        std::future::pending().await
    }
}

/// A chat whose first turn panics over a secret: how it ended.
pub(crate) async fn panics() -> Value {
    let machine = Machine::new();
    let owner = hmz_wire::harness::Owner {
        pid: std::process::id().into(),
        started: String::new(),
        run: None,
    };
    let clock = Breaks {
        read: AtomicUsize::new(0),
        over: "a secret",
    };
    let means = Means {
        clock: Arc::new(clock),
        ..Means::default()
    };
    let agents = Harnesses::new(machine.places.clone(), owner, means);
    let (started, ended) = machine.chats(Arc::new(agents)).await;
    started.unwrap_or_else(|no| panic!("it did not begin: {}", no.why));
    ended
}

/// REQ-DAEMON-016: a chat whose first turn panics crashed, as one that went wrong otherwise did.
#[tokio::test]
async fn a_chat_whose_first_turn_panics_crashed() {
    let ended = panics().await;
    assert_eq!(ended["how"], json!("crashed"), "{ended}");
    let why = ended["why"].as_str().unwrap();
    assert!(why.starts_with("The turn was lost: "), "{ended}");
    assert!(!why.contains("a secret"), "{ended}");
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
        let said = said.expect_err("it has no agent");
        assert_eq!((said.code, said.why), (Some(code), no.message));
    }
}

/// REQ-DAEMON-028: every client is told that a run that panicked crashed.
#[tokio::test]
async fn a_run_that_panicked_crashed() {
    let house = House::new("", "", true);
    let mut one = house.attaches();
    one.starts(json!({})).await.unwrap();
    house.run(0).ends(Err(Failure::new("Panicked", "it broke")));
    let ended = one.hears("ended").await;
    assert_eq!(ended["how"], json!("crashed"), "{ended}");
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
