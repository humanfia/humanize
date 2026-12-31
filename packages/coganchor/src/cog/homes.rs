//! A CLI's virtual home: a directory standing in for its own home for one process of it, built
//! as it starts and dropped when it stops. Port of `hmz.coganchor.homes` (`Virtual`, `build`,
//! `Home.drop`, `_respelled`, `SCRIPT`, `BACK`, `words`) and the `atomic.writes` dropping
//! uses; the mergers it names are [`crate::cog::mergers`]. [Unit 14]
//!
//! - what the CLI rewrites (`Virtual::rewrites`) is a *copy* of the user's own, so what it
//!   writes lands in the copy and goes with it;
//! - everything else of the user's home is *linked*, so credentials, caches and conversations
//!   are the ones it always reads and writes; a link the CLI replaced by renaming a file over
//!   it is written back as the home is dropped ([`Home::drop_home`]), unless what is there is
//!   newer;
//! - the skills directory (`Virtual::lodges`) is a directory of links to each of the user's
//!   skills, with the flow's beside them;
//! - what [`Virtual::own`], `copies`, `scoped` and `files` name is the home's own instead
//!   ([`own`]).
//!
//! It is built and written back outside the fence of the program it is for, by what that fence
//! lets the program reach ([`reach`]).

mod answers;
mod lodge;
mod own;
pub(crate) mod paths;
mod reach;
mod records;
pub mod respeller;
mod scripts;
mod sqlite;

use std::cell::RefCell;
use std::collections::{HashMap, HashSet};
use std::ffi::{OsStr, OsString};
use std::fs;
use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use nix::errno::Errno;
use nix::fcntl::{OFlag, open, openat};
use nix::sys::stat::{Mode, mkdirat};
use nix::unistd::{UnlinkatFlags, unlinkat};
use serde_json::{Map, Value};

use crate::beneath::Root;
use crate::cog::mergers::{self, pyjson};

pub use answers::{Answers, Pairs};
pub use lodge::{Homeless, Lodged, Lodgings, finish, opened};
pub use paths::realpath;
pub use reach::Judge;
pub use scripts::{BACK, SCRIPT, words};

/// What one CLI's virtual home is made of, wherever it is built: `hmz.coganchor.homes.Virtual`,
/// field for field (its docstring says what each is).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Virtual {
    /// The variable that moves the CLI's home, set to the virtual one; "" for a CLI only a
    /// flag moves.
    pub variable: String,
    /// Where that home is under the user's own where the variable is unset.
    pub default: String,
    /// What under that home is copied rather than linked, relative to it.
    pub rewrites: Vec<String>,
    /// Of those, the ones kept outside the home while the variable is unset, as `(path under
    /// the home, path under ~)`.
    pub outside: Vec<(String, String)>,
    /// The user-level skills directory under the home, or "".
    pub lodges: String,
    /// A variable keeping where the CLI looks for its sign-in where the user's home puts it.
    pub secures: String,
    /// Globs of names directly under the home that are neither linked nor made.
    pub private: Vec<String>,
    /// Names directly under the home whose directory is made in the user's where missing.
    pub made: Vec<String>,
    /// Globs of names the CLI may make that are moved into the user's home as it is dropped.
    pub kept: Vec<String>,
    /// The flow's own skills, as `(name, the directory holding its SKILL.md)`.
    pub skills: Vec<(String, String)>,
    /// The flag that moves the home where no variable does, or "".
    pub flag: String,
    /// What a driver merges in once it is built, as `(merger, its argument as JSON)`.
    pub merges: Vec<(String, String)>,
    /// Where the CLI writes down paths of its home, as `(database glob, table, column)`.
    pub records: Vec<(String, String, String)>,
    /// The absolute directory its conversations are kept in instead of the user's home, or "".
    pub keeps: String,
    /// The directory `homes.open` answered that it is built in and kept in between turns, or ""
    /// for one of the turn's own.
    pub at: String,
    /// Directories under the home that are its own, holding a link to each entry of the user's
    /// that no other key names, as `(path, "back" or "")`: with "back", what is made or changed
    /// beneath goes back to the user's. `*` in a name is any run of characters, of a directory
    /// that is no link.
    pub own: Vec<(String, String)>,
    /// Files and directories under the home that are copies of the user's, `*` as in `own`.
    pub copies: Vec<String>,
    /// Names directly in the home that are links to directories of the driver's, as
    /// `(name, absolute directory)`.
    pub scoped: Vec<(String, String)>,
    /// Files written into the home once all else is there, as `(path, bytes in base64)`.
    pub files: Vec<(String, String)>,
}

impl Virtual {
    /// Reads `--home JSON`: what `Virtual.dumps` wrote, and refuses what `Virtual` refuses.
    pub fn loads(said: &str) -> Result<Virtual, String> {
        let wrong = || format!("not a virtual home: {said:?}");
        let held: Value =
            serde_json::from_str(said).map_err(|error| format!("{}: {error}", wrong()))?;
        let held = held.as_object().ok_or_else(wrong)?;
        let text = |key: &str, required: bool| -> Result<String, String> {
            match held.get(key) {
                Some(Value::String(one)) => Ok(one.clone()),
                None if !required => Ok(String::new()),
                _ => Err(wrong()),
            }
        };
        let tuples =
            |key: &str, width: usize, required: bool| -> Result<Vec<Vec<String>>, String> {
                let items = match held.get(key) {
                    Some(Value::Array(items)) => items,
                    None if !required => return Ok(Vec::new()),
                    _ => return Err(wrong()),
                };
                items
                    .iter()
                    .map(|item| {
                        let strings = |all: &Vec<Value>| -> Option<Vec<String>> {
                            all.iter()
                                .map(|one| one.as_str().map(str::to_owned))
                                .collect()
                        };
                        match (width, item) {
                            (0, Value::String(one)) => Some(vec![one.clone()]),
                            (0, _) => None,
                            (_, Value::Array(all)) if all.len() == width => strings(all),
                            _ => None,
                        }
                        .ok_or_else(wrong)
                    })
                    .collect()
            };
        let names = |key: &str| -> Result<Vec<String>, String> {
            Ok(tuples(key, 0, true)?.into_iter().flatten().collect())
        };
        let pairs = |key: &str, required: bool| -> Result<Vec<(String, String)>, String> {
            Ok(tuples(key, 2, required)?
                .into_iter()
                .map(|mut one| {
                    let second = one.pop().unwrap_or_default();
                    (one.pop().unwrap_or_default(), second)
                })
                .collect())
        };
        let spec = Virtual {
            variable: text("variable", true)?,
            default: text("default", true)?,
            rewrites: names("rewrites")?,
            outside: pairs("outside", true)?,
            lodges: text("lodges", true)?,
            secures: text("secures", true)?,
            private: names("private")?,
            made: names("made")?,
            kept: names("kept")?,
            skills: pairs("skills", true)?,
            flag: text("flag", false)?,
            merges: pairs("merges", false)?,
            records: tuples("records", 3, false)?
                .into_iter()
                .map(|one| (one[0].clone(), one[1].clone(), one[2].clone()))
                .collect(),
            keeps: text("keeps", false)?,
            at: text("at", false)?,
            own: pairs("own", false)?,
            copies: tuples("copies", 0, false)?.into_iter().flatten().collect(),
            scoped: pairs("scoped", false)?,
            files: pairs("files", false)?,
        };
        spec.checked()?;
        Ok(spec)
    }

