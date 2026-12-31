//! The archives a package may come as: looked at whole, then unpacked where nothing else is.
//!
//! What is unpacked is kept by the SHA-256 of its archive, and is in its place whole or not at all.

mod tarred;
mod zipped;

use std::collections::{BTreeSet, HashSet};
use std::fs::{self, File};
use std::io::{self, Read};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};
use uuid::Uuid;

use super::manifest::{FILE, reason};
use super::names::quoted;
use super::source::{ARCHIVES, archived, name_of};
use crate::places::Places;

/// The most files one may hold, and the most bytes they may come to: far beyond any package, and
/// short of what fills a disk.
pub(super) const MOST_MEMBERS: usize = 100_000;
pub(super) const MOST_BYTES: u64 = 4 << 30;
/// The most bytes of its `hmz.toml`, which is read whole.
const MOST_SAID: u64 = 1 << 20;

/// Why an archive was not read.
#[derive(Debug)]
enum Fault {
    /// It is damaged, or written in a way nothing here reads.
    Unreadable(String),
    /// It holds what no package may.
    Refused(String),
    Disk(io::Error),
}

impl From<io::Error> for Fault {
    fn from(why: io::Error) -> Self {
        // An error with a number is the system's; any other is of what was read.
        if why.raw_os_error().is_some() {
            Self::Disk(why)
        } else if why.kind() == io::ErrorKind::OutOfMemory {
            Self::Unreadable("it takes more memory to read than any package".to_owned())
        } else {
            Self::Unreadable(why.to_string())
        }
    }
}

/// What is looked at of one member before anything is unpacked.
struct Member {
    name: String,
    link: bool,
    folder: bool,
    size: u64,
}

/// The directory holding the `hmz.toml` of a directory or of an archive, which is unpacked once.
///
/// What is in the cache is no one's to write into.
pub fn opened(places: &Places, path: &Path) -> Result<PathBuf, String> {
    if path.is_dir() {
        return Ok(path.to_owned());
    }
    let shown = path.display();
    if !path.is_file() || !archived(&name_of(path)) {
        let all = ARCHIVES.join(", ");
        return Err(format!(
            "{shown} is neither a directory nor an archive: {all}"
        ));
    }
    let at = unpacked(&places.cache.join("archives"), path).map_err(|why| match why {
        Fault::Disk(why) => format!("{shown} could not be unpacked: {}", reason(&why)),
        why => told(path, why),
    })?;
    if at.join(FILE).is_file() {
        return Ok(at);
    }
    let tops = fs::read_dir(&at).into_iter().flatten().flatten();
    let mut tops = tops.filter(|one| !is_litter(&one.file_name().to_string_lossy()));
    if let (Some(top), None) = (tops.next(), tops.next())
        && top.path().join(FILE).is_file()
    {
        return Ok(top.path());
    }
    Err(format!(
        "{shown} holds no {FILE} at its root or in its one directory"
    ))
}

/// Unpacks one directory of the only one an archive in the `tar` format holds, as one of a
/// repository is, but for what is `without` of it, and nothing else. There is nothing yet at `into`.
pub fn directory(path: &Path, within: &str, without: &[&str], into: &Path) -> Result<(), String> {
    tarred::directory(path, within, without, into).map_err(|why| told(path, why))
}

/// The `hmz.toml` an archive holds, read without unpacking the rest, or None where it has none
/// that [`opened`] would find.
pub fn peeked(path: &Path) -> Result<Option<String>, String> {
    let read = match is_zip(path) {
        true => zipped::peeked(path),
        false => tarred::peeked(path),
    };
    let held = read.map_err(|why| told(path, why))?;
    let Some(held) = held else { return Ok(None) };
    let text = String::from_utf8(held);
    text.map(Some)
        .map_err(|_| format!("{}: its {FILE} is not UTF-8", path.display()))
}

fn told(path: &Path, why: Fault) -> String {
    let path = path.display();
    let unread = |why: &str| format!("{path} is not an archive Humanize can read: {why}");
    match why {
        Fault::Refused(why) => format!("{path} {why}"),
        Fault::Unreadable(why) => unread(&why),
        Fault::Disk(why) => unread(&reason(&why)),
    }
}

fn is_zip(path: &Path) -> bool {
    name_of(path).to_ascii_lowercase().ends_with(".zip")
}

fn unpacked(kept: &Path, path: &Path) -> Result<PathBuf, Fault> {
    let at = kept.join(digest(path)?);
    if at.is_dir() {
        return Ok(at);
    }
    fs::create_dir_all(kept)?;
    let beside = Beside::new(kept);
    fs::create_dir(&beside.0)?;
    match is_zip(path) {
        true => zipped::unpacked(path, &beside.0)?,
        false => tarred::unpacked(path, &beside.0)?,
    }
    match fs::rename(&beside.0, &at) {
        // Another unpacked the same meanwhile, and its copy is as good.
        Err(why) if !at.is_dir() => Err(why.into()),
        _ => Ok(at),
    }
}

