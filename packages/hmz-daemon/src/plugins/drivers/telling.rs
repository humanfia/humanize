//! What each driver says it is, asked once for whoever wants to know.

use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use hmz_wire::harness::{DriverInfo, ErrorKind, method};
use serde_json::json;
use tokio::sync::watch;
use tokio::time::Instant;

use super::files::{Files, files};
use super::{Drivers, PREPARING, Stamp};
use crate::plugins::DiscoveredPlugin;
use crate::seam::Failure;
use crate::session::lock;

/// How long whoever asks what a driver is waits for it to say so.
const DESCRIBING: Duration = Duration::from_secs(60);
/// How long one that could not say what it is is not asked again.
const FAILED: Duration = Duration::from_secs(10);

type Said = Result<Arc<DriverInfo>, Failure>;

/// What a driver was asked it is, answered or not yet.
pub(super) struct Telling {
    of: Stamp,
    /// Its files before it was asked.
    files: Files,
    said: watch::Receiver<Option<(Instant, Said)>>,
    /// Who waits for it, each with a receiver of this.
    asked: Asked,
}

type Asked = Arc<watch::Sender<()>>;

impl Telling {
    /// Whether it is no answer any more: another package is there, or it failed a while ago.
    fn is_over(&self, now: Stamp) -> bool {
        let failed = match &*self.said.borrow() {
            Some((at, said)) => said.is_err() && at.elapsed() >= FAILED,
            None => self.said.has_changed().is_err(),
        };
        self.of != now || failed
    }
}

impl Drivers {
    /// Has a package that was edited where it is, since it said what it is, asked anew: whoever
    /// goes by what its driver does as it is now asks for this first. Nobody else does, as a driver
    /// may keep files of its own beside its program.
    pub async fn renewed(&self, root: &Path) {
        let edited = |one: &Telling| one.files != files(root);
        if lock(&self.0.told).get(root).is_some_and(edited) {
            self.forget(root).await;
        }
    }

    /// What a driver says it is, its `driver.info`, kept until its package changes. None for one
    /// that is not ready to say: it is let get ready, and whoever asks meanwhile waits for the same
    /// answer.
    pub async fn info(
        &self,
        plugin: &DiscoveredPlugin,
    ) -> Result<Option<Arc<DriverInfo>>, Failure> {
        self.info_within(plugin, DESCRIBING).await
    }

    pub(super) async fn info_within(
        &self,
        plugin: &DiscoveredPlugin,
        patience: Duration,
    ) -> Result<Option<Arc<DriverInfo>>, Failure> {
        let now = Stamp::of(&plugin.root);
        let (mut said, _asking) = {
            let mut told = lock(&self.0.told);
            let kept = told.get(&plugin.root).filter(|one| !one.is_over(now));
            match kept {
                Some(kept) => (kept.said.clone(), kept.asked.subscribe()),
                None => {
                    let files = files(&plugin.root);
                    let asked = Asked::default();
                    let asking = asked.subscribe();
                    let said = self.tells(plugin.clone(), patience, asked.clone());
                    let telling = Telling {
                        of: now,
                        files,
                        said: said.clone(),
                        asked,
                    };
                    told.insert(plugin.root.clone(), telling);
                    (said, asking)
                }
            }
        };
        let answer = tokio::time::timeout(patience, said.wait_for(Option::is_some)).await;
        match answer {
            Ok(Ok(answer)) => {
                let (_, said) = answer.as_ref().expect("waited for");
                said.clone().map(Some)
            }
            Ok(Err(_)) => {
                let why = format!("asking the driver {} was given up", plugin.manifest.id);
                Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
            }
            Err(_) => Ok(None),
        }
    }

    /// Has a driver say what it is, however long it takes to get ready for that. One that has not
    /// said hello by the time nobody waits for it any more is ended.
    fn tells(
        &self,
        plugin: DiscoveredPlugin,
        patience: Duration,
        asked: Asked,
    ) -> watch::Receiver<Option<(Instant, Said)>> {
        let (tells, said) = watch::channel(None);
        let own = self.clone();
        tokio::spawn(async move {
            let starts = async {
                let turn = own.0.loading.acquire().await.expect("never closed");
                (turn, own.using(&plugin).await)
            };
            let mut starts = std::pin::pin!(starts);
            let (turn, started) = loop {
                tokio::select! {
                    started = &mut starts => break started,
                    () = asked.closed() => {
                        // Whoever asks from now on finds it given up, and asks anew.
                        let _told = lock(&own.0.told);
                        if asked.receiver_count() == 0 {
                            drop(tells);
                            return;
                        }
                    }
                }
            };
            let _started = match started {
                Ok(started) => started,
                Err(why) => {
                    tells.send_replace(Some((Instant::now(), Err(why))));
                    return;
                }
            };
            let nothing = json!({});
            let asked = own.call(&plugin, method::DRIVER_INFO, &nothing, PREPARING);
            let mut asked = std::pin::pin!(asked);
            let answer = match tokio::time::timeout(patience, &mut asked).await {
                Ok(answer) => answer,
                Err(_) => {
                    // One that installs for long keeps no other from being asked.
                    drop(turn);
                    asked.await
                }
            };
            tells.send_replace(Some((Instant::now(), answer.map(Arc::new))));
        });
        said
    }

    /// Has a driver that could not say what it is asked again.
    pub fn retries(&self, root: &Path) {
        let mut told = lock(&self.0.told);
        let failed = |one: &Telling| matches!(&*one.said.borrow(), Some((_, Err(_))));
        if told.get(root).is_some_and(failed) {
            told.remove(root);
        }
    }
}
