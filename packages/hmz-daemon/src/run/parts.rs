//! What epics are checked against and run with, put together out of the parts that do it: the one
//! place they are.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::harness::{AgentCheckResult, Permission, Preset, Strictness};
use serde_json::Value;
use tokio_util::sync::CancellationToken;

use super::admission::{Check, Checks, Grounds, Listings};
use super::drivers::Installed;
use super::epic::Epics;
use super::holding::Reach;
use super::readied::Readied;
use crate::accounts::Accounts;
use crate::api::{DaemonApp, Part};
use crate::catalogue::PriceList;
use crate::envs::Environments;
use crate::flow::{self, Declaring, Workers};
use crate::flow_names::finding::Finding;
use crate::flow_names::serving::{Loads, Serving};
use crate::harness::{Asking, Harnesses, Means};
use crate::nous::reading::Reader;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::plugins::{Kind, discover_plugins};
use crate::seam::Failure;
use crate::seam::flow::Flows;
use crate::seam::reach::{self, Controller, Envs, Parts, Prices, Route, SystemClock};
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// What a process keeps for every epic it checks or runs: the flows, accounts, nous and prices.
#[derive(Clone)]
pub struct Shelf {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub declares: Loads,
    pub workers: Arc<Workers>,
    pub accounts: Arc<Accounts>,
    pub nous: Arc<Reader>,
    pub prices: Arc<PriceList>,
}

impl Shelf {
    /// One whose harnesses are asked in the processes of `drivers`.
    pub fn new(places: &Places, drivers: Drivers) -> Self {
        let accounts = Arc::new(Accounts::over(places.clone(), drivers));
        let flows: Arc<dyn Flows> = Arc::new(Finding::new(places));
        let workers = Arc::<Workers>::default();
        let asked = (places.clone(), flows.clone(), workers.clone());
        Self {
            places: places.clone(),
            flows,
            declares: Arc::new(move |workspace: &Path| {
                Arc::new(Declaring {
                    places: asked.0.clone(),
                    flows: asked.1.clone(),
                    workspace: workspace.to_owned(),
                    clock: Arc::new(SystemClock),
                    workers: asked.2.clone(),
                })
            }),
            workers,
            nous: Arc::new(Reader::over(accounts.clone(), Arc::new(SystemClock))),
            accounts,
            prices: PriceList::new(places.clone(), Arc::new(SystemClock)),
        }
    }

