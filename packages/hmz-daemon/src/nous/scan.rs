//! Asking every harness here what it runs, as each of its accounts, one asking at a time.

use std::sync::{Arc, Mutex};
use std::time::SystemTime;

use futures_util::{StreamExt, stream};
use serde_json::{Value, json};
use tokio::sync::watch;

use crate::accounts::Accounts;
use crate::accounts::drivers::Told;
use crate::accounts::store::Saved;
use crate::api::{DaemonApp, Part};
use crate::catalogue::models::kept;
use crate::rpc::RpcError;
use crate::session::lock;
use crate::store::settings::read_settings_json;

/// The setting that has a daemon ask, as it starts, what it holds no fresh answer to.
const SCAN: &str = "scan_harnesses";
/// How many are asked at once.
const AT_ONCE: usize = 4;

/// What came of a scan: those that would not say, or why there was none.
type Found = Result<Vec<Value>, RpcError>;

/// A scan going on.
#[derive(Clone)]
struct Going {
    found: watch::Receiver<Option<Found>>,
    /// Whether it asks only what is stale.
    stale: bool,
}

pub struct Scans {
    accounts: Arc<Accounts>,
    going: Arc<Mutex<Option<Going>>>,
}

impl Part for Scans {
    fn new(app: &DaemonApp) -> Self {
        Self {
            accounts: app.part(),
            going: Arc::default(),
        }
    }
}

/// Clears the way for the next scan however one ends.
struct Clears(Arc<Mutex<Option<Going>>>);

impl Drop for Clears {
    fn drop(&mut self) {
        *lock(&self.0) = None;
    }
}

impl Scans {
    pub fn going(&self) -> bool {
        lock(&self.going).is_some()
    }

    /// Scans, or waits for the one going on that asks as much. Answers with those that would
    /// not say, and why.
    pub async fn scan(&self, stale: bool) -> Found {
        loop {
            let (mut going, mine) = self.begins(stale);
            // One whose asking came to nothing at all has dropped its end.
            let found = going.found.wait_for(Option::is_some).await;
            let found = found.map(|found| found.clone());
            if mine || stale || !going.stale {
                let ended = || RpcError::internal("the scan ended before it was done");
                return found.ok().flatten().ok_or_else(ended)?;
            }
        }
    }

    /// The scan going on, begun where there is none, and whether it was. It goes on whoever asked
    /// for it going away.
    fn begins(&self, stale: bool) -> (Going, bool) {
        let mut held = lock(&self.going);
        if let Some(going) = &*held {
            return (going.clone(), false);
        }
        let (says, found) = watch::channel(None);
        let going = Going { found, stale };
        *held = Some(going.clone());
        let (accounts, clears) = (self.accounts.clone(), Clears(self.going.clone()));
        tokio::spawn(async move {
            let found = scans(accounts, stale).await;
            // Not going on by the time anybody hears it is over.
            drop(clears);
            says.send_replace(Some(found));
        });
        (going, true)
    }
}

pub(super) async fn scans(accounts: Arc<Accounts>, stale: bool) -> Found {
    let known = accounts.known();
    let saved = accounts.store.all(&known);
    let mut asked = Vec::new();
    for one in accounts.drivers.told(&known).await {
        if !accounts.drivers.installed(&one).await {
            continue;
        }
        let own = Saved {
            cli: one.id().to_owned(),
            ..Saved::default()
        };
        let whose = saved.iter().filter(|saved| saved.cli == one.id()).cloned();
        let whose = [own].into_iter().chain(whose);
        let (places, now) = (accounts.store.places(), SystemTime::now());
        let is_stale = |saved: &Saved| kept(places, &saved.cli, &saved.name).is_stale(now);
        let whose = whose.filter(|saved| !stale || is_stale(saved));
        asked.extend(whose.map(|saved| asks(accounts.clone(), one.clone(), saved)));
    }
    let at_once = if stale { 1 } else { AT_ONCE };
    let failed = stream::iter(asked).buffered(at_once);
    Ok(failed.filter_map(std::future::ready).collect().await)
}

async fn asks(accounts: Arc<Accounts>, one: Told, account: Saved) -> Option<Value> {
    let why = accounts.ask(&one, &account).await.err()?;
    Some(json!({"cli": one.id(), "account": account.name, "why": why}))
}

/// Asks, as the daemon starts, what was never asked or too long ago, unless told not to.
pub fn begins(app: &Arc<DaemonApp>) {
    let settings = read_settings_json(&app.places.settings_toml()).unwrap_or_default();
    if settings[SCAN] == false {
        return;
    }
    let scans = app.part::<Scans>();
    tokio::spawn(async move { scans.scan(true).await });
}