    /// It, as the one JSON line `Virtual.dumps` writes: the same bytes.
    pub fn dumps(&self) -> String {
        let strings =
            |all: &[String]| Value::Array(all.iter().cloned().map(Value::String).collect());
        let pairs = |all: &[(String, String)]| {
            Value::Array(
                all.iter()
                    .map(|(one, other)| {
                        Value::Array(vec![one.clone().into(), other.clone().into()])
                    })
                    .collect(),
            )
        };
        let mut held = Map::new();
        held.insert("variable".into(), self.variable.clone().into());
        held.insert("default".into(), self.default.clone().into());
        held.insert("rewrites".into(), strings(&self.rewrites));
        held.insert("outside".into(), pairs(&self.outside));
        held.insert("lodges".into(), self.lodges.clone().into());
        held.insert("secures".into(), self.secures.clone().into());
        held.insert("private".into(), strings(&self.private));
        held.insert("made".into(), strings(&self.made));
        held.insert("kept".into(), strings(&self.kept));
        held.insert("skills".into(), pairs(&self.skills));
        held.insert("flag".into(), self.flag.clone().into());
        held.insert("merges".into(), pairs(&self.merges));
        held.insert(
            "records".into(),
            Value::Array(
                self.records
                    .iter()
                    .map(|(one, table, column)| {
                        Value::Array(vec![
                            one.clone().into(),
                            table.clone().into(),
                            column.clone().into(),
                        ])
                    })
                    .collect(),
            ),
        );
        held.insert("keeps".into(), self.keeps.clone().into());
        // What Python's `Virtual` has not, only where it says something.
        if !self.at.is_empty() {
            held.insert("at".into(), self.at.clone().into());
        }
        if !self.copies.is_empty() {
            held.insert("copies".into(), strings(&self.copies));
        }
        for (key, all) in [
            ("own", &self.own),
            ("scoped", &self.scoped),
            ("files", &self.files),
        ] {
            if !all.is_empty() {
                held.insert(key.into(), pairs(all));
            }
        }
        pyjson::dumps(&Value::Object(held), pyjson::Layout::Compact)
    }

    /// `Virtual.__post_init__`: refuses a virtual home that would name something outside
    /// itself.
    pub fn checked(&self) -> Result<(), String> {
        for name in [&self.variable, &self.secures] {
            if !name.is_empty() && !name.chars().all(|one| one == '_' || one.is_alphanumeric()) {
                return Err(format!("unsupported variable {name:?}"));
            }
        }
        if self.variable.is_empty() && !self.flag.starts_with("--") {
            return Err("a virtual home needs the variable or the flag that moves it".into());
        }
        let named = std::iter::once(&self.default)
            .chain(&self.rewrites)
            .chain(self.outside.iter().map(|(_, there)| there))
            .chain(std::iter::once(&self.lodges))
            .chain(&self.made)
            .chain(self.skills.iter().map(|(name, _)| name));
        for one in named {
            if one.starts_with('/') || one.split('/').any(|part| part == "..") {
                return Err(format!("unsupported path {one:?} in a virtual home"));
            }
        }
        if !self.keeps.is_empty() && !self.keeps.starts_with('/') {
            return Err(format!(
                "unsupported directory {:?} to keep sessions in",
                self.keeps
            ));
        }
        self.apart()
    }

    /// The user's own home for this CLI, as a process with that environment finds it.
    pub fn real(&self, environ: &HashMap<String, String>) -> PathBuf {
        if let Some(moved) = environ
            .get(&self.variable)
            .filter(|one| !self.variable.is_empty() && !one.is_empty())
        {
            return paths::pure(moved);
        }
        in_home(environ, &self.default)
    }
}

/// `environ.get("HOME") or Path.home()`.
fn user_home(environ: &HashMap<String, String>) -> String {
    if let Some(home) = environ.get("HOME").filter(|one| !one.is_empty()) {
        return home.clone();
    }
    crate::fence::wrap::home()
}

/// A place in it. `/` is the home of some: what is in it has one slash before it.
fn in_home(environ: &HashMap<String, String>, within: &str) -> PathBuf {
    let home = user_home(environ);
    paths::pure(&format!("{}/{within}", home.trim_end_matches('/')))
}

/// Whether the agent a home is for may reach a path, every link in it followed.
pub type Reaches = Box<dyn Fn(&str) -> bool + Send + Sync>;

/// What [`build_with`] takes beside the virtual home: `build`'s keyword arguments.
pub struct Options {
    /// The directory to make the home in, or `None` for the system's temporary one.
    pub under: Option<PathBuf>,
    /// What a supervisor answers a path of the user's home with: a provider's own copy of a
    /// credential, which is copied in its place and written back to.
    pub answered: Answers,
    /// Whether the agent may read a path: a file it may not is never copied in.
    pub readable: Reaches,
    /// Whether it may write one: where the home is written back to as it is dropped.
    pub writable: Reaches,
    /// What the fences the program was held to let it reach, all of which are asked too.
    pub judges: Vec<Arc<Judge>>,
    /// The directory, made and empty, that is to be the home, rather than one made in `under`.
    pub at: Option<PathBuf>,
    /// The `coganchor` that is started to read a database, or `None` for the one that runs.
    pub program: Option<PathBuf>,
}

impl Default for Options {
    fn default() -> Options {
        Options {
            under: None,
            answered: Answers::default(),
            readable: Box::new(|_| true),
            writable: Box::new(|_| true),
            judges: Vec::new(),
            at: None,
            program: None,
        }
    }
}

/// A virtual home built on this machine: `hmz.coganchor.homes.Home`.
pub struct Home {
    /// Where it is, every link in its path followed: the spelling a CLI is told.
    dir: PathBuf,
    /// The user's own home it stands for.
    real: PathBuf,
    /// What of the environment it was built in said where that is.
    environ: HashMap<String, String>,
    /// The variables a process started in it is started with.
    sets: Vec<(String, String)>,
    /// Globs of what of it is moved into the user's home as it is dropped.
    kept: Vec<String>,
    /// What the CLI is told after its own name: the flag naming it, for one no variable moves.
    argv: Vec<String>,
    /// The names directly in it that were links when it was built, written back if replaced.
    linked: Vec<OsString>,
    /// Where the CLI writes down paths of this home.
    records: Vec<(String, String, String)>,
    /// Where its conversations are kept instead of `real`, if anywhere.
    keeps: Option<PathBuf>,
    /// The names of `linked` that were links into `keeps`.
    held: Vec<OsString>,
    options: Options,
    /// What it is made of, and what of it is its own rather than linked.
    spec: Virtual,
    owned: own::Owned,
    /// What was in it once it was built.
    layout: answers::Layout,
    /// What of it is a copy of a file kept outside the user's home, and of which.
    outside: Vec<(String, PathBuf)>,
    /// What answered some of it until something else was to, where that could not be done.
    spoiled: Option<Answers>,
    /// It, held open: what is written back out of it is reached from here through no link.
    root: Root,
    /// The directory it was built in, held while it is and taken away as it goes
    /// ([`Homing`]); `None` for one built where its caller said.
    homed: Option<Homing>,
    /// What counts it, until it is taken away.
    standing: Option<lodge::Standing>,
}

