//! Which release of hmz is the newest, kept for this machine a day at a time.

use std::str::FromStr;
use std::sync::{Arc, OnceLock};
use std::time::Duration;

use hmz_wire::pyjson;
use pep440_rs::Version;
use serde_json::json;
use tokio::sync::watch;

use super::source::{Answer, Reading, named};
use super::{fresh, loose};
use crate::api::{DaemonApp, Part};
use crate::places::{Places, atomic_write};
use crate::seam::reach::{Clock, SystemClock};

/// What PyPI says of the package: its `info.version` is the newest release that is no
/// pre-release.
const SOURCE: &str = "https://pypi.org/pypi/hmz/json";
/// The setting that names another source, or turns the asking off.
const SETTING: &str = "releases";
/// How long the one hello that asks for it to be learned first waits.
const LEARNING: Duration = Duration::from_secs(5);

const READING: Reading = Reading {
    patience: Duration::from_secs(10),
    most: 16 << 20,
    plain: false,
};

/// The newest release, as this machine last learned it.
#[derive(Clone)]
pub struct Releases {
    places: Places,
    clock: Arc<dyn Clock>,
    reading: Reading,
    /// The release this daemon is of.
    running: &'static str,
    /// Set by the one asking a hello waited for, and true once that is over.
    learning: Arc<OnceLock<watch::Receiver<bool>>>,
}

impl Part for Releases {
    fn new(app: &DaemonApp) -> Self {
        let clock = Arc::new(SystemClock);
        let running = env!("CARGO_PKG_VERSION");
        Self::of(app.places.clone(), clock, READING, running)
    }
}

impl Releases {
    fn of(places: Places, clock: Arc<dyn Clock>, reading: Reading, running: &'static str) -> Self {
        Self {
            places,
            clock,
            reading,
            running,
            learning: Arc::default(),
        }
    }

    /// The newest release kept here, or None where none ever was.
    pub fn latest(&self) -> Option<String> {
        let said = loose::read(&std::fs::read(self.places.releases_json()).ok()?)?;
        let latest = said.get("latest")?.as_str()?;
        (!latest.is_empty()).then(|| latest.to_owned())
    }

    /// The newest release where it is newer than this one, or "". `learning`: where none was ever
    /// learned it is asked for first, once for the life of this daemon.
    pub async fn newer(&self, learning: bool) -> String {
        if learning && self.latest().is_none() {
            self.learns().await;
        }
        let latest = self.latest().unwrap_or_default();
        if is_newer(&latest, self.running) {
            latest
        } else {
            String::new()
        }
    }

    async fn learns(&self) {
        let asking = self.learning.get_or_init(|| {
            let (over, asking) = watch::channel(false);
            let releases = self.clone();
            tokio::spawn(async move {
                releases.refresh().await;
                let _ = over.send(true);
            });
            asking
        });
        let mut asking = asking.clone();
        tokio::select! {
            _ = asking.wait_for(|over| *over) => {}
            () = self.clock.sleep(LEARNING) => {}
        }
    }

    /// Asks which is the newest, where what is kept is a day old or missing.
    pub async fn refresh(&self) {
        if !fresh(&self.places.releases_json(), self.clock.wall()) {
            self.fetched().await;
        }
    }

    /// Asks which is the newest now, and keeps it. None, and nothing kept, where asking is turned
    /// off, or is not answered with a release.
    pub async fn fetched(&self) -> Option<String> {
        let source = named(&self.places, SETTING, SOURCE)?;
        let Ok(Answer::Said(said, _)) = self.reading.read(&source, "").await else {
            return None;
        };
        let said = loose::read(&said)?;
        let latest = said.get("info")?.get("version")?.as_str()?.to_owned();
        Version::from_str(&latest).ok()?;
        let kept = pyjson::dumps(&json!({"latest": latest}), pyjson::Style::DEFAULT);
        let _ = atomic_write(&self.places.releases_json(), kept.as_bytes(), 0o600);
        Some(latest)
    }
}

/// Whether a release is newer than the one running. A source tree says `0.0.0`, and is behind
/// none.
fn is_newer(latest: &str, running: &str) -> bool {
    let read = |said: &str| Version::from_str(said).ok();
    running != "0.0.0"
        && matches!((read(latest), read(running)), (Some(latest), Some(running)) if latest > running)
}

#[cfg(test)]
mod tests;
