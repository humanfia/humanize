//! The temporary copies held in this process, each by one holder at a time, and the marks other
//! processes of this machine see them by.

use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, LazyLock, Mutex, Weak};

use nix::errno::Errno;
use nix::fcntl::{Flock, FlockArg};

use super::machine::Shared;
use super::trouble::{Trouble, error, kind};
use crate::seam::Failure;
use crate::session::lock;

/// A place on a machine: the machine's identity, and the path there.
pub type Key = (String, String);

struct Hold {
    holder: String,
    through: Arc<Shared>,
    claim: Option<Claim>,
}

/// Of the process rather than of one environment: two runs in one process deriving one id from
/// one workdir would otherwise both be handed the one directory the id names.
static HELD: LazyLock<Mutex<HashMap<Key, Hold>>> = LazyLock::new(Mutex::default);

/// What making and removing what is at one place takes turns by, and adding to one repository.
static TURNS: LazyLock<Mutex<HashMap<Key, Weak<tokio::sync::Mutex<()>>>>> =
    LazyLock::new(Mutex::default);

pub async fn turn(key: &Key) -> tokio::sync::OwnedMutexGuard<()> {
    let turns = {
        let mut held = lock(&TURNS);
        held.retain(|_, one| one.strong_count() > 0);
        let turns = held.get(key).and_then(Weak::upgrade).unwrap_or_default();
        held.insert(key.clone(), Arc::downgrade(&turns));
        turns
    };
    turns.lock_owned().await
}

/// Whether a holder holds a place, refused where another does.
pub fn held(key: &Key, holder: &str) -> Result<bool, Failure> {
    match lock(&HELD).get(key) {
        Some(hold) if hold.holder != holder => {
            let why = format!("the temporary copy at {} is held by another env", key.1);
            Err(Failure::new(kind::BUSY, why))
        }
        found => Ok(found.is_some()),
    }
}

pub fn takes(key: &Key, holder: &str, through: &Arc<Shared>, claim: Option<Claim>) {
    let hold = Hold {
        holder: holder.to_owned(),
        through: through.clone(),
        claim,
    };
    lock(&HELD).insert(key.clone(), hold);
    lock(&through.holding).insert(key.clone());
}

/// Lets go of a place whoever holds it, and answers whether anybody did, with their claim.
pub fn drops(key: &Key) -> Option<Option<Claim>> {
    let hold = lock(&HELD).remove(key)?;
    lock(&hold.through.holding).remove(key);
    Some(hold.claim)
}

/// Lets go of every copy held through a machine, leaving them on disk.
pub fn drops_all(through: &Arc<Shared>) {
    let keys = std::mem::take(&mut *lock(&through.holding));
    let mut held = lock(&HELD);
    for key in keys {
        if held
            .get(&key)
            .is_some_and(|one| Arc::ptr_eq(&one.through, through))
        {
            held.remove(&key);
        }
    }
}

/// A lock file beside a temporary copy, held until it is dropped, or this process ends.
pub struct Claim {
    _lock: Flock<File>,
    path: PathBuf,
}

impl Claim {
    /// Lets go of it for a copy that is gone.
    pub fn forgets(self) {
        // While it is still held, so that nobody can hold the name in between: whoever opened it
        // before finds that the file it holds is not the one of that name, and opens it again.
        let _ = fs::remove_file(&self.path);
    }

    /// Holds the lock file beside a copy, `TempCloneBusy` where another process does.
    pub fn takes(copy: &str) -> Result<Self, Failure> {
        let path = PathBuf::from(format!("{copy}.lock"));
        let failed = |why: Trouble| {
            let named = why.named.is_none().then(|| path.display().to_string());
            let why = Trouble {
                named: why.named.clone().or(named),
                ..why
            };
            error(format!("could not hold {copy}: {why}"))
        };
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(|why| failed(why.into()))?;
        }
        loop {
            let opened = opens(&path).map_err(|why| failed(why.into()))?;
            let held = match Flock::lock(opened, FlockArg::LockExclusiveNonblock) {
                Ok(held) => held,
                Err((_, Errno::EWOULDBLOCK)) => {
                    let path = path.display();
                    let why =
                        format!("the temporary copy beside {path} is held by another process");
                    return Err(Failure::new(kind::BUSY, why));
                }
                Err((_, why)) => return Err(failed(why.into())),
            };
            if is_named(&held, &path).map_err(|why| failed(why.into()))? {
                return Ok(Self { _lock: held, path });
            }
        }
    }
}

fn opens(path: &Path) -> io::Result<File> {
    let mut open = OpenOptions::new();
    let open = open.read(true).write(true).create(true).truncate(false);
    open.mode(0o644).open(path)
}

/// Whether a file is still the one of its name.
fn is_named(held: &File, path: &Path) -> io::Result<bool> {
    let held = held.metadata()?;
    match fs::metadata(path) {
        Ok(there) => Ok((there.dev(), there.ino()) == (held.dev(), held.ino())),
        Err(why) if why.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(why) => Err(why),
    }
}
