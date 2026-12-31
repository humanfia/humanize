//! The directories a session has of its own on this machine, taken away with it.
//!
//! They are made as those of the engine of a driver are, and among those: in `homes` of the
//! machine directory, by a name both know, and locked for as long as they are held, so that
//! whoever sweeps what was left there leaves them, and takes them once their owner is gone.

use std::fs::{DirBuilder, File, OpenOptions};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, symlink};
use std::path::{Path, PathBuf};
use std::time::Duration;

use super::Rooms;
use crate::places::{ensure_own_dir, temporary};
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, GivenSkill};

const NAMED: &str = "hmz.";
/// What a name ends with, of these.
const LETTERS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
const LONG: usize = 8;
/// How long one that nobody has locked is left, whose maker is about to.
const NEW: Duration = Duration::from_secs(60);

/// Those of one session, there until it is dropped.
pub struct Lodging {
    pub rooms: Rooms,
    /// Where the skills it was opened with are, by their names. In what is given to it, so that
    /// nothing else is let be read for them.
    pub skills: PathBuf,
    at: PathBuf,
    _held: [File; 2],
}

impl Drop for Lodging {
    fn drop(&mut self) {
        for one in [&self.at, &self.rooms.scratch] {
            let _ = std::fs::remove_dir_all(one);
        }
    }
}

fn is_one(name: &str) -> bool {
    let rest = name.strip_prefix(NAMED);
    rest.is_some_and(|rest| rest.len() == LONG && rest.bytes().all(|one| LETTERS.contains(&one)))
}

/// Opens a directory, itself and not what a link in its place leads to, and locks it where nobody
/// has.
fn locked(at: &Path) -> io::Result<Option<File>> {
    let mut opens = OpenOptions::new();
    let held = opens
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(at)?;
    // SAFETY: `flock` on a descriptor that `held` owns, which waits for nobody.
    let taken = unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) };
    if taken == 0 {
        return Ok(Some(held));
    }
    let why = io::Error::last_os_error();
    match why.kind() {
        io::ErrorKind::WouldBlock => Ok(None),
        _ => Err(why),
    }
}

/// Takes away what sessions that ended without doing so left in a directory.
fn sweeps(under: &Path) {
    for one in under.read_dir().into_iter().flatten().flatten() {
        let is_one = one.file_name().to_str().is_some_and(is_one);
        let changed = one.metadata().and_then(|seen| seen.modified());
        let is_old = changed.is_ok_and(|at| at.elapsed().is_ok_and(|age| age > NEW));
        if is_one && is_old && matches!(locked(&one.path()), Ok(Some(_))) {
            let _ = std::fs::remove_dir_all(one.path());
        }
    }
}

/// Makes a directory of a name nobody has, locked.
fn makes(under: &Path) -> io::Result<(PathBuf, File)> {
    loop {
        let name = uuid::Uuid::new_v4().simple().to_string();
        let at = under.join(format!("{NAMED}{}", &name[..LONG]));
        match DirBuilder::new().mode(0o700).create(&at) {
            Err(why) if why.kind() == io::ErrorKind::AlreadyExists => continue,
            made => made?,
        }
        match locked(&at)? {
            Some(held) => return Ok((at, held)),
            // Swept as it was made, however unlikely.
            None => continue,
        }
    }
}

impl Lodging {
    /// Makes those of a session, in the machine directory of this process.
    pub fn new(machine: &Path, skills: &[GivenSkill]) -> Result<Self, Fault> {
        let failed = |why: String| {
            let why = format!("The session has no directory of its own: {why}");
            ErrorKind::HarnessUnrecoverable.fault(why)
        };
        let made = (|| {
            let machine = machine.canonicalize()?;
            let homes = machine.join("homes");
            ensure_own_dir(&homes)?;
            sweeps(&homes);
            let (at, held) = makes(&homes)?;
            let temporary = temporary().canonicalize()?;
            let (scratch, scratched) = makes(&temporary).inspect_err(|_| {
                let _ = std::fs::remove_dir_all(&at);
            })?;
            let lodging = Self {
                rooms: Rooms {
                    given: at.join("given"),
                    unpacked: at.join("unpacked"),
                    staged: at.join("staged"),
                    scratch,
                },
                skills: at.join("given/skills"),
                at,
                _held: [held, scratched],
            };
            let rooms = &lodging.rooms;
            let all = [
                &rooms.given,
                &rooms.unpacked,
                &rooms.staged,
                &lodging.skills,
            ];
            for one in all {
                DirBuilder::new().mode(0o700).create(one)?;
            }
            for one in skills {
                symlink(&one.at, lodging.skills.join(&one.name))?;
            }
            anyhow::Ok(lodging)
        })();
        made.map_err(|why| failed(format!("{why:#}")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn given(name: &str, at: &str) -> GivenSkill {
        GivenSkill {
            name: name.to_owned(),
            at: at.to_owned(),
        }
    }

    #[test]
    fn they_are_there_until_the_session_goes() {
        let machine = tempfile::tempdir().unwrap();
        let lodging = Lodging::new(machine.path(), &[given("note", "/etc")]).unwrap();
        let rooms = lodging.rooms.clone();
        let of = |lodging: &Lodging| std::fs::read_link(lodging.skills.join("note")).unwrap();
        assert_eq!(of(&lodging), Path::new("/etc"));
        // One held is never taken for one left behind.
        sweeps(&machine.path().join("homes"));
        assert!(rooms.given.is_dir() && rooms.scratch.is_dir());
        drop(lodging);
        assert!(!rooms.given.parent().unwrap().exists() && !rooms.scratch.exists());
    }

    #[test]
    fn what_is_left_behind_is_taken_away_once_it_is_old() {
        let machine = tempfile::tempdir().unwrap();
        let homes = machine.path().join("homes");
        let old = std::time::SystemTime::now() - NEW * 2;
        for (name, stays) in [
            ("hmz.abcdefgh", false),
            ("hmz.k3pt", true),
            ("hmz.0ther-un", true),
        ] {
            std::fs::create_dir_all(homes.join(name)).unwrap();
            File::open(homes.join(name))
                .unwrap()
                .set_modified(old)
                .unwrap();
            sweeps(&homes);
            assert_eq!(homes.join(name).exists(), stays, "{name}");
        }
        std::fs::create_dir(homes.join("hmz.justmade")).unwrap();
        sweeps(&homes);
        assert!(homes.join("hmz.justmade").exists());
    }

    #[test]
    fn a_link_in_place_of_them_is_refused() {
        let (machine, other) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        symlink(other.path(), machine.path().join("homes")).unwrap();
        assert!(Lodging::new(machine.path(), &[]).is_err());
        assert_eq!(other.path().read_dir().unwrap().count(), 0);
    }
}
