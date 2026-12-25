//! Every method of `protocol/daemon/openrpc.json`, one file to a family.
//!
//! A family names its methods in `METHODS`, each with what carries it out. A call reaches it
//! checked: of a method there is, with the parameters it takes, on a session that said hello.

use std::collections::HashMap;
use std::future::Future;
use std::pin::Pin;
use std::sync::{Arc, OnceLock};

use serde_json::{Map, Value};
use tokio_util::sync::CancellationToken;

use crate::coganchor::CogAnchorClient;
use crate::desk::DeskState;
use crate::hosts::Hosts;
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::session::{Session, Sessions};
use crate::store::files::FileStore;

/// The methods of a family, each beside what carries it out.
macro_rules! methods {
    ($($name:literal => $does:path),* $(,)?) => {
        pub const METHODS: &[(&str, $crate::api::Handler)] =
            &[$(($name, |ask| Box::pin($does(ask)))),*];
    };
}

mod accounts;
mod aichan;
mod backups;
mod btw;
mod chat;
mod env;
mod envdrivers;
mod epic;
mod files;
mod flows;
mod flowverses;
mod harnessdrivers;
mod harnesses;
mod hosts;
mod hosts_env;
mod machines;
mod notices;
mod nous;
mod paths;
mod runners;
mod runs;
mod runs_trace;
mod runtimes;
mod secrets;
mod session;
mod settings;
pub mod workspace;
mod workspaces;

pub type Answering = Pin<Box<dyn Future<Output = RpcResult> + Send>>;

/// What carries one method out.
pub type Handler = fn(Ask) -> Answering;

/// One call, as what carries it out is given it.
#[derive(Clone)]
pub struct Ask {
    pub app: Arc<DaemonApp>,
    pub session: Arc<Session>,
    pub method: String,
    pub params: Value,
    /// Set once the caller gives it up, or its session closes. It is carried out all the same,
    /// but for what only waits.
    pub cancelled: CancellationToken,
}

impl Ask {
    /// A parameter that is text, or "".
    pub fn text(&self, name: &str) -> &str {
        self.said(name).unwrap_or("")
    }

    /// A parameter that is text, or None.
    pub fn said(&self, name: &str) -> Option<&str> {
        self.params.get(name).and_then(Value::as_str)
    }

    pub fn flag(&self, name: &str) -> bool {
        self.params.get(name).and_then(Value::as_bool) == Some(true)
    }

    /// Every parameter but those named.
    pub fn but(&self, names: &[&str]) -> Map<String, Value> {
        let said = self.params.as_object().into_iter().flatten();
        said.filter(|(name, _)| !names.contains(&name.as_str()))
            .map(|(name, value)| (name.clone(), value.clone()))
            .collect()
    }
}

/// Declared in `openrpc.json` and not carried out yet: said, never answered as though done.
async fn unfinished(ask: Ask) -> RpcResult {
    Err(RpcError::unfinished(&ask.method))
}

/// Every method served, by name.
pub fn served() -> &'static HashMap<&'static str, Handler> {
    static SERVED: OnceLock<HashMap<&'static str, Handler>> = OnceLock::new();
    SERVED.get_or_init(|| FAMILIES.iter().copied().flatten().copied().collect())
}

const FAMILIES: &[&[(&str, Handler)]] = &[
    accounts::METHODS,
    aichan::METHODS,
    backups::METHODS,
    btw::METHODS,
    chat::METHODS,
    env::METHODS,
    envdrivers::METHODS,
    epic::METHODS,
    files::METHODS,
    flows::METHODS,
    flowverses::METHODS,
    harnessdrivers::METHODS,
    harnesses::METHODS,
    hosts::METHODS,
    hosts_env::METHODS,
    machines::METHODS,
    notices::METHODS,
    nous::METHODS,
    paths::METHODS,
    runners::METHODS,
    runs::METHODS,
    runs_trace::METHODS,
    runtimes::METHODS,
    secrets::METHODS,
    session::METHODS,
    settings::METHODS,
    workspaces::METHODS,
];

/// This machine's daemon, as what it serves reaches it.
pub struct DaemonApp {
    pub places: Places,
    pub sessions: Sessions,
    pub hosts: Arc<Hosts>,
    pub files: FileStore,
    pub desk: DeskState,
    pub coganchor: CogAnchorClient,
}

impl DaemonApp {
    pub fn new(places: Places) -> Arc<Self> {
        Arc::new(Self {
            files: FileStore::new(&places.cache),
            sessions: Sessions::default(),
            hosts: Hosts::new(places.clone()),
            desk: DeskState::default(),
            coganchor: CogAnchorClient::new(places.clone()),
            places,
        })
    }
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use super::*;

    /// REQ-DAEMON-001: each method the contract declares is one family's, and no other is served.
    #[test]
    fn every_declared_method_is_served_by_one_family() {
        let named: Vec<&str> = FAMILIES
            .iter()
            .copied()
            .flatten()
            .map(|one| one.0)
            .collect();
        let served: BTreeSet<&str> = named.iter().copied().collect();
        assert_eq!(named.len(), served.len(), "a method is in two families");
        let declared: BTreeSet<&str> = crate::rpc::catalog()
            .methods
            .keys()
            .map(String::as_str)
            .collect();
        assert_eq!(served, declared);
    }
}
