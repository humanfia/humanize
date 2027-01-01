//! The virtual homes of a cog's turns: one of a turn's own, taken away as it ends, and those
//! that several turns of a channel share, one after another, in a directory the controller's
//! `homes.open` made, taken away by `home.close` or with the channel ([`Lodgings`]).

use std::collections::HashMap;
use std::ffi::OsString;
use std::io;
use std::os::unix::fs::PermissionsExt as _;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant, SystemTime};

use super::reach::Judge;
use super::{Answers, Home, Homing, Options, Pairs, Virtual, homed, realpath};
use crate::beneath::{entries, unlinked};
use crate::fence::Fence;
use crate::fence::seat::overlay;

/// How long the end of this process waits for the homes that are not taken away yet.
const LEAVING: Duration = Duration::from_secs(5);

/// How many homes are there now, those being built and those being taken away among them.
static STANDING: (Mutex<usize>, Condvar) = (Mutex::new(0), Condvar::new());

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// One home counted, for as long as this is there.
pub(super) struct Standing;

impl Standing {
    pub(super) fn new() -> Standing {
        *locked(&STANDING.0) += 1;
        Standing
    }
}

impl Drop for Standing {
    fn drop(&mut self) {
        *locked(&STANDING.0) -= 1;
        STANDING.1.notify_all();
    }
}

/// Waits until every home is taken away, before this process ends: no longer than one may take.
pub fn finish() {
    let until = Instant::now() + LEAVING;
    let mut standing = locked(&STANDING.0);
    while *standing > 0 {
        let left = until.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return tracing::warn!("{standing} virtual homes were not taken away");
        }
        standing = STANDING
            .1
            .wait_timeout(standing, left)
            .unwrap_or_else(PoisonError::into_inner)
            .0;
    }
}

/// Why a turn has no home.
#[derive(Debug)]
pub enum Homeless {
    /// Its fence cannot be put up, and so nothing can be judged by it.
    Unfenced(String),
    /// It cannot be built.
    Unbuilt(io::Error),
}

impl From<io::Error> for Homeless {
    fn from(why: io::Error) -> Homeless {
        Homeless::Unbuilt(why)
    }
}

impl std::fmt::Display for Homeless {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Homeless::Unfenced(why) => f.write_str(why),
            Homeless::Unbuilt(why) => write!(
                f,
                "the virtual home cannot be built: {}",
                crate::fence::policy::spelled(why)
            ),
        }
    }
}

/// The homes that turns of one channel share, by the directory each is at.
#[derive(Default)]
pub struct Lodgings(Mutex<HashMap<PathBuf, Arc<Lodging>>>);

/// A home several turns share, one after another.
struct Lodging {
    /// Built for the first of them.
    home: Mutex<Option<Home>>,
    at: PathBuf,
}

/// A home while a turn runs in it.
pub struct Lodged {
    sets: Vec<(OsString, OsString)>,
    argv: Vec<OsString>,
    answers: (Pairs, Pairs),
    dir: PathBuf,
    whose: Whose,
}

enum Whose {
    Turns(Box<Home>),
    Shared(Arc<Lodging>),
}

impl Lodged {
    /// Points the CLI at it in `env`, the environment it would have had.
    pub fn over(&self, env: &mut Vec<(OsString, OsString)>) {
        for (name, value) in &self.sets {
            overlay(env, name.clone(), value.clone());
        }
    }

    /// Where it is.
    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// What answers the paths of its program, those of the home among them, as `--map` and as
    /// `--redirect` pairs: what said so before it was lodged says nothing of the home.
    pub fn answers(&self) -> (Pairs, Pairs) {
        self.answers.clone()
    }

    /// What its CLI is told after its own name.
    pub fn argv(&self) -> &[OsString] {
        &self.argv
    }

    /// The turn has ended: its own home is written back and taken away, and one that is shared
    /// left for the next.
    pub fn leave(self) -> io::Result<()> {
        match self.whose {
            Whose::Turns(home) => home.drop_home(),
            Whose::Shared(shared) => {
                drop(shared);
                Ok(())
            }
        }
    }
}

