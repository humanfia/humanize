//! The env drivers the daemon asks whether an epic may start on them.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::api::{DaemonApp, Part};
use crate::envs::Environments;
use crate::going::Going;
use crate::places::Places;
use crate::plugins::{Kind, discover_plugins};
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// The env drivers the daemon asks, which bring nothing up here, and which packages they are of.
pub struct Checking {
    held: Mutex<(Vec<Package>, Arc<Environments>)>,
    /// Those whose packages are others now, until their processes have ended.
    were: Going,
}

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

pub fn environments(places: &Places) -> Arc<Environments> {
    let owner = crate::wire::env::Owner {
        pid: std::process::id().into(),
        started: utc_stamp(),
        run: None,
    };
    Arc::new(Environments::new(places.clone(), owner, None))
}

impl Part for Checking {
    fn new(app: &DaemonApp) -> Self {
        let places = &app.places;
        Self {
            held: Mutex::new((packages(places), environments(places))),
            were: Going::default(),
        }
    }
}

impl Checking {
    /// The env drivers as they are installed now. Those there were end once nothing asks them.
    pub fn envs(&self, places: &Places) -> Arc<Environments> {
        let now = packages(places);
        let mut held = lock(&self.held);
        if held.0 != now {
            self.lets_go(std::mem::replace(&mut *held, (now, environments(places))).1);
        }
        held.1.clone()
    }

    fn lets_go(&self, was: Arc<Environments>) {
        let (ending, stopping) = (self.were.hold(), self.were.stopping());
        tokio::spawn(async move {
            let _ending = ending;
            while Arc::strong_count(&was) > 1 && !stopping.is_cancelled() {
                let a_while = tokio::time::sleep(Duration::from_secs(1));
                let _ = stopping.run_until_cancelled(a_while).await;
            }
            was.close().await;
        });
    }

    fn rests(&self, places: &Places) {
        let mut held = lock(&self.held);
        if !held.1.is_unused() {
            self.lets_go(std::mem::replace(&mut held.1, environments(places)));
        }
    }

    async fn closes(&self) {
        let now = lock(&self.held).1.clone();
        self.were.stops();
        tokio::join!(now.close(), self.were.ended());
    }
}

/// Has the processes of the env drivers the daemon checks epics against end. One asked anything
/// after is started anew.
pub fn rests(app: &DaemonApp) {
    app.part::<Checking>().rests(&app.places);
}

/// Whether every one that was let go of has ended.
pub fn have_ended(app: &DaemonApp) -> bool {
    app.part::<Checking>().were.over().is_some()
}

/// Ends the processes of the env drivers the daemon checks epics against, and waits for that.
pub async fn closes(app: &DaemonApp) {
    app.part::<Checking>().closes().await;
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::seam::reach::Envs as _;

    /// REQ-DAEMON-016: a daemon that stops waits for the env drivers it checked with, one another
    /// took the place of among them.
    #[tokio::test]
    async fn the_env_drivers_it_checked_with_are_waited_for() {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        let at = app.places.data.join("envdrivers/slow");
        let checking = app.part::<Checking>();
        let mut held = Vec::new();
        for (name, lasting) in [("was", 1.5), ("is", 0.5)] {
            let _ = std::fs::rename(&at, root.path().join("away"));
            std::fs::create_dir_all(&at).unwrap();
            let ended = root.path().join(name);
            let program = concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/tests/doubles/driver/driver.py"
            );
            let ended_at = ended.display();
            let script = format!("python3 {program}; sleep {lasting}; touch {ended_at}");
            let said = format!(
                "format = \"1\"\ntype = \"env-driver\"\nid = \"slow\"\nname = \"Slow\"\n\
                 [driver]\nhere-default = true\n[exec]\ncommand = {}\n",
                json!(["sh", "-c", script])
            );
            std::fs::write(at.join("hmz.toml"), said).unwrap();
            let envs = checking.envs(&app.places);
            // It says hello, and brings up nothing.
            assert!(envs.open("slow/x").await.is_err());
            held.push((envs, ended));
        }
        closes(&app).await;
        for (_, ended) in held {
            assert!(ended.exists(), "{}", ended.display());
        }
    }
}