    /// What the agents of this process are driven by.
    pub fn means(&self) -> Means {
        Means {
            prices: Some(self.prices.reads()),
            ..self.nous.means()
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
            workers: app.part(),
            accounts: app.part(),
            nous: app.part(),
            prices: PriceList::new(app.places.clone(), Arc::new(SystemClock)),
        }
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

/// What the epics of a workspace are checked against, `harnesses` being asked of its agents, and
/// `envs` of what a fence can hold them to where they work.
pub fn grounds(
    shelf: &Shelf,
    workspace: &Path,
    harnesses: &Arc<Harnesses>,
    envs: Arc<dyn Envs>,
) -> Grounds {
    let accounts: Arc<dyn reach::Accounts> = shelf.accounts.clone();
    Grounds {
        places: shelf.places.clone(),
        flows: shelf.flows.clone(),
        declares: (shelf.declares)(workspace),
        drivers: Arc::new(Installed {
            places: shelf.places.clone(),
            workspace: workspace.to_owned(),
            harnesses: harnesses.clone(),
        }),
        books: shelf.nous.clone(),
        listings: Arc::new(shelf.clone()),
        checks: Arc::new(Asked {
            harnesses: harnesses.clone(),
            accounts: accounts.clone(),
            envs,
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
        grounds: grounds(shelf, workspace, harnesses, parts.envs.clone()),
        engine: Arc::new(flow::Epics {
            places: shelf.places.clone(),
            parts,
            flows: shelf.flows.clone(),
            controller: Some(controller),
            workers: shelf.workers.clone(),
        }),
        readied: Readied::default(),
    }
}

/// The env drivers the daemon asks, which bring nothing up here, and which packages they are of.
struct Checking(Mutex<(Vec<Package>, Arc<Environments>)>);

/// A package, by where it is, and which directory is there: one installed again is another.
type Package = (PathBuf, Option<(u64, i64)>);

fn packages(places: &Places) -> Vec<Package> {
    let all = discover_plugins(places, Kind::Env).into_values();
    let which = |at: &Path| {
        let held = std::fs::metadata(at).ok()?;
        Some((held.ino(), held.ctime()))
    };
    all.map(|one| (one.root.clone(), which(&one.root)))
        .collect()
}

fn environments(places: &Places) -> Arc<Environments> {
    let owner = hmz_wire::env::Owner {
        pid: std::process::id().into(),
        started: utc_stamp(),
        run: None,
    };
    Arc::new(Environments::new(places.clone(), owner, None))
}

impl Part for Checking {
    fn new(app: &DaemonApp) -> Self {
        let places = &app.places;
        Self(Mutex::new((packages(places), environments(places))))
    }
}

impl Checking {
    /// The env drivers as they are installed now. Those there were end once nothing asks them.
    fn envs(&self, places: &Places) -> Arc<Environments> {
        let now = packages(places);
        let mut held = lock(&self.0);
        if held.0 != now {
            let was = std::mem::replace(&mut *held, (now, environments(places))).1;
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
    let shelf = app.part::<Shelf>();
    let drivers = (*app.part::<Drivers>()).clone();
    let harnesses = Harnesses::new(app.places.clone(), drivers, shelf.means());
    let envs = app.part::<Checking>().envs(&app.places);
    grounds(&shelf, workspace, &harnesses, envs)
}

/// Asks the drivers of the harnesses and of the environments.
struct Asked {
    harnesses: Arc<Harnesses>,
    accounts: Arc<dyn reach::Accounts>,
    envs: Arc<dyn Envs>,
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
            name: check.role,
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

    async fn readies(&self, role: &str, at: Route) {
        // Whatever it is held to: the answer is let go of, and most of the time goes into what the
        // driver loads for the first.
        let _ = self
            .agent(Check {
                role: role.to_owned(),
                at,
                strictness: Strictness::Off,
                permission: Permission {
                    preset: Preset::ReadOnly,
                    network: false,
                    granular: None,
                },
                reach: Reach::default(),
                probe: false,
            })
            .await;
    }

    async fn unfenced(&self, driver: &str, name: &str, config: &Value) -> Option<bool> {
        self.envs.unfenced(driver, name, config).await
    }
}

#[cfg(test)]
mod tests {
    use hmz_wire::harness::{Counting, Predicted};

    use serde_json::json;

    use super::*;
    use crate::run::drivers::{Drivers as _, Machines};
    use crate::run::holding::reach;
    use crate::run::specs::EnvSpec;

    fn installs(places: &Places, name: &str) {
        let at = places.data.join("harnessdrivers").join(name);
        std::fs::create_dir_all(&at).unwrap();
        let from = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/harness");
        for one in ["hmz.toml", "harness_driver.py"] {
            std::fs::copy(from.join(one), at.join(one)).unwrap();
        }
    }

    /// Puts the double of an env driver in the data directory, and says where.
    fn brings(places: &Places, name: &str) -> PathBuf {
        let at = places.data.join("envdrivers").join(name);
        std::fs::create_dir_all(&at).unwrap();
        let from = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/env");
        for one in std::fs::read_dir(from).unwrap().map(Result::unwrap) {
            std::fs::copy(one.path(), at.join(one.file_name())).unwrap();
        }
        at
    }

    fn asked(places: &Places) -> Asked {
        let drivers = Drivers::own();
        Asked {
            envs: environments(places),
            harnesses: Harnesses::new(places.clone(), drivers.clone(), Means::default()),
            accounts: Arc::new(Accounts::over(places.clone(), drivers)),
        }
    }

    fn check(model: &str, probe: bool) -> Check {
        Check {
            role: "coder".to_owned(),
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
        }
    }

    /// An agent is checked by the process of its harness driver.
    #[tokio::test]
    async fn an_agent_is_checked_by_its_driver() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        installs(&places, "double");
        let checks = asked(&places);
        let said = checks.agent(check("m", false)).await.unwrap();
        assert_eq!(
            (said.counting, &*said.uncounted),
            (Counting::Accounted, "exact")
        );
        assert_eq!(said.unheld, "It was not asked.");
        let held = said.prediction.unwrap();
        assert_eq!((held.holder, &*held.why), (Predicted::Refused, "read-only"));
        assert_eq!(checks.agent(check("m", true)).await.unwrap().unheld, "");
        let why = checks.agent(check("gone", false)).await.unwrap_err();
        assert_eq!(why.kind, "HarnessUnrecoverable");
        assert_eq!(why.message, "There is no model gone.");
        checks.harnesses.close().await;
    }

    /// REQ-DAEMON-016: the daemon asks a driver about its accounts, and checks an agent of it, in
    /// one process.
    #[tokio::test]
    async fn accounts_and_checks_ask_one_process() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        installs(&app.places, "double");
        let accounts = app.part::<Accounts>();
        let known = accounts.known();
        let double = known.named("double").unwrap();
        let told = accounts.drivers.tell(double).await.unwrap();
        assert!(told.info.is_some());
        let grounds = checking(&app, root.path());
        grounds.checks.agent(check("m", false)).await.unwrap();
        let at = app.places.data.join("harnessdrivers/double/heard.jsonl");
        let heard = std::fs::read_to_string(at).unwrap();
        for method in ["driver.hello", "driver.info", "agent.check"] {
            let count = heard.matches(&format!("\"{method}\"")).count();
            assert_eq!(count, 1, "{method}");
        }
    }

    /// The driver of an agent a start names has loaded what it checks one with before the start asks.
    /// One that is wrong is told of then.
    #[tokio::test]
    async fn the_driver_of_a_start_is_asked_ahead_of_it() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        installs(&app.places, "double");
        let grounds = checking(&app, root.path());
        let said = json!({"agents": {"coder": "double/m:low", "other": "double/refused:low"}});
        grounds.wakes(said.as_object().unwrap(), false).await;
        let at = app.places.data.join("harnessdrivers/double/heard.jsonl");
        let heard = std::fs::read_to_string(at).unwrap();
        assert_eq!(heard.matches("\"driver.hello\"").count(), 1);
        assert_eq!(heard.matches("\"agent.check\"").count(), 2);
        assert!(heard.contains("\"name\":\"other\""), "{heard}");
    }

    /// A driver installed again is asked again, and not the one it took the place of.
    #[tokio::test]
    async fn a_driver_installed_again_takes_the_place_of_the_one_asked() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let of = places.data.join("harnessdrivers");
        installs(&places, "double");
        let checks = asked(&places);
        for _ in 0..2 {
            checks.agent(check("m", false)).await.unwrap();
        }
        installs(&places, "next");
        std::fs::rename(of.join("double"), root.path().join("was")).unwrap();
        std::fs::rename(of.join("next"), of.join("double")).unwrap();
        checks.agent(check("m", false)).await.unwrap();
        let count = |at: &Path, method: &str| {
            let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap();
            heard.matches(&format!("\"{method}\"")).count()
        };
        let was = root.path().join("was");
        assert_eq!(count(&was, "driver.hello"), 1);
        assert_eq!(count(&was, "agent.check"), 2);
        assert_eq!(count(&of.join("double"), "agent.check"), 1);
        checks.harnesses.close().await;
    }

    /// REQ-DAEMON-016: an agent whose driver of the user's will not load is checked, and bound to a
    /// role, by the next of its id.
    #[tokio::test]
    async fn a_driver_that_will_not_load_is_passed_over() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        installs(&places, "double");
        let mine = places.data.join("harnessdrivers/double");
        let theirs = places.data.join("flowverses/theirs");
        std::fs::create_dir_all(theirs.join("harnessdrivers")).unwrap();
        std::fs::write(
            theirs.join("hmz.toml"),
            "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n",
        )
        .unwrap();
        std::fs::rename(&mine, theirs.join("harnessdrivers/double")).unwrap();
        installs(&places, "double");
        std::fs::write(mine.join("harness_driver.py"), "raise SystemExit(3)\n").unwrap();
        let manifest = std::fs::read_to_string(mine.join("hmz.toml")).unwrap();
        let less = manifest.replace("\"steering\", ", "");
        assert_ne!(less, manifest);
        std::fs::write(mine.join("hmz.toml"), less).unwrap();
        let checks = asked(&places);
        checks.agent(check("m", false)).await.unwrap();
        let known = Installed {
            places,
            workspace: root.path().to_owned(),
            harnesses: checks.harnesses.clone(),
        };
        let nearest = known.harness("dbl").unwrap().unwrap();
        assert!(!nearest.capabilities.contains("SteeringAgentMixin"));
        let driven = known.driven(nearest).await;
        assert!(driven.capabilities.contains("SteeringAgentMixin"));
        checks.harnesses.close().await;
    }

    /// An env driver installed again is asked again, and not the one it took the place of.
    #[tokio::test]
    async fn an_env_driver_installed_again_takes_the_place_of_the_one_asked() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        let of = app.places.data.join("envdrivers");
        brings(&app.places, "double");
        let checking = app.part::<Checking>();
        let first = checking.envs(&app.places);
        assert!(Arc::ptr_eq(&first, &checking.envs(&app.places)));
        brings(&app.places, "next");
        std::fs::rename(of.join("double"), root.path().join("was")).unwrap();
        std::fs::rename(of.join("next"), of.join("double")).unwrap();
        let next = checking.envs(&app.places);
        assert!(!Arc::ptr_eq(&first, &next));
        assert!(Arc::ptr_eq(&next, &checking.envs(&app.places)));
    }