impl Lodgings {
    /// The home `spec` says, for a turn whose program is held to `fence`, and that fence with the
    /// home let through. What puts the fence up holds it as `held` says, and a path of the
    /// user's is answered as `answered` does, for this turn alone.
    ///
    /// # Errors
    ///
    /// The turn's program is not to run, and there is nothing left of the home but the directory
    /// it was to be in, where that is not the turn's own.
    pub fn lodge(
        &self,
        spec: &Virtual,
        fence: Option<&Fence>,
        held: impl FnOnce(&Fence) -> Result<Fence, String>,
        answered: Answers,
    ) -> Result<(Lodged, Option<Fence>), Homeless> {
        let standing = Standing::new();
        let (dir, homing, shared) = if spec.at.is_empty() {
            let homing = super::homing()?;
            (homing.made()?, Some(homing), None)
        } else {
            let at = PathBuf::from(&spec.at);
            let mut all = locked(&self.0);
            // What is there once a program had it is as that left it. Where a turn runs, its
            // home may be being built, and the count tells.
            let built =
                |one: &Arc<Lodging>| Arc::strong_count(one) > 1 || locked(&one.home).is_some();
            if !all.get(&at).is_some_and(built) {
                place(&at)?;
                alone(&at)?;
            }
            let shared = all.entry(at.clone()).or_insert_with(|| {
                Arc::new(Lodging {
                    home: Mutex::new(None),
                    at: at.clone(),
                })
            });
            if Arc::strong_count(shared) > 1 {
                return Err(io::Error::other(format!("a turn runs in {}", at.display())).into());
            }
            (at, None, Some(Arc::clone(shared)))
        };
        let (fence, judge) = match fence {
            None => (None, None),
            Some(fence) => {
                let within = dir.to_string_lossy().into_owned();
                let drawn = fence.granting(&[], &[within], &[], &[]);
                let held = held(&drawn).map_err(Homeless::Unfenced)?;
                let judge = Judge::of(drawn.clone(), &held)?;
                (Some(drawn), Some(Arc::new(judge)))
            }
        };
        let build = |answered: Answers, judge: Option<Arc<Judge>>, homing: Option<Homing>| {
            let options = Options {
                at: Some(dir.clone()),
                answered,
                judges: judge.into_iter().collect(),
                ..Options::default()
            };
            super::build_with(spec, &super::environment(), options).map(|mut home| {
                home.homed = homing;
                home.standing = Some(standing);
                home
            })
        };
        let lodged = match shared {
            None => {
                let home = build(answered, judge, homing)?;
                Lodged {
                    sets: home.environ(),
                    argv: home.argv(),
                    answers: home.answers()?,
                    dir,
                    whose: Whose::Turns(Box::new(home)),
                }
            }
            Some(shared) => {
                let mut there = locked(&shared.home);
                let home = match there.as_mut() {
                    // Every fence a turn had here is asked as it is written back.
                    Some(home) => {
                        home.answered_by(answered, judge.clone())?;
                        home.judged_too(judge);
                        home
                    }
                    None => there.insert(build(answered, judge, None)?),
                };
                let (sets, argv, answers) = (home.environ(), home.argv(), home.answers()?);
                drop(there);
                Lodged {
                    sets,
                    argv,
                    answers,
                    dir,
                    whose: Whose::Shared(shared),
                }
            }
        };
        Ok((lodged, fence))
    }

