//! How the files of a project are looked at: on this machine, through an anchor of another, or
//! through an environment opened on it.

use std::io::Read;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::sync::Arc;

use async_trait::async_trait;

use crate::coganchor::anchor::Anchor;
use crate::coganchor::failure::{errno, is_gone};
use crate::seam::Failure;
use crate::seam::env::{EntryKind, EnvDriver};

/// What a path is, a link not followed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum Is {
    Nothing,
    File,
    Dir,
    /// A link, and where it points.
    Link(String),
    Other,
}

/// Errors that say nothing is there.
const ABSENT: [i32; 2] = [libc::ENOENT, libc::ENOTDIR];
/// The same, or that nothing there may be looked at: whoever is kept from it, a CLI too.
const UNSEEN: [i32; 3] = [libc::ENOENT, libc::ENOTDIR, libc::EACCES];
/// The kind a file that is not there fails with in an environment.
const NOT_FOUND: &str = "EnvFileNotFound";
/// The kind a file larger than is read fails with.
pub(super) const TOO_LARGE: &str = "TooLarge";

fn too_large(path: &str) -> Failure {
    Failure::new(TOO_LARGE, format!("{path} is too large"))
}

#[async_trait]
pub(crate) trait Looks: Send + Sync {
    /// What is at a path. A machine that cannot be asked fails it.
    async fn is(&self, path: &str) -> Result<Is, Failure>;
    /// What a directory holds, by name: no more than one past `most` of it.
    async fn list(&self, path: &str, most: usize) -> Result<Vec<(String, Is)>, Failure>;
    /// A file, whole where it is no larger than `most`; [`TOO_LARGE`] fails one that is.
    async fn read(&self, path: &str, most: usize) -> Result<Vec<u8>, Failure>;
    /// The file system a directory is on, where that is known.
    async fn device(&self, _path: &str) -> Option<u64> {
        None
    }
}

/// This machine.
pub(crate) struct Here;

fn is_of(path: &Path) -> std::io::Result<Is> {
    let meta = match std::fs::symlink_metadata(path) {
        Ok(meta) => meta,
        Err(why) if why.raw_os_error().is_some_and(|one| UNSEEN.contains(&one)) => {
            return Ok(Is::Nothing);
        }
        Err(why) => return Err(why),
    };
    let kind = meta.file_type();
    Ok(if kind.is_symlink() {
        let target = std::fs::read_link(path)?;
        Is::Link(target.to_string_lossy().into_owned())
    } else if kind.is_dir() {
        Is::Dir
    } else if kind.is_file() {
        Is::File
    } else {
        Is::Other
    })
}

fn failed(path: &str, why: &std::io::Error) -> Failure {
    Failure::new("EnvError", format!("{path}: {why}"))
}

async fn aside<T: Send + 'static>(
    does: impl FnOnce() -> Result<T, Failure> + Send + 'static,
) -> Result<T, Failure> {
    tokio::task::spawn_blocking(does)
        .await
        .unwrap_or_else(|why| Err(Failure::unanswered(&why)))
}

#[async_trait]
impl Looks for Here {
    async fn is(&self, path: &str) -> Result<Is, Failure> {
        let at = path.to_owned();
        aside(move || is_of(Path::new(&at)).map_err(|why| failed(&at, &why))).await
    }

    async fn list(&self, path: &str, most: usize) -> Result<Vec<(String, Is)>, Failure> {
        let at = path.to_owned();
        aside(move || {
            let all = std::fs::read_dir(&at).map_err(|why| failed(&at, &why))?;
            let mut said = Vec::new();
            for one in all.take(most.saturating_add(1)) {
                let one = one.map_err(|why| failed(&at, &why))?;
                let is = is_of(&one.path()).map_err(|why| failed(&at, &why))?;
                said.push((one.file_name().to_string_lossy().into_owned(), is));
            }
            Ok(said)
        })
        .await
    }

