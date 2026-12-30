//! What each driver says it is, asked once for whoever wants to know.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use crate::wire::harness::{DriverInfo, ErrorKind, method};
use serde_json::json;
use tokio::sync::{SemaphorePermit, watch};
use tokio::time::Instant;

use super::files::{self, Files, stamp, written};
use super::{Drivers, IDLE, PREPARING, Stamp, calls};
use crate::plugins::DiscoveredPlugin;
use crate::seam::Failure;
use crate::session::lock;

/// How long whoever asks what a driver is waits for it to say so.
pub(super) const DESCRIBING: Duration = Duration::from_secs(60);
/// How long one that could not say what it is is not asked again.
const FAILED: Duration = Duration::from_secs(10);
/// A file written as its driver was asked this many times in a row is taken for the driver's own.
const SEVERAL: usize = 3;
/// How long an answer is kept at the most that took any file for the driver's own: it may be of
/// somebody who works on it after all, and the answer of what that was before.
pub(super) const LATER: Duration = Duration::from_secs(600);

/// The files of a package that were written as its driver was asked, by the driver or whoever works
/// on it, each with how many times in a row it was. Those taken away are one, under no path: a
/// driver that keeps the last few logs of its own takes another away each time.
pub(super) type Written = HashMap<PathBuf, usize>;

/// What a file is counted by in [`Written`].
fn counted(at: &Path, is_there: bool) -> &Path {
    if is_there { at } else { Path::new("") }
}

type Said = Result<Arc<DriverInfo>, Failure>;

/// What came of asking one, and when.
pub(super) struct Answer {
    at: Instant,
    /// What its package was as it was asked, and as it was answered what its driver is taken to
    /// have written meanwhile.
    pub of: Files,
    pub written: Written,
    pub said: Said,
}

impl Answer {
    /// The answer of one asked as its package, at `root`, was of `files`. What was written there
    /// as it was asked may be an edit, or the driver's own doing. What was written as it was asked
    /// `before` too is taken for that, or a driver that writes as it starts would be asked for ever,
    /// but is looked at from here on: it may be whoever works on it who wrote it both times. See
    /// [`Self::holds`] for one that writes on.
    pub fn now(
        root: &Path,
        mut files: Files,
        said: Result<DriverInfo, Failure>,
        before: &Written,
    ) -> Self {
        let now = files::files(root);
        let mut counts = Written::new();
        for at in written(&files, &now) {
            let by = counted(&at, now.contains_key(&at));
            let times = before.get(by).map_or(1, |before| before + 1);
            counts.insert(by.to_owned(), times);
            match (files.get_mut(&at), now.get(&at)) {
                _ if times == 1 => {}
                (Some(was), Some(now)) => *was = *now,
                (Some(_), None) => drop(files.remove(&at)),
                // One that was not there as it was asked is its driver's own.
                (None, _) => {}
            }
        }
        Self {
            at: Instant::now(),
            of: files,
            written: counts,
            said: said.map(Arc::new),
        }
    }

    /// Whether nothing of what the package was asked as was edited since. A file that was not there
    /// then is its driver's own, or one an edited file brought; and so is one that its driver seems
    /// to write whenever it is asked. One that took any for that holds no longer than [`LATER`].
    pub fn holds(&self) -> bool {
        if self.written.values().any(|times| *times > 1) && self.at.elapsed() >= LATER {
            return false;
        }
        self.of.iter().all(|(at, was)| {
            let now = stamp(at);
            let times = self.written.get(counted(at, now.is_some()));
            now == Some(*was) || times.is_some_and(|times| *times >= SEVERAL)
        })
    }

    /// Whether it failed long enough ago to ask again.
    pub fn is_over(&self) -> bool {
        self.said.is_err() && self.at.elapsed() >= FAILED
    }
}

/// What a driver was asked it is, answered or not yet.
pub(super) struct Telling {
    of: Stamp,
    said: watch::Receiver<Option<Answer>>,
    /// Whether its turn to be loaded came.
    begun: watch::Receiver<bool>,
    /// Who waits for it, each with a receiver of this.
    asked: Asked,
}

type Asked = Arc<watch::Sender<()>>;

impl Telling {
    /// Whether it is no answer any more: another package is there, or it failed a while ago.
    fn is_over(&self, now: Stamp) -> bool {
        let failed = match &*self.said.borrow() {
            Some(answer) => answer.is_over(),
            None => self.said.has_changed().is_err(),
        };
        self.of != now || failed
    }

    /// Whether it said what it is as a package that was edited since, which is not looked at again
    /// at once: a driver may write a file of its own there each time its process ends.
    fn is_outdated(&self) -> bool {
        matches!(
            &*self.said.borrow(),
            Some(answer) if answer.said.is_ok() && answer.at.elapsed() >= IDLE && !answer.holds()
        )
    }

    /// Whether it was answered, and by a package that is as it was.
    pub fn is_as_asked(&self) -> bool {
        matches!(&*self.said.borrow(), Some(answer) if answer.holds())
    }

    /// What was written in its package as it was asked, once it was answered.
    pub fn written(&self) -> Option<Written> {
        self.said.borrow().as_ref().map(|one| one.written.clone())
    }

