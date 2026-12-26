//! What another part of the daemon does as hosts come up and go.

use std::sync::Arc;

use async_trait::async_trait;

use super::Hosted;
use crate::epic;
use crate::places::Places;
use crate::rpc::RpcError;

/// What starts the hosts of Ai-chan's conversations, the `ai:` slots, and follows them.
#[async_trait]
pub trait Conversations: Send + Sync {
    /// What the runner of a conversation's host is started with in its environment: 404 for a
    /// slot of no conversation.
    async fn before(&self, workspace: &str, slot: &str) -> Result<Vec<(String, String)>, RpcError>;
    /// Begins the conversation on a host that has just come up.
    async fn after(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()>;
    /// Takes up the conversation of a host an earlier daemon started.
    async fn again(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()>;
    /// Lets go of what followed a slot whose host has gone, or never came up.
    fn went(&self, slot: &str);
}

/// What the record of a runner that did not end well says of it.
#[derive(Debug, Clone, PartialEq)]
pub struct Left {
    pub workspace: String,
    pub slot: String,
    /// None where the record says no number a process can have.
    pub pid: Option<u32>,
    /// When it started, in seconds since 1970, or 0 where it does not say.
    pub started: f64,
    /// What it ended with, or None where it died without saying.
    pub status: Option<i32>,
}

/// What writes down the end of the runs a runner left without one.
#[async_trait]
pub trait Settling: Send + Sync {
    /// Settles what a runner left, whose process group is killed already. Where it fails it is
    /// asked again, by when another may run on that slot: what it did settle, it leaves as it is.
    async fn settles(&self, left: &Left) -> anyhow::Result<()>;
}

/// Settles what a runner left in the records of its epics and chats.
pub struct Records(pub Places);

#[async_trait]
impl Settling for Records {
    async fn settles(&self, left: &Left) -> anyhow::Result<()> {
        let (places, left) = (self.0.clone(), left.clone());
        // No record says it was opened by a process of no number.
        let Some(pid) = left.pid else {
            return Ok(());
        };
        let ends = move || epic::settles(&places, &left.workspace, pid, left.started, left.status);
        Ok(tokio::task::spawn_blocking(ends).await??)
    }
}
