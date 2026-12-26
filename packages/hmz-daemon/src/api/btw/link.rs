//! The daemon's own frontend of a host, which side questions are asked through.

use std::sync::{Arc, Weak};

use async_trait::async_trait;
use serde_json::{Map, Value};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::sync::mpsc;

use crate::api::DaemonApp;
use crate::hosts::Subscription;
use crate::rpc::RpcError;
use crate::session::{Carried, Session, Sessions};

/// What the frontend is called, and its kind.
const NAME: &str = "btw";
/// How much of what a host tells waits to be read.
const PIPE: usize = 1 << 16;

/// What reaches the hosts of this machine.
#[async_trait]
pub trait Reaching: Send + Sync {
    /// Attaches to the host of a workspace's slot, started where it is not. `heard` is sent
    /// everything it tells, and closed once it has gone.
    async fn attach(
        &self,
        workspace: &str,
        slot: &str,
        heard: mpsc::UnboundedSender<Value>,
    ) -> Result<Arc<dyn Linked>, RpcError>;

    /// The slot of the host of a workspace whose epic or chat going, stopping or last has a
    /// name.
    async fn holding(&self, workspace: &str, epic: &str) -> Option<String>;
}

/// The daemon's frontend of one host.
#[async_trait]
pub trait Linked: Send + Sync {
    async fn ask(&self, said: Map<String, Value>) -> Result<Value, RpcError>;
    fn is_gone(&self) -> bool;
    /// Lets the host go.
    fn drops(&self);
}

/// The hosts this daemon holds.
pub struct Hosting(pub Weak<DaemonApp>);

impl Hosting {
    fn app(&self) -> Result<Arc<DaemonApp>, RpcError> {
        let app = self.0.upgrade();
        app.ok_or_else(|| RpcError::conflict("the daemon is going"))
    }
}

#[async_trait]
impl Reaching for Hosting {
    async fn attach(
        &self,
        workspace: &str,
        slot: &str,
        heard: mpsc::UnboundedSender<Value>,
    ) -> Result<Arc<dyn Linked>, RpcError> {
        let app = self.app()?;
        let hosted = app.hosts.opened(workspace, slot).await?;
        let (ours, theirs) = tokio::io::duplex(PIPE);
        let session = Sessions::admit(&app, tokio::io::split(theirs), Carried::local(), || true);
        let session = session.ok_or_else(|| RpcError::conflict("the daemon is going"))?;
        // No client's: nobody is served by it, and it keeps the daemon from nothing.
        app.sessions.forget(&session);
        session.named(NAME, NAME);
        let sub = Subscription::new(&app.hosts, session.clone(), hosted.clone(), false);
        let link = Attached { session, sub };
        hosted
            .attach(&link.sub, true, None, &app.places.user())
            .await?;
        tokio::spawn(hears(ours, heard));
        link.sub.opened();
        Ok(Arc::new(link))
    }

    async fn holding(&self, workspace: &str, epic: &str) -> Option<String> {
        for hosted in self.app().ok()?.hosts.listed() {
            if hosted.workspace == workspace {
                let status = hosted.status().await;
                if status["epic"] == epic || status["chat"] == epic {
                    return Some(hosted.slot.clone());
                }
            }
        }
        None
    }
}

/// Hands on each message told, until there are no more or nobody listens.
async fn hears(from: tokio::io::DuplexStream, heard: mpsc::UnboundedSender<Value>) {
    let mut lines = BufReader::new(from).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        let Ok(mut said) = serde_json::from_str::<Value>(&line) else {
            continue;
        };
        if said["method"] == "epic.event" && heard.send(said["params"]["message"].take()).is_err() {
            return;
        }
    }
}

/// One subscription on a session of its own, closed with it.
struct Attached {
    session: Arc<Session>,
    sub: Arc<Subscription>,
}

#[async_trait]
impl Linked for Attached {
    async fn ask(&self, said: Map<String, Value>) -> Result<Value, RpcError> {
        self.sub.hosted.ask(self.sub.client(), said).await
    }

    fn is_gone(&self) -> bool {
        self.sub.is_gone() || self.session.is_closed()
    }

    fn drops(&self) {
        self.sub.dropped();
        self.session.close();
    }
}

impl Drop for Attached {
    fn drop(&mut self) {
        // Which ends what is on it, wherever this is dropped.
        self.session.close();
    }
}
