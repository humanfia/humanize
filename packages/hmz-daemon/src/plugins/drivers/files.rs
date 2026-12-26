//! The files a package is of, as they stand.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use hmz_wire::harness::{DriverInfo, ErrorKind, method};
use serde_json::json;

use super::telling::{Answer, DESCRIBING};
use super::{Drivers, unanswered};
use crate::harness::Driving;
use crate::plugins::DiscoveredPlugin;
use crate::plugins::driven::agrees;
use crate::seam::Failure;
use crate::session::lock;

/// Each by where it is, which file it is, how long, and when it was last written: another where the
/// package was installed again, or edited where it is.
pub(super) type Files = Vec<(PathBuf, FileStamp)>;
type FileStamp = (u64, u64, (i64, i64));

/// How a file stands, or what a link leads to; None where nothing is there.
fn stamp(at: &Path) -> Option<FileStamp> {
    let said = at.metadata().ok()?;
    Some(if said.is_dir() {
        (said.ino(), 0, (0, 0))
    } else {
        (said.ino(), said.size(), (said.ctime(), said.ctime_nsec()))
    })
}

/// The files of a package, taken before its driver was asked, but for what that wrote beside its
/// program meanwhile. The program itself no driver writes: that was edited as it was asked.
pub(super) fn shipped(plugin: &DiscoveredPlugin, files: Files) -> Files {
    let command = plugin.manifest.exec.iter().flat_map(|exec| &exec.command);
    let command: Vec<PathBuf> = command.map(|one| plugin.root.join(one)).collect();
    let is_program = |at: &PathBuf| at.extension() == Some("py".as_ref()) || command.contains(at);
    let kept = files
        .into_iter()
        .filter(|(at, was)| is_program(at) || stamp(at) == Some(*was));
    kept.collect()
}

/// Whether nothing of what a package was asked as was edited since. A file that was not there then
/// is its driver's own, or one an edited file brought.
fn are_so(files: &Files) -> bool {
    files.iter().all(|(at, was)| stamp(at) == Some(*was))
}

/// The files of the package in a directory, but for what Python makes of it as it runs.
pub(super) fn files(root: &Path) -> Files {
    let within = walkdir::WalkDir::new(root).sort_by_file_name().into_iter();
    let within = within.filter_entry(|one| one.file_name() != "__pycache__");
    let files = within
        .flatten()
        .filter(|one| !one.file_type().is_dir() || one.depth() == 0);
    let one = |one: walkdir::DirEntry| stamp(one.path()).map(|now| (one.into_path(), now));
    files.filter_map(one).collect()
}

impl Drivers {
    fn is_as_asked(&self, root: &Path) -> bool {
        let told = lock(&self.0.told);
        told.get(root).is_some_and(|one| one.is_as_asked(are_so))
    }

    /// What the driver of a package says it is as the files of the package are now, `said` being
    /// what it says it is in the process everybody asks. One edited where it is since is asked in a
    /// process of its own: whoever uses the other goes on with it.
    pub async fn as_it_is(
        &self,
        plugin: &DiscoveredPlugin,
        said: Arc<DriverInfo>,
    ) -> Result<Arc<DriverInfo>, Failure> {
        let root = &plugin.root;
        if self.is_as_asked(root) {
            return Ok(said);
        }
        let mut edited = self.0.edited.lock().await;
        if let Some(answer) = edited.get(root)
            && are_so(&answer.of)
            && !answer.is_over()
        {
            return answer.said.clone();
        }
        let of = files(root);
        let mut said = self.asks_apart(plugin).await;
        if said.is_err() {
            // That a process died once says nothing of the edit.
            said = self.asks_apart(plugin).await;
        }
        let answer = Answer::now(plugin, of, said);
        let said = answer.said.clone();
        edited.insert(root.clone(), answer);
        said
    }

    /// Asks a driver what it is in a process of its own.
    async fn asks_apart(&self, plugin: &DiscoveredPlugin) -> Result<DriverInfo, Failure> {
        let process = Driving::start(plugin, &self.0.owner).await?;
        let nothing = json!({});
        let asked = async {
            let mut asked = process.ask(method::DRIVER_INFO, &nothing).await?;
            process.answer(&mut asked).await
        };
        let said = tokio::time::timeout(DESCRIBING, asked).await;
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
