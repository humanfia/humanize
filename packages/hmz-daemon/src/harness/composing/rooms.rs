//! The directories a session has of its own on this machine, taken away with it.
//!
//! They are made as those of the engine of a driver are, and among those: in `homes` of the
//! machine directory, by a name both know, and locked for as long as they are held, so that
//! whoever sweeps what was left there leaves them, and takes them once their owner is gone.
//!
//! What a CLI left in them is as much as it liked, so they are taken away where nobody waits for
//! more of this process than that.

use std::fs::{DirBuilder, File, OpenOptions};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use nix::fcntl::AT_FDCWD;
use nix::sys::stat::{FchmodatFlags, Mode, fchmodat};
use tokio::runtime::Handle;

use super::Rooms;
use super::clearing::cleared;
use crate::lifecycle::logs;
use crate::places::{ensure_own_dir, temporary};
use crate::seam::agent::Skill;
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::ErrorKind;

const NAMED: &str = "hmz.";
/// The same of a temporary one: a name of these alone, as the engine of a driver has others there
/// that it does not lock.
const SCRATCH: &str = "hmz.s.";
/// What a name ends with, of these.
const LETTERS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
const LONG: usize = 8;
/// How long one that nobody has locked is left, whose maker is about to.
const NEW: Duration = Duration::from_secs(60);
/// How long whoever closes a session waits for them to be taken away, which goes on after that.
const LEAVING: Duration = Duration::from_secs(30);

/// One of them that this process holds, taken away with all in it once it is dropped.
struct Own {
    at: PathBuf,
    held: File,
}

impl Drop for Own {
    fn drop(&mut self) {
        if let Err(why) = cleared(&self.at, &self.held) {
            let at = self.at.display();
            logs(format_args!(
                "what a session left at {at} stays there: {why}"
            ));
        }
    }
}

/// Drops them where that may take as long as it does. Whoever waits for it may stop waiting.
fn drops(all: Vec<Own>) -> Option<tokio::task::JoinHandle<()>> {
    if all.is_empty() {
        return None;
    }
    // Given up by a runtime that ends, it drops them as well.
    Handle::try_current().map_or(None, |runtime| Some(runtime.spawn_blocking(|| drop(all))))
}

/// Those of one session, there until it leaves them or this is dropped.
pub struct Lodging {
    pub rooms: Rooms,
    /// Where the skills it was opened with are, by their names. In what is given to it, so that
    /// nothing else is let be read for them.
    pub skills: PathBuf,
    own: Mutex<Vec<Own>>,
}

impl Drop for Lodging {
    fn drop(&mut self) {
        drops(std::mem::take(&mut *lock(&self.own)));
    }
}

