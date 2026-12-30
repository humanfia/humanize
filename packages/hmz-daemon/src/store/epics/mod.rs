//! Every epic and chat of this machine, as last read, and what is asked of them beyond the one
//! record of each: which there are, which harness logged them, and what they came to.

mod cached;
#[cfg(test)]
mod figures;
mod spend;

use std::collections::BTreeMap;
use std::fs::File;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use crate::wire::harness::Profile;

use crate::api::workspace::resolved;
use crate::epic::{self, CHATTED, JOURNAL, Kept};
use crate::places::Places;

pub use cached::{RanIn, Runs, unreadable};
pub use spend::{labelled, spending};

/// The most a name on a disk may have, in bytes.
const NAME: usize = 255;

/// Whether what is read are the epics or the chats.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Epic,
    Chat,
}

impl Kind {
    pub fn word(self) -> &'static str {
        match self {
            Self::Epic => "epic",
            Self::Chat => "chat",
        }
    }

    pub fn record(self) -> &'static str {
        match self {
            Self::Epic => JOURNAL,
            Self::Chat => CHATTED,
        }
    }

    pub fn kept(self, places: &Places) -> PathBuf {
        match self {
            Self::Epic => places.epics_dir(),
            Self::Chat => places.chats_dir(),
        }
    }
}

/// Whether nothing is there, rather than something that cannot be told of.
pub fn absent(why: &io::Error) -> bool {
    matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
}

/// What a directory or a file is called.
pub fn name_of(at: &Path) -> String {
    at.file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .into_owned()
}

/// The directory the epics, or chats, of a workspace are kept in.
pub fn under(places: &Places, kind: Kind, workspace: &str) -> PathBuf {
    epic::under(
        &kind.kept(places),
        Path::new(&resolved(Path::new(workspace))),
    )
}

/// The epic, or chat, of a name, looked for where it would be: an error where one may be there
/// and cannot be told of.
pub fn looked_up(places: &Places, kind: Kind, name: &str) -> io::Result<Option<PathBuf>> {
    if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) || name.len() > NAME {
        return Ok(None);
    }
    let listed = match std::fs::read_dir(kind.kept(places)) {
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(None),
        listed => listed?,
    };
    let mut unseen = None;
    for kept in listed {
        let at = kept?.path().join(name);
        match std::fs::metadata(at.join(kind.record())) {
            Ok(_) => return Ok(Some(at)),
            Err(why) if absent(&why) => {}
            // It may be of another workspace, whose epics can be looked through.
            Err(why) => unseen = Some(why),
        }
    }
    unseen.map_or(Ok(None), Err)
}

/// Locks an open file, waiting for it or not.
pub(crate) fn locks(file: &File, how: i32) -> io::Result<()> {
    use std::os::fd::AsRawFd;
    loop {
        // SAFETY: flock takes an open descriptor and nothing else.
        if unsafe { libc::flock(file.as_raw_fd(), how) } == 0 {
            return Ok(());
        }
        let why = io::Error::last_os_error();
        if why.kind() != ErrorKind::Interrupted {
            return Err(why);
        }
    }
}

/// A harness that takes turns here.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Harness {
    pub profile: Profile,
    /// Its own home on this machine.
    pub home: PathBuf,
}

/// The harnesses there are, as their drivers say.
pub trait Harnesses: Send + Sync {
    /// The harness of a name or an alias: None where there is none, and why where its driver
    /// does not say.
    fn named(&self, name: &str) -> Result<Option<Harness>, String>;

    /// All that the harness of a name was here for as long as this process runs, as it is now the
    /// first: a session was logged as any of them says.
    fn been(&self, name: &str) -> Vec<Harness> {
        self.named(name).ok().flatten().into_iter().collect()
    }
}

/// Every file a session was logged to, by where it is under [`epic::where_kept`], as any of what
/// its harness has `been` says. Of a harness that is not known, those alone that an early release
/// kept in the epic itself.
pub fn logs(epic: &Path, one: &Kept, been: &[Harness]) -> BTreeMap<String, PathBuf> {
    let unknown = [Harness::default()];
    let been = if been.is_empty() { &unknown } else { been };
    let all = been
        .iter()
        .flat_map(|harness| epic::logs(epic, one, &harness.profile, &harness.home));
    all.collect()
}