    /// What it says, whether its turn came, and what whoever waits for it holds.
    fn shared(&self) -> Shared {
        let said = self.said.clone();
        (said, self.begun.clone(), self.asked.subscribe())
    }
}

type Shared = (
    watch::Receiver<Option<Answer>>,
    watch::Receiver<bool>,
    watch::Receiver<()>,
);

impl Drivers {
    /// What a driver says it is, its `driver.info`, kept until its package changes. Where no process
    /// of it runs, that is so of any of its files: the next process is of what they are then. None for
    /// one that is not ready to say in 60 s from when its turn to be loaded came: it is let get ready,
    /// and whoever asks meanwhile waits for the same answer.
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
        // Once they are closed no other process is started, and what was said is all there is.
        let runs = self.0.over.is_cancelled() || self.runs(&plugin.root);
        let (mut said, mut begun, _asking) = {
            let mut told = lock(&self.0.told);
            let kept = told
                .get(&plugin.root)
                .filter(|one| !one.is_over(now) && (runs || !one.is_outdated()));
            match kept {
                Some(kept) => kept.shared(),
                None => {
                    let before = told.get(&plugin.root).and_then(Telling::written);
                    let telling = self.tells(plugin, now, patience, before.unwrap_or_default());
                    let shared = telling.shared();
                    told.insert(plugin.root.clone(), telling);
                    shared
                }
            }
        };
        // Waiting behind others is no fault of its own. One given up before says so below.
        let _ = begun.wait_for(|begun| *begun).await;
        let answer = tokio::time::timeout(patience, said.wait_for(Option::is_some)).await;
        match answer {
            Ok(Ok(answer)) => {
                let answer = answer.as_ref().expect("waited for");
                answer.said.clone().map(Some)
            }
            Ok(Err(_)) => {
                let why = format!("asking the driver {} was given up", plugin.manifest.id);
                Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
            }
            Err(_) => Ok(None),
        }
    }

    /// Has a driver say what it is, however long it takes to get ready for that. One that has not
    /// said hello by the time nobody waits for it any more is ended. `before` is what was written in
    /// its package the last time.
    fn tells(
        &self,
        plugin: &DiscoveredPlugin,
        now: Stamp,
        patience: Duration,
        before: Written,
    ) -> Telling {
        let (tells, said) = watch::channel(None);
        let (begins, begun) = watch::channel(false);
        let telling = Telling {
            of: now,
            said,
            begun,
            asked: Asked::default(),
        };
        let files = files::files(&plugin.root);
        let (own, plugin, asked) = (self.clone(), plugin.clone(), telling.asked.clone());
        tokio::spawn(async move {
            let greeted = AtomicBool::new(false);
            let saying = async {
                let turn = own.0.loading.acquire().await.expect("never closed");
                begins.send_replace(true);
                let mut turn = Some(turn);
                let (said, lost) = own.asks(&plugin, patience, &mut turn, &greeted).await;
                if !lost {
                    return said;
                }
                // That a process died or was not started says nothing of its package yet.
                own.asks(&plugin, patience, &mut turn, &greeted).await.0
            };
            let mut saying = std::pin::pin!(saying);
            let said = loop {
                tokio::select! {
                    said = &mut saying => break said,
                    () = asked.closed(), if !greeted.load(Ordering::SeqCst) => {
                        // Whoever asks from now on finds it given up, and asks anew.
                        let _told = lock(&own.0.told);
                        if asked.receiver_count() == 0 && !greeted.load(Ordering::SeqCst) {
                            drop(tells);
                            return;
                        }
                    }
                }
            };
            tells.send_replace(Some(Answer::now(&plugin.root, files, said, &before)));
        });
        telling
    }

    /// Asks a driver what it is, `greeted` once it said hello, and whether it failed for its
    /// process and not for what it answered. One that takes longer than `patience`, as one that
    /// installs does, gives up its turn, and so keeps no other from being asked.
    async fn asks(
        &self,
        plugin: &DiscoveredPlugin,
        patience: Duration,
        turn: &mut Option<SemaphorePermit<'_>>,
        greeted: &AtomicBool,
    ) -> (Result<DriverInfo, Failure>, bool) {
        let process = match self.using_for(plugin, self.0.known).await {
            Ok(process) => process,
            Err(why) => return (Err(why), true),
        };
        greeted.store(true, Ordering::SeqCst);
        let (id, nothing) = (&plugin.manifest.id, json!({}));
        let asked = calls(&process, id, method::DRIVER_INFO, &nothing, PREPARING);
        let mut asked = std::pin::pin!(asked);
        let said = match tokio::time::timeout(patience, &mut asked).await {
            Ok(said) => said,
            Err(_) => {
                drop(turn.take());
                asked.await
            }
        };
        let lost = said.is_err() && process.is_closed();
        (said, lost)
    }

    /// Has a driver that could not say what it is asked again.
    pub fn retries(&self, root: &Path) {
        let mut told = lock(&self.0.told);
        let failed =
            |one: &Telling| matches!(&*one.said.borrow(), Some(answer) if answer.said.is_err());
        if told.get(root).is_some_and(failed) {
            told.remove(root);
        }
    }
}
