//! What epics are checked against and run with, put together out of the parts that do it: the one
//! place they are.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::harness::{AgentCheckResult, Owner};
use tokio_util::sync::CancellationToken;

use super::admission::{Books, Check, Checks, Grounds, Listings};
use super::drivers::Installed;
use super::epic::Epics;
use crate::accounts::Accounts;
use crate::api::{DaemonApp, Part};
use crate::catalogue::PriceList;
use crate::flow::{self, Declaring};
use crate::flow_names::finding::Finding;
use crate::flow_names::serving::{Loads, Serving};
use crate::harness::{Asking, Harnesses, Means};
use crate::nous::reading::Reader;
use crate::places::Places;
use crate::plugins::{Kind, discover_plugins};
use crate::seam::Failure;
use crate::seam::flow::Flows;
use crate::seam::reach::{self, Controller, Nous, Parts, Prices, SystemClock};
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// What a process keeps for every epic it checks or runs: the flows, accounts, nous and prices.
#[derive(Clone)]
pub struct Shelf {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub declares: Loads,
    pub accounts: Arc<Accounts>,
    pub nous: Arc<Reader>,
    pub prices: Arc<PriceList>,
}

impl Shelf {
    pub fn new(places: &Places) -> Self {
        let accounts = Arc::new(Accounts::over(places.clone()));
        let flows: Arc<dyn Flows> = Arc::new(Finding::new(places));
        let asked = (places.clone(), flows.clone());
        Self {
            places: places.clone(),
            flows,
            declares: Arc::new(move |workspace: &Path| {
                Arc::new(Declaring {
                    places: asked.0.clone(),
                    flows: asked.1.clone(),
                    workspace: workspace.to_owned(),
                    clock: Arc::new(SystemClock),
                    // A runner leads the process group its workers are in.
                    questions: None,
                })
            }),
            nous: Arc::new(Reader::over(accounts.clone(), Arc::new(SystemClock))),
            accounts,
            prices: PriceList::new(places.clone(), Arc::new(SystemClock)),
        }
    }

    /// What the agents of this process are driven by.
    pub fn means(&self) -> Means {
        Means {
            prices: Some(self.prices.reads()),
            nous: Some(self.nous.clone().reads(Some(self.prices.clone()))),
            accounts: Some(self.accounts.clone()),
            models: Some(self.accounts.clone()),
            ..Means::default()
        }
    }
}

impl Part for Shelf {
    fn new(app: &DaemonApp) -> Self {
        let serving = app.part::<Serving>();
        Self {
            places: app.places.clone(),
            flows: serving.flows.clone(),
            declares: serving.declares.clone(),
            accounts: app.part(),
            nous: app.part(),
            prices: PriceList::new(app.places.clone(), Arc::new(SystemClock)),
        }
    }
}

#[async_trait]
impl Books for Shelf {
    async fn read(&self, roots: &[String]) -> Result<Arc<dyn Nous>, Failure> {
        let roots: Vec<&str> = roots.iter().map(String::as_str).collect();
        let prices = self.prices.clone();
        Ok(Arc::new(self.nous.read(&roots, Some(prices)).await))
    }
}

#[async_trait]
impl Listings for Shelf {
    fn due(&self) -> bool {
        self.prices.due()
    }
    fn refresh(&self) {
        self.prices.refresh();
    }
    async fn ready(&self) {
        // What cannot be read of it is said by whoever reads it next.
        let _ = self.prices.ready(&CancellationToken::new()).await;
    }
    fn read(&self) -> Result<Arc<dyn Prices>, Failure> {
        Ok(self.prices.read()?)
    }
}

/// What the epics of a workspace are checked against, `harnesses` being asked of its agents.
pub fn grounds(shelf: &Shelf, workspace: &Path, harnesses: &Arc<Harnesses>) -> Grounds {
    let accounts: Arc<dyn reach::Accounts> = shelf.accounts.clone();
    let shared = Arc::new(shelf.clone());
    Grounds {
        places: shelf.places.clone(),
        flows: shelf.flows.clone(),
        declares: (shelf.declares)(workspace),
        drivers: Arc::new(Installed {
            places: shelf.places.clone(),
            workspace: workspace.to_owned(),
        }),
        books: shared.clone(),
        listings: shared,
        checks: Arc::new(Asked {
            harnesses: harnesses.clone(),
            accounts: accounts.clone(),
        }),
        accounts,
    }
}

/// What makes the epics of a workspace in the process that holds them: `parts` opens what they
/// run with, and `controller` starts the worker of one on another machine.
pub fn epics(
    shelf: &Shelf,
    workspace: &Path,
    harnesses: &Arc<Harnesses>,
    parts: Parts,
    controller: Arc<dyn Controller>,
) -> Epics {
    Epics {
        grounds: grounds(shelf, workspace, harnesses),
        engine: Arc::new(flow::Epics {
            places: shelf.places.clone(),
            parts,
            flows: shelf.flows.clone(),
            controller: Some(controller),
        }),
    }
}

/// The harness drivers the daemon asks, which take no turn here, and which packages they are of.
struct Checking(Arc<Shelf>, Mutex<(Vec<Package>, Arc<Harnesses>)>);

/// A package, by where it is, and which directory is there: one installed again is another.
type Package = (PathBuf, Option<(u64, i64)>);

