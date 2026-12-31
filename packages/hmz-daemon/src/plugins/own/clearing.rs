//! The drivers of earlier releases, kept for as long as a process of theirs may run them
//! (REQ-DAEMON-090).

use std::collections::HashMap;
use std::fs::{self, File};
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, SystemTime};

use uuid::Uuid;

use super::kept;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::python;
use crate::session::lock;

/// What this process holds, for as long as it runs: another that would remove one finds it held.
static HELD: Mutex<Option<HashMap<PathBuf, File>>> = Mutex::new(None);

/// Has nobody remove the drivers in a directory while this process runs, and says whether they are
/// there.
pub fn holds(at: &Path) -> bool {
    let is_there = |held: &File| {
        let (held, there) = (held.metadata(), at.metadata());
        let (Ok(held), Ok(there)) = (held, there) else {
            return false;
        };
        (held.dev(), held.ino()) == (there.dev(), there.ino())
    };
    let mut all = lock(&HELD);
    let all = all.get_or_insert_default();
    if all.get(at).is_some_and(is_there) {
        return true;
    }
    let Ok(held) = File::open(at) else {
        return false;
    };
    // Where they cannot be held, as on a disk that locks no directory, none is removed either.
    let locked = held.try_lock_shared();
    if matches!(locked, Err(fs::TryLockError::WouldBlock)) || !at.is_dir() || !is_there(&held) {
        return false;
    }
    all.insert(at.to_owned(), held);
    true
}

/// Removes the drivers of every release but those just put `at` their place, those fetched last
/// before them, and those that a process holds; and then the Python environments made for none of
/// those left (REQ-DAEMON-092).
pub fn clears(places: &Places, at: &Path) {
    let kept = kept(places);
    let held = fs::read_dir(&kept).into_iter().flatten().flatten();
    let mut others: Vec<(SystemTime, PathBuf)> = held
        .filter(|one| !one.file_name().to_string_lossy().starts_with('.'))
        .map(|one| one.path())
        .filter(|one| one != at && one.is_dir())
        .filter_map(|one| Some((one.metadata().ok()?.modified().ok()?, one)))
        .collect();
    others.sort();
    others.pop();
    let mut removed = false;
    for (_, one) in others {
        match removes(&one) {
            Ok(done) => removed |= done,
            Err(why) => logs(format_args!("{} is not removed: {why}", one.display())),
        }
    }
    if removed {
        python::clears(places, &kept);
    }
}

/// What a directory is called that goes, until all in it has gone.
const GOES: &str = ".gone.";

/// Has a directory go from its place whole, so that nobody finds a part of it there, and removes it.
/// What is left of it where that fails goes with the next that is swept.
pub fn goes(at: &Path) -> io::Result<()> {
    let aside = at.with_file_name(format!("{GOES}{}", Uuid::new_v4().simple()));
    fs::rename(at, &aside)?;
    gone(&aside);
    Ok(())
}

/// Removes what was moved aside, which another process may do meanwhile.
fn gone(at: &Path) {
    match fs::remove_dir_all(at) {
        Err(why) if why.kind() != io::ErrorKind::NotFound => {
            logs(format_args!("{} is not removed: {why}", at.display()));
        }
        _ => {}
    }
}

/// Removes what those that were killed left in a directory: what was to go, and whatever was being
/// made there `stale` ago.
pub fn left_in(within: &Path, stale: Duration) {
    let since = SystemTime::now().checked_sub(stale);
    for one in fs::read_dir(within).into_iter().flatten().flatten() {
        let name = one.file_name();
        let name = name.to_string_lossy();
        let is_old = || {
            let made = one.metadata().and_then(|said| said.modified());
            made.is_ok_and(|made| since.is_some_and(|since| made < since))
        };
        if name.starts_with(GOES) || (name.starts_with('.') && is_old()) {
            gone(&one.path());
        }
    }
}

/// Removes a directory nobody holds.
fn removes(at: &Path) -> io::Result<bool> {
    let held = File::open(at)?;
    if held.try_lock().is_err() {
        return Ok(false);
    }
    goes(at)?;
    Ok(true)
}