/// A directory a home is built in: `hmz.<8>` in `homes` of this machine's directory, `0700`,
/// which no fence reaches, locked for as long as this is held, as `homes.homing` makes one for
/// an agent of this machine's; taken away, with all in it, as this is dropped.
pub struct Homing {
    /// Where it is: in `homes`, as [`homing_in`] was told it.
    dir: PathBuf,
    /// `homes`, held open: what it is taken away from, never through a link.
    homes: OwnedFd,
    /// Its lock, which a sweep finds taken.
    lock: fs::File,
}

impl Homing {
    /// Lets go of its lock, and leaves it and all in it: for a sweep, once that is old.
    pub fn left(mut self) {
        self.dir = PathBuf::new();
    }
}

impl Drop for Homing {
    fn drop(&mut self) {
        // Before its lock goes, with the rest of it, from `homes` as it is held.
        if let Some(name) = self.dir.file_name() {
            let _ = crate::beneath::raze(&self.homes, name);
        }
    }
}

/// How long a directory of homes is left alone before a sweep may take it as one left behind:
/// its maker locks it as soon as it is made, so this only covers the moment between the two
/// (`homes._SWEPT_AFTER`).
const SWEPT_AFTER: std::time::Duration = std::time::Duration::from_secs(60);

/// How `homes`, and a directory of homes in it, are held: to be read or locked, never through a
/// link at their own name (`homes._HELD`).
pub(crate) const HELD: OFlag = OFlag::O_RDONLY
    .union(OFlag::O_DIRECTORY)
    .union(OFlag::O_NOFOLLOW)
    .union(OFlag::O_CLOEXEC);

/// Makes a [`Homing`]; those whose maker went without taking theirs away -- killed, or
/// crashed -- swept away first, as `homes.homing` sweeps them.
pub fn homing() -> io::Result<Homing> {
    homing_in(&realpath(&crate::transport::road::machine()?).join("homes"))
}

/// [`homing`], in `root`: made `0700` where it is missing, and refused where it is not what the
/// machine directory must be, a directory of this user's that nobody else can write
/// (`road::private_directory`). It is then held open, and making the directory of homes in it,
/// locking it, sweeping those left behind and taking it away all go through that descriptor,
/// never through a link (`homes.homing`).
fn homing_in(root: &Path) -> io::Result<Homing> {
    match fs::DirBuilder::new().mode(0o700).create(root) {
        Err(why) if why.kind() != io::ErrorKind::AlreadyExists => return Err(why),
        _ => {}
    }
    if !crate::transport::road::private_directory(root)? {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!(
                "{} is not a directory of this user's that nobody else can write",
                root.display()
            ),
        ));
    }
    let homes = open(root, HELD, Mode::empty())?;
    swept(&homes);
    let name = made_in(&homes)?;
    let lock = openat(&homes, name.as_str(), HELD, Mode::empty()).map_err(|why| {
        let _ = unlinkat(&homes, name.as_str(), UnlinkatFlags::RemoveDir);
        io::Error::from(why)
    })?;
    let homing = Homing {
        dir: root.join(name),
        homes,
        lock: lock.into(),
    };
    locked(&homing.lock)?;
    Ok(homing)
}

/// Takes the lock on a directory `held` opens, never waiting.
fn locked(held: &fs::File) -> io::Result<()> {
    use std::os::fd::AsRawFd;
    // SAFETY: `flock` on a descriptor `held` owns, never waiting.
    if unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

/// Takes away each directory of homes its maker left behind in `homes`, held open
/// (`homes._swept`): one named as [`mkdtemp`] names them, held through no link, old enough that
/// no maker can still be about to lock it -- told before its lock is tried, since a lock tried
/// on one just made would fail its maker's, and again under the lock -- and found unlocked; the
/// lock held until it is gone.
fn swept(homes: &OwnedFd) {
    let Ok(names) = crate::beneath::entries(homes) else {
        return;
    };
    for name in names.flatten() {
        if !homed(&name) {
            continue;
        }
        let Ok(held) = openat(homes, name.as_os_str(), HELD, Mode::empty()).map(fs::File::from)
        else {
            continue;
        };
        let old = || {
            held.metadata()
                .and_then(|seen| seen.modified())
                .ok()
                .and_then(|when| when.elapsed().ok())
                .is_some_and(|age| age > SWEPT_AFTER)
        };
        if old() && locked(&held).is_ok() && old() {
            let _ = crate::beneath::raze(homes, &name);
        }
    }
}

/// Whether `name` is one [`mkdtemp`] makes, a virtual home's or a directory of homes': `hmz.`
/// and eight of [`CHARACTERS`] (`homes._HOMED`).
pub(crate) fn homed(name: &std::ffi::OsStr) -> bool {
    name.to_str()
        .and_then(|name| name.strip_prefix("hmz."))
        .is_some_and(|rest| rest.len() == 8 && rest.bytes().all(|one| CHARACTERS.contains(&one)))
}

/// This process's environment, as Python's `os.environ` holds it (what is not UTF-8 left out).
fn environment() -> HashMap<String, String> {
    crate::fence::seat::vars_os()
        .into_iter()
        .filter_map(|(key, value)| Some((key.into_string().ok()?, value.into_string().ok()?)))
        .collect()
}

/// Builds one virtual home on this machine, for one process of the CLI about to start in
/// `environ`: `homes.build`.
///
/// # Errors
///
/// Whatever stopped it being built -- a turn that must not run, since a CLI pointed at half a
/// home is one that has lost its settings -- with nothing of it left; `InvalidInput` for a
/// merge no merger has, and whatever a merger refused.
pub fn build_with(
    spec: &Virtual,
    environ: &HashMap<String, String>,
    options: Options,
) -> io::Result<Home> {
    let real = spec.real(environ);
    let dir = match &options.at {
        Some(at) => realpath(at),
        None => realpath(&mkdtemp(options.under.as_deref())?),
    };
    let root = Root::led(&dir, &dir)?;
    if crate::beneath::entries(root.fd())?.next().is_some() {
        return Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            format!("{} is not empty", dir.display()),
        ));
    }
    let laying = own::Laying {
        spec,
        real: &real,
        options: &options,
        home: &root,
    };
    let outside = outside(spec, environ);
    let built = built(&outside, &dir, &laying).and_then(|(linked, mut owned)| {
        let mut theirs: Vec<OsString> = Vec::new();
        for (name, argument) in &spec.merges {
            let said: Value = serde_json::from_str(argument)
                .map_err(|error| io::Error::new(io::ErrorKind::InvalidInput, error))?;
            let reaches = |write| {
                let options = &options;
                move |path: &str| options.reaches(Path::new(path), write)
            };
            theirs.extend(
                mergers::merge(name, &dir, &said, &reaches(false), &reaches(true))?
                    .into_iter()
                    .map(OsString::from),
            );
        }
        laying.files(&owned)?;
        laying.built(&mut owned);
        let layout = laying.layout(&owned)?;
        Ok((linked, theirs, owned, layout))
    });
    let ((linked, held), theirs, owned, layout) = match built {
        Ok(one) => one,
        Err(error) => {
            // The directory itself is its maker's, where the caller said it.
            let _ = match options.at {
                Some(_) => crate::beneath::empty(root.fd()),
                None => removed(&dir),
            };
            return Err(error);
        }
    };
    // What a merge made the home's own in place of a link is the driver's, never written back
    // -- unless the merger said its files are still the user's.
    let linked: Vec<OsString> = linked
        .into_iter()
        .filter(|one| is_link(&dir.join(one)) || theirs.contains(one))
        .collect();
    let held: Vec<OsString> = held
        .into_iter()
        .filter(|one| linked.contains(one))
        .collect();
    // Paths an earlier home never dropped wrote down, followed before the CLI reads them.
    records::Respelling {
        at: &dir,
        records: &spec.records,
        options: &options,
        theirs: &|below| spec.theirs(&real, below),
        which: &|_, linked| linked,
        left: true,
    }
    .said();
    let mut sets = Vec::new();
    if !spec.variable.is_empty() {
        sets.push((spec.variable.clone(), dir.to_string_lossy().into_owned()));
    }
    let mut argv = Vec::new();
    if !spec.flag.is_empty() {
        // Relative to where the default home is, the only way such a flag takes one.
        let whence = in_home(environ, &spec.default);
        let parent = whence.parent().unwrap_or(Path::new("/"));
        argv.push(format!("{}={}", spec.flag, paths::relpath(&dir, parent)));
    }
    if !spec.secures.is_empty() && !environ.contains_key(&spec.secures) {
        // The user's own value of the home variable, or nothing: Claude Code names its
        // keychain item and finds `.credentials.json` by this.
        let theirs = environ.get(&spec.variable).cloned().unwrap_or_default();
        sets.push((spec.secures.clone(), theirs));
    }
    Ok(Home {
        dir,
        real,
        environ: said_in(spec, environ),
        sets,
        kept: spec.kept.clone(),
        argv,
        linked,
        records: spec.records.clone(),
        keeps: (!spec.keeps.is_empty()).then(|| paths::pure(&spec.keeps)),
        held,
        options,
        spec: spec.clone(),
        owned,
        layout,
        outside,
        spoiled: None,
        root,
        homed: None,
        standing: None,
    })
}

