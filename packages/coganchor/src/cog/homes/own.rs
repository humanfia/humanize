//! What a virtual home has of its own rather than linked (`Virtual::own`, `copies`, `scoped` and
//! `files`): laid out as the home is built, before any program can reach it, and what is beneath
//! `own` written back as it is taken away.
//!
//! A path here is one in the home, relative to it, its names as the wire spells them
//! ([`from_os`]).

use std::collections::{BTreeMap, BTreeSet};
use std::ffi::{OsStr, OsString};
use std::io;
use std::os::fd::{AsFd as _, OwnedFd};
use std::path::{Path, PathBuf};

use base64::Engine as _;
use nix::errno::Errno;
use nix::fcntl::{openat, readlinkat};
use nix::sys::stat::{Mode, fstat, mkdirat};
use nix::unistd::{UnlinkatFlags, symlinkat, unlinkat};

use super::answers::{Here, Layout, led};
use super::reach::{From, Place, alike, missing, put, seen, walked, withheld};
use super::{Options, Virtual, paths};
use crate::beneath::{Root, Stat, entries, passing, remove_in, unlinked};
use crate::proto::json::{from_os, to_os};

/// Whether `name` is what `pattern` says: `*` is any run of characters, anything else itself.
fn starred(name: &str, pattern: &str) -> bool {
    let mut parts = pattern.split('*');
    let first = parts.next().unwrap_or_default();
    let Some(mut rest) = name.strip_prefix(first) else {
        return false;
    };
    let mut parts: Vec<&str> = parts.collect();
    let Some(last) = parts.pop() else {
        return rest.is_empty();
    };
    for part in parts {
        match rest.find(part) {
            Some(at) => rest = &rest[at + part.len()..],
            None => return false,
        }
    }
    rest.ends_with(last)
}

/// Whether the path `at` is what `pattern` says, name for name.
pub(super) fn named(at: &str, pattern: &str) -> bool {
    at.split('/').count() == pattern.split('/').count()
        && at
            .split('/')
            .zip(pattern.split('/'))
            .all(|(name, pattern)| starred(name, pattern))
}

/// The directory a path is in, "" for the home, and its name.
pub(super) fn parted(at: &str) -> (&str, &str) {
    at.rsplit_once('/').unwrap_or(("", at))
}

/// Whether `at` is `above` or beneath it.
pub(super) fn within(at: &str, above: &str) -> bool {
    at.strip_prefix(above)
        .is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
}

/// A path's names, each with the path it ends.
pub(super) fn ways(at: &str) -> impl Iterator<Item = &str> {
    at.match_indices('/')
        .map(|(end, _)| &at[..end])
        .chain(std::iter::once(at))
}

fn cannot(why: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, why.into())
}

impl Virtual {
    /// Refuses what coganchor.1 says these keys may not name.
    pub(super) fn apart(&self) -> Result<(), String> {
        let within = self
            .own
            .iter()
            .map(|(path, _)| ("own", path))
            .chain(self.copies.iter().map(|path| ("copies", path)))
            .chain(self.files.iter().map(|(path, _)| ("files", path)));
        for (key, path) in within {
            if path
                .split('/')
                .any(|name| matches!(name, "" | "." | "..") || name.contains('\0'))
            {
                return Err(format!("unsupported path {path:?} in {key}"));
            }
        }
        for (path, back) in &self.own {
            if !matches!(back.as_str(), "" | "back") {
                return Err(format!(
                    "unsupported {back:?} in own; expected \"back\" or \"\""
                ));
            }
            if let Some(both) = self
                .copies
                .iter()
                .find(|copy| named(copy, path) || named(path, copy))
            {
                return Err(format!("{both:?} is both in own and in copies"));
            }
        }
        for path in self.own.iter().map(|(path, _)| path).chain(&self.copies) {
            let (parent, _) = parted(path);
            if !parent.is_empty() && !self.own.iter().any(|(own, _)| named(parent, own)) {
                return Err(format!("{path:?} is in no directory that own names"));
            }
        }
        for (path, bytes) in &self.files {
            if decoded(bytes).is_none() {
                return Err(format!("the file {path:?} is not base64"));
            }
            if self.own.iter().any(|(own, _)| own == path) {
                return Err(format!("{path:?} is both in own and in files"));
            }
        }
        for (name, dir) in &self.scoped {
            if matches!(name.as_str(), "" | "." | "..") || name.contains(['/', '\0']) {
                return Err(format!("unsupported name {name:?} in scoped"));
            }
            if !dir.starts_with('/') || dir.contains('\0') || dir.split('/').any(|one| one == "..")
            {
                return Err(format!(
                    "unsupported directory {dir:?} in scoped; expected an absolute path"
                ));
            }
            let mut others = self
                .own
                .iter()
                .map(|(path, _)| path)
                .chain(&self.copies)
                .chain(self.files.iter().map(|(path, _)| path));
            if others.any(|path| path.split('/').next() == Some(name)) {
                return Err(format!("{name:?} is in scoped and in another key"));
            }
        }
        if !self.at.is_empty() && !self.at.starts_with('/') {
            return Err(format!(
                "unsupported at {:?}; expected an absolute path",
                self.at
            ));
        }
        Ok(())
    }

