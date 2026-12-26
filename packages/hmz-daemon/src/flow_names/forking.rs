//! A flow copied among somebody's own, to be changed.

use std::ffi::{OsStr, OsString};
use std::fs;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::symlink;
use std::path::{Component, Path, PathBuf};

use nix::dir::Dir;
use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat};
use nix::sys::stat::{FileStat, Mode, SFlag, fstat, fstatat};

use super::finding::Place;
use super::naming::{LOCAL, USER, called, keyed, plain};
use super::package::{Kind, read};
use crate::epic::copying::{PASSED, entered, filled};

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
    let unread = |why: io::Error| format!("{shown} could not be read: {why}");
    let of = Area::new(found.clone()).map_err(unread)?;
    // Where that cannot be told, no link leads into it either.
    let beside = fs::canonicalize(&place.catalog.workspace).ok();
    let id = match read(&found) {
        Ok(Kind::Flow(flow)) => flow.id,
        Ok(Kind::Other(kind)) => return Err(format!("{shown} is a {kind}, not a flow to copy")),
        Err(why) => return Err(format!("{shown} is no flow to copy: {why}")),
    };
    let project = place.catalog.workspace.join(".hmz");
    let (verse, mine) = if is_earlier_home(&project) {
        (USER, user.to_owned())
    } else {
        (LOCAL, project.join("flows"))
    };
    let flows = place.catalog.held(&mine, true).flows;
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
    copied(of, beside, &mine, &id, &at).map_err(|why| why.to_string())?;
    Ok((at, called(verse, &name)))
}

/// Copies beside its place and moves it there whole, so that half of one is never left.
fn copied(of: Area, beside: Option<PathBuf>, mine: &Path, id: &str, at: &Path) -> io::Result<()> {
    fs::create_dir_all(mine)?;
    let held = tempdir(mine, id)?;
    let staged = held.join(id);
    let done = fs::canonicalize(&held)
        .and_then(|held| Copying { of, beside, held }.whole(&staged))
        .and_then(|()| fs::rename(&staged, at));
    let _ = fs::remove_dir_all(&held);
    done
}

fn tempdir(mine: &Path, id: &str) -> io::Result<PathBuf> {
    let at = mine.join(format!(".{id}.{}", uuid::Uuid::new_v4().simple()));
    crate::places::ensure_private_dir(&at).map_err(io::Error::other)?;
    Ok(at)
}

/// A directory held open: all that is read is opened below it, a name at a time.
struct Area {
    /// Where it is, with no link on the way to it.
    root: PathBuf,
    top: OwnedFd,
}

impl Area {
    fn new(root: PathBuf) -> io::Result<Self> {
        let top = entered(&root)?;
        Ok(Self { root, top })
    }

    /// Opens what is at a path within, none of its names a link by now, and says which virtual
    /// environment it is, or is in.
    fn opened(&self, within: &Path) -> nix::Result<(OwnedFd, Option<PathBuf>)> {
        let how = |last| if last { OPENED } else { PASSED };
        let mut names = within.iter().peekable();
        let mut at = openat(&self.top, ".", how(names.peek().is_none()), Mode::empty())?;
        let mut real = self.root.clone();
        let mut venv = is_venv(&at).then(|| real.clone());
        while let Some(name) = names.next() {
            at = openat(&at, name, how(names.peek().is_none()), Mode::empty())?;
            real.push(name);
            if is_venv(&at) {
                venv = Some(real.clone());
            }
        }
        Ok((at, venv))
    }
}

/// What a flow is copied out of, and where the copy is made.
struct Copying {
    /// The flow's own directory.
    of: Area,
    /// The workspace it is copied for, which no more than a link into it opens. A link is
    /// followed into these two alone (`{flow:dir}/**` and `{workspace}/**` of effects.yaml), though
    /// the daemon may read directories of its own as well.
    beside: Option<PathBuf>,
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
        !is_left(text) && names.all(|one| matches!(one, Component::Normal(_) | Component::CurDir))
    }
}

