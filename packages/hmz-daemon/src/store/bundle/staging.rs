//! One epic from elsewhere, checked and put in its place among those of this machine.

use std::io::{self, ErrorKind};
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};

use hmz_wire::pyjson::{Style, dumps};
use serde_json::{Map, Value, json};

use crate::epic::SESSIONS;
use crate::places::Places;
use crate::store::artifacts::ARTIFACTS;
use crate::store::epics::framed::{parsed, text};
use crate::store::epics::{
    self, Event, JOURNAL, Kind, MANIFEST, RESUME, checked_paths, claims, kept_at, name_of, noted,
    picking, predecessor, reason, recorded, records, synced, unclaimed,
};

/// Why an epic is not brought in.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refused {
    /// One of its name is here, and is as it was.
    Here {
        name: String,
        at: PathBuf,
    },
    Bad(String),
}

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Here { name, at } => write!(f, "{name} is already here, at {}", at.display()),
            Self::Bad(why) => f.write_str(why),
        }
    }
}

/// What a member of a bundle, or of a directory laid out as one, is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Member {
    File,
    Directory,
    /// A link, a device, or anything else no epic holds.
    Other,
}

/// An epic from elsewhere, what it says of itself read already.
pub(super) struct Arriving<'a> {
    pub name: &'a str,
    pub manifest: &'a [u8],
    pub record: &'a [u8],
    pub kind: Kind,
    /// Where it came from, as its record will say.
    pub origin: &'a str,
}

/// The one epic members are of, checked to be plain files and directories under one plain name,
/// its record and its manifest among them.
pub(super) fn one(
    source: &str,
    members: &[(String, Member)],
    record: &str,
) -> Result<String, String> {
    let tops: Vec<&str> = members
        .iter()
        .map(|(one, _)| one.split('/').next().unwrap_or(""))
        .collect();
    let [name, rest @ ..] = &tops[..] else {
        return Err(format!("{source} does not hold exactly one epic"));
    };
    if rest.iter().any(|one| one != name) {
        return Err(format!("{source} does not hold exactly one epic"));
    }
    if name.is_empty() || name.starts_with('.') || name.contains(['\\', '\0']) {
        return Err(format!("{source} holds an epic named '{name}'"));
    }
    for (one, kind) in members {
        let odd = *kind == Member::Other || one.contains('\0');
        if odd || one.split('/').any(|part| part == "..") {
            return Err(format!("{source} holds {one}, which is not a file in it"));
        }
    }
    for needed in [record, MANIFEST] {
        let needs = format!("{name}/{needed}");
        let there = |(one, kind): &(String, Member)| *kind == Member::File && *one == needs;
        if !members.iter().any(there) {
            return Err(format!("{source} has no {needed}"));
        }
    }
    Ok((*name).to_owned())
}

/// Puts an epic where it goes here, saying where it came from; `fills` writes it, as
/// `<name>/`, into the directory it is handed. Refused, it leaves nothing.
pub(super) fn places(
    places: &Places,
    arriving: &Arriving<'_>,
    fills: impl FnOnce(&Path) -> Result<(), String>,
) -> Result<PathBuf, Refused> {
    let name = arriving.name;
    let workspace = workspace(name, arriving.record).map_err(Refused::Bad)?;
    let kept = epics::under(places, arriving.kind, &workspace);
    let here = |within: &Path| {
        let at = within.join(name);
        let taken = at.symlink_metadata().is_ok();
        let name = name.to_owned();
        if taken {
            Err(Refused::Here { name, at })
        } else {
            Ok(())
        }
    };
    here(&kept)?;
    let io = |why: io::Error| Refused::Bad(unread(arriving.origin, &why));
    std::fs::create_dir_all(&kept).map_err(io)?;
    let made = hex::encode(rand::random::<[u8; 4]>());
    let staged = Staged {
        // A name nothing that lists epics reads.
        at: kept.join(format!(".{name}.{made}")),
        kept: kept.clone(),
    };
    let mut making = std::fs::DirBuilder::new();
    making.mode(0o700).create(&staged.at).map_err(io)?;
    fills(&staged.at).map_err(Refused::Bad)?;
    let epic = staged.at.join(name);
    // What was checked is what landed, whatever else lands under a name this one is taken for.
    let landed = std::fs::read(epic.join(arriving.kind.record())).map_err(io)?;
    if landed != arriving.record {
        let why = format!("{} holds two records", arriving.origin);
        return Err(Refused::Bad(why));
    }
    rehomed(&epic).map_err(Refused::Bad)?;
    settles(&epic, &staged.at).map_err(Refused::Bad)?;
    let mut into = kept;
    let mut chat = arriving.kind == Kind::Chat;
    if !chat && was_chat(places, &epic).map_err(io)? {
        // A chat an earlier version kept as an epic is a chat here.
        chat = true;
        into = epics::under(places, Kind::Chat, &workspace);
        here(&into)?;
        std::fs::create_dir_all(&into).map_err(io)?;
        std::fs::rename(epic.join(JOURNAL), epic.join(epics::CHATTED)).map_err(io)?;
    }
    let mut said = Map::new();
    said.insert("from".into(), json!(arriving.origin));
    said.insert("head".into(), json!(head(arriving.manifest)));
    noted(&epic, "imported", said).map_err(io)?;
    let at = into.join(name);
    if chat {
        here(&into)?;
        std::fs::rename(&epic, &at).map_err(io)?;
        return Ok(at);
    }
    // The epics there are held still meanwhile, as where one is picked up: one that goes on
    // from another there claims it, and where one did already, the line forks for all to see.
    let _still = picking(&into).map_err(io)?;
    here(&into)?;
    let source = predecessor(&epic, &into).map_err(Refused::Bad)?;
    let Some(source) = source else {
        std::fs::rename(&epic, &at).map_err(io)?;
        return Ok(at);
    };
    let lasts = || {
        synced(&epic.join(JOURNAL))?;
        match synced(&epic.join(RESUME)) {
            Err(why) if why.kind() == ErrorKind::NotFound => {}
            done => done?,
        }
        synced(&epic)
    };
    lasts().map_err(io)?;
    std::fs::rename(&epic, &at).map_err(io)?;
    let claimed = synced(&into).and_then(|()| claims(&source, name));
    let Err(why) = claimed else {
        return Ok(at);
    };
    // Out of place again, before anything read it as here, where no claim of it was made or
    // may have been.
    if unclaimed(&source, name) && std::fs::rename(&at, &epic).is_ok() {
        return Err(io(why));
    }
    let (why, source) = (reason(&why), name_of(&source));
    Err(Refused::Bad(format!(
        "{name} could not be imported whole ({why}): it stays at {}, going on from {source}",
        at.display()
    )))
}