    async fn read(&self, path: &str, most: usize) -> Result<Vec<u8>, Failure> {
        let at = path.to_owned();
        aside(move || {
            let file = std::fs::OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
                .open(&at)
                .map_err(|why| failed(&at, &why))?;
            let mut said = Vec::new();
            let limit = u64::try_from(most).unwrap_or(u64::MAX).saturating_add(1);
            file.take(limit)
                .read_to_end(&mut said)
                .map_err(|why| failed(&at, &why))?;
            if said.len() > most {
                return Err(too_large(&at));
            }
            Ok(said)
        })
        .await
    }

    async fn device(&self, path: &str) -> Option<u64> {
        let at = path.to_owned();
        let said = tokio::task::spawn_blocking(move || std::fs::metadata(at).ok());
        said.await.ok().flatten().map(|meta| meta.dev())
    }
}

/// Another machine, through an anchor opened on it.
pub(crate) struct Far<'a>(pub &'a Anchor);

fn by_kind(kind: EntryKind, target: Option<String>) -> Is {
    match kind {
        EntryKind::File => Is::File,
        EntryKind::Dir => Is::Dir,
        EntryKind::Link => Is::Link(target.unwrap_or_default()),
        EntryKind::Other => Is::Other,
    }
}

/// Whether a failure says that nothing is there; one that says the way there is gone fails.
fn absent(why: &Failure) -> bool {
    !is_gone(why) && (why.kind == NOT_FOUND || errno(why).is_some_and(|one| ABSENT.contains(&one)))
}

#[async_trait]
impl Looks for Far<'_> {
    async fn is(&self, path: &str) -> Result<Is, Failure> {
        match self.0.stat(path).await {
            Ok(stat) => Ok(by_kind(stat.kind, stat.target)),
            Err(why) if absent(&why) => Ok(Is::Nothing),
            Err(why) => Err(why),
        }
    }

    async fn list(&self, path: &str, most: usize) -> Result<Vec<(String, Is)>, Failure> {
        let all = self.0.list(path).await?;
        Ok(all
            .into_iter()
            .take(most.saturating_add(1))
            .map(|(name, stat)| (name, by_kind(stat.kind, stat.target)))
            .collect())
    }

    async fn read(&self, path: &str, most: usize) -> Result<Vec<u8>, Failure> {
        let mut whole = Vec::new();
        loop {
            let (some, eof) = self.0.read_some(path, whole.len() as u64, most + 1).await?;
            whole.extend_from_slice(&some);
            if whole.len() > most {
                return Err(too_large(path));
            }
            if eof || some.is_empty() {
                return Ok(whole);
            }
        }
    }
}

/// Another machine, through an environment opened on it.
pub(crate) struct OnMachine(pub Arc<dyn EnvDriver>);

#[async_trait]
impl Looks for OnMachine {
    async fn is(&self, path: &str) -> Result<Is, Failure> {
        match self.0.stat(path).await {
            Ok(entry) => Ok(by_kind(entry.kind, entry.target)),
            Err(why) if absent(&why) => Ok(Is::Nothing),
            Err(why) => Err(why),
        }
    }

    async fn list(&self, path: &str, most: usize) -> Result<Vec<(String, Is)>, Failure> {
        let all = self.0.list(path).await?;
        Ok(all
            .into_iter()
            .take(most.saturating_add(1))
            .map(|one| (one.name, by_kind(one.kind, one.target)))
            .collect())
    }

    /// Not read where it says it is larger than `most`.
    async fn read(&self, path: &str, most: usize) -> Result<Vec<u8>, Failure> {
        let entry = self.0.stat(path).await?;
        if entry.kind != EntryKind::File {
            return Err(Failure::new("EnvError", format!("{path} is not a file")));
        }
        if entry.size > u64::try_from(most).unwrap_or(u64::MAX) {
            return Err(too_large(path));
        }
        let said = self.0.read(path).await?;
        if said.len() > most {
            return Err(too_large(path));
        }
        Ok(said)
    }
}
