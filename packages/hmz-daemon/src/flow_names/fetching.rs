//! The repositories flows are named in, each fetched once at each commit, by the catalog's git: a
//! flow installed from a repository and one named by it have one checkout between them.

use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

use tokio_util::sync::CancellationToken;

use super::naming::plain;
use crate::catalog::{git, offloaded};
use crate::epic::whole;
use crate::places::{Places, make_private_dir};
use crate::seam::Failure;

/// The checkouts of this machine, by repository and commit.
pub struct Pins {
    machine: PathBuf,
}

impl Pins {
    pub fn new(places: &Places) -> Self {
        Self {
            machine: places.machine.clone(),
        }
    }

    /// A checkout of a repository at the commit a rev stands at now, cloned if it is not here.
    pub async fn pinned(
        &self,
        named: git::Named,
        url: &str,
        rev: Option<&str>,
    ) -> Result<PathBuf, Failure> {
        let not_fetched = |why: io::Error| {
            let at = rev.map_or_else(String::new, |rev| format!("@{rev}"));
            Failure::new(
                "FlowNotFound",
                format!("{}{at} could not be fetched: {why}", plain(url)),
            )
        };
        // Given to git beside its options, and no branch or tag starts so.
        if rev.is_some_and(|rev| rev.starts_with('-')) {
            return Err(not_fetched(io::Error::other("there is no such ref")));
        }
        owned(&self.machine).map_err(not_fetched)?;
        let (under, url) = (self.machine.join("pinned"), url.to_owned());
        let rev = rev.map(str::to_owned);
        // One that is let go of is given up.
        let given_up = CancellationToken::new();
        let _held = given_up.clone().drop_guard();
        offloaded(&given_up, move || {
            git::pinned(named, &under, &url, rev.as_deref())
        })
        .await
        .map_err(|why| Failure::new("FlowNotFound", why))
    }
}

/// Refuses a directory for this machine that is not a directory only this user can write, making
/// it where there is none: in a temporary directory everybody shares, one is somebody else's way
/// of handing this user a checkout to trust.
fn owned(machine: &Path) -> io::Result<()> {
    if !machine.exists()
        && let Err(why) = make_private_dir(machine)
    {
        match why.downcast_ref::<io::Error>() {
            // Something is there that is no directory: a link that leads nowhere, say.
            Some(why) if why.kind() == io::ErrorKind::AlreadyExists => {}
            Some(why) => return Err(io::Error::other(whole(why, machine))),
            None => return Err(io::Error::other(why)),
        }
    }
    let found = std::fs::symlink_metadata(machine);
    let found = found.map_err(|why| io::Error::other(whole(&why, machine)))?;
    let is_mine = found.is_dir() && found.uid() == nix::unistd::geteuid().as_raw();
    if is_mine && found.mode() & 0o022 == 0 {
        return Ok(());
    }
    let at = machine.display();
    Err(io::Error::other(format!(
        "{at} is not a directory only this user can write; remove it"
    )))
}