fn is_one(name: &str, named: &str) -> bool {
    let rest = name.strip_prefix(named);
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

/// What sessions that ended without taking it away left in a directory.
fn left(under: &Path, named: &str) -> Vec<Own> {
    let user = nix::unistd::geteuid().as_raw();
    let mut found = Vec::new();
    for one in under.read_dir().into_iter().flatten().flatten() {
        let is_one = one
            .file_name()
            .to_str()
            .is_some_and(|name| is_one(name, named));
        let Some(seen) = one.metadata().ok().filter(|_| is_one) else {
            continue;
        };
        let changed = seen.modified();
        // A CLI may have dated its own in a time to come.
        let is_old = changed.is_ok_and(|at| at.elapsed().map_or(true, |age| age > NEW));
        if !is_old || seen.uid() != user || !seen.is_dir() {
            continue;
        }
        let at = one.path();
        let held = locked(&at).or_else(|why| {
            if why.kind() != io::ErrorKind::PermissionDenied {
                return Err(why);
            }
            // Or have shut it to all.
            fchmodat(AT_FDCWD, &at, Mode::S_IRWXU, FchmodatFlags::NoFollowSymlink)?;
            locked(&at)
        });
        if let Ok(Some(held)) = held {
            found.push(Own { at, held });
        }
    }
    found
}

/// Makes a directory of a name nobody has, locked.
fn makes(under: &Path, named: &str) -> io::Result<Own> {
    loop {
        let name = uuid::Uuid::new_v4().simple().to_string();
        let at = under.join(format!("{named}{}", &name[..LONG]));
        match DirBuilder::new().mode(0o700).create(&at) {
            Err(why) if why.kind() == io::ErrorKind::AlreadyExists => continue,
            made => made?,
        }
        match locked(&at)? {
            Some(held) => return Ok(Own { at, held }),
            // Swept as it was made, however unlikely.
            None => continue,
        }
    }
}

impl Lodging {
    /// Makes those of a session, in the machine directory of this process.
    pub fn new(machine: &Path, skills: &[Skill]) -> Result<Self, Fault> {
        Self::within(machine, &temporary(), skills)
    }

    /// The same with this temporary directory, where what was left is taken away too.
    fn within(machine: &Path, temporary: &Path, skills: &[Skill]) -> Result<Self, Fault> {
        let failed = |why: String| {
            let why = format!("The session has no directory of its own: {why}");
            ErrorKind::HarnessUnrecoverable.fault(why)
        };
        let made = (|| {
            let machine = machine.canonicalize()?;
            let homes = machine.join("homes");
            ensure_own_dir(&homes)?;
            let temporary = temporary.canonicalize()?;
            let mut swept = left(&homes, NAMED);
            swept.extend(left(&temporary, SCRATCH));
            drops(swept);
            let homed = makes(&homes, NAMED)?;
            let scratched = makes(&temporary, SCRATCH)?;
            let (at, scratch) = (homed.at.clone(), scratched.at.clone());
            let lodging = Self {
                rooms: Rooms {
                    given: at.join("given"),
                    unpacked: at.join("unpacked"),
                    staged: at.join("staged"),
                    scratch,
                },
                skills: at.join("given/skills"),
                own: Mutex::new(vec![homed, scratched]),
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

    /// Takes them away, now that nothing of the session runs any more.
    pub async fn leaves(&self) {
        let all = std::mem::take(&mut *lock(&self.own));
        if let Some(dropped) = drops(all) {
            let _ = tokio::time::timeout(LEAVING, dropped).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use std::os::fd::FromRawFd;

    use super::*;

    fn given(name: &str, at: &str) -> Skill {
        Skill {
            name: name.to_owned(),
            at: at.into(),
            root: at.into(),
        }
    }

    #[test]
    fn they_are_there_until_the_session_goes() {
        let machine = tempfile::tempdir().unwrap();
        let lodging = Lodging::new(machine.path(), &[given("note", "/etc")]).unwrap();
        let rooms = lodging.rooms.clone();
        let of = |lodging: &Lodging| std::fs::read_link(lodging.skills.join("note")).unwrap();
        assert_eq!(of(&lodging), Path::new("/etc"));
        // One held is never taken for one left behind, which another test may have left there.
        assert!(left(&machine.path().join("homes"), NAMED).is_empty());
        let mut others = left(rooms.scratch.parent().unwrap(), SCRATCH).into_iter();
        assert!(others.all(|one| one.at.file_name() != rooms.scratch.file_name()));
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
            drop(left(&homes, NAMED));
            assert_eq!(homes.join(name).exists(), stays, "{name}");
        }
        std::fs::create_dir(homes.join("hmz.justmade")).unwrap();
        drop(left(&homes, NAMED));
        assert!(homes.join("hmz.justmade").exists());
    }

    /// What a session left in its temporary directory is taken away with it, or by
    /// the next where nobody was left to: however it left that, and nothing that is not of these.
    #[tokio::test(flavor = "multi_thread")]
    async fn what_was_left_in_the_temporary_directory_goes() {
        let machine = tempfile::tempdir().unwrap();
        // Of its own: any session that begins takes away what is left in the one all have.
        let temporary = tempfile::tempdir().unwrap();
        let temporary = &temporary.path().canonicalize().unwrap();
        let lodges = |at: &Path| Lodging::within(at, temporary, &[]).unwrap();
        let lodging = lodges(machine.path());
        let scratch = lodging.rooms.scratch.clone();
        let shut = |at: &Path| {
            std::fs::create_dir_all(at.join("a/b")).unwrap();
            for one in [at.join("a"), at.to_owned()] {
                let none = std::os::unix::fs::PermissionsExt::from_mode(0o0);
                std::fs::set_permissions(one, none).unwrap();
            }
        };
        shut(&scratch.join("shut"));
        lodging.leaves().await;
        assert!(!scratch.exists());
        drop(lodging);

        assert_eq!(scratch.parent(), Some(&**temporary));
        let named = |prefix: &str| {
            let one = Own::let_go(makes(temporary, prefix).unwrap());
            shut(&one.join("shut"));
            let old = std::time::SystemTime::now() - NEW * 2;
            File::open(&one).unwrap().set_modified(old).unwrap();
            one
        };
        let none = |at: &Path| {
            let none = std::os::unix::fs::PermissionsExt::from_mode(0o0);
            std::fs::set_permissions(at, none).unwrap();
        };
        // Whose maker is gone, as is its lock; and one of a driver's engine, which locks none.
        let (ours, theirs) = (named(SCRATCH), named(NAMED));
        // One that is shut itself, and one of a time to come.
        let (closed, ahead) = (named(SCRATCH), named(SCRATCH));
        let later = std::time::SystemTime::now() + NEW * 60;
        File::open(&ahead).unwrap().set_modified(later).unwrap();
        none(&closed);
        // One that a session has is never taken, whatever its CLI made of it.
        std::fs::create_dir(machine.path().join("other")).unwrap();
        let living = lodges(&machine.path().join("other"));
        let used = living.rooms.scratch.clone();
        File::open(&used).unwrap().set_modified(later).unwrap();
        none(&used);
        // Nor is what is no directory made anything else.
        let link = temporary.join(format!(
            "{SCRATCH}{}",
            &uuid::Uuid::new_v4().simple().to_string()[..LONG]
        ));
        let kept = machine.path().join("kept");
        std::fs::create_dir(&kept).unwrap();
        none(&kept);
        symlink(&kept, &link).unwrap();
        let next = lodges(machine.path());
        for _ in 0..500 {
            if ![&ours, &closed, &ahead].iter().any(|one| one.exists()) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        for one in [&ours, &closed, &ahead] {
            assert!(!one.exists(), "{}", one.display());
        }
        assert!(theirs.exists() && used.exists());
        assert_eq!(kept.metadata().unwrap().mode() & 0o777, 0);
        std::fs::remove_file(&link).unwrap();
        living.leaves().await;
        assert!(!used.exists());
        drop((
            next,
            Own {
                held: File::open(&theirs).unwrap(),
                at: theirs,
            },
        ));
    }

    impl Own {
        /// Where it is, let go of without being taken away.
        fn let_go(self) -> PathBuf {
            let at = self.at.clone();
            let one = std::mem::ManuallyDrop::new(self);
            // Said, as closing it is not enough: a process that another test forks has it as well,
            // until it is the program it starts.
            // SAFETY: `flock` on a descriptor that is held.
            assert_eq!(
                unsafe { libc::flock(one.held.as_raw_fd(), libc::LOCK_UN) },
                0
            );
            // SAFETY: a descriptor of this one's alone, which nothing closes after this.
            drop(unsafe { std::os::fd::OwnedFd::from_raw_fd(one.held.as_raw_fd()) });
            at
        }
    }

    #[test]
    fn a_link_in_place_of_them_is_refused() {
        let (machine, other) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        symlink(other.path(), machine.path().join("homes")).unwrap();
        assert!(Lodging::new(machine.path(), &[]).is_err());
        assert_eq!(other.path().read_dir().unwrap().count(), 0);
    }
}