/// What of `environ` a home of `spec` is built by.
fn said_in(spec: &Virtual, environ: &HashMap<String, String>) -> HashMap<String, String> {
    let names = ["HOME", &spec.variable, &spec.secures];
    let of = |name: &str| Some((name.to_owned(), environ.get(name)?.clone()));
    names.into_iter().filter_map(of).collect()
}

/// A home and what is to answer the user's paths in it instead: which of its paths that is so of.
struct Between<'a> {
    home: &'a Home,
    others: &'a Answers,
    /// Of the user's paths, each looked at more than once.
    directories: RefCell<answers::Directories>,
}

impl Between<'_> {
    fn spellings(&self, at: &str) -> Vec<String> {
        let theirs = self.home.whence(at);
        self.directories.borrow_mut().spellings(&theirs)
    }

    /// Whether the others answer what `at` of the home stands for with another file than it was
    /// taken from, and goes back to.
    fn apart(&self, at: &str) -> bool {
        if self.home.spec.gives(at) {
            return false;
        }
        let spellings = self.spellings(at);
        let of = |all: &Answers| all.answer_any(&spellings).map(|(one, _)| one);
        of(&self.home.options.answered) != of(self.others)
    }

    /// Whether that may be so of `at`, or of something beneath it.
    fn may_be(&self, at: &str) -> bool {
        let ours = &self.home.options.answered;
        !self.home.spec.gives(at) && ours.apart_at(self.others, &self.spellings(at))
    }
}

/// What may follow `hmz.` in a name [`mkdtemp`] picks, as `tempfile.mkdtemp` picks them.
const CHARACTERS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";

