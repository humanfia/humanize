//! A bundle read back in, or an epic laid out as one, every member of it checked before
//! anything is written.

use std::cell::Cell;
use std::collections::{HashMap, HashSet};
use std::fs::{File, OpenOptions};
use std::io::{self, BufReader, ErrorKind, Read, Write};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::{Duration, UNIX_EPOCH};

use flate2::read::MultiGzDecoder;
use serde_json::Value;
use tar::EntryType;

use super::EXTENSION;
use super::staging::{Arriving, Member, Refused, one, places, unfilled, unread, unwalked};
use crate::epic::{CHATTED, JOURNAL, MANIFEST, is_record, loads, why_not};
use crate::places::Places;
use crate::store::artifacts::{ARTIFACTS, MOST, MOST_BYTES, MOST_TOTAL, hashed, is_digest};
use crate::store::epics::{Kind, name_of};
use crate::walking::walk;

/// The most of a manifest, and of a record, that is read of an archive somebody sent.
const MANIFEST_MOST: u64 = 64 << 20;
const RECORD_MOST: u64 = 512 << 20;
/// The most an archive unpacks to in all: what one as long as a client may send, 2 GiB, comes to
/// where logs are what it holds.
const UNPACKED_MOST: u64 = 16 << 30;
/// The most of an archive that is read before a member's own bytes: its header, a name too long
/// for that, and whatever else is said of it. Also the most that comes after the last of them.
const SAID_MOST: u64 = 1 << 20;
/// The longest name in an archive, which is what a path here may be, and the most of all of them
/// that is held at once, each with what is kept beside it.
const NAME_MOST: usize = libc::PATH_MAX as usize;
const NAMES_MOST: usize = 16 << 20;
const BESIDE_NAME: usize = 64;

/// Reads one bundle in as an epic of the workspace it says it ran in: where it is now.
pub fn imported(places_: &Places, archive: &Path) -> Result<PathBuf, Refused> {
    let source = name_of(archive);
    if !source.ends_with(EXTENSION) {
        let why = format!("{source} is not a {EXTENSION} file");
        return Err(Refused::Bad(why));
    }
    let read = Opened::of(archive, &source).map_err(Refused::Bad)?;
    let arriving = Arriving {
        name: &read.name,
        manifest: &read.manifest,
        record: &read.record,
        kind: Kind::Epic,
        origin: &source,
    };
    places(places_, &arriving, |into| {
        extracts(archive, into).map_err(|(why, at)| unreadable(&source, &why, &at))
    })
}

/// Reads one epic, or chat, laid out as files in a directory of its name in, as a bundle is.
pub fn placed(places_: &Places, epic: &Path, origin: &str) -> Result<PathBuf, Refused> {
    let name = name_of(epic);
    let bad = |why: io::Error, at: &Path| Refused::Bad(unread(&name, &why, at));
    let chat = !epic.join(JOURNAL).is_file();
    let (kind, record) = if chat {
        (Kind::Chat, CHATTED)
    } else {
        (Kind::Epic, JOURNAL)
    };
    let mut members = Vec::new();
    for found in walk(epic).sort_by_file_name() {
        let found = found.map_err(|why| Refused::Bad(unwalked(&name, why, epic)))?;
        let under = found.path().strip_prefix(epic).unwrap_or(found.path());
        let under = under
            .to_str()
            .ok_or_else(|| Refused::Bad(format!("{origin} holds a name that is no text")))?;
        let top = under.split('/').next().unwrap_or("");
        if top.to_lowercase() == ARTIFACTS {
            let why = format!("{name} holds artifact bytes, which a backup never carries");
            return Err(Refused::Bad(why));
        }
        let kind = match found.file_type() {
            one if one.is_dir() => Member::Directory,
            one if one.is_file() => Member::File,
            _ => Member::Other,
        };
        members.push((
            format!("{name}/{under}").trim_end_matches('/').to_owned(),
            kind,
        ));
    }
    one(origin, &members, record).map_err(Refused::Bad)?;
    let read = |name: &str| {
        let at = epic.join(name);
        let read = File::open(&at).and_then(|one| whole(one, name));
        read.map_err(|why| bad(why, &at))
    };
    let arriving = Arriving {
        name: &name,
        manifest: &read(MANIFEST)?,
        record: &read(record)?,
        kind,
        origin,
    };
    places(places_, &arriving, |into| {
        for (one, kind) in &members {
            let (from, to) = (epic.with_file_name(one), into.join(one));
            let copied = match kind {
                Member::Directory => std::fs::create_dir_all(to),
                _ => std::fs::copy(&from, to).map(|_| ()),
            };
            copied.map_err(|why| unfilled(&name, &why, &from))?;
        }
        Ok(())
    })
}

