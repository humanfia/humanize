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
use crate::seam::Failure;

/// Each by where it is, which file it is, how long, and when it was last written: another where the
/// package was installed again, or edited where it is.
pub(super) type Files = Vec<(PathBuf, u64, u64, (i64, i64))>;

/// The files of the package in a directory, but for what Python makes of it as it runs.
pub(super) fn files(root: &Path) -> Files {
    let within = walkdir::WalkDir::new(root).sort_by_file_name().into_iter();
    let within = within.filter_entry(|one| one.file_name() != "__pycache__");
    let files = within
        .flatten()
        .filter(|one| !one.file_type().is_dir() || one.depth() == 0);
    let one = |one: walkdir::DirEntry| {
        // Of what a link in it leads to.
        let said = one.path().metadata().ok()?;
        let (size, when) = if said.is_dir() {
            (0, (0, 0))
        } else {
            (said.size(), (said.ctime(), said.ctime_nsec()))
        };
        Some((one.into_path(), said.ino(), size, when))
    };
    files.filter_map(one).collect()
}

impl Drivers {
    /// What the driver of a package says it is as the files of the package are now, `said` being
    /// what it says it is in the process everybody asks. One edited where it is since is asked in a
    /// process of its own: whoever uses the other goes on with it.
    pub async fn as_it_is(
        &self,
        plugin: &DiscoveredPlugin,
        said: Arc<DriverInfo>,
    ) -> Result<Arc<DriverInfo>, Failure> {
        let root = &plugin.root;
        if self.is_as_asked(root, &files(root)) {
            return Ok(said);
        }
        let mut edited = self.0.edited.lock().await;
        if let Some((then, answer)) = edited.get(root)
            && *then == files(root)
            && !answer.is_over()
        {
            return answer.said.clone();
        }
        let answer = Answer::now(self.asks_apart(plugin).await);
        let said = answer.said.clone();
        // As they are after it, what a driver keeps beside its program being no edit.
        edited.insert(root.clone(), (files(root), answer));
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
        said.unwrap_or_else(|_| {
            let why = unanswered(&plugin.manifest.id, method::DRIVER_INFO, DESCRIBING);
            Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
        })
    }
}