/// A hidden place beside where something is to be kept, gone once it is let go of.
struct Beside(PathBuf);

impl Beside {
    fn new(kept: &Path) -> Self {
        Self(kept.join(format!(".{}", Uuid::new_v4().simple())))
    }
}

impl Drop for Beside {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0).or_else(|_| fs::remove_file(&self.0));
    }
}

fn digest(path: &Path) -> io::Result<String> {
    let mut read = File::open(path)?;
    let mut hashed = Sha256::new();
    let mut chunk = vec![0; 1 << 20];
    loop {
        match read.read(&mut chunk)? {
            0 => return Ok(hex::encode(hashed.finalize())),
            count => hashed.update(&chunk[..count]),
        }
    }
}

/// Refuses an archive that is no plain tree of files of a sensible size: one with a member that is
/// outside it, a link, two files of one name, or too much.
fn check(members: &[Member]) -> Result<(), Fault> {
    let refused = |why: String| Err(Fault::Refused(why));
    if members.len() > MOST_MEMBERS {
        return refused(format!("holds more than {MOST_MEMBERS} files"));
    }
    let mut files = HashSet::new();
    let mut total: u64 = 0;
    for one in members {
        let name = one.name.replace('\\', "/");
        let mut parts = name
            .split('/')
            .filter(|part| !part.is_empty() && *part != ".");
        let drive = parts.clone().next().is_some_and(|part| part.contains(':'));
        if name.starts_with('/') || drive || parts.any(|part| part == "..") {
            let name = quoted(&one.name);
            return refused(format!("holds {name}, which is outside it"));
        }
        if one.link {
            return refused(format!("holds a link, {}", one.name));
        }
        if !one.folder && !files.insert(clean(&name)) {
            return refused(format!("holds {} twice", quoted(&one.name)));
        }
        total = total.saturating_add(one.size);
    }
    if total > MOST_BYTES {
        return Err(too_much());
    }
    Ok(())
}

fn too_much() -> Fault {
    Fault::Refused(format!("holds more than {} MiB unpacked", MOST_BYTES >> 20))
}

/// A member's name as a path from the archive's root.
fn clean(name: &str) -> String {
    let parts = name
        .split('/')
        .filter(|part| !part.is_empty() && *part != ".");
    parts.collect::<Vec<_>>().join("/")
}

/// Which member is the `hmz.toml` of an archive to be read, refused where that is too long.
fn said_in(members: &[Member]) -> Result<Option<usize>, Fault> {
    let at = manifest_of(members).filter(|at| !members[*at].folder);
    if at.is_some_and(|at| members[at].size > MOST_SAID) {
        let most = MOST_SAID >> 20;
        return Err(Fault::Refused(format!("holds an {FILE} over {most} MiB")));
    }
    Ok(at)
}

/// Which member is the `hmz.toml` of an archive: at its root, or in the one directory it holds.
fn manifest_of(members: &[Member]) -> Option<usize> {
    let clean: Vec<String> = members.iter().map(|one| clean(&one.name)).collect();
    let find = |wanted: &str| clean.iter().position(|one| one == wanted);
    if let Some(at) = find(FILE) {
        return Some(at);
    }
    let tops = clean.iter().filter_map(|one| one.split('/').next());
    let tops: BTreeSet<&str> = tops
        .filter(|one| !one.is_empty() && !is_litter(one))
        .collect();
    match tops.first() {
        Some(top) if tops.len() == 1 => find(&format!("{top}/{FILE}")),
        _ => None,
    }
}

/// Whether what is at an archive's root was left there by what made it.
fn is_litter(name: &str) -> bool {
    name.starts_with('.') || name == "__MACOSX"
}

/// Writes one member, checked before, where it goes under `into`.
fn written(
    into: &Path,
    name: &Path,
    from: &mut dyn Read,
    size: u64,
    program: bool,
) -> Result<(), Fault> {
    use std::os::unix::fs::OpenOptionsExt;

    let at = into.join(name);
    if let Some(above) = at.parent() {
        fs::create_dir_all(above)?;
    }
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(if program { 0o755 } else { 0o644 })
        .open(&at)?;
    // No more than what was said of it when its size was looked at.
    let wrote = io::copy(&mut from.take(size.saturating_add(1)), &mut file)?;
    if wrote != size {
        let name = quoted(&name.display().to_string());
        return Err(Fault::Unreadable(format!(
            "{name} is not of the size it says"
        )));
    }
    Ok(())
}

#[cfg(test)]
mod tests;