fn packages(places: &Places) -> Vec<Package> {
    let all = discover_plugins(places, Kind::Harness).into_values();
    let which = |at: &Path| {
        let held = std::fs::metadata(at).ok()?;
        Some((held.ino(), held.ctime()))
    };
    all.map(|one| (one.root.clone(), which(&one.root)))
        .collect()
}

fn asked(places: &Places, means: Means) -> Arc<Harnesses> {
    let owner = Owner {
        pid: std::process::id().into(),
        started: utc_stamp(),
        run: None,
    };
    Harnesses::new(places.clone(), owner, means)
}

impl Part for Checking {
    fn new(app: &DaemonApp) -> Self {
        let shelf = app.part::<Shelf>();
        let asks = asked(&app.places, shelf.means());
        Self(shelf, Mutex::new((packages(&app.places), asks)))
    }
}

impl Checking {
    /// The drivers as they are installed now. Those there were end once nothing asks them.
    fn harnesses(&self, places: &Places) -> Arc<Harnesses> {
        let now = packages(places);
        let mut held = lock(&self.1);
        if held.0 != now {
            let was = std::mem::replace(&mut *held, (now, asked(places, self.0.means()))).1;
            tokio::spawn(async move {
                while Arc::strong_count(&was) > 1 {
                    tokio::time::sleep(Duration::from_secs(1)).await;
                }
                was.close().await;
            });
        }
        held.1.clone()
    }
}

/// What the daemon checks an epic of a workspace against.
pub fn checking(app: &DaemonApp, workspace: &Path) -> Grounds {
    let checking = app.part::<Checking>();
    let harnesses = checking.harnesses(&app.places);
    grounds(&checking.0, workspace, &harnesses)
}

/// Asks the drivers of the harnesses.
struct Asked {
    harnesses: Arc<Harnesses>,
    accounts: Arc<dyn reach::Accounts>,
}

#[async_trait]
impl Checks for Asked {
    async fn agent(&self, check: Check) -> Result<AgentCheckResult, Failure> {
        let account = match check.at.provider.as_str() {
            "" => None,
            name => {
                let found = self.accounts.find(&check.at.harness, name)?;
                Some(found.ok_or_else(|| {
                    let harness = &check.at.harness;
                    Failure::new("HarnessError", format!("{harness} has no account {name}."))
                })?)
            }
        };
        let asking = Asking {
            harness: check.at.harness,
            model: check.at.model,
            effort: check.at.effort,
            account,
            strictness: check.strictness,
            permission: check.permission,
            dirs: check.reach.dirs,
            elsewhere: check.reach.elsewhere,
            fenceless: check.reach.fenceless,
            probe: check.probe,
        };
        self.harnesses.check(asking).await
    }
}

#[cfg(test)]
mod tests {
    use hmz_wire::harness::{Counting, Permission, Predicted, Preset, Strictness};

    use super::*;
    use crate::run::holding::Reach;
    use crate::seam::reach::Route;

    fn installs(places: &Places, name: &str) {
        let at = places.data.join("harnessdrivers").join(name);
        std::fs::create_dir_all(&at).unwrap();
        let from = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/harness");
        for one in ["hmz.toml", "harness_driver.py"] {
            std::fs::copy(from.join(one), at.join(one)).unwrap();
        }
    }

    /// An agent is checked by the process of its harness driver.
    #[tokio::test]
    async fn an_agent_is_checked_by_its_driver() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        installs(&places, "double");
        let checks = Asked {
            harnesses: asked(&places, Means::default()),
            accounts: Arc::new(Accounts::over(places.clone())),
        };
        let check = |model: &str, probe| Check {
            at: Route {
                harness: "double".to_owned(),
                model: model.to_owned(),
                ..Route::default()
            },
            strictness: Strictness::Exact,
            permission: Permission {
                preset: Preset::ReadOnly,
                network: false,
                granular: None,
            },
            reach: Reach::default(),
            probe,
        };
        let said = checks.agent(check("m", false)).await.unwrap();
        assert_eq!(
            (said.counting, &*said.uncounted),
            (Counting::Accounted, "exact")
        );
        assert_eq!(said.unheld, "It was not asked.");
        let held = said.prediction.unwrap();
        assert_eq!((held.holder, &*held.why), (Predicted::Native, "read-only"));
        assert_eq!(checks.agent(check("m", true)).await.unwrap().unheld, "");
        let why = checks.agent(check("gone", false)).await.unwrap_err();
        assert_eq!(why.kind, "HarnessUnrecoverable");
        assert_eq!(why.message, "There is no model gone.");
        checks.harnesses.close().await;
    }

    /// A driver installed again is asked again, and not the one it took the place of.
    #[tokio::test]
    async fn a_driver_installed_again_takes_the_place_of_the_one_asked() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        let of = app.places.data.join("harnessdrivers");
        installs(&app.places, "double");
        let checking = app.part::<Checking>();
        let first = checking.harnesses(&app.places);
        assert!(Arc::ptr_eq(&first, &checking.harnesses(&app.places)));
        installs(&app.places, "next");
        std::fs::rename(of.join("double"), root.path().join("was")).unwrap();
        std::fs::rename(of.join("next"), of.join("double")).unwrap();
        let next = checking.harnesses(&app.places);
        assert!(!Arc::ptr_eq(&first, &next));
        assert!(Arc::ptr_eq(&next, &checking.harnesses(&app.places)));
    }
}