    /// `home.close`: writes the home at `at` back and takes it away, with that directory, whether
    /// or not one was built there; a turn that was given up on there is waited for a while.
    pub fn close(&self, at: &str) -> io::Result<()> {
        let at = PathBuf::from(at);
        let until = Instant::now() + LEAVING;
        let shared = loop {
            let mut all = locked(&self.0);
            let runs = |shared: &Arc<Lodging>| Arc::strong_count(shared) > 1;
            if !all.get(&at).is_some_and(runs) {
                break all.remove(&at);
            }
            drop(all);
            if Instant::now() >= until {
                return Err(io::Error::other(format!("a turn runs in {}", at.display())));
            }
            std::thread::sleep(Duration::from_millis(20));
        };
        let home = shared.and_then(|shared| locked(&shared.home).take());
        match home {
            Some(home) => home.drop_home()?,
            None => {
                place(&at)?;
                super::removed(&at)?;
            }
        }
        if at.exists() {
            return Err(io::Error::other(format!("{} is still there", at.display())));
        }
        Ok(())
    }

    /// The channel has ended: each home goes once no turn runs in it, apart from the caller.
    pub fn end(&self) {
        let all: Vec<_> = locked(&self.0).drain().collect();
        if all.is_empty() {
            return;
        }
        let standing = Standing::new();
        std::thread::spawn(move || {
            drop(all);
            drop(standing);
        });
    }
}

impl Drop for Lodging {
    /// Its channel ended, and the last turn that ran here: nobody will close it.
    fn drop(&mut self) {
        let home = self.home.get_mut().unwrap_or_else(PoisonError::into_inner);
        let Some(home) = home.take() else { return };
        // Whoever made the directory it is in may be gone, and with it the lock that keeps a
        // sweep from it.
        let outer = self.at.parent().map(Path::to_owned);
        if let Some(outer) = outer
            .as_deref()
            .and_then(|outer| std::fs::File::open(outer).ok())
        {
            let _ = outer.set_modified(SystemTime::now());
        }
        if let Err(why) = home.drop_home() {
            tracing::warn!("cannot take {} away: {why}", self.at.display());
        }
        // Only where nothing else is in it.
        if let Some(outer) = outer {
            let _ = std::fs::remove_dir(outer);
        }
    }
}

/// `at`, where it is a directory for a home in one of the directories of homes of this machine,
/// this user's alone and reached through no link.
fn place(at: &Path) -> io::Result<()> {
    let homes = realpath(&crate::transport::road::machine()?).join("homes");
    let named = |path: &Path| path.file_name().is_some_and(homed);
    let ours = at
        .parent()
        .is_some_and(|outer| outer.parent() == Some(&homes) && named(outer) && named(at));
    let refused = |why: &dyn std::fmt::Display| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("{} is no directory for a virtual home: {why}", at.display()),
        )
    };
    if !ours {
        return Err(refused(&"homes.open answered none there"));
    }
    let dir = unlinked(at, &|_, _| false).map_err(|why| refused(&why))?;
    let _ = entries(&dir).map_err(|why| refused(&why))?;
    let mode = std::fs::symlink_metadata(at)?.permissions().mode();
    if mode & 0o077 != 0 {
        return Err(refused(&"others may reach it"));
    }
    Ok(())
}

/// Refuses the directory `at` of a home where something is beside it: a cog that ended as it took
/// one of a home's sign-ins out for another left there what it had ([`Home::answered_by`]).
fn alone(at: &Path) -> io::Result<()> {
    let outer = at.parent().unwrap_or(at);
    for name in entries(&unlinked(outer, &|_, _| false)?)? {
        if Some(name?.as_os_str()) != at.file_name() {
            return Err(io::Error::other(format!(
                "the home at {} was left half changed",
                at.display()
            )));
        }
    }
    Ok(())
}

