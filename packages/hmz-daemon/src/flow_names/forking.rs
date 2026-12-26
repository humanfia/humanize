//! A flow copied among somebody's own, to be changed.

use std::ffi::OsStr;
use std::fs;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};

use nix::dir::Dir;
use nix::fcntl::{AtFlags, OFlag, open, openat, readlinkat};
use nix::sys::stat::{FileStat, Mode, SFlag, fstat, fstatat};

use super::finding::Place;
use super::naming::{LOCAL, USER, called, keyed, plain};
use super::shelves::{Held, Manifest};
use crate::epic::copying::filled;

/// What an installed flow says of the release it is of, and what Python writes beside a module.
const LEFT: [&str; 2] = [".installed.json", "__pycache__"];

/// What only an earlier installation's home holds.
const HOME: [&str; 12] = [
    "providers",
    "flowverses",
    "identity",
    "ai",
    "history.jsonl",
    "web-port",
    "epics",
    "chats",
    "local",
    "server.json",
    "settings.yaml",
    "envs",
];

/// Copies a flow into the workspace's own flows, and answers where it is and what it is called.
/// A workspace whose `.hmz` is an earlier installation's home has it among the user's instead.
pub fn fork(place: &Place<'_>, user: &Path, named: &str) -> Result<(PathBuf, String), String> {
    let shown = plain(named);
    let found = place
        .at(named)
        .ok_or_else(|| format!("there is no flow called {shown} to copy"))?;
    let id = match place.shelves.read(&found) {
        Ok(Manifest::Flow(flow)) => flow.id,
        Ok(Manifest::Ref { .. }) => return Err(format!("{shown} is a ref, not a flow to copy")),
        Ok(Manifest::Other(kind)) => {
            return Err(format!("{shown} is a {kind}, not a flow to copy"));
        }
        Err(why) => return Err(format!("{shown} is no flow to copy: {why}")),
    };
    let project = place.workspace.join(".hmz");
    let (verse, mine) = if is_earlier_home(&project) {
        (USER, user.to_owned())
    } else {
        (LOCAL, project.join("flows"))
    };
    let Held { flows, .. } = place.shelves.held(&mine, true);
    if let Some((at, _)) = flows.iter().find(|one| one.1.id == id) {
        let at = at.display();
        return Err(format!(
            "there is already a flow of your own called {id}, at {at}"
        ));
    }
    let at = mine.join(&id);
    if fs::symlink_metadata(&at).is_ok() {
        return Err(format!(
            "there is already a flow of your own at {}",
            at.display()
        ));
    }
    let key = keyed(named).1;
    let name = if key.is_empty() {
        id.clone()
    } else {
        format!("{id}:{key}")
    };
    copied(&found, &mine, &id, &at).map_err(|why| why.to_string())?;
    Ok((at, called(verse, &name)))
}

/// Copies beside its place and moves it there whole, so that half of one is never left.
fn copied(from: &Path, mine: &Path, id: &str, at: &Path) -> io::Result<()> {
    fs::create_dir_all(mine)?;
    let held = tempdir(mine, id)?;
    let staged = held.join(id);
    let done = Copying::new(from, &held)
        .and_then(|copying| copying.whole(from, &staged))
        .and_then(|()| fs::rename(&staged, at));
    let _ = fs::remove_dir_all(&held);
    done
}

fn tempdir(mine: &Path, id: &str) -> io::Result<PathBuf> {
    let at = mine.join(format!(".{id}.{}", uuid::Uuid::new_v4().simple()));
    crate::places::ensure_private_dir(&at).map_err(io::Error::other)?;
    Ok(at)
}

/// What a flow is copied out of, and where the copy is made.
struct Copying {
    root: PathBuf,
    /// The root, held open: all that is read is opened below it, a name at a time.
    top: OwnedFd,
    held: PathBuf,
}

/// A directory being copied.
struct From {
    at: OwnedFd,
    /// Where it is, and where it was come to: through a link, that is another place.
    real: PathBuf,
    shown: PathBuf,
    /// Whether it is of a virtual environment, whose links lead to the interpreter it was made of.
    is_venv: bool,
}

/// How what a flow holds is opened: never through a link, nor waiting for a pipe's other end.
const OPENED: OFlag = OFlag::O_RDONLY
    .union(OFlag::O_NOFOLLOW)
    .union(OFlag::O_NONBLOCK)
    .union(OFlag::O_CLOEXEC);

const OTHER: &str = "is neither a file nor a directory";

impl Copying {
    fn new(from: &Path, held: &Path) -> io::Result<Self> {
        let root = fs::canonicalize(from)?;
        let how = OPENED | OFlag::O_DIRECTORY;
        Ok(Self {
            top: open(&root, how, Mode::empty())?,
            held: fs::canonicalize(held)?,
            root,
        })
    }