/// How what a flow holds is opened: never through a link, nor waiting for a pipe's other end.
const OPENED: OFlag = OFlag::O_RDONLY
    .union(OFlag::O_NOFOLLOW)
    .union(OFlag::O_NONBLOCK)
    .union(OFlag::O_CLOEXEC);

/// What a flow may hold.
const HELD: [SFlag; 3] = [SFlag::S_IFLNK, SFlag::S_IFDIR, SFlag::S_IFREG];

const OTHER: &str = "is neither a file nor a directory";

impl Copying {
    fn whole(&self, to: &Path) -> io::Result<()> {
        let from = From {
            real: self.of.root.clone(),
            shown: self.of.root.clone(),
            whole: self.of.root.clone(),
            venv: None,
        };
        self.directory(self.of.opened(Path::new(""))?.0, from, to, &mut Vec::new())
    }

    /// Copies files and directories, each link as what it leads to in the flow or the workspace,
    /// so that the copy shares no file with another. One that leads out of both is refused. Those
    /// of a virtual environment stay links in the copy where [`Copying::kept`] says so.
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
            let unread = |why: Errno| refused(&format!("could not be read: {why}"));
            if !HELD.contains(&kind(&listed, name).map_err(unread)?) {
                return Err(refused(OTHER));
            }
            // What is a link is told by opening it, so that nothing comes between the two.
            let opened = match openat(&listed, name, OPENED, Mode::empty()) {
                Err(Errno::ELOOP) => {
                    let text = PathBuf::from(readlinkat(&listed, name).map_err(unread)?);
                    let led = fs::canonicalize(&real);
                    if let Some(text) = self.kept(&from, &text, led.as_deref().ok()) {
                        symlink(text, target)?;
                        continue;
                    }
                    real = led.map_err(|why| refused(&format!("leads nowhere: {why}")))?;
                    let beside;
                    let area = if real.starts_with(&self.of.root) {
                        &self.of
                    } else if let Some(root) = self.is_beside(&real) {
                        beside = Area::new(root.clone())
                            .map_err(|why| refused(&format!("could not be read: {why}")))?;
                        &beside
                    } else {
                        return Err(refused("is a link out of the flow"));
                    };
                    whole.clone_from(&real);
                    area.opened(real.strip_prefix(&area.root).unwrap_or(&real))
                        .map(|(at, of)| {
                            venv = of;
                            at
                        })
                }
                opened => opened,
            };
            // A flow whose directory is what the copy is made in does not hold the copy.
            if real == self.held {
                continue;
            }
            let at = opened.map_err(unread)?;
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

    /// The workspace, where a path is in it.
    fn is_beside(&self, at: &Path) -> Option<&PathBuf> {
        self.beside.as_ref().filter(|root| at.starts_with(root))
    }

    /// What a link of `text`, which leads to `led`, says in the copy where it stays a link: in an
    /// environment one that leads to the same in the copy, and one to a program of an
    /// environment's that is out of the flow and the workspace.
    fn kept(&self, from: &From, text: &Path, led: Option<&Path>) -> Option<PathBuf> {
        let alike = from.alike(text);
        if let Some(within) = led.and_then(|at| at.strip_prefix(&self.of.root).ok()) {
            let same = from.venv.is_some() && alike && !is_left(within);
            return same.then(|| text.to_owned());
        }
        if led.is_some_and(|at| self.is_beside(at).is_some()) {
            return None;
        }
        let own = is_programs(&from.real, from.venv.as_deref());
        if !own && (led.is_none() || !self.is_led_out(from, text)) {
            return None;
        }
        // One that leads out by way of the flow would go by way of the original.
        let mut ways = text.ancestors().skip(1);
        let by_way = |at: &Path| fs::canonicalize(at).is_ok_and(|at| at.starts_with(&self.of.root));
        if alike || text.is_absolute() && !ways.any(by_way) {
            return Some(text.to_owned());
        }
        led.map(ToOwned::to_owned)
    }