/// [`Homing`] with a directory for a home in it, for `homes.open`: where that is.
pub fn opened() -> io::Result<(Homing, PathBuf)> {
    let homing = super::homing()?;
    let at = homing.made()?;
    Ok((homing, at))
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::symlink;

    use super::*;
    use crate::fence::seat;

    /// A user's home and a machine directory, which are this thread's for as long as it is held.
    struct User {
        at: PathBuf,
        _held: (seat::Holding, tempfile::TempDir),
    }

    impl User {
        fn new() -> User {
            let held = tempfile::tempdir().unwrap();
            let at = realpath(held.path());
            for name in ["run", ".x"] {
                fs::DirBuilder::new().create(at.join(name)).unwrap();
            }
            fs::set_permissions(at.join("run"), fs::Permissions::from_mode(0o700)).unwrap();
            fs::write(at.join(".x/a"), "the user's").unwrap();
            let env = [("HOME", at.clone()), ("XDG_RUNTIME_DIR", at.join("run"))];
            let env = env.map(|(name, at)| (name.into(), at.into_os_string()));
            let holding = seat::hold(Some(env.into()), None);
            User {
                at,
                _held: (holding, held),
            }
        }
    }

    fn spec(at: &Path) -> Virtual {
        Virtual {
            variable: "X".into(),
            default: ".x".into(),
            rewrites: vec!["a".into()],
            at: at.to_str().unwrap().into(),
            ..Virtual::default()
        }
    }

    /// Puts a link to `to` where the directory `at` is, which is moved out of its way.
    fn replaced(at: &Path, to: &Path) {
        fs::rename(at, at.with_extension("moved")).unwrap();
        symlink(to, at).unwrap();
    }

    /// A home is built in the directory that was made for it, of a turn's own or kept between
    /// turns: where a link is in its place, the turn has none, and what that leads to stays as
    /// it is.
    #[test]
    fn a_home_is_built_through_no_link() {
        for kept in [false, true] {
            for full in [false, true] {
                let user = User::new();
                let elsewhere = user.at.join("elsewhere");
                fs::create_dir(&elsewhere).unwrap();
                if full {
                    fs::write(elsewhere.join("kept"), "kept").unwrap();
                }
                let opened = kept.then(|| opened().unwrap());
                let at = opened.as_ref().map_or(Path::new(""), |one| &one.1);
                let fence = Fence {
                    write: vec![user.at.to_str().unwrap().into()],
                    ..Fence::default()
                };
                // Asked once the directory is there, and before anything is built in it.
                let held = |fence: &Fence| {
                    let made = fence.write.last().unwrap();
                    replaced(Path::new(made), &elsewhere);
                    Ok(fence.clone())
                };
                let lodgings = Lodgings::default();
                let lodged = lodgings.lodge(&spec(at), Some(&fence), held, Answers::default());
                let why = lodged.err().expect("no home is built");
                assert!(matches!(why, Homeless::Unbuilt(_)), "{why}");
                let left = fs::read_dir(&elsewhere).unwrap().count();
                assert_eq!(left, usize::from(full), "{kept}");
            }
        }
    }

    /// Where a link is in the place of a home that was opened, neither is one built nor one closed.
    #[test]
    fn a_link_where_a_home_was_opened_is_no_home() {
        let user = User::new();
        let elsewhere = user.at.join("elsewhere");
        fs::create_dir(&elsewhere).unwrap();
        let (homing, at) = opened().unwrap();
        assert_eq!(at.parent(), Some(&*homing.dir));
        replaced(&at, &elsewhere);
        let lodgings = Lodgings::default();
        let held = |fence: &Fence| Ok(fence.clone());
        let lodged = lodgings.lodge(&spec(&at), None, held, Answers::default());
        assert!(lodged.is_err());
        assert!(lodgings.close(at.to_str().unwrap()).is_err());
        assert_eq!(fs::read_dir(&elsewhere).unwrap().count(), 0);
    }

    /// The directory for a home is made in the one of homes that is held, whatever has been put
    /// in the place of that since.
    #[test]
    fn a_directory_for_a_home_is_made_in_the_one_held() {
        let user = User::new();
        let elsewhere = user.at.join("elsewhere");
        fs::create_dir(&elsewhere).unwrap();
        let homing = super::super::homing().unwrap();
        replaced(&homing.dir, &elsewhere);
        let made = homing.made().unwrap();
        assert!(fs::symlink_metadata(&made).is_err());
        assert_eq!(fs::read_dir(&elsewhere).unwrap().count(), 0);
        let moved = homing.dir.with_extension("moved");
        assert!(moved.join(made.file_name().unwrap()).is_dir());
    }
}
