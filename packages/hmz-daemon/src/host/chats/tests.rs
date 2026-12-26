use std::path::Path;

use async_trait::async_trait;
use hmz_wire::env::Owner;
use tokio::time::Instant;

use super::*;
use crate::backup::Backups;
use crate::chat::Chat;
use crate::envs::Environments;
use crate::host::FOLD;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, FakeAgents, FakeClock, FakeRecords};
use crate::seam::reach::Parts;
use crate::seam::run::{EpicSpec, Outworlder, Person, Running, Runs};

struct Talks(Places, Parts);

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

    async fn epic(&self, _: EpicSpec, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        Err(Failure::new("InternalError", "only chats are had here"))
    }
}

/// Looks as the host does on every tick, `ago` having passed since the chat was first alone.
fn looks(host: &Host, ago: Duration) -> bool {
    let mut state = lock(&host.state);
    state.folds();
    state.alone = state.alone.map(|_| Instant::now() - ago);
    state.folds();
    state.folded
}

/// REQ-DAEMON-032: a chat between turns that nobody looks at folds away, and only then.
#[tokio::test]
async fn a_chat_nobody_looks_at_folds_away_after_a_minute() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    places.ensure_dirs().unwrap();
    std::fs::write(places.settings_toml(), "chat.titles = false\n").unwrap();
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/talker/hmz.toml");
    let at = places.harnessdrivers_dir().join("talker");
    std::fs::create_dir_all(&at).unwrap();
    std::fs::copy(double, at.join("hmz.toml")).unwrap();
    let agent = FakeAgent::new("Otter", []);
    let owner = Owner {
        pid: 1,
        started: "0".to_owned(),
        run: None,
    };
    let parts = Parts {
        agents: Arc::new(FakeAgents(agent.clone())),
        envs: Arc::new(Environments::new(places.clone(), owner, None)),
        records: Arc::new(FakeRecords {
            under: root.path().join("chats"),
            ..FakeRecords::default()
        }),
        clock: FakeClock::new(true),
    };
    let workspace = root.path().canonicalize().unwrap();
    let workspace = workspace.to_string_lossy();
    let talks = Arc::new(Talks(places.clone(), parts));
    let host = Host::new(places, &workspace, "chat:0a", talks);
    let asks = |said: Value| host.chatted(members(said));

    let given = json!({"do": "start", "by": "test", "agent": "talker/m", "task": "hello"});
    let started = asks(given).await.map_err(|no| no.why).unwrap();
    assert_eq!(started["chat"], json!("run-1"));
    while host.status()["turn"] != "done" {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    assert!(!looks(&host, FOLD - Duration::from_secs(5)));
    assert!(looks(&host, FOLD));
    let no = asks(json!({"do": "say", "by": "test", "text": "more"})).await;
    let no = no.map(|_| ()).unwrap_err();
    assert_eq!((no.code, no.why.as_str()), (Some(409), FOLDED));
    while lock(&host.state).going().is_some() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    assert_eq!(agent.asked().len(), 1);
}