    /// Whether the way a link leads goes over one an environment of the flow has among its
    /// programs.
    fn is_led_out(&self, from: &From, text: &Path) -> bool {
        let mut at = from.real.clone();
        let mut names: Vec<OsString> = text.iter().rev().map(ToOwned::to_owned).collect();
        let mut links = 0;
        while let Some(name) = names.pop() {
            if name == ".." {
                at.pop();
                continue;
            }
            let next = at.join(&name);
            let Ok(text) = fs::read_link(&next) else {
                at = next;
                continue;
            };
            if let Ok(within) = at.strip_prefix(&self.of.root) {
                let venv = self.of.opened(within).ok().and_then(|(_, venv)| venv);
                if is_programs(&at, venv.as_deref()) {
                    return true;
                }
            }
            links += 1;
            // As many as the system follows.
            if links > 40 {
                return false;
            }
            names.extend(text.iter().rev().map(ToOwned::to_owned));
        }
        false
    }
}

/// Whether a directory is of what a virtual environment has its programs in.
fn is_programs(at: &Path, venv: Option<&Path>) -> bool {
    venv.is_some_and(|venv| at.starts_with(venv.join("bin")))
}

/// Whether a path in a flow is of what no copy of it has.
fn is_left(within: &Path) -> bool {
    within
        .iter()
        .any(|name| LEFT.iter().any(|left| name == *left))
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

#[cfg(test)]
mod tests {
    use super::*;

    /// A flow with a file at `deep/er/note`, one beside it that says something else, and a
    /// directory to copy to.
    fn flow() -> (tempfile::TempDir, PathBuf, PathBuf) {
        let kept = tempfile::tempdir().unwrap();
        let root = kept.path().canonicalize().unwrap();
        for (at, said) in [("flow/deep/er", "how"), ("secrets/er", "secret")] {
            fs::create_dir_all(root.join(at)).unwrap();
            fs::write(root.join(at).join("note"), said).unwrap();
        }
        fs::create_dir(root.join("mine")).unwrap();
        (kept, root.join("flow"), root.join("secrets"))
    }

    fn swapped(at: &Path, to: &Path) {
        fs::rename(at, at.with_extension("away")).unwrap();
        symlink(to, at).unwrap();
    }

    /// REQ-DAEMON-001: whichever name on the way to where a link of a flow leads is a link by the
    /// time it is opened, it is not read through.
    #[test]
    fn a_way_that_turned_into_a_link_is_not_taken() {
        for name in ["deep", "deep/er", "deep/er/note"] {
            let (_kept, root, secrets) = flow();
            let area = Area::new(root.clone()).unwrap();
            let note = Path::new("deep/er/note");
            assert!(area.opened(note).is_ok());
            let to = secrets.join(Path::new(name).strip_prefix("deep").unwrap());
            swapped(&root.join(name), &to);
            assert_eq!(fs::read_to_string(root.join(note)).unwrap(), "secret");
            assert!(area.opened(note).is_err(), "{name}");
        }
    }

    /// The workspace of a daemon that runs in `/` is `/`.
    #[test]
    fn what_is_below_the_root_is_opened() {
        let (_kept, root, _) = flow();
        let area = Area::new(PathBuf::from("/")).unwrap();
        let note = root.join("deep/er/note");
        assert!(area.opened(note.strip_prefix("/").unwrap()).is_ok());
    }

    /// REQ-DAEMON-001: a flow is copied from the directory it was found at, whatever is in its
    /// place by then, and none is entered through a link.
    #[test]
    fn a_flow_that_turned_into_a_link_is_not_followed() {
        let (_kept, root, secrets) = flow();
        let of = Area::new(root.clone()).unwrap();
        swapped(&root, &secrets);
        let mine = root.with_file_name("mine");
        let at = mine.join("one");
        copied(of, None, &mine, "one", &at).unwrap();
        assert_eq!(fs::read_to_string(at.join("deep/er/note")).unwrap(), "how");
        assert!(!at.join("er").exists());
        assert!(entered(&root).is_err() && entered(&root.join("er")).is_err());
    }
}
