//! The files a package is of, as they stand.

use std::collections::{HashMap, HashSet};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::harness::{DriverInfo, ErrorKind, method};
use serde_json::json;

use super::telling::{Answer, DESCRIBING, Telling};
use super::{Drivers, Stamp, unanswered};
use crate::catalog::manifest::FILE;
use crate::harness::Driving;
use crate::plugins::DiscoveredPlugin;
use crate::plugins::driven::agrees;
use crate::seam::Failure;
use crate::session::lock;
use crate::walking::walk;

/// Each by where it is, which file it is, how long, and when it was last written: another where the
/// package was installed again, or edited where it is.
pub(crate) type Files = HashMap<PathBuf, FileStamp>;
type FileStamp = (u64, u64, (i64, i64));

/// How a file stands, or what a link leads to; None where nothing is there.
pub(crate) fn stamp(at: &Path) -> Option<FileStamp> {
    let said = at.metadata().ok()?;
    Some(if said.is_dir() {
        (said.ino(), 0, (0, 0))
    } else {
        (said.ino(), said.size(), (said.ctime(), said.ctime_nsec()))
    })
}

/// The files of a package that were written, made or taken away as it went from `was` to `now`.
pub(super) fn written(was: &Files, now: &Files) -> HashSet<PathBuf> {
    let differs = |at: &&PathBuf| was.get(*at) != now.get(*at);
    was.keys()
        .chain(now.keys())
        .filter(differs)
        .cloned()
        .collect()
}

/// The files of the package in a directory, but for what Python makes of it as it runs, and for its
/// manifest: one of another manifest is another package, which a [`Stamp`](super::Stamp) tells.
pub(crate) fn files(root: &Path) -> Files {
    let within = walk(root).into_iter();
    let within = within.filter_entry(|one| one.file_name() != "__pycache__");
    let manifest = root.join(FILE);
    let files = within
        .flatten()
        .filter(|one| !one.file_type().is_dir() || one.depth() == 0)
        .filter(|one| one.path() != manifest);
    let one = |one: walkdir::DirEntry| stamp(one.path()).map(|now| (one.into_path(), now));
    files.filter_map(one).collect()
}

/// Has what reads the files of a package done on a thread that may wait for the disk.
async fn reads<T: Send + 'static>(does: impl FnOnce() -> T + Send + 'static) -> Result<T, Failure> {
    let done = tokio::task::spawn_blocking(does).await;
    done.map_err(|why| Failure::new(ErrorKind::Cancelled.as_str(), why.to_string()))
}

impl Drivers {
    fn is_as_asked(&self, root: &Path) -> bool {
        let told = lock(&self.0.told);
        told.get(root).is_some_and(|one| one.is_as_asked())
    }

    /// What the driver of a package says it is as the files of the package are now, `said` being
    /// what it says it is in the process everybody asks. One edited where it is since is asked in a
    /// process of its own: whoever uses the other goes on with it. Whoever asks of the same one
    /// meanwhile waits for that answer, and nobody who asks of another does.
    pub async fn as_it_is(
        &self,
        plugin: &DiscoveredPlugin,
        said: Arc<DriverInfo>,
    ) -> Result<Arc<DriverInfo>, Failure> {
        let root = &plugin.root;
        if self.is_as_asked(root) {
            return Ok(said);
        }
        let edited = lock(&self.0.edited)
            .entry(root.clone())
            .or_default()
            .clone();
        let mut edited = edited.lock().await;
        // As the package is now: what is not of its files, as its manifest, only that says.
        let now = Stamp::of(root);
        if let Some((of, answer)) = &*edited
            && *of == now
            && !answer.is_over()
        {
            let kept = answer.clone();
            if reads(move || kept.holds()).await? {
                return answer.said.clone();
            }
        }
        let at = root.clone();
        let of = reads(move || files(&at)).await?;
        let mut said = self.asks_apart(plugin).await;
        if said.is_err() {
            // That a process died once says nothing of the edit.
            said = self.asks_apart(plugin).await;
        }
        let told = || lock(&self.0.told).get(root).and_then(Telling::written);
        let before = edited.as_ref().map(|(_, one)| one.written.clone());
        let before = before.or_else(told).unwrap_or_default();
        let at = root.clone();
        let answer = reads(move || Answer::now(&at, of, said, &before)).await?;
        let said = answer.said.clone();
        *edited = Some((now, Arc::new(answer)));
        said
    }

    /// Asks a driver what it is in a process of its own, one of those loaded at once.
    async fn asks_apart(&self, plugin: &DiscoveredPlugin) -> Result<DriverInfo, Failure> {
        let turn = self.0.loading.acquire().await.expect("never closed");
        let follows = |process| self.0.follows(process);
        let process = Driving::start(&self.0.places, plugin, &self.0.owner, follows).await?;
        let nothing = json!({});
        let asked = async {
            let mut asked = process.ask(method::DRIVER_INFO, &nothing).await?;
            process.answer(&mut asked).await
        };
        let said = tokio::time::timeout(DESCRIBING, asked).await;
        // One that takes long to end keeps no other from being asked.
        drop(turn);
        process.close().await;
        let info = said.unwrap_or_else(|_| {
            let why = unanswered(&plugin.manifest.id, method::DRIVER_INFO, DESCRIBING);
            Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
        })?;
        let refused = |why| Failure::new(ErrorKind::HarnessUnrecoverable.as_str(), why);
        agrees(&plugin.manifest, &info).map_err(refused)?;
        Ok(info)
    }
}