    /// Whether it says any of what a home has of its own, or where it is.
    pub(crate) fn has_own(&self) -> bool {
        !(self.own.is_empty()
            && self.copies.is_empty()
            && self.scoped.is_empty()
            && self.files.is_empty()
            && self.at.is_empty())
    }

    /// Whether a key says that `at`, a path the user has, is not linked in the home: whatever
    /// takes its place there, or nothing.
    pub(super) fn takes(&self, at: &str) -> bool {
        self.files.iter().any(|(path, _)| path == at)
            || self.own.iter().any(|(path, _)| path == at)
            || self.copies.iter().any(|path| named(at, path))
            || self.scoped.iter().any(|(name, _)| name == at)
            || self.keeps_out(at)
    }

    /// Whether `at` is what a key gives the home, or where one leads: nothing of the user's.
    pub(super) fn gives(&self, at: &str) -> bool {
        self.files.iter().any(|(path, _)| path == at)
            || self.scoped.iter().any(|(name, _)| within(at, name))
    }

    /// Whether `at`, below a directory, is one of `private`.
    fn keeps_out(&self, at: &str) -> bool {
        at.contains('/')
            && self.private.iter().any(|pattern| {
                at.split('/').count() == pattern.split('/').count()
                    && at
                        .split('/')
                        .zip(pattern.split('/'))
                        .all(|(name, pattern)| paths::fnmatch(name, pattern))
            })
    }

    /// Whether a pattern of `own` names `at`.
    fn patterned(&self, at: &str) -> bool {
        self.own
            .iter()
            .any(|(path, _)| path.contains('*') && named(at, path))
    }

    /// Whether what is made in the directory `dir` goes back to the user's: what the deepest
    /// path of `own` that it is at or beneath says, one without `*` before any with, and of
    /// several with, only where all do.
    pub(super) fn goes_back(&self, dir: &str) -> bool {
        let mut said = false;
        for way in ways(dir).filter(|way| !way.is_empty()) {
            let mut here = self.own.iter().filter(|(path, _)| named(way, path));
            if let Some((_, back)) = here.clone().find(|(path, _)| !path.contains('*')) {
                said = back == "back";
            } else if here.clone().next().is_some() {
                said = here.all(|(_, back)| back == "back");
            }
        }
        said
    }
}

fn decoded(bytes: &str) -> Option<Vec<u8>> {
    base64::engine::general_purpose::STANDARD.decode(bytes).ok()
}

/// What a home has of its own, once it is built.
#[derive(Debug, Default)]
pub(super) struct Owned {
    /// The directories that `own` made its own.
    dirs: BTreeSet<String>,
    /// What `copies` brought.
    brought: Vec<String>,
    /// The files beneath those that go back, as they were once the home was built.
    was: BTreeMap<String, As>,
}