/// `tempfile.mkdtemp(prefix="hmz.", dir=under)`: a directory of its own, `0700`.
fn mkdtemp(under: Option<&Path>) -> io::Result<PathBuf> {
    let under = match under {
        Some(one) => one.to_path_buf(),
        None => std::env::temp_dir(),
    };
    let under = if under.is_absolute() {
        under
    } else {
        std::env::current_dir()?.join(under)
    };
    loop {
        let at = under.join(named());
        match fs::DirBuilder::new().mode(0o700).create(&at) {
            Ok(()) => return Ok(at),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
}

/// [`mkdtemp`] in the directory `dir` holds: its name there.
pub(crate) fn made_in(dir: &OwnedFd) -> io::Result<String> {
    loop {
        let name = named();
        match mkdirat(dir, name.as_str(), Mode::from_bits_truncate(0o700)) {
            Err(Errno::EEXIST) => {}
            made => return made.map(|()| name).map_err(io::Error::from),
        }
    }
}

/// A name [`homed`] matches, picked as `tempfile.mkdtemp` picks one: `hmz.` and eight of
/// [`CHARACTERS`].
fn named() -> String {
    let rest: String = (0..8)
        .map(|_| CHARACTERS[rand::random_range(0..CHARACTERS.len())] as char)
        .collect();
    format!("hmz.{rest}")
}

/// Removes the home at `dir`, with all in it, whatever the program made of the modes there and
/// however deep it goes.
fn removed(dir: &Path) -> io::Result<()> {
    let (Some(parent), Some(name)) = (dir.parent(), dir.file_name()) else {
        return Err(Errno::EISDIR.into());
    };
    crate::beneath::raze(&crate::beneath::unlinked(parent, &|_, _| false)?, name)
}

/// What a home of `spec` copies from outside the user's home for the CLI, and where that is: none
/// where that home is moved.
fn outside(spec: &Virtual, environ: &HashMap<String, String>) -> Vec<(String, PathBuf)> {
    let moved = environ
        .get(&spec.variable)
        .is_some_and(|one| !one.is_empty() && !spec.variable.is_empty());
    let all = spec
        .outside
        .iter()
        .filter(|(name, _)| !moved && spec.rewrites.contains(name));
    all.map(|(name, there)| (name.clone(), in_home(environ, there)))
        .collect()
}

fn is_link(at: &Path) -> bool {
    fs::symlink_metadata(at).is_ok_and(|one| one.file_type().is_symlink())
}

/// Python's `fnmatch.fnmatchcase(name, one)` for any of `globs`.
fn globbed(name: &str, globs: &[String]) -> bool {
    globs.iter().any(|one| paths::fnmatch(name, one))
}

/// `at.symlink_to(to)`, leaving one already there as it is: whether it linked it.
fn link(at: &Path, to: &Path) -> io::Result<bool> {
    match std::os::unix::fs::symlink(to, at) {
        Ok(()) => Ok(true),
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => Ok(false),
        Err(error) => Err(error),
    }
}

/// The names directly in a home that it links to the user's home or to where conversations are
/// kept, and of those the latter.
type Linked = (Vec<OsString>, Vec<OsString>);

/// Fills a virtual home in (`homes._built`), returning what it linked and what is its own.
fn built(
    outside: &[(String, PathBuf)],
    at: &Path,
    laying: &own::Laying,
) -> io::Result<(Linked, own::Owned)> {
    let own::Laying {
        spec,
        real,
        options,
        ..
    } = *laying;
    let mut linked = Vec::new();
    let mut held = Vec::new();
    let keeps = (!spec.keeps.is_empty()).then(|| paths::pure(&spec.keeps));
    let sessions = keeps.clone().unwrap_or_else(|| real.to_path_buf());
    for one in &spec.rewrites {
        let mut whence = paths::pure(&format!("{}/{one}", real.display()));
        if let Some((_, there)) = outside.iter().rfind(|(name, _)| name == one) {
            whence.clone_from(there);
        }
        let source = options.answers(whence);
        let into = paths::pure(&format!("{}/{one}", at.display()));
        if let Some(parent) = into.parent() {
            fs::create_dir_all(parent)?;
        }
        let Ok(place) = reach::Place::of(&source) else {
            continue;
        };
        let Ok(Some(what)) = place.seen() else {
            continue;
        };
        if what.is_dir() {
            // A directory the CLI writes into starts empty: none of the user's is read back.
            match fs::create_dir(&into) {
                Err(error) if !(error.kind() == io::ErrorKind::AlreadyExists && into.is_dir()) => {
                    return Err(error);
                }
                _ => {}
            }
        } else if what.is_file() {
            let file = match options.read(&place) {
                Ok(Some(file)) => file,
                Err(error) if !options.judged() || !reach::withheld(&error) => return Err(error),
                _ => {
                    tracing::warn!(
                        "not copying {}: the agent may not read it",
                        source.display()
                    );
                    continue;
                }
            };
            let into = reach::Place::of(&into)?;
            if into.seen()?.is_some() {
                crate::beneath::remove_in(&into.dir, &into.name)?;
            }
            let mode = what.mode() & 0o7777;
            reach::put(
                &into.dir,
                &into.name,
                reach::From::File(&file),
                mode,
                Some(&what),
            )?;
        }
    }
    let copied: Vec<&str> = spec
        .rewrites
        .iter()
        .map(|one| one.split('/').next().unwrap_or(""))
        .collect();
    let made = || {
        // One below a directory is made with that directory, where that is the home's own.
        let below = |name: &str| {
            spec.own
                .iter()
                .any(|(one, _)| own::named(own::parted(name).0, one))
        };
        spec.made
            .iter()
            .filter(move |name| **name != spec.lodges && !below(name))
    };
    for name in made().filter(|name| !copied.contains(&name.as_str())) {
        if !name.contains('.') {
            options.made(&sessions.join(name))?;
        } else if !sessions.is_dir() {
            options.made(&sessions)?;
        }
    }
    let owned = laying.owned()?;
    // What a key gave the home already stays as it is, and what one leaves out stays out.
    let link = |name: &OsStr, to: &Path| -> io::Result<bool> {
        Ok(!spec.takes(&crate::proto::json::from_os(name)) && link(&at.join(name), to)?)
    };
    for name in made().filter(|name| !copied.contains(&name.as_str())) {
        if link(OsStr::new(name), &sessions.join(name))? {
            linked.push(OsString::from(name));
            held.push(OsString::from(name));
        }
    }
    if let Some(keeps) = keeps.as_ref().filter(|_| !spec.kept.is_empty()) {
        // A database named for its schema's version: whichever the user's home or the kept
        // directory has, linked to the kept one -- there or not yet.
        options.made(keeps)?;
        let mut names = std::collections::BTreeSet::new();
        for root in [real, keeps.as_path()] {
            // Matched as Python spells a name it cannot decode, linked by its own bytes.
            let listed = options.listed(&options.answers(root.to_owned()))?;
            let listed = listed.map(|listing| listing.names);
            names.extend(
                listed
                    .into_iter()
                    .flatten()
                    .filter(|name| globbed(&name.to_string_lossy(), &spec.kept)),
            );
        }
        for name in names {
            if link(&name, &keeps.join(&name))? {
                linked.push(name.clone());
                held.push(name);
            }
        }
    }
    let theirs = options.listed(&options.answers(real.to_path_buf()))?;
    for name in theirs.into_iter().flat_map(|one| one.names) {
        let said = name.to_string_lossy();
        if copied.contains(&&*said) || said == spec.lodges.as_str() || globbed(&said, &spec.private)
        {
            continue;
        }
        if link(&name, &real.join(&name))? {
            linked.push(name);
        }
    }
    let link = self::link;
    if !spec.lodges.is_empty() {
        let into = paths::pure(&format!("{}/{}", at.display(), spec.lodges));
        fs::create_dir_all(&into)?;
        let theirs = paths::pure(&format!("{}/{}", real.display(), spec.lodges));
        for name in options
            .listed(&options.answers(theirs.clone()))?
            .into_iter()
            .flat_map(|one| one.names)
        {
            if !spec.skills.iter().any(|(one, _)| *one.as_str() == *name) {
                link(&into.join(&name), &theirs.join(&name))?;
            }
        }
        for (name, whence) in &spec.skills {
            link(&into.join(name), &paths::pure(whence))?;
        }
    }
    laying.scoped()?;
    Ok(((linked, held), owned))
}

impl Home {
    /// Its directory.
    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// The user's own home it stands for.
    pub fn real(&self) -> &Path {
        &self.real
    }

    /// The names directly in it that are links to the user's home (or to where conversations
    /// are kept), written back as it is dropped where the CLI replaced one.
    pub fn linked(&self) -> &[OsString] {
        &self.linked
    }

    /// The variables pointing the CLI at it, to set over the environment it would have had.
    pub fn environ(&self) -> Vec<(OsString, OsString)> {
        self.sets
            .iter()
            .map(|(key, value)| (key.into(), value.into()))
            .collect()
    }

    /// Arguments to put after the program's name.
    pub fn argv(&self) -> Vec<OsString> {
        self.argv.iter().map(OsString::from).collect()
    }

    /// Writes back what the session changed, respells its records, and removes the directory
    /// (`Home.drop`). Takes away the copies and the links, never what a link points at. Never fails
    /// on what it could not write back, which is logged, nor on what it could not remove.
    pub fn drop_home(self) -> io::Result<()> {
        let _moved = match &self.spoiled {
            None => self.written_back(&|_| true),
            // Nobody knows whose the rest is.
            Some(others) => {
                tracing::warn!(
                    "what cred answers in {} is not written back: whose it is is not known",
                    self.dir.display()
                );
                let between = self.between(others);
                self.written_back(&|at| !between.apart(at))
            }
        };
        // What may be a sign-in goes before anything that may take long, or not go at all.
        for at in self.spec.rewrites.iter().chain(self.owned.brought()) {
            let (parent, name) = own::parted(at);
            let gone = self
                .root
                .unlinked(parent, &|_, _| false)
                .and_then(|dir| crate::beneath::raze(&dir, &crate::proto::json::to_os(name)));
            if let Err(why) = gone
                && !reach::missing(&why)
            {
                tracing::warn!("could not remove {}: {why}", self.dir.join(at).display());
            }
        }
        // `shutil.rmtree(at, ignore_errors=True)`: what cannot be removed is left.
        if let Err(why) = removed(&self.dir) {
            tracing::warn!("could not remove {}: {why}", self.dir.display());
        }
        // And the directory it was built in goes with `homed`.
        Ok(())
    }

    /// Writes back what the session changed of the paths that `concerns` says, and respells the
    /// records there.
    ///
    /// A path of this home a database holds is said again with its links followed first,
    /// while they are there to follow. A link the CLI replaced is then written back to what it
    /// stood for (or what a supervisor answers that with): a file whole and atomically, a
    /// directory a file at a time; never over one that is newer, nor where the agent may not
    /// write, nor from a file it may not read. What the CLI made that is the user's to keep
    /// (`kept`) and that the user's home has none of yet is moved there. What could not be written
    /// back is logged.
    ///
    /// What was made or changed beneath a directory of its own with "back" goes back before the
    /// rest ([`own`]), but for a database that holds paths of the home: once those are said again,
    /// which they are as where what they name is by then.
    ///
    /// The names of what was moved there, and is not in the home any more.
    fn written_back(&self, concerns: &dyn Fn(&str) -> bool) -> Vec<OsString> {
        // Whatever the program made of its mode.
        let _ = nix::sys::stat::fchmodat(
            nix::fcntl::AT_FDCWD,
            &self.dir,
            Mode::S_IRWXU,
            nix::sys::stat::FchmodatFlags::NoFollowSymlink,
        );
        let laying = self.laying();
        let below = |path: &Path| {
            let below = path.strip_prefix(&self.dir).unwrap_or(path);
            crate::proto::json::from_os(below.as_os_str())
        };
        let databases = self
            .records
            .iter()
            .flat_map(|(pattern, ..)| paths::glob(&self.dir, pattern))
            .filter(|database| !is_link(database))
            .map(|database| below(&database))
            .collect();
        let changed = laying.write_back(&self.dir, &self.owned, &databases, concerns);
        records::Respelling {
            at: &self.dir,
            records: &self.records,
            options: &self.options,
            theirs: &|below| self.spec.theirs(&self.real, below),
            which: &|below, linked| {
                let kept = || globbed(own::parted(below).1, &self.kept);
                concerns(below) && (linked || kept() || changed.contains(below))
            },
            left: false,
        }
        .said();
        laying.write_back_databases(&self.dir, &self.owned, &changed);
        for name in &self.linked {
            let whence = match &self.keeps {
                Some(keeps) if self.held.contains(name) => keeps,
                _ => &self.real,
            };
            // Neither what is still a link nor what is gone.
            if let Err(why) = self.back(name, whence, true, concerns) {
                tracing::warn!(
                    "could not write {} back: {why}",
                    self.dir.join(name).display()
                );
            }
        }
        let mut moved = Vec::new();
        if !self.kept.is_empty() {
            // Any failure ends the moving, as Python's `contextlib.suppress(OSError)` does.
            let into = self.keeps.as_ref().unwrap_or(&self.real);
            if let Err(why) = self.moved_to(into, concerns, &mut moved) {
                tracing::warn!("could not move all of {} there: {why}", into.display());
            }
        }
        moved
    }

    fn laying(&self) -> own::Laying<'_> {
        own::Laying {
            spec: &self.spec,
            real: &self.real,
            options: &self.options,
            home: &self.root,
        }
    }

    /// What answers the paths of its program: those of the user's it was given, and each again for
    /// the home, as `--map` and as `--redirect` pairs.
    ///
    /// # Errors
    ///
    /// One cannot be said: a path of the home has a `*`, which in a pair stands for any.
    pub fn answers(&self) -> io::Result<(Pairs, Pairs)> {
        self.options
            .answered
            .spelled(&self.dir, &self.layout, &|at| {
                self.spec.theirs(&self.real, at)
            })
    }

    /// The file or directory of the user's that `at` of the home stands for.
    fn whence(&self, at: &str) -> PathBuf {
        let copied = self.outside.iter().rev().find_map(|(name, there)| {
            let rest = at.strip_prefix(name.as_str())?;
            match rest.strip_prefix('/') {
                Some(rest) => Some(there.join(crate::proto::json::to_os(rest))),
                None => rest.is_empty().then(|| there.clone()),
            }
        });
        copied.unwrap_or_else(|| self.spec.theirs(&self.real, at))
    }

    fn between<'a>(&'a self, others: &'a Answers) -> Between<'a> {
        Between {
            home: self,
            others,
            directories: RefCell::default(),
        }
    }

    /// Has `answers` answer what the user's home is asked for from now on, for the next program in
    /// this one, held to what `judge` judges by. What was answered otherwise until now is written
    /// back to what answered it, and is then as a home built now has it: what a program made there
    /// by a name of its own goes, which may be a copy of a sign-in. All else stays as the programs
    /// before left it.
    ///
    /// # Errors
    ///
    /// The program is not to run. The home is as it was, or, where it is no longer known what of it
    /// is whose, none runs in it any more.
    fn answered_by(&mut self, answers: Answers, judge: Option<Arc<Judge>>) -> io::Result<()> {
        if self.spoiled.is_some() {
            return Err(io::Error::other(
                "another account's sign-in may be left in it",
            ));
        }
        if self.options.answered == answers {
            // Which of the pairs may be answered from a copy is each turn's to say.
            self.options.answered = answers;
            return Ok(());
        }
        let between = self.between(&answers);
        let moved = self.written_back(&|at| between.apart(at));
        drop(between);
        self.led_to(&moved)?;
        // Built where this one is, whose path a merger may write down, and this one put back.
        let aside = loop {
            let aside = self.dir.with_file_name(named());
            if fs::symlink_metadata(&aside).is_err() {
                break aside;
            }
        };
        let options = Options {
            at: Some(self.dir.clone()),
            answered: answers.clone(),
            judges: judge.into_iter().collect(),
            ..Options::default()
        };
        // Nothing is to be said again for one that is only taken from.
        let spec = Virtual {
            records: Vec::new(),
            ..self.spec.clone()
        };
        fs::rename(&self.dir, &aside)?;
        let made = fs::DirBuilder::new().mode(0o700).create(&self.dir);
        let made = made.and_then(|()| build_with(&spec, &self.environ, options));
        let made = match made {
            Ok(made) => made,
            Err(why) => {
                let _ = removed(&self.dir);
                if fs::rename(&aside, &self.dir).is_err() {
                    self.spoiled = Some(answers);
                }
                return Err(why);
            }
        };
        let taken = self.taken(&made);
        let back = removed(&self.dir).and_then(|()| fs::rename(&aside, &self.dir));
        match taken.and_then(|taken| back.map(|()| taken)) {
            Ok(taken) => {
                self.became(made, &taken);
                Ok(())
            }
            Err(why) => {
                self.spoiled = Some(answers);
                Err(why)
            }
        }
    }

    /// Links each name of `moved` to where [`Home::moved_to`] took it, as if it had been there when
    /// the home was built.
    fn led_to(&mut self, moved: &[OsString]) -> io::Result<()> {
        let into = self.keeps.as_ref().unwrap_or(&self.real).clone();
        for name in moved {
            let to = into.join(name);
            if !link(&self.dir.join(name), &to)? {
                continue;
            }
            let at = crate::proto::json::from_os(name);
            self.layout.insert(at, answers::Here::Link(to));
            self.linked.push(name.clone());
            if self.keeps.is_some() {
                self.held.push(name.clone());
            }
        }
        Ok(())
    }

    /// Puts each path of `other` in place of this home's where they are answered otherwise, and
    /// takes away those that it has not: which paths, each with all beneath it.
    fn taken(&self, other: &Home) -> io::Result<Vec<String>> {
        let mut taken = Vec::new();
        self.taken_in(
            &self.between(&other.options.answered),
            "",
            self.root.fd(),
            Some(other.root.fd()),
            0,
            &mut taken,
        )?;
        Ok(taken)
    }

    /// [`Home::taken`], of the directory `at`, open in both where the other has it, `deep` down:
    /// `between` says what is answered otherwise.
    fn taken_in(
        &self,
        between: &Between<'_>,
        at: &str,
        here: &OwnedFd,
        there: Option<&OwnedFd>,
        deep: usize,
        taken: &mut Vec<String>,
    ) -> io::Result<()> {
        use crate::proto::json::from_os;

        let mut names: Vec<OsString> = crate::beneath::entries(here)?.collect::<io::Result<_>>()?;
        if let Some(there) = there {
            for name in crate::beneath::entries(there)? {
                names.push(name?);
            }
        }
        names.sort();
        names.dedup();
        for name in names {
            let below = match at {
                "" => from_os(&name),
                at => format!("{at}/{}", from_os(&name)),
            };
            if !between.may_be(&below) {
                continue;
            }
            let mine = reach::seen(here, &name)?;
            let theirs = match there {
                Some(there) => reach::seen(there, &name)?,
                None => None,
            };
            let directory = |one: &Option<crate::beneath::Stat>| {
                one.as_ref().is_some_and(crate::beneath::Stat::is_dir)
            };
            let apart = between.apart(&below);
            if directory(&mine) && (directory(&theirs) || !apart) {
                if deep == reach::DEEPEST {
                    return Err(io::Error::other(format!("{below} is too deep")));
                }
                let how = nix::sys::stat::FchmodatFlags::NoFollowSymlink;
                nix::sys::stat::fchmodat(here, name.as_os_str(), Mode::S_IRWXU, how)?;
                let open = |dir: &OwnedFd| {
                    openat(
                        dir,
                        name.as_os_str(),
                        crate::beneath::passing(),
                        Mode::empty(),
                    )
                };
                let here = open(here)?;
                let there = match there.filter(|_| directory(&theirs)) {
                    Some(there) => Some(open(there)?),
                    None => None,
                };
                self.taken_in(between, &below, &here, there.as_ref(), deep + 1, taken)?;
            } else if apart || (theirs.is_some() && mine.is_none() && directory(&theirs)) {
                if mine.is_some() {
                    crate::beneath::raze(here, &name)?;
                }
                if let (Some(there), Some(_)) = (there, &theirs) {
                    nix::fcntl::renameat(there, name.as_os_str(), here, name.as_os_str())?;
                }
                taken.push(below);
            }
        }
        Ok(())
    }

    /// Is what it was and, at and beneath each path of `taken`, what `other` was built as.
    fn became(&mut self, other: Home, taken: &[String]) {
        let all: HashSet<&str> = taken.iter().map(String::as_str).collect();
        let taken = |at: &str| own::ways(at).any(|way| all.contains(way));
        self.owned.became(other.owned, &taken);
        self.layout.retain(|at, _| !taken(at));
        let layout = other.layout.into_iter().filter(|(at, _)| taken(at));
        self.layout.extend(layout);
        for (mine, theirs) in [
            (&mut self.linked, other.linked),
            (&mut self.held, other.held),
        ] {
            let taken = |name: &OsString| taken(&crate::proto::json::from_os(name));
            mine.retain(|name| !taken(name));
            mine.extend(theirs.into_iter().filter(taken));
        }
        self.options.answered = other.options.answered;
    }

    /// Moves what the CLI made that is the user's to keep into `into`, where there is none yet, and
    /// adds the name of each to `moved`.
    fn moved_to(
        &self,
        into: &Path,
        concerns: &dyn Fn(&str) -> bool,
        moved: &mut Vec<OsString>,
    ) -> io::Result<()> {
        for name in crate::beneath::entries(self.root.fd())? {
            let name = name?;
            if !concerns(&crate::proto::json::from_os(&name)) {
                continue;
            }
            let theirs = into.join(&name);
            let there = self.options.answers(theirs.clone());
            // Nor a link, which a move across devices would write through.
            let link = reach::seen(self.root.fd(), &name)?.is_none_or(|one| one.is_link());
            if link
                || !globbed(&name.to_string_lossy(), &self.kept)
                || self.spec.takes(&crate::proto::json::from_os(&name))
                || fs::symlink_metadata(&there).is_ok()
            {
                continue;
            }
            if self.options.judged() || there != theirs {
                self.back(&name, into, false, &|_| true)?;
                // Left where it could not be written.
                if fs::symlink_metadata(&there).is_err() {
                    continue;
                }
                crate::beneath::raze(self.root.fd(), &name)?;
            } else {
                paths::move_to(&self.dir.join(&name), &there)?;
            }
            moved.push(name);
        }
        Ok(())
    }

    /// Writes what the CLI saved at `name`, a file or a directory with every file in it, to where
    /// `whence` has it (`homes._back`): over what is there only where `over`, and only what
    /// `concerns` says.
    fn back(
        &self,
        name: &OsStr,
        whence: &Path,
        over: bool,
        concerns: &dyn Fn(&str) -> bool,
    ) -> io::Result<()> {
        let home = self.root.fd();
        let back = |dir: &OwnedFd, name: &OsStr, below: &Path| {
            if !concerns(&crate::proto::json::from_os(below.as_os_str())) {
                return;
            }
            let (at, whence) = (self.dir.join(below), whence.join(below));
            if let Err(why) = self.options.back(dir, name, &at, whence, over) {
                tracing::warn!("could not write {} back: {why}", at.display());
            }
        };
        match reach::seen(home, name)? {
            Some(one) if one.is_file() => back(home, name, Path::new(name)),
            Some(one) if one.is_dir() => {
                let dir = openat(home, name, crate::beneath::passing(), Mode::empty())?;
                let at = crate::proto::json::from_os(name);
                reach::walked(&dir, &at, &|_| false, &mut |dir, name, below| {
                    back(dir, name, Path::new(&crate::proto::json::to_os(below)));
                });
            }
            _ => {}
        }
        Ok(())
    }

    /// Holds what is written back out of it to one more fence, that of another turn in it.
    fn judged_too(&mut self, judge: Option<Arc<Judge>>) {
        if let Some(judge) = judge
            && self.options.judges.last() != Some(&judge)
        {
            self.options.judges.push(judge);
        }
    }
}

#[cfg(test)]
mod tests {
    /// A home set as nothing is `/`: where the daemon looks for what a harness keeps there.
    #[test]
    fn a_home_set_as_nothing_is_the_root() {
        let none = std::collections::HashMap::new();
        for (home, at) in [("", "/.x"), ("/", "/.x"), ("/home/dana/", "/home/dana/.x")] {
            let at = std::path::Path::new(at);
            let _held = crate::fence::seat::hold(Some(vec![("HOME".into(), home.into())]), None);
            assert_eq!(super::in_home(&none, ".x"), at);
            let said = [("HOME".to_owned(), home.to_owned())];
            assert_eq!(super::in_home(&said.into(), ".x"), at);
        }
    }

    /// A directory of homes its maker left behind is swept as a later one is made; one its
    /// maker still holds, one just made, one of another name, and a link are not.
    #[test]
    fn a_directory_of_homes_left_behind_is_swept_and_nothing_else_is() {
        let machine = tempfile::tempdir().unwrap();
        // Made by `homing_in`, as private as it makes one, whatever the umask makes of `machine`.
        let root = machine.path().join("homes");
        let elsewhere = tempfile::tempdir().unwrap();
        let live = super::homing_in(&root).unwrap();
        let at = |name: &str| root.join(name);
        let (left, young, alien, linked) = (
            at("hmz.k1ll3d00"),
            at("hmz.y0ung000"),
            at("hmz.n0t-ours"),
            at("hmz.l1nk0000"),
        );
        for one in [&left, &young, &alien] {
            std::fs::create_dir(one).unwrap();
        }
        std::os::unix::fs::symlink(elsewhere.path(), &linked).unwrap();
        let long_ago = std::time::SystemTime::now() - std::time::Duration::from_secs(3600);
        for one in [&live.dir, &left, &alien, elsewhere.path()] {
            std::fs::File::open(one)
                .unwrap()
                .set_modified(long_ago)
                .unwrap();
        }
        let made = super::homing_in(&root).unwrap();
        assert!(!left.exists());
        for kept in [&live.dir, &young, &alien, &linked, elsewhere.path()] {
            assert!(
                std::fs::symlink_metadata(kept).is_ok(),
                "{} was swept",
                kept.display()
            );
        }
        assert_eq!(made.dir.parent(), Some(root.as_path()));
    }

    /// The same pairs said as others were -- a mapped path now kept -- are what a home is answered
    /// with from then on, all it holds staying as it is.
    #[test]
    fn a_home_is_answered_by_the_pairs_it_was_given_last() {
        let user = tempfile::tempdir().unwrap();
        let at = super::realpath(user.path());
        std::fs::create_dir_all(at.join(".x")).unwrap();
        std::fs::write(at.join(".x/creds"), "the user's").unwrap();
        std::fs::write(at.join("account"), "one").unwrap();
        let said = |path: std::path::PathBuf| path.to_str().unwrap().to_owned();
        let pairs = vec![(said(at.join(".x/creds")), said(at.join("account")))];
        let environ = [("HOME".to_owned(), said(at.clone()))].into();
        let spec = super::Virtual {
            variable: "X".into(),
            default: ".x".into(),
            ..super::Virtual::default()
        };
        let options = super::Options {
            under: Some(at),
            answered: super::Answers::of(pairs.clone(), Vec::new()),
            ..super::Options::default()
        };
        let mut home = super::build_with(&spec, &environ, options).unwrap();
        let (maps, redirects) = home.answers().unwrap();
        assert!(maps.len() == 2 && redirects.is_empty(), "{maps:?}");
        std::fs::write(home.dir().join("own"), "").unwrap();
        home.answered_by(super::Answers::of(Vec::new(), pairs), None)
            .unwrap();
        assert_eq!(home.answers().unwrap(), (Vec::new(), maps));
        assert!(home.dir().join("own").exists());
        home.drop_home().unwrap();
    }

    /// A home that cannot be built takes the directory made for it away with it.
    #[test]
    fn a_home_that_cannot_be_built_leaves_no_directory_behind() {
        let user = tempfile::tempdir().unwrap();
        let _held = crate::fence::seat::hold(
            Some(vec![("HOME".into(), user.path().as_os_str().to_owned())]),
            None,
        );
        let root = user.path().join("homes");
        let spec = super::Virtual {
            variable: "X".into(),
            default: ".x".into(),
            merges: vec![("no merger's".into(), "{}".into())],
            ..super::Virtual::default()
        };
        let homing = super::homing_in(&root).unwrap();
        let options = super::Options {
            at: Some(super::mkdtemp(Some(&homing.dir)).unwrap()),
            ..super::Options::default()
        };
        assert!(super::build_with(&spec, &super::environment(), options).is_err());
        drop(homing);
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 0);
    }

    /// A directory of homes is made only in a `homes` of Humanize's own: a link in its place is
    /// refused, and nothing is made through it.
    #[test]
    fn a_link_in_place_of_homes_is_refused_and_nothing_is_made_through_it() {
        let machine = tempfile::tempdir().unwrap();
        let elsewhere = tempfile::tempdir().unwrap();
        let root = machine.path().join("homes");
        std::os::unix::fs::symlink(elsewhere.path(), &root).unwrap();

        let refused = super::homing_in(&root).err().expect("refused");

        assert_eq!(refused.kind(), std::io::ErrorKind::PermissionDenied);
        assert_eq!(std::fs::read_dir(elsewhere.path()).unwrap().count(), 0);
    }

    /// A directory of homes is taken away from the `homes` it was made in, held open, even once
    /// the directory above it has been renamed: not from wherever its path now leads.
    #[test]
    fn a_directory_of_homes_is_taken_away_from_the_homes_it_was_made_in() {
        let top = tempfile::tempdir().unwrap();
        let machine = top.path().join("machine");
        std::fs::create_dir(&machine).unwrap();
        let homing = super::homing_in(&machine.join("homes")).unwrap();
        let name = homing.dir.file_name().unwrap().to_owned();
        let moved = top.path().join("moved");
        std::fs::rename(&machine, &moved).unwrap();
        let left = moved.join("homes").join(name);
        assert!(left.is_dir());

        drop(homing);

        assert!(!left.exists());
        assert!(moved.join("homes").is_dir());
    }
}