fn unreadable(source: &str, why: &io::Error, at: &Path) -> String {
    match why.raw_os_error() {
        Some(_) => unfilled(source, why, at),
        None => format!("{source} is not a bundle Humanize can read: {why}"),
    }
}

/// What one pass over an archive finds in it, all of it checked.
struct Opened {
    name: String,
    manifest: Vec<u8>,
    record: Vec<u8>,
}

/// What an archive holds that lands where artifacts are kept: its name, where, and its size.
struct Blob {
    named: String,
    lands: String,
    size: u64,
}

/// What is read of an archive, for so many bytes more at most.
struct Metered {
    reading: MultiGzDecoder<BufReader<File>>,
    left: Rc<Cell<u64>>,
}

impl Read for Metered {
    fn read(&mut self, into: &mut [u8]) -> io::Result<usize> {
        let left = self.left.get();
        if left == 0 {
            return Err(io::Error::other(
                "more is said of a member than of any file",
            ));
        }
        let most = into.len().min(usize::try_from(left).unwrap_or(usize::MAX));
        let read = self.reading.read(&mut into[..most])?;
        self.left.set(left - read as u64);
        Ok(read)
    }
}

type Entry<'a> = tar::Entry<'a, Metered>;

/// Visits every member of an archive, to the end of what holds it, which says whether it is as
/// it was written.
///
/// One with holes in it is refused where it is met: neither daemon writes one, and it may say
/// it is longer than any disk while it takes nothing here. So is one that, by what it says of
/// its size, makes the whole longer than an epic is.
fn each<E>(
    archive: &Path,
    bad: impl Fn(io::Error) -> E,
    mut visit: impl FnMut(&mut Entry<'_>, String, Member) -> Result<(), E>,
) -> Result<(), E> {
    let left = Rc::new(Cell::new(u64::MAX));
    let reading = BufReader::new(File::open(archive).map_err(&bad)?);
    let mut reading = tar::Archive::new(Metered {
        reading: MultiGzDecoder::new(reading),
        left: left.clone(),
    });
    let mut entries = reading.entries().map_err(&bad)?;
    let mut names = 0;
    let mut unpacked: u64 = 0;
    loop {
        // Held in memory by what reads it, until a member is told from what is said of one.
        left.set(SAID_MOST);
        let Some(entry) = entries.next() else { break };
        let mut entry = entry.map_err(&bad)?;
        let (named, kind) = member(&mut entry).map_err(&bad)?;
        // What is said of it is unpacked as well.
        let said = SAID_MOST - left.replace(u64::MAX);
        names += named.len() + BESIDE_NAME;
        if names > NAMES_MOST {
            let why = "it holds more files than an epic has";
            return Err(bad(io::Error::other(why)));
        }
        unpacked = unpacked.saturating_add(said).saturating_add(entry.size());
        if unpacked > UNPACKED_MOST {
            let why = format!("it holds more than {} MiB unpacked", UNPACKED_MOST >> 20);
            return Err(bad(io::Error::other(why)));
        }
        visit(&mut entry, named, kind)?;
        io::copy(&mut entry, &mut io::sink()).map_err(&bad)?;
    }
    left.set(u64::MAX);
    let mut after = reading.into_inner().take(SAID_MOST + 1);
    if io::copy(&mut after, &mut io::sink()).map_err(&bad)? > SAID_MOST {
        let why = "it goes on long after its last member";
        return Err(bad(io::Error::other(why)));
    }
    Ok(())
}

/// Reads the manifest or the record of an epic, whichever `what` is, into memory: no more of it
/// than one is ever long.
pub fn whole(from: impl Read, what: &str) -> io::Result<Vec<u8>> {
    let most = if what == MANIFEST {
        MANIFEST_MOST
    } else {
        RECORD_MOST
    };
    let mut said = Vec::new();
    from.take(most + 1).read_to_end(&mut said)?;
    if said.len() as u64 > most {
        return Err(too_long(what));
    }
    Ok(said)
}

fn too_long(what: &str) -> io::Error {
    io::Error::other(format!("its {what} is larger than a run's"))
}

/// Where a member lands, whatever its name repeats or says of where it is already.
fn lands(name: &str) -> String {
    let mut parts = name.split('/').filter(|one| !matches!(*one, "" | "."));
    let first = if name.starts_with('/') {
        Some("")
    } else {
        parts.next()
    };
    first.into_iter().chain(parts).collect::<Vec<_>>().join("/")
}

/// What a member is called, and what it is, none of it read.
fn member(entry: &mut Entry<'_>) -> io::Result<(String, Member)> {
    let named = entry.path_bytes();
    if named.len() > NAME_MOST {
        return Err(io::Error::other("a name in it is longer than any path"));
    }
    let named = String::from_utf8(named.into_owned())
        .map_err(|_| io::Error::other("a name in it is no text"))?;
    let kind = entry.header().entry_type();
    // Before it is asked what is said of it: of one of these, that is all it holds.
    if matches!(
        kind,
        EntryType::XGlobalHeader
            | EntryType::XHeader
            | EntryType::GNULongName
            | EntryType::GNULongLink
    ) {
        let why = format!("{named} is no member, but says something of others");
        return Err(io::Error::other(why));
    }
    let mut holes = kind == EntryType::GNUSparse;
    for one in entry.pax_extensions()?.into_iter().flatten() {
        holes |= one?.key_bytes().starts_with(b"GNU.sparse.");
    }
    if holes {
        return Err(io::Error::other(format!("{named} has holes in it")));
    }
    let kind = match kind {
        // As archives named a directory before there was a type for one.
        EntryType::Regular if named.ends_with('/') => Member::Directory,
        EntryType::Regular | EntryType::Continuous => Member::File,
        EntryType::Directory => Member::Directory,
        _ => Member::Other,
    };
    Ok((named, kind))
}

/// Under what name in an epic's artifacts a member lands, or None for one that does not.
fn artifact(at: &str, kind: Member) -> Option<&str> {
    let within = at.split_once('/').map_or("", |(_, within)| within);
    let (top, name) = within.split_once('/').unwrap_or((within, ""));
    (kind == Member::File && top.to_lowercase() == ARTIFACTS).then_some(name)
}

impl Opened {
    fn of(archive: &Path, source: &str) -> Result<Self, String> {
        let bad = |why: io::Error| unreadable(source, &why, archive);
        let mut members = Vec::new();
        let (mut manifest, mut record) = (Vec::new(), Vec::new());
        let mut blobs = Vec::new();
        each(archive, bad, |entry, named, kind| {
            let at = lands(&named);
            if let Some(digest) = artifact(&at, kind) {
                blobs.push(Blob {
                    named,
                    lands: digest.to_owned(),
                    size: entry.size(),
                });
            } else if kind == Member::File {
                // Of two, the one that lands last is what stays.
                match at.split_once('/') {
                    Some((_, MANIFEST)) => manifest = whole(entry, MANIFEST).map_err(bad)?,
                    Some((_, JOURNAL)) => record = whole(entry, JOURNAL).map_err(bad)?,
                    // Read whole too, once it is in place.
                    Some((_, called)) if is_record(called) && entry.size() > RECORD_MOST => {
                        return Err(bad(too_long(called)));
                    }
                    _ => {}
                }
            }
            members.push((at, kind));
            Ok(())
        })?;
        let name = one(source, &members, JOURNAL)?;
        artifacts(&name, &manifest, &blobs)?;
        if !blobs.is_empty() {
            each(archive, bad, |entry, named, kind| {
                let at = lands(&named);
                let Some(digest) = artifact(&at, kind) else {
                    return Ok(());
                };
                // Of the size the manifest says, and so of one a run may keep.
                let (_, holds) = hashed(entry.take(MOST_BYTES)).map_err(bad)?;
                if holds == digest {
                    return Ok(());
                }
                let why = format!("{name}'s artifact {digest} is not the bytes it recorded");
                Err(why)
            })?;
        }
        Ok(Self {
            name,
            manifest,
            record,
        })
    }
}

/// Checks that what lands as artifacts is what the manifest says is carried, each once and at the
/// size its records say, none of it read.
fn artifacts(name: &str, manifest: &[u8], blobs: &[Blob]) -> Result<(), String> {
    let carried = carried(manifest)?;
    let mut found = HashSet::new();
    for one in blobs {
        let digest = &*one.lands;
        if digest.is_empty() || digest.contains('/') {
            return Err(format!("{} is no artifact a bundle carries", one.named));
        }
        if !found.insert(digest) {
            return Err(format!("{name} carries the artifact {digest} twice"));
        }
        let Some(size) = carried.get(digest) else {
            let named = &one.named;
            return Err(format!(
                "{name} carries a file its manifest does not list: {named}"
            ));
        };
        if *size != one.size {
            return Err(format!(
                "{name}'s artifact {digest} is not the size it recorded"
            ));
        }
    }
    let mut missing: Vec<&str> = carried.keys().map(|one| &**one).collect();
    missing.retain(|one| !found.contains(one));
    if missing.is_empty() {
        return Ok(());
    }
    missing.sort_unstable();
    Err(format!(
        "{name} says it carries artifacts it does not: ['{}']",
        missing.join("', '")
    ))
}

/// The size of each blob a manifest says is carried, by digest, all it says of artifacts
/// checked.
fn carried(manifest: &[u8]) -> Result<HashMap<String, u64>, String> {
    let unread = || format!("the manifest cannot be read ({})", why_not(manifest));
    let read = loads(manifest).ok_or_else(unread)?;
    let read = read.as_object().ok_or("the manifest is no manifest")?;
    let said = match read.get("artifacts") {
        // One made before runs registered files.
        None | Some(Value::Null) => return Ok(HashMap::new()),
        Some(said) => said.as_object(),
    };
    let said = said.ok_or("the manifest's artifacts are no object")?;
    let records = said.get("records").and_then(Value::as_array);
    let records = records.ok_or("the manifest's artifacts hold no records")?;
    let many = records.len();
    if many > MOST {
        return Err(format!(
            "the bundle holds more registrations than a run may take ({many})"
        ));
    }
    let digest = |one: &Value, of: &str| {
        let digest = one["digest"].as_str().filter(|one| is_digest(one));
        let digest = digest.map(ToOwned::to_owned);
        digest.ok_or_else(|| format!("the manifest's {of} says no digest"))
    };
    let mut sizes: HashMap<String, u64> = HashMap::new();
    for one in records {
        if !one.is_object() {
            return Err("an artifact record is no record".into());
        }
        let (Some(name), Some(size)) = (one["name"].as_str(), one["size"].as_u64()) else {
            return Err("an artifact record is not a name and a size".into());
        };
        if size > MOST_BYTES {
            return Err(format!("the artifact {name} is larger than a run may keep"));
        }
        let digest = digest(one, &format!("artifact {name}"))?;
        if *sizes.entry(digest.clone()).or_insert(size) != size {
            return Err(format!(
                "the bundle records the artifact {digest} at two sizes"
            ));
        }
    }
    if sizes.values().sum::<u64>() > MOST_TOTAL {
        return Err("the bundle records more artifact bytes than a run may keep".into());
    }
    let listed = |of: &str| match said.get(of) {
        None | Some(Value::Null) => Ok(&[][..]),
        Some(Value::Array(all)) => Ok(&all[..]),
        Some(_) => Err(format!("the manifest's {of} artifacts are no list")),
    };
    let names = |one: &Value| match one.get("names") {
        None | Some(Value::Null) => Ok(()),
        Some(Value::Array(all)) if all.iter().all(Value::is_string) => Ok(()),
        Some(_) => Err("an artifact's names are not names".to_owned()),
    };
    let mut held = HashMap::new();
    for one in listed("carried")? {
        let digest = digest(one, "carried artifact")?;
        let size = one["size"]
            .as_u64()
            .ok_or("a carried artifact is not a size")?;
        names(one)?;
        if sizes.get(&digest) != Some(&size) {
            return Err(format!(
                "the bundle carries {digest}, which its records do not say it registered"
            ));
        }
        if held.insert(digest.clone(), size).is_some() {
            return Err(format!("the bundle carries {digest} twice"));
        }
    }
    for one in listed("omitted")? {
        let digest = digest(one, "omitted artifact")?;
        if one["reason"].as_str().is_none_or(str::is_empty) {
            return Err("an omitted artifact is not a reason".into());
        }
        names(one)?;
        if held.contains_key(&digest) {
            return Err(format!("the bundle carries {digest} and says it could not"));
        }
    }
    Ok(held)
}

/// Writes every member of an archive, checked already, under a directory nothing else is in:
/// where it cannot, why, and of which file.
fn extracts(archive: &Path, into: &Path) -> Result<(), (io::Error, PathBuf)> {
    let odd = || io::Error::other("it is not what it was as it was checked");
    each(
        archive,
        |why| (why, archive.to_owned()),
        |entry, named, kind| {
            let name = lands(&named);
            if name.is_empty() || name.starts_with('/') || name.split('/').any(|one| one == "..") {
                return Err((odd(), archive.to_owned()));
            }
            let at = into.join(name);
            let mut writes = || match kind {
                Member::Other => Err(odd()),
                Member::Directory => std::fs::create_dir_all(&at),
                Member::File => {
                    std::fs::create_dir_all(at.parent().ok_or_else(odd)?)?;
                    match std::fs::remove_file(&at) {
                        Err(why) if why.kind() != ErrorKind::NotFound => return Err(why),
                        _ => {}
                    }
                    let mut file = OpenOptions::new()
                        .write(true)
                        .create_new(true)
                        .mode(0o600)
                        .open(&at)?;
                    io::copy(entry, &mut file)?;
                    file.flush()?;
                    // Written by its owner alone, and run by nobody it was not run by.
                    let mode = entry.header().mode().unwrap_or(0o600);
                    let runs = if mode & 0o100 == 0 { 0o644 } else { 0o755 };
                    let mode = mode & runs | 0o600;
                    file.set_permissions(std::fs::Permissions::from_mode(mode))?;
                    let when = entry.header().mtime().unwrap_or(0);
                    if let Some(when) = UNIX_EPOCH.checked_add(Duration::from_secs(when)) {
                        let _ = file.set_modified(when);
                    }
                    Ok(())
                }
            };
            writes().map_err(|why| (why, at.clone()))
        },
    )
}