impl Owned {
    /// What `copies` brought.
    pub(super) fn brought(&self) -> &[String] {
        &self.brought
    }

    /// Is what it was and, where `taken` says, `other`.
    pub(super) fn became(&mut self, other: Owned, taken: &dyn Fn(&str) -> bool) {
        self.dirs.retain(|at| !taken(at));
        self.dirs
            .extend(other.dirs.into_iter().filter(|at| taken(at)));
        self.brought.retain(|at| !taken(at));
        self.brought
            .extend(other.brought.into_iter().filter(|at| taken(at)));
        self.was.retain(|at, _| !taken(at));
        self.was
            .extend(other.was.into_iter().filter(|(at, _)| taken(at)));
    }
}

/// What tells whether a file was changed: which it is, when it was written, and its size.
type As = (u64, i64, i64);

fn said(seen: &Stat) -> As {
    (seen.ino(), seen.mtime_ns(), seen.size())
}

/// A home as what it has of its own is laid out in it.
pub(super) struct Laying<'a> {
    pub(super) spec: &'a Virtual,
    /// The user's own home.
    pub(super) real: &'a Path,
    pub(super) options: &'a Options,
    /// The home, held open.
    pub(super) home: &'a Root,
}

impl Virtual {
    /// Where the user has `at`: their home, or where conversations are kept instead.
    pub(super) fn theirs(&self, real: &Path, at: &str) -> PathBuf {
        let first = at.split('/').next().unwrap_or_default();
        let kept = || self.kept.iter().any(|one| paths::fnmatch(first, one));
        let root =
            if !self.keeps.is_empty() && (self.made.iter().any(|name| name == first) || kept()) {
                paths::pure(&self.keeps)
            } else {
                real.to_path_buf()
            };
        root.join(to_os(at))
    }
}