    /// Copies the flow, of which `shown` is what it was found at.
    fn whole(&self, shown: &Path, to: &Path) -> io::Result<()> {
        let from = From {
            at: self.opened(Path::new(""))?,
            real: self.root.clone(),
            shown: shown.to_owned(),
            is_venv: false,
        };
        self.directory(from, to, &mut Vec::new())
    }

    /// Copies files and directories, each link within the flow as what it leads to. One that
    /// leads out of the flow is refused: what is there is not the flow's to hand on. Those of a
    /// virtual environment are kept as the links they are.
    fn directory(&self, from: From, to: &Path, above: &mut Vec<PathBuf>) -> io::Result<()> {
        if above.contains(&from.real) {
            let why = format!("{} is a link to a directory it is in", from.shown.display());
            return Err(io::Error::other(why));
        }
        fs::create_dir(to)?;
        above.push(from.real.clone());
        let at = fs::File::from(from.at);
        let allowed = at.metadata()?.permissions();
        let mut listed = Dir::from_fd(at.into())?;
        let names: Result<Vec<_>, _> = listed.iter().collect();
        let is_venv = from.is_venv || kind(&listed, OsStr::new("pyvenv.cfg")) == Ok(SFlag::S_IFREG);
        for name in names? {
            let name = OsStr::from_bytes(name.file_name().to_bytes());
            if [".", ".."].iter().chain(&LEFT).any(|one| name == *one) {
                continue;
            }
            let (shown, target) = (from.shown.join(name), to.join(name));
            let refused = |why: &str| io::Error::other(format!("{} {why}", shown.display()));
            let mut real = from.real.join(name);
            let opened = match kind(&listed, name)? {
                SFlag::S_IFLNK if is_venv => {
                    symlink(readlinkat(&listed, name)?, target)?;
                    continue;
                }
                SFlag::S_IFLNK => {
                    real = fs::canonicalize(&real)
                        .map_err(|why| refused(&format!("leads nowhere: {why}")))?;
                    let within = real.strip_prefix(&self.root);
                    self.opened(within.map_err(|_| refused("is a link out of the flow"))?)
                }
                SFlag::S_IFDIR | SFlag::S_IFREG => openat(&listed, name, OPENED, Mode::empty()),
                _ => return Err(refused(OTHER)),
            };
            // A flow whose directory is what the copy is made in does not hold the copy.
            if real == self.held {
                continue;
            }
            let at = opened.map_err(|why| refused(&format!("could not be read: {why}")))?;
            match kind_of(&fstat(&at)?) {
                SFlag::S_IFDIR => {
                    let from = From {
                        at,
                        real,
                        shown,
                        is_venv,
                    };
                    self.directory(from, &target, above)?;
                }
                SFlag::S_IFREG => filled(at.into(), &target)?,
                _ => return Err(refused(OTHER)),
            }
        }
        above.pop();
        fs::set_permissions(to, allowed)
    }

    /// Opens what is at a path within the flow, none of its names a link by now.
    fn opened(&self, within: &Path) -> nix::Result<OwnedFd> {
        let mut at = openat(&self.top, ".", OPENED, Mode::empty())?;
        for name in within {
            at = openat(&at, name, OPENED, Mode::empty())?;
        }
        Ok(at)
    }
}

/// What is under a name in a directory: a link is one, whatever it leads to.
fn kind(held: impl AsFd, name: &OsStr) -> nix::Result<SFlag> {
    fstatat(held, name, AtFlags::AT_SYMLINK_NOFOLLOW).map(|one| kind_of(&one))
}

fn kind_of(one: &FileStat) -> SFlag {
    SFlag::from_bits_truncate(one.st_mode & SFlag::S_IFMT.bits())
}

/// Whether a workspace's own directory is what an earlier installation kept everything in.
fn is_earlier_home(project: &Path) -> bool {
    let real = |at: &Path| PathBuf::from(crate::api::workspace::resolved(at));
    let project = real(project);
    let configured = std::env::var_os("HUMANIZE_HOME").filter(|one| !one.is_empty());
    let configured = configured.and_then(|one| std::path::absolute(one).ok());
    if configured.is_some_and(|one| real(&one) == project) {
        return true;
    }
    let Some(default) = std::env::home_dir().map(|home| home.join(".hmz")) else {
        return false;
    };
    real(&default) == project
        && (default.is_symlink()
            || HOME
                .iter()
                .any(|one| fs::symlink_metadata(default.join(one)).is_ok()))
}
