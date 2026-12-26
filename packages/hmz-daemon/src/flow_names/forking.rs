//! A flow copied among somebody's own, to be changed.

use std::ffi::OsStr;
use std::fs;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::symlink;
use std::path::{Component, Path, PathBuf};

use nix::dir::Dir;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat};
use nix::sys::stat::{FileStat, Mode, SFlag, fstat, fstatat};

use super::finding::Place;
use super::naming::{LOCAL, USER, called, keyed, plain};
use super::shelves::{Held, Manifest};
use crate::epic::copying::{entered, filled};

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
    // Held from here on: what is put in its place meanwhile is not what was named.
    let top = entered(&found).map_err(|why| format!("{shown} could not be read: {why}"))?;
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
    copied((&found, top), &mine, &id, &at).map_err(|why| why.to_string())?;
    Ok((at, called(verse, &name)))
}

/// Copies beside its place and moves it there whole, so that half of one is never left.
fn copied((root, top): (&Path, OwnedFd), mine: &Path, id: &str, at: &Path) -> io::Result<()> {
    fs::create_dir_all(mine)?;
    let held = tempdir(mine, id)?;
    let staged = held.join(id);
    let done = fs::canonicalize(&held)
        .and_then(|held| Copying { root, top, held }.whole(&staged))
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
struct Copying<'a> {
    /// Its directory, with no link on the way to it.
    root: &'a Path,
    /// The root, held open: all that is read is opened below it, a name at a time.
    top: OwnedFd,
    held: PathBuf,
}

/// A directory being copied.
struct From {
    /// Where it is, and where it was come to: through a link, that is another place.
    real: PathBuf,
    shown: PathBuf,
    /// What was copied as it stands, without a link followed since, that this directory is in.
    whole: PathBuf,
    /// The virtual environment it is of.
    venv: Option<PathBuf>,
}

impl From {
    /// Whether a link here says a path that leads to the same in the copy: a relative one that
    /// leaves nothing of what was copied as it stands.
    fn alike(&self, text: &Path) -> bool {
        let mut at = self.real.as_path();
        let mut names = text.components().peekable();
        while names.next_if_eq(&Component::ParentDir).is_some() {
            let above = at.parent().filter(|above| above.starts_with(&self.whole));
            let Some(above) = above else { return false };
            at = above;
        }
        names.all(|one| matches!(one, Component::Normal(_) | Component::CurDir))
    }
}

/// How what a flow holds is opened: never through a link, nor waiting for a pipe's other end.
const OPENED: OFlag = OFlag::O_RDONLY
    .union(OFlag::O_NOFOLLOW)
    .union(OFlag::O_NONBLOCK)
    .union(OFlag::O_CLOEXEC);

const OTHER: &str = "is neither a file nor a directory";

impl Copying<'_> {
    fn whole(&self, to: &Path) -> io::Result<()> {
        let from = From {
            real: self.root.to_owned(),
            shown: self.root.to_owned(),
            whole: self.root.to_owned(),
            venv: None,
        };
        self.directory(self.opened(Path::new(""))?.0, from, to, &mut Vec::new())
    }

    /// Copies files and directories, each link within the flow as what it leads to. One that
    /// leads out of the flow is refused: what is there is not the flow's to hand on. Those a
    /// virtual environment needs are links in the copy too, as [`Copying::kept`] has them.
    fn directory(
        &self,
        at: OwnedFd,
        mut from: From,
        to: &Path,
        above: &mut Vec<PathBuf>,
    ) -> io::Result<()> {
        if above.contains(&from.real) {
            let why = format!("{} is a link to a directory it is in", from.shown.display());
            return Err(io::Error::other(why));
        }
        fs::create_dir(to)?;
        above.push(from.real.clone());
        let at = fs::File::from(at);
        let allowed = at.metadata()?.permissions();
        let mut listed = Dir::from_fd(at.into())?;
        let names: Result<Vec<_>, _> = listed.iter().collect();
        if is_venv(&listed) {
            from.venv = Some(from.real.clone());
        }
        for name in names? {
            let name = OsStr::from_bytes(name.file_name().to_bytes());
            if [".", ".."].iter().chain(&LEFT).any(|one| name == *one) {
                continue;
            }
            let (shown, target) = (from.shown.join(name), to.join(name));
            let refused = |why: &str| io::Error::other(format!("{} {why}", shown.display()));
            let mut real = from.real.join(name);
            let (mut whole, mut venv) = (from.whole.clone(), from.venv.clone());
            let opened = match kind(&listed, name)? {
                SFlag::S_IFLNK => {
                    let text = PathBuf::from(readlinkat(&listed, name)?);
                    let led = fs::canonicalize(&real);
                    if let Some(text) = self.kept(&from, &text, led.as_deref().ok()) {
                        symlink(text, target)?;
                        continue;
                    }
                    real = led.map_err(|why| refused(&format!("leads nowhere: {why}")))?;
                    let within = real.strip_prefix(self.root);
                    let within = within.map_err(|_| refused("is a link out of the flow"))?;
                    whole.clone_from(&real);
                    self.opened(within).map(|(at, of)| {
                        venv = of;
                        at
                    })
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
                        real,
                        shown,
                        whole,
                        venv,
                    };
                    self.directory(at, from, &target, above)?;
                }
                SFlag::S_IFREG => filled(at.into(), &target)?,
                _ => return Err(refused(OTHER)),
            }
        }
        above.pop();
        fs::set_permissions(to, allowed)
    }

    /// What a link of `text`, which leads to `led`, says in the copy where it stays a link. In a
    /// virtual environment that is one that leads to the same in the copy; and in its `bin`, one
    /// to an interpreter out of the flow, or to nothing.
    fn kept(&self, from: &From, text: &Path, led: Option<&Path>) -> Option<PathBuf> {
        let venv = from.venv.as_ref()?;
        let is_within = |at: &Path| at.starts_with(self.root);
        let alike = from.alike(text);
        if led.is_some_and(is_within) {
            return alike.then(|| text.to_owned());
        }
        if from.real != venv.join("bin") {
            return None;
        }
        // One that leads out by way of the flow would go by way of the original.
        let above = text.parent().and_then(|at| fs::canonicalize(at).ok());
        let is_out = text.is_absolute() && !above.is_some_and(|at| is_within(&at));
        let led = led.filter(|_| !alike && !is_out);
        Some(led.unwrap_or(text).to_owned())
    }

    /// Opens what is at a path within the flow, none of its names a link by now, and says which
    /// virtual environment it is in.
    fn opened(&self, within: &Path) -> nix::Result<(OwnedFd, Option<PathBuf>)> {
        let mut at = openat(&self.top, ".", OPENED, Mode::empty())?;
        let (mut real, mut venv) = (self.root.to_owned(), None);
        for name in within {
            if is_venv(&at) {
                venv = Some(real.clone());
            }
            at = openat(&at, name, OPENED, Mode::empty())?;
            real.push(name);
        }
        Ok((at, venv))
    }
}

/// Whether a directory is a virtual environment: it has a file of its own that says so.
fn is_venv(held: impl AsFd) -> bool {
    kind(held, OsStr::new("pyvenv.cfg")) == Ok(SFlag::S_IFREG)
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