pub(super) fn unread(source: &str, why: &io::Error) -> String {
    format!("{source} could not be imported: {}", reason(why))
}

/// The directory an epic is made in, gone once it is in place, or is not to be.
struct Staged {
    at: PathBuf,
    kept: PathBuf,
}

impl Drop for Staged {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.at);
        // The workspace's own, where nothing is kept in it.
        let _ = std::fs::remove_dir(&self.kept);
    }
}

/// Whether an epic is one an earlier version began for a chat.
fn was_chat(places: &Places, epic: &Path) -> io::Result<bool> {
    Ok(epics::read(places, epic)?.is_some_and(|ran| ran.kind == Kind::Chat))
}

/// The commit a manifest says its workspace was on, or "".
fn head(manifest: &[u8]) -> String {
    let said = parsed(manifest).unwrap_or_default();
    text(said["workspace"].get("head"))
}

/// Where a run says it ran, off its record read whole.
fn workspace(name: &str, record: &[u8]) -> Result<String, String> {
    let events = recorded(record)
        .map_err(|why| format!("{name} cannot be imported: its record cannot be read ({why})"))?;
    let ran_in = events.first().map(|one| text(one.get("workspace")));
    let ran_in = ran_in.filter(|one| Path::new(one).is_absolute() && !one.contains('\0'));
    ran_in.ok_or_else(|| format!("{name} says no workspace it ran in"))
}

/// Checks every path the records say, and has each session kept at another machine's home be
/// kept in the epic instead.
fn rehomed(epic: &Path) -> Result<(), String> {
    for record in records(epic) {
        let name = name_of(&record);
        let unread = |why: io::Error| unread(&name, &why);
        let said = std::fs::read(&record).map_err(unread)?;
        let said = String::from_utf8_lossy(&said);
        // What a run killed as it wrote left at the end is no line, and is not kept as one.
        let whole = &said[..said.rfind('\n').map_or(0, |at| at + 1)];
        let mut held = String::with_capacity(whole.len());
        for line in whole.split_inclusive('\n') {
            match rehomes(&name, line)? {
                Some(line) => {
                    held.push_str(&line);
                    held.push('\n');
                }
                None => held.push_str(line),
            }
        }
        std::fs::write(&record, held).map_err(unread)?;
    }
    Ok(())
}

/// One line of a record as it is to be here, or None as it is.
fn rehomes(record: &str, line: &str) -> Result<Option<String>, String> {
    let Some(Value::Object(mut said)) = parsed(line.as_bytes()) else {
        return Ok(None);
    };
    let Some(session) = checked_paths(record, &said, "", true)? else {
        return Ok(None);
    };
    placeable(record, &said, &session.place)?;
    if said.get("where").and_then(Value::as_str).unwrap_or("") == session.place {
        return Ok(None);
    }
    said.insert("where".into(), json!(session.place));
    Ok(Some(dumps(&Value::Object(said), Style::DEFAULT)))
}

/// Refuses a session kept where something else of the epic's is, which its logs would then be
/// taken for.
fn placeable(record: &str, said: &Event, place: &str) -> Result<(), String> {
    let mut parts = place.split('/').filter(|one| !matches!(*one, "" | "."));
    let top = parts.next().unwrap_or(SESSIONS).to_lowercase();
    if top.starts_with('.') || [ARTIFACTS, MANIFEST].contains(&&*top) {
        let name = text(said.get("name"));
        return Err(format!("{record}: {name} cannot be kept in {place}"));
    }
    Ok(())
}

/// Moves each session's logs from where a bundle files them, under its name, to where it is
/// kept.
fn settles(epic: &Path, beside: &Path) -> Result<(), String> {
    let name = name_of(epic);
    let unread = |why: io::Error| unread(&name, &why);
    let staged = epic.join(SESSIONS);
    if !staged.is_dir() {
        return Ok(());
    }
    let filed = beside.join(format!(".{SESSIONS}"));
    std::fs::rename(&staged, &filed).map_err(unread)?;
    for one in epics::sessions(epic) {
        let source = filed.join(&one.name);
        let target = kept_at(epic, &one);
        if !source.is_dir() || !target.starts_with(epic) {
            continue;
        }
        for found in walkdir::WalkDir::new(&source).sort_by_file_name() {
            let found = found.map_err(|why| unread(why.into()))?;
            if !found.file_type().is_file() {
                continue;
            }
            let under = found.path().strip_prefix(&source).unwrap_or(found.path());
            let at = target.join(under);
            let made = at.parent().map_or(Ok(()), std::fs::create_dir_all);
            made.and_then(|()| std::fs::rename(found.path(), &at))
                .map_err(unread)?;
        }
    }
    Ok(())
}