impl Laying<'_> {
    /// Makes each directory of `own`, and copies in what `copies` names.
    pub(super) fn owned(&self) -> io::Result<Owned> {
        let mut laid = Owned::default();
        // By depth, so that what is in a directory of the home's own comes after it.
        let deep = |at: &str| (at.split('/').count(), at.to_owned());
        let literal = |path: &&String| !path.contains('*');
        let mut todo: BTreeSet<(usize, String)> = self
            .spec
            .own
            .iter()
            .map(|(path, _)| path)
            .filter(literal)
            .map(|path| deep(path))
            .collect();
        let mut copying: BTreeSet<String> =
            self.spec.copies.iter().filter(literal).cloned().collect();
        let own = self.spec.own.iter().map(|(path, _)| path);
        if own
            .chain(&self.spec.copies)
            .any(|path| path.contains('*') && !path.contains('/'))
        {
            self.listed("", self.real, false, &mut todo, &mut copying)?;
        }
        while let Some((_, at)) = todo.pop_first() {
            self.own(&at, &mut todo, &mut copying)?;
            laid.dirs.insert(at);
        }
        for at in copying {
            if self.copy(&at)? {
                laid.brought.push(at);
            }
        }
        Ok(laid)
    }

    /// The directory of the home that `at` is in, through no link, and its name.
    fn place(&self, at: &str) -> io::Result<(OwnedFd, OsString)> {
        let (parent, name) = parted(at);
        let dir = self.home.unlinked(parent, &|_, _| false).map_err(|why| {
            cannot(format!(
                "{at}: {parent:?} is no directory of its own: {why}"
            ))
        })?;
        Ok((dir, to_os(name)))
    }

    /// Makes `at` a directory of the home's own: a link in it to each entry of the user's that
    /// no other key names.
    fn own(
        &self,
        at: &str,
        todo: &mut BTreeSet<(usize, String)>,
        copying: &mut BTreeSet<String>,
    ) -> io::Result<()> {
        let (parent, name) = parted(at);
        let shut =
            |why: io::Error| cannot(format!("{at}: cannot be a directory of its own: {why}"));
        let dir = self.home.unlinked(parent, &|_, _| true).map_err(shut)?;
        match mkdirat(&dir, to_os(name).as_os_str(), Mode::S_IRWXU) {
            Ok(()) | Err(Errno::EEXIST) => {}
            Err(why) => return Err(shut(why.into())),
        }
        self.home.unlinked(at, &|_, _| false).map_err(shut)?;
        for made in self.spec.made.iter().filter(|made| parted(made).0 == at) {
            if !parted(made).1.contains('.') {
                self.options.made(&self.spec.theirs(self.real, made))?;
            }
        }
        self.listed(at, &self.spec.theirs(self.real, at), true, todo, copying)
    }

    /// Goes through what the user has in the directory `at`, which is at `theirs`: what a
    /// pattern makes the home's own is added to `todo`, what one copies to `copying`, and, where
    /// `links`, everything no key names linked.
    ///
    /// What the program would list there: where that is answered, what answers it. The links lead
    /// to the user's all the same, which are answered as they are followed.
    fn listed(
        &self,
        at: &str,
        theirs: &Path,
        links: bool,
        todo: &mut BTreeSet<(usize, String)>,
        copying: &mut BTreeSet<String>,
    ) -> io::Result<()> {
        let refused = |why: &dyn std::fmt::Display| {
            cannot(format!("{} cannot be listed: {why}", theirs.display()))
        };
        let below = |name: &str| match at {
            "" => name.to_owned(),
            at => format!("{at}/{name}"),
        };
        for name in self.options.answered.names_in(theirs) {
            let below = below(&name);
            if self.spec.copies.iter().any(|path| named(&below, path)) {
                copying.insert(below);
            }
        }
        // Which need not be there yet, whatever the user has.
        let answered = self.options.answers(theirs.to_owned());
        let listing = match self.options.listed(&answered) {
            Ok(None) if std::fs::symlink_metadata(&answered).is_ok() => {
                return Err(refused(&"it is no directory"));
            }
            Ok(None) => return Ok(()),
            Ok(Some(listing)) if links && !listing.whole => {
                return Err(refused(&"the agent may not read it"));
            }
            Ok(Some(listing)) => listing,
            Err(why) => return Err(refused(&why)),
        };
        let into = self.home.unlinked(at, &|_, _| false)?;
        for name in &listing.names {
            let below = below(&from_os(name));
            if self.spec.keeps_out(&below) {
                continue;
            }
            let copied = self.spec.copies.iter().any(|path| named(&below, path));
            let owned = self.spec.patterned(&below) && self.lists(&listing.dir, name, &listing.at);
            if owned && copied {
                return Err(cannot(format!("{below} is both in own and in copies")));
            }
            if owned && !self.spec.takes(&below) {
                todo.insert((below.split('/').count(), below));
            } else if copied {
                copying.insert(below);
            } else if links && !self.spec.takes(&below) {
                match symlinkat(&theirs.join(name), &into, name.as_os_str()) {
                    // What a key before these put there stays.
                    Ok(()) | Err(Errno::EEXIST) => {}
                    Err(why) => return Err(why.into()),
                }
            }
        }
        Ok(())
    }

    /// Whether `name` in `dir`, which is at `at`, is a directory the program may list, and no
    /// link.
    fn lists(&self, dir: &OwnedFd, name: &OsStr, at: &Path) -> bool {
        openat(dir, name, passing(), Mode::empty()).is_ok_and(|inner| {
            self.options
                .may(&at.join(name), &[dir.as_fd(), inner.as_fd()], false)
                && entries(&inner).is_ok()
        })
    }

    /// Copies what the user has at `at` into the home, and says whether there was anything the
    /// program may read.
    fn copy(&self, at: &str) -> io::Result<bool> {
        if self.spec.keeps_out(at) {
            return Ok(false);
        }
        let whence = self.options.answers(self.spec.theirs(self.real, at));
        let place = match Place::of(&whence) {
            Ok(place) => Some(place),
            Err(why) if withheld(&why) => None,
            Err(why) => return Err(why),
        };
        let what = match &place {
            Some(place) => place.seen()?,
            None => None,
        };
        if what.is_none() && !self.answered_in(at) {
            return Ok(false);
        }
        let (into, name) = self.place(at)?;
        if seen(&into, &name)?.is_some() {
            remove_in(&into, &name)?;
        }
        match (place, what) {
            (Some(place), Some(what)) if !what.is_dir() => {
                self.copy_file(&place.dir, &place.name, &place.at, &into, &name)
            }
            _ => self.copy_dir(at),
        }
    }

    /// Whether something in the directory `at` is answered, the user having that or not.
    fn answered_in(&self, at: &str) -> bool {
        let theirs = self.spec.theirs(self.real, at);
        !self.options.answered.names_in(&theirs).is_empty()
    }

    /// Copies the file `name` in `dir`, which is at `at`, to `named` in `into`.
    fn copy_file(
        &self,
        dir: &OwnedFd,
        name: &OsStr,
        at: &Path,
        into: &OwnedFd,
        named: &OsStr,
    ) -> io::Result<bool> {
        let file = match self.options.read_in(dir, name, at) {
            Ok(Some(file)) => file,
            Err(why) if !withheld(&why) => return Err(why),
            _ => {
                tracing::warn!("not copying {}: the agent may not read it", at.display());
                return Ok(false);
            }
        };
        // As it was before it was read, which the reading may change.
        let now = Stat(fstat(&file)?);
        put(
            into,
            named,
            From::File(&file),
            now.mode() & 0o7777,
            Some(&now),
        )?;
        Ok(true)
    }

    /// Copies the user's directory `at`, its links followed, to `at` in the home: each file and
    /// directory with its mode and times, a link as a link, and nothing of what `private` names,
    /// what the program may not read or what is neither. What is answered in it is copied from
    /// what answers it, and never from the user's. Each directory is reached again as its turn
    /// comes, so that none is held open meanwhile.
    fn copy_dir(&self, at: &str) -> io::Result<bool> {
        let mut pending = vec![at.to_owned()];
        let mut made: Vec<(String, Option<Stat>)> = Vec::new();
        while let Some(at) = pending.pop() {
            let theirs = self.spec.theirs(self.real, &at);
            let whence = self.options.answers(theirs.clone());
            let from = super::realpath(&whence);
            let answered = self.options.answered.names_in(&theirs);
            let left_out = || {
                tracing::warn!("not copying {}: the agent may not read it", from.display());
            };
            let names = |dir: &OwnedFd| entries(dir)?.collect::<io::Result<Vec<_>>>();
            let read = unlinked(&from, &|_, _| false).and_then(|dir| {
                let names = names(&dir)?;
                Ok((dir, names))
            });
            let (dir, mut names) = match read {
                Ok((dir, names)) => (Some(dir), names),
                Err(why) if missing(&why) && !answered.is_empty() => (None, Vec::new()),
                Err(why) if withheld(&why) => {
                    left_out();
                    continue;
                }
                Err(why) => return Err(why),
            };
            if let Some(dir) = &dir
                && !self.options.may(&from, &[dir.as_fd()], false)
            {
                left_out();
                continue;
            }
            let (parent, name) = self.place(&at)?;
            mkdirat(&parent, name.as_os_str(), Mode::S_IRWXU)?;
            let into = openat(&parent, name.as_os_str(), super::HELD, Mode::empty())?;
            names.extend(answered.iter().map(|one| to_os(one)));
            names.sort();
            names.dedup();
            for name in names {
                let (inner, below) = (from.join(&name), format!("{at}/{}", from_os(&name)));
                if self.spec.keeps_out(&below) {
                    continue;
                }
                let entry = theirs.join(&name);
                let instead = self.options.answers(entry.clone());
                if instead != entry && instead != whence.join(&name) {
                    // Answered by itself, and not as the rest of the directory is.
                    self.copy_answered(&instead, &below, &into, &name, &mut pending)?;
                    continue;
                }
                let what = match &dir {
                    Some(dir) => seen(dir, &name)?,
                    None => None,
                };
                let (Some(dir), Some(what)) = (&dir, what) else {
                    if self.answered_in(&below) {
                        pending.push(below);
                    }
                    continue;
                };
                if what.is_dir() {
                    pending.push(below);
                } else if what.is_file() {
                    self.copy_file(dir, &name, &inner, &into, &name)?;
                } else if what.is_link() && self.options.may(&inner, &[dir.as_fd()], false) {
                    match readlinkat(dir, name.as_os_str()) {
                        Ok(to) => symlinkat(to.as_os_str(), &into, name.as_os_str())?,
                        // No link any more.
                        Err(Errno::EINVAL | Errno::ENOENT) => {}
                        Err(why) => return Err(why.into()),
                    }
                }
            }
            let like = dir.map(|dir| fstat(&dir).map(Stat)).transpose()?;
            made.push((at, like));
        }
        // Once nothing more is put in any.
        for (at, like) in made.iter().rev() {
            let Some(like) = like else { continue };
            let (parent, name) = self.place(at)?;
            let dir = openat(&parent, name.as_os_str(), super::HELD, Mode::empty())?;
            alike(&dir, like.mode() & 0o7777 | 0o700, Some(like))?;
        }
        Ok(!made.is_empty())
    }

    /// Copies what answers `below`, a path in a copied directory, at `instead`, to `name` in
    /// `into`: a file, its links followed, or a directory, which `pending` is told.
    fn copy_answered(
        &self,
        instead: &Path,
        below: &str,
        into: &OwnedFd,
        name: &OsStr,
        pending: &mut Vec<String>,
    ) -> io::Result<()> {
        let place = match Place::of(instead) {
            Ok(place) => Some(place),
            Err(why) if withheld(&why) => None,
            Err(why) => return Err(why),
        };
        let what = match &place {
            Some(place) => place.seen()?,
            None => None,
        };
        match (place, what) {
            (Some(place), Some(what)) if what.is_file() => {
                self.copy_file(&place.dir, &place.name, &place.at, into, name)?;
            }
            (_, Some(what)) if !what.is_dir() => {}
            (_, what) => {
                if what.is_some() || self.answered_in(below) {
                    pending.push(below.to_owned());
                }
            }
        }
        Ok(())
    }

    /// Links each name of `scoped` to the directory it names, made where it is missing.
    pub(super) fn scoped(&self) -> io::Result<()> {
        for (name, dir) in &self.spec.scoped {
            let to = paths::pure(dir);
            if self.options.judged() {
                for judge in &self.options.judges {
                    let lead = judge.lead(&to).ok_or_else(|| {
                        cannot(format!(
                            "{dir}: the agent could have made a link on the way to it"
                        ))
                    })?;
                    unlinked(&lead, &|_, _| true)?;
                }
            } else {
                std::fs::create_dir_all(&to)?;
            }
            symlinkat(&to, self.home.fd(), name.as_str())
                .map_err(|why| cannot(format!("{name} cannot be linked to {dir}: {why}")))?;
        }
        Ok(())
    }

    /// Writes each of `files` into the home, whose own `owned` are.
    pub(super) fn files(&self, owned: &Owned) -> io::Result<()> {
        let mut made: BTreeSet<&str> = BTreeSet::new();
        for (path, bytes) in &self.spec.files {
            let parents = ways(path).filter(|way| way.len() < path.len());
            for way in parents {
                let brought = owned.brought.iter().any(|one| within(way, one));
                if made.contains(way) || brought || owned.dirs.contains(way) {
                    continue;
                }
                let (dir, name) = self.place(way)?;
                let theirs = std::fs::symlink_metadata(self.spec.theirs(self.real, way));
                if seen(&dir, &name)?.is_some() || !theirs.is_err_and(|why| missing(&why)) {
                    return Err(cannot(format!(
                        "{path:?} of files is in {way:?}, which own does not name"
                    )));
                }
                mkdirat(&dir, name.as_os_str(), Mode::S_IRWXU)?;
                made.insert(way);
            }
            let (dir, name) = self.place(path)?;
            let mode = match seen(&dir, &name)? {
                Some(one) if one.is_dir() => {
                    return Err(cannot(format!("{path:?} of files is a directory")));
                }
                Some(one) => {
                    unlinkat(&dir, name.as_os_str(), UnlinkatFlags::NoRemoveDir)?;
                    if one.is_file() {
                        one.mode() & 0o777
                    } else {
                        0o600
                    }
                }
                None => 0o600,
            };
            let bytes = decoded(bytes).ok_or_else(|| cannot(format!("{path:?} is not base64")))?;
            put(&dir, &name, From::Bytes(&bytes), mode, None)?;
        }
        Ok(())
    }

    /// Calls `each` with each file beneath a path of `own` with `back`, by the directory it is in,
    /// its name and its path: but what `files` gave or `copies` brought.
    fn returning(&self, owned: &Owned, each: &mut dyn FnMut(&OwnedFd, &OsStr, &str)) {
        if !self.spec.own.iter().any(|(_, back)| back == "back") {
            return;
        }
        let skips = |at: &str| {
            let at = &at[1..];
            !self.spec.own.iter().any(|(path, _)| {
                starred(
                    ways(at).next().unwrap_or(at),
                    ways(path).next().unwrap_or(path),
                )
            }) || owned.brought.iter().any(|one| one == at)
                || self.spec.files.iter().any(|(path, _)| path == at)
        };
        walked(self.home.fd(), "", &skips, &mut |held, name, at| {
            let at = &at[1..];
            if self.spec.goes_back(parted(at).0) {
                each(held, name, at);
            }
        });
    }

    /// What is in the home, once it is built, whose own `owned` are: a name that is to be a copy
    /// is the home's own, whether there was anything to copy or not.
    pub(super) fn layout(&self, owned: &Owned) -> io::Result<Layout> {
        let mut layout = Layout::new();
        if self.options.answered.is_empty() && self.spec.at.is_empty() {
            // Nothing is asked of it.
            return Ok(layout);
        }
        let lodges = &self.spec.lodges;
        // Each directory with whether it holds links to all of the user's.
        let mut pending = vec![(String::new(), true)];
        while let Some((at, open)) = pending.pop() {
            let dir = self.home.unlinked(&at, &|_, _| false)?;
            for name in entries(&dir)? {
                let name = name?;
                let below = match at.as_str() {
                    "" => from_os(&name),
                    at => format!("{at}/{}", from_os(&name)),
                };
                let Some(what) = seen(&dir, &name)? else {
                    continue;
                };
                if what.is_link() {
                    let to = readlinkat(&dir, name.as_os_str())?;
                    let parent = self.home.named().join(to_os(&at));
                    layout.insert(below, Here::Link(led(&parent, &to)));
                } else if what.is_dir() {
                    let inner = open && (owned.dirs.contains(&below) || below == *lodges);
                    if open {
                        let here = if inner { Here::Open } else { Here::Own };
                        layout.insert(below.clone(), here);
                    }
                    pending.push((below, inner));
                } else if open {
                    layout.insert(below, Here::Own);
                }
            }
        }
        // `rewrites` leaves nothing of the first name on the way to one linked.
        let rewritten = self.spec.rewrites.iter().filter_map(|one| ways(one).next());
        let copied = self.spec.copies.iter().map(String::as_str);
        for at in rewritten.chain(copied.filter(|one| !one.contains('*'))) {
            layout.entry(at.to_owned()).or_insert(Here::Own);
        }
        Ok(layout)
    }

    /// The home is built: what is in it now, nobody has made or changed.
    pub(super) fn built(&self, owned: &mut Owned) {
        let mut was = BTreeMap::new();
        self.returning(owned, &mut |held, name, at| {
            if let Ok(Some(now)) = seen(held, name) {
                was.insert(at.to_owned(), said(&now));
            }
        });
        owned.was = was;
    }

    /// Writes each file made or changed beneath a path of `own` with `back`, of those `concerns`
    /// says, to where the user has it. Those of a database at one of `databases` are left for
    /// [`Laying::write_back_databases`]: the databases that this is so of are returned.
    pub(super) fn write_back(
        &self,
        dir: &Path,
        owned: &Owned,
        databases: &BTreeSet<String>,
        concerns: &dyn Fn(&str) -> bool,
    ) -> BTreeSet<String> {
        let mut left = BTreeSet::new();
        self.returning(owned, &mut |held, name, at| {
            let now = seen(held, name).ok().flatten();
            if !concerns(at) {
                return;
            }
            if now.is_some_and(|now| owned.was.get(at) == Some(&said(&now))) {
                return;
            }
            match databases.iter().find(|one| of_database(at, one)) {
                Some(database) => {
                    left.insert(database.clone());
                }
                None => self.returned(dir, held, name, at),
            }
        });
        left
    }

    /// [`Laying::write_back`], of the databases `databases`, whatever changed them.
    pub(super) fn write_back_databases(
        &self,
        dir: &Path,
        owned: &Owned,
        databases: &BTreeSet<String>,
    ) {
        if databases.is_empty() {
            return;
        }
        self.returning(owned, &mut |held, name, at| {
            if databases.iter().any(|one| of_database(at, one)) {
                self.returned(dir, held, name, at);
            }
        });
    }

    fn returned(&self, dir: &Path, held: &OwnedFd, name: &OsStr, at: &str) {
        let whence = self.spec.theirs(self.real, at);
        let path = dir.join(to_os(at));
        if let Err(why) = self.options.back(held, name, &path, whence, true) {
            tracing::warn!("could not write {} back: {why}", path.display());
        }
    }
}

