//! What another part of the daemon does as hosts come up and go.

use std::sync::Arc;

use async_trait::async_trait;

use super::Hosted;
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

/// What writes down the end of the runs a runner left without one.
#[async_trait]
pub trait Settling: Send + Sync {
    /// Settles what the runner of a slot left, which ended with `status`, or None where it died
    /// without saying. Its record stays locked, and its process group is killed already.
    async fn settles(&self, workspace: &str, slot: &str, status: Option<i64>)
    -> anyhow::Result<()>;
}
