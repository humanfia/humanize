//! Flows and drivers installed, listed, fetched and removed, and the flowverses they come from.
//!
//! [`Catalog`] is what there is for one workspace. What a flowverse holds to be run is
//! [`Catalog::flows_of`] and [`Catalog::offers`], in the order of [`Catalog::flowverses`]; where a
//! bare name is looked for is [`Catalog::nearest`]; where an installed flow is, is
//! [`Catalog::within`], and one beside another [`Catalog::beside`]. The skills a flow brings are
//! [`Catalog::skills`]. A repository a flow names is had by [`git::pinned`] under
//! [`Catalog::pins`], and a directory or an archive is opened by [`archive::opened`].
//!
//! All of it waits on disks, and some of it on repositories: it is called where that may block.

pub mod archive;
pub mod digest;
pub mod download;
pub mod git;
pub mod held;
pub mod host;
pub mod index;
pub mod installing;
pub mod manifest;
pub mod names;
pub mod placing;
pub mod program;
pub mod scan;
pub mod skills;
pub mod source;
pub mod verses;

use std::path::PathBuf;

use tokio_util::sync::CancellationToken;

use crate::places::Places;

/// The flows and flowverses of this machine, with those a workspace adds.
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

#[cfg(test)]
mod tests;