    /// Whether what an environment is put on can fence is asked of its driver before anything is
    /// brought up, by the daemon and by the process that runs the epic alike.
    #[tokio::test]
    async fn an_env_driver_is_asked_whether_its_machines_can_fence() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let double = brings(&places, "double");
        let machines = Machines::of(&json!({"runtimes": {"double": {
            "none": {"unfenced": true}, "all": {"unfenced": false}, "silent": {},
        }}}));
        let role = json!({"name": "far", "required": true, "local": false, "capabilities": []});
        let spec = json!({
            "ref": "a:b", "name": "a", "description": "", "hidden": false, "resumable": false,
            "at": "/x", "params": {}, "agents": [], "envs": [role], "pools": [],
        });
        let spec = serde_json::from_value(spec).unwrap();
        let app = DaemonApp::new(places.clone());
        let work = root.path();
        let (shelf, envs) = (Shelf::new(&places, Drivers::own()), environments(&places));
        let harnesses = Harnesses::new(places.clone(), Drivers::own(), shelf.means());
        let runs = grounds(&shelf, work, &harnesses, envs.clone());
        for of in [checking(&app, work), runs] {
            for (name, fenceless, anywhere) in [
                ("none", true, false),
                ("all", false, false),
                ("silent", false, true),
            ] {
                let env = EnvSpec {
                    role: "far".to_owned(),
                    driver: "double".to_owned(),
                    provider: name.to_owned(),
                    workdir: "/work".to_owned(),
                };
                let there = of.drivers.envs();
                let found = reach(work, &spec, &[env], &there, &machines, &*of.checks).await;
                assert!(found.elsewhere);
                assert_eq!(found.fenceless, fenceless, "{name}");
                assert_eq!(found.dirs.contains(&"/".to_owned()), anywhere, "{name}");
            }
        }
        let heard = std::fs::read_to_string(double.join("heard.jsonl")).unwrap();
        assert!(
            heard.contains("env.unfenced") && !heard.contains("env.open"),
            "{heard}"
        );
        envs.close().await;
    }
}