/// Whether the file at `at` is the database at `database`, or one SQLite keeps beside it.
fn of_database(at: &str, database: &str) -> bool {
    at.strip_prefix(database)
        .is_some_and(|rest| matches!(rest, "" | "-wal" | "-shm" | "-journal"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_star_is_any_run_of_one_names_characters_and_nothing_else_is_special() {
        for (at, pattern, wanted) in [
            ("s/a", "s/*", true),
            ("s", "s/*", false),
            ("s/a/b", "s/*", false),
            ("s/a/b", "s/*/b", true),
            ("s/a/b", "s/*/c", false),
            ("a.b.c", "a.*.c", true),
            ("a.c", "a.*.c", false),
            ("a", "a*a", false),
            ("aa", "a*a", true),
            ("abcab", "a*b*b", true),
            ("ab", "a*b*b", false),
            ("a?", "a?", true),
            ("ab", "a?", false),
            ("[a]", "[*]", true),
            ("", "*", true),
        ] {
            assert_eq!(named(at, pattern), wanted, "{at} {pattern}");
        }
    }

    #[test]
    fn the_deepest_path_says_whether_a_file_goes_back() {
        let own = |pairs: &[(&str, &str)]| Virtual {
            own: pairs
                .iter()
                .map(|(path, back)| ((*path).to_owned(), (*back).to_owned()))
                .collect(),
            ..Virtual::default()
        };
        let one = own(&[("s", "back"), ("s/a", ""), ("s/a/b", "back")]);
        for (dir, wanted) in [
            ("s", true),
            ("s/x/y", true),
            ("s/a", false),
            ("s/a/x", false),
            ("s/a/b/c", true),
            ("t", false),
            ("", false),
        ] {
            assert_eq!(one.goes_back(dir), wanted, "{dir}");
        }
        // One that is named says it before patterns do, and of those all have to.
        let many = own(&[("s", ""), ("s/a*", "back"), ("s/*b", ""), ("s/ab", "back")]);
        assert!(many.goes_back("s/ab") && many.goes_back("s/ac"));
        assert!(!many.goes_back("s/acb") && !many.goes_back("s/xb"));
    }
}
