//! Drivers installed, listed, fetched and removed; what a catalogue lists; the skills a flow's
//! roles name.
//!
//! [`Catalog`] is what there is for one workspace. What a catalogue lists is read by [`listing`].
//! The skills a flow brings are [`Catalog::skills`]. A repository a driver or a skill names is had
//! by [`git::pinned`], and a directory or an archive is opened by [`archive::opened`].
//!
//! All of it waits on disks, and some of it on repositories: it is called where that may block.

pub mod archive;
pub mod digest;
pub mod download;
pub mod git;
pub mod host;
pub mod installing;
pub mod listing;
pub mod manifest;
pub mod names;
pub mod placing;
pub mod program;
pub mod scan;
pub mod skills;
pub mod source;

use std::path::PathBuf;

use tokio_util::sync::CancellationToken;

use crate::places::Places;

/// The drivers of this machine, with those a workspace adds.
#[derive(Debug, Clone)]
pub struct Catalog {
    pub places: Places,
    pub workspace: PathBuf,
}

impl Catalog {
    /// That of a workspace, or of this machine alone: which is that of its home directory.
    pub fn new(places: &Places, workspace: Option<PathBuf>) -> Self {
        Self {
            places: places.clone(),
            workspace: workspace.or_else(crate::places::home).unwrap_or_default(),
        }
    }

    /// Where the checkouts of repositories drivers are installed out of are kept.
    pub fn pins(&self) -> PathBuf {
        self.places.machine.join("pinned")
    }
}

/// Does what waits for a disk, a program or a host off the threads that serve, for a call: what it
/// waits for is given up once `cancelled` is.
pub async fn offloaded<T: Send + 'static>(
    cancelled: &CancellationToken,
    does: impl FnOnce() -> Result<T, String> + Send + 'static,
) -> Result<T, String> {
    let cancelled = cancelled.clone();
    let done = tokio::task::spawn_blocking(|| program::during(cancelled, does)).await;
    done.unwrap_or_else(|gone| Err(gone.to_string()))
}
