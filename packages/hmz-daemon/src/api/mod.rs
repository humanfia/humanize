//! Every method of `protocol/daemon/openrpc.json`, one file to a family.
//!
//! A family names its methods in `METHODS`, each with what carries it out. A call reaches it
//! checked: of a method there is, with the parameters it takes, on a session that said hello.

use std::any::{Any, TypeId};
use std::collections::HashMap;
use std::future::Future;
use std::pin::Pin;
use std::sync::{Arc, Mutex, OnceLock};

use serde_json::{Map, Value};
use tokio_util::sync::CancellationToken;

use crate::coganchor::CogAnchorClient;
use crate::desk::DeskState;
use crate::hosts::{Hosts, Records};
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::session::{Session, Sessions, lock};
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
    /// Whether every whole number sent is in `params` as itself, not as the float nearest to it.
    pub exact: bool,
    /// Set once the caller gives it up, or its session closes. It is carried out all the same,
    /// but for what only waits.
    pub cancelled: CancellationToken,
    /// Set once the call is answered, for what is to come after that.
    pub answered: CancellationToken,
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

    /// Refuses a whole number past the 64 bits a TOML file has room for, wherever it is said.
    pub fn fits(&self) -> Result<(), RpcError> {
        self.fits_beside(&Value::Null)
    }

    /// The same, but for one sent back from where `shown` has it in the parameters.
    pub fn fits_beside(&self, shown: &Value) -> Result<(), RpcError> {
        fn is_one(said: &Value, shown: &Value) -> bool {
            match said {
                Value::Number(one) => one.as_i64().is_some() || !one.is_u64() || said == shown,
                Value::Array(all) => {
                    let mut all = all.iter().enumerate();
                    all.all(|(at, one)| is_one(one, &shown[at]))
                }
                Value::Object(all) => all.iter().all(|(name, one)| is_one(one, &shown[name])),
                _ => true,
            }
        }
        if self.exact && is_one(&self.params, shown) {
            return Ok(());
        }
        let (least, most) = (i64::MIN, i64::MAX);
        let why = format!("A whole number is from {least} to {most}.");
        Err(RpcError::bad_request(why))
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
    parts: Mutex<HashMap<TypeId, Arc<OnceLock<Kept>>>>,
}

type Kept = Arc<dyn Any + Send + Sync>;

/// What a family keeps for as long as the daemon runs, made the first time it is asked for.
pub trait Part: Send + Sync + 'static {
    fn new(app: &DaemonApp) -> Self;
}

/// What is begun as the daemon starts, beside what it is asked.
pub const BEGUN: &[fn(&Arc<DaemonApp>)] = &[
    crate::store::migration::begins,
    crate::catalogue::begins,
    crate::nous::scan::begins,
];

impl DaemonApp {
    pub fn new(places: Places) -> Arc<Self> {
        let hosts = Hosts::new(places.clone());
        hosts.settled_by(Arc::new(Records(places.clone())));
        Arc::new(Self {
            hosts,
            files: FileStore::new(&places.cache),
            sessions: Sessions::default(),
            desk: DeskState::default(),
            parts: Mutex::default(),
            coganchor: CogAnchorClient::new(places.clone()),
            places,
        })
    }

    /// The one of a kind this daemon keeps.
    pub fn part<T: Part>(&self) -> Arc<T> {
        let held = lock(&self.parts)
            .entry(TypeId::of::<T>())
            .or_default()
            .clone();
        // Made outside the lock, so that one may ask for another as it is made.
        let kept = held.get_or_init(|| Arc::new(T::new(self))).clone();
        kept.downcast().expect("kept under its own type")
    }

    /// Keeps this one of its kind, which a test made.
    #[cfg(test)]
    pub(crate) fn keeps<T: Part>(&self, part: T) {
        let kept: Kept = Arc::new(part);
        lock(&self.parts).insert(TypeId::of::<T>(), Arc::new(OnceLock::from(kept)));
    }
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use super::*;

    struct Counted(usize);

    impl Part for Counted {
        fn new(app: &DaemonApp) -> Self {
            Self(app.part::<Another>().0 + 1)
        }
    }

    struct Another(usize);

    impl Part for Another {
        fn new(_app: &DaemonApp) -> Self {
            Self(1)
        }
    }

    #[test]
    fn a_part_is_made_once_and_may_ask_for_another() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        assert_eq!(app.part::<Counted>().0, 2);
        assert!(Arc::ptr_eq(&app.part::<Counted>(), &app.part::<Counted>()));
    }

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
