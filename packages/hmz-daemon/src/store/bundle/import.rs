//! A bundle read back in, or an epic laid out as one, every member of it checked before
//! anything is written.

use std::collections::{HashMap, HashSet};
use std::fs::{File, OpenOptions};
use std::io::{self, BufReader, ErrorKind, Read, Write};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::time::{Duration, UNIX_EPOCH};

use flate2::read::MultiGzDecoder;
use serde_json::Value;
use tar::EntryType;

use super::EXTENSION;
use super::staging::{Arriving, Member, Refused, one, places, unread};
use crate::places::Places;
use crate::store::artifacts::{ARTIFACTS, MOST, MOST_BYTES, MOST_TOTAL, hashed, is_digest};
use crate::store::epics::framed::parsed;
use crate::store::epics::{CHATTED, JOURNAL, Kind, MANIFEST, name_of};

/// The most of a manifest, and of a record, that is read of an archive somebody sent.
const MANIFEST_MOST: u64 = 64 << 20;
const RECORD_MOST: u64 = 512 << 20;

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
        extracts(archive, into).map_err(|why| unreadable(&source, &why))
    })
}

/// Reads one epic, or chat, laid out as files in a directory of its name in, as a bundle is.
pub fn placed(places_: &Places, epic: &Path, origin: &str) -> Result<PathBuf, Refused> {
    let name = name_of(epic);
    let bad = |why: io::Error| Refused::Bad(unread(&name, &why));
    let chat = !epic.join(JOURNAL).is_file();
    let (kind, record) = if chat {
        (Kind::Chat, CHATTED)
    } else {
        (Kind::Epic, JOURNAL)
    };
    let mut members = Vec::new();
    for found in walkdir::WalkDir::new(epic).sort_by_file_name() {
        let found = found.map_err(|why| bad(why.into()))?;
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
    let read = |name: &str| std::fs::read(epic.join(name)).map_err(bad);
    let arriving = Arriving {
        name: &name,
        manifest: &read(MANIFEST)?,
        record: &read(record)?,
        kind,
        origin,
    };
    places(places_, &arriving, |into| {
        let copies = || {
            for (one, kind) in &members {
                let (from, to) = (epic.with_file_name(one), into.join(one));
                match kind {
                    Member::Directory => std::fs::create_dir_all(to)?,
                    _ => std::fs::copy(from, to).map(|_| ())?,
                }
            }
            Ok(())
        };
        copies().map_err(|why| unread(&name, &why))
    })
}

fn unreadable(source: &str, why: &io::Error) -> String {
    match why.raw_os_error() {
        Some(_) => unread(source, why),
        None => format!("{source} is not a bundle Humanize can read: {why}"),
    }
}

/// What one pass over an archive finds in it, all of it checked.
struct Opened {
    name: String,
    manifest: Vec<u8>,
    record: Vec<u8>,
}

/// What an archive holds that lands where artifacts are kept: its name, size and digest.
struct Blob {
    named: String,
    lands: String,
    size: u64,
    digest: String,
}

type Archive = tar::Archive<MultiGzDecoder<BufReader<File>>>;

fn opened(archive: &Path) -> io::Result<Archive> {
    let reading = BufReader::new(File::open(archive)?);
    Ok(tar::Archive::new(MultiGzDecoder::new(reading)))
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

fn member<R: Read>(entry: &tar::Entry<'_, R>) -> io::Result<(String, Member)> {
    let named = String::from_utf8(entry.path_bytes().into_owned())
        .map_err(|_| io::Error::other("a name in it is no text"))?;
    let kind = match entry.header().entry_type() {
        // As archives named a directory before there was a type for one.
        EntryType::Regular if named.ends_with('/') => Member::Directory,
        EntryType::Regular | EntryType::Continuous | EntryType::GNUSparse => Member::File,
        EntryType::Directory => Member::Directory,
        _ => Member::Other,
    };
    Ok((named, kind))
}

impl Opened {
    fn of(archive: &Path, source: &str) -> Result<Self, String> {
        let bad = |why: io::Error| unreadable(source, &why);
        let mut members = Vec::new();
        let (mut manifest, mut record) = (Vec::new(), Vec::new());
        let mut blobs = Vec::new();
        let mut reading = opened(archive).map_err(bad)?;
        for entry in reading.entries().map_err(bad)? {
            let mut entry = entry.map_err(bad)?;
            let (named, kind) = member(&entry).map_err(bad)?;
            let at = lands(&named);
            let mut parts = at.split('/').skip(1);
            let top = parts.next().unwrap_or("");
            let deep = parts.clone().next().is_some();
            if kind == Member::File && !deep && [MANIFEST, JOURNAL].contains(&top) {
                let most = if top == MANIFEST {
                    MANIFEST_MOST
                } else {
                    RECORD_MOST
                };
                let mut said = Vec::new();
                (&mut entry)
                    .take(most + 1)
                    .read_to_end(&mut said)
                    .map_err(bad)?;
                if said.len() as u64 > most {
                    return Err(format!("{source} holds a {top} larger than a run's"));
                }
                // Of two, the one that lands last is what stays.
                *(if top == MANIFEST {
                    &mut manifest
                } else {
                    &mut record
                }) = said;
            } else if kind == Member::File && top.to_lowercase() == ARTIFACTS {
                let (size, digest) = hashed(&mut entry).map_err(bad)?;
                blobs.push(Blob {
                    named,
                    lands: parts.collect::<Vec<_>>().join("/"),
                    size,
                    digest,
                });
            }
            members.push((at, kind));
        }
        // To the end of what holds it, which says whether it is as it was written.
        let mut rest = reading.into_inner();
        io::copy(&mut rest, &mut io::sink()).map_err(bad)?;
        let name = one(source, &members, JOURNAL)?;
        artifacts(&name, &manifest, &blobs)?;
        Ok(Self {
            name,
            manifest,
            record,
        })
    }
}

/// Checks that the bytes that land as artifacts are those the manifest says are carried, each
/// once, at the size and digest its records say.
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
        if one.digest != digest {
            return Err(format!(
                "{name}'s artifact {digest} is not the bytes it recorded"
            ));
        }
    }
    let mut missing = carried.keys().filter(|one| !found.contains(&***one));
    match missing.next() {
        Some(one) => Err(format!(
            "{name} says it carries artifacts it does not: {one}"
        )),
        None => Ok(()),
    }
}

/// The size of each blob a manifest says is carried, by digest, all it says of artifacts
/// checked.
fn carried(manifest: &[u8]) -> Result<HashMap<String, u64>, String> {
    let read = parsed(manifest).ok_or("the manifest cannot be read")?;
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

/// Writes every member of an archive, checked already, under a directory nothing else is in.
fn extracts(archive: &Path, into: &Path) -> io::Result<()> {
    let odd = || io::Error::other("it is not what it was as it was checked");
    for entry in opened(archive)?.entries()? {
        let mut entry = entry?;
        let (named, kind) = member(&entry)?;
        let name = lands(&named);
        if name.is_empty() || name.starts_with('/') || name.split('/').any(|one| one == "..") {
            return Err(odd());
        }
        let at = into.join(name);
        match kind {
            Member::Other => return Err(odd()),
            Member::Directory => std::fs::create_dir_all(&at)?,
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
                io::copy(&mut entry, &mut file)?;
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
            }
        }
    }
    Ok(())
}
