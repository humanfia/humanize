//! The name a chat is started by, however long it is opened for.

use super::*;
use crate::seam::agent::AgentDriver;
use crate::seam::reach::{Agents, Driving};

/// Opens its agent after so long.
struct Slow(Arc<FakeAgent>, Duration);

#[async_trait]
impl Agents for Slow {
    async fn open(&self, _: &str, _: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        tokio::time::sleep(self.1).await;
        Ok(self.0.clone())
    }
}

/// `chat.start`: a chat whose agent is a minute in opening is answered by its name all the same,
/// which is the only one there is to carry it on by.
#[tokio::test(start_paused = true)]
async fn a_chat_that_is_slow_to_open_is_answered_by_its_name() {
    let mut had = Had::with(FakeAgent::new("Otter", []));
    let slow = Slow(had.agent.clone(), Duration::from_secs(60));
    let parts = Parts {
        agents: Arc::new(slow),
        ..had.talks.1.clone()
    };
    let talks = Arc::new(Talks(had.places.clone(), parts, &[]));
    had.host = Had::hosts(&had.root, &had.places, &talks, "chat:0a");
    let before = Instant::now();
    let named = had.starts("hello").await;
    assert_ne!(named, "");
    assert_eq!(json!(named), had.host.status()["chat"]);
    assert!(before.elapsed() >= Duration::from_secs(60));
}
