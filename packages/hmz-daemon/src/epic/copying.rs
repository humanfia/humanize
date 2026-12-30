//! Chats made from a copy of a conversation: another chat's, or a session a harness had of its
//! own. And the files a session was logged to.
//!
//! An agent's fence may write where its sessions are kept, so a file there is reached through no
//! link at all: one it left is no file of the session's, wherever it leads.

use std::ffi::OsStr;
use std::fs::{DirBuilder, File, FileTimes, OpenOptions};
use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};

use crate::wire::harness::Profile;
use crate::wire::pyjson::{self, Style};
use base64::Engine;
use base64::prelude::BASE64_URL_SAFE_NO_PAD;
use nix::fcntl::{AtFlags, OFlag, openat};
use nix::sys::stat::{Mode, fstatat};
use regex::Regex;
use serde_json::{Map, Value, json};

use super::files::{makes, synced, whole};
use super::reading::{
    Agent, Event, Kept, events, historical, is, read_chat_some, record as recorded, where_kept,
};
use super::{
    CHATTED, LOCAL, MANIFEST, SESSIONS, called, event, journal, name_of, named_now, under,
};
use crate::api::workspace::resolved;
use crate::places::Places;

/// Makes a chat that goes on from a copy of what one has kept so far, and answers its directory.
/// An error says, in words, why it cannot be: its conversation is not kept in it, or there is
/// none yet, or it is no chat.
pub fn forked(chat: &Path) -> Result<PathBuf, String> {
    let name = name_of(chat);
    if historical(chat) {
        return Err(format!(
            "{name} worked in an earlier directory left in place by hmz migrate"
        ));
    }
    let ran = read_chat_some(chat).ok_or_else(|| format!("{name} is not a chat"))?;
    let kept = |one: &Kept| where_kept(chat, one).starts_with(chat);
    if !ran.sessions.last().is_some_and(kept) {
        return Err(format!(
            "{name} cannot be forked: its conversation is not kept in the chat"
        ));
    }
    let mut began = Map::new();
    began.insert("task".into(), json!(ran.task));
    began.insert("workspace".into(), json!(ran.workspace));
    let agents: Vec<Value> = ran.agents.iter().map(Agent::to_json).collect();
    began.insert("agents".into(), json!(agents));
    began.insert("title".into(), json!(ran.title));
    began.insert("forked".into(), json!(name));
    if !ran.backup.is_empty() {
        began.insert("backup".into(), json!(ran.backup));
    }
    for (key, said) in [
        ("prefer", &ran.prefer),
        ("permission", &ran.permission),
        ("workdir", &ran.workdir),
        ("env", &ran.env),
    ] {
        if !said.is_empty() {
            began.insert(key.into(), json!(said));
        }
    }
    let mut lines = vec![event("began", began)];
    // Each session it kept, as it was opened and held: what carrying the copy on goes on from.
    let all = events(&chat.join(CHATTED));
    let mut names: Vec<Option<&Value>> = Vec::new();
    for one in &all {
        let of = one.get("name");
        let kept = is(one, "opened") && {
            let at = one.get("where").and_then(Value::as_str).unwrap_or("");
            !at.starts_with('/')
        };
        if kept {
            names.push(of);
        }
        if kept || is(one, "held") && names.contains(&of) {
            lines.push(Value::Object(one.clone()));
        }
    }
    let at = chat.with_file_name(named_now());
    let made = std::fs::create_dir_all(&at)
        // The directory itself, where a link stands for it: a copy shares nothing with its chat.
        .and_then(|()| {
            copied(
                &chat.join(SESSIONS).join(".").canonicalize()?,
                &at.join(SESSIONS),
            )
        })
        .and_then(|()| rests(&at, lines));
    or_none(&at, made).map_err(|why| {
        format!(
            "{name} cannot be forked: {}",
            whole(&why, &chat.join(SESSIONS))
        )
    })?;
    Ok(at)
}

/// Makes a chat that goes on from a copy of a session a harness had of its own, and answers its
/// directory. `files` is every file of the session: where it is under its CLI's home, and where
/// it is. An error says, in words, why one of them cannot be copied.
pub fn adopted(
    places: &Places,
    workspace: &Path,
    agent: &Agent,
    session: &str,
    files: &[(String, PathBuf)],
    title: &str,
) -> Result<PathBuf, String> {
    let workspace = resolved(workspace);
    let backend = &agent.backend;
    let at = under(&places.chats_dir(), Path::new(&workspace)).join(named_now());
    let kept = format!("{SESSIONS}/{backend}");
    let failed = |why: String| format!("{session} cannot be continued: {why}");
    let brings = || {
        makes(&at, 0o777).map_err(|why| why.to_string())?;
        for (under, source) in files {
            brought(source, &at.join(&kept), Path::new(under))
                .map_err(|why| whole(&why, source))?;
        }
        let began = json!({
            "task": title, "workspace": workspace, "agents": [agent.to_json()], "title": title,
            "adopted": format!("{backend}:{session}"),
        });
        let provider = if agent.provider.is_empty() {
            LOCAL
        } else {
            &agent.provider
        };
        let opened = json!({
            "agent": agent.name, "backend": backend, "provider": provider, "session": session,
            "name": called(&agent.name, backend, &agent.provider, session), "where": kept,
        });
        let lines = [("began", began), ("opened", opened)];
        let lines =
            lines.map(|(name, said)| event(name, said.as_object().cloned().unwrap_or_default()));
        rests(&at, lines.into()).map_err(|why| whole(&why, &at.join(CHATTED)))
    };
    or_none(&at, brings()).map_err(failed)?;
    Ok(at)
}

/// Takes away what was made where not all of it could be.
fn or_none<E>(at: &Path, made: Result<(), E>) -> Result<(), E> {
    if made.is_err() {
        let _ = std::fs::remove_dir_all(at);
    }
    made
}

/// Writes the record of a chat made from another conversation, which rests: it spent nothing
/// being made, and says so, since an opening that says nothing of it is one not known.
fn rests(at: &Path, mut lines: Vec<Value>) -> io::Result<()> {
    let object = |said: Value| said.as_object().cloned().unwrap_or_default();
    let nothing = json!({"cost": 0.0, "output_tokens": 0, "seconds": 0.0});
    lines.push(event("usage", object(nothing)));
    lines.push(event("ended", object(json!({"how": "stopped"}))));
    let said: String = lines
        .iter()
        .map(|one| pyjson::dumps(one, Style::DEFAULT) + "\n")
        .collect();
    // There whole or not at all, since what has it is a chat.
    let beside = at.join(format!(".{CHATTED}.new"));
    std::fs::write(&beside, said)?;
    synced(&beside)?;
    std::fs::rename(&beside, at.join(CHATTED))?;
    synced(at)
}

/// Copies a directory whole, a link in it as the link it is.
fn copied(from: &Path, to: &Path) -> io::Result<()> {
    let seen = from.symlink_metadata()?;
    if seen.is_symlink() {
        return std::os::unix::fs::symlink(std::fs::read_link(from)?, to);
    }
    if !seen.is_dir() {
        let reading = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(from)?;
        return filled(reading, to);
    }
    // Its own alone until it is whole, whatever it is copied from allows.
    DirBuilder::new().mode(0o700).create(to)?;
    for one in std::fs::read_dir(from)? {
        let one = one?;
        copied(&one.path(), &to.join(one.file_name()))?;
    }
    std::fs::set_permissions(to, seen.permissions())
}

/// Copies an open regular file to a name nothing has, with its mode and its times.
pub(crate) fn filled(mut reading: File, to: &Path) -> io::Result<()> {
    let seen = reading.metadata()?;
    if !seen.is_file() {
        return Err(io::Error::from_raw_os_error(libc::EINVAL));
    }
    let mut writing = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(to)?;
    io::copy(&mut reading, &mut writing)?;
    let mode = std::fs::Permissions::from_mode(seen.mode() & 0o7777);
    writing.set_permissions(mode)?;
    let times = FileTimes::new()
        .set_accessed(seen.accessed()?)
        .set_modified(seen.modified()?);
    // The copy stays the copy made where its times cannot be set.
    let _ = writing.set_times(times);
    Ok(())
}

/// Copies one file of a session, which is at `under` in its CLI's home, to there in `kept`.
fn brought(source: &Path, kept: &Path, under: &Path) -> io::Result<()> {
    let plain = under
        .components()
        .all(|one| matches!(one, Component::Normal(_)));
    let depth = under.components().count();
    let (Some(home), Some(above), Some(name)) = (
        source.ancestors().nth(depth),
        source.parent(),
        source.file_name(),
    ) else {
        return Err(io::Error::from_raw_os_error(libc::EINVAL));
    };
    // As its home's own links lead, and nowhere outside of it.
    let (home, above) = (home.canonicalize()?, above.canonicalize()?);
    if !plain || depth == 0 || !above.starts_with(&home) {
        return Err(io::Error::from_raw_os_error(libc::EACCES));
    }
    let to = kept.join(under);
    std::fs::create_dir_all(to.parent().unwrap_or(kept))?;
    filled(opened(&above.join(name))?, &to)
}

/// Opens the regular file at a path, reached from `/` through no link: `ELOOP` or `ENOTDIR`
/// where a name on the way is one, and `EINVAL` where it is no regular file.
pub fn opened(at: &Path) -> io::Result<File> {
    let (above, name) = above(at)?;
    let how = OFlag::O_RDONLY | OFlag::O_NONBLOCK | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let file = File::from(openat(&above, name, how, Mode::empty())?);
    if file.metadata()?.is_file() {
        Ok(file)
    } else {
        Err(io::Error::from_raw_os_error(libc::EINVAL))
    }
}

/// Opens the directory at a path for what is in it to be opened, reached from `/` through no link.
/// It may be one that lets nobody list it.
pub(crate) fn entered(at: &Path) -> io::Result<OwnedFd> {
    if at == Path::new("/") {
        return Ok(nix::fcntl::open(at, PASSED, Mode::empty())?);
    }
    let (above, name) = above(at)?;
    Ok(openat(&above, name, PASSED, Mode::empty())?)
}

/// Whether a path is a regular file reached from `/` through no link. It is not opened: a
/// database this process holds open would lose its locks as it closed.
pub fn reached(at: &Path) -> bool {
    let seen = above(at).and_then(|(above, name)| {
        let seen = fstatat(&above, name, AtFlags::AT_SYMLINK_NOFOLLOW)?;
        Ok(seen.st_mode & libc::S_IFMT == libc::S_IFREG)
    });
    seen.unwrap_or(false)
}

/// How a directory on the way is opened: to be searched, which it may allow without being read.
#[cfg(target_os = "linux")]
const PASSING: OFlag = OFlag::O_PATH;
#[cfg(target_vendor = "apple")]
const PASSING: OFlag = OFlag::from_bits_retain(libc::O_SEARCH);
#[cfg(not(any(target_os = "linux", target_vendor = "apple")))]
const PASSING: OFlag = OFlag::O_RDONLY;

/// The same of one that no link may stand for.
pub(crate) const PASSED: OFlag = PASSING
    .union(OFlag::O_DIRECTORY)
    .union(OFlag::O_NOFOLLOW)
    .union(OFlag::O_CLOEXEC);

/// The directory a path is in, entered from `/` a name at a time, none of them a link, and the
/// name it has there.
fn above(at: &Path) -> io::Result<(OwnedFd, &OsStr)> {
    let refused = || io::Error::from_raw_os_error(libc::EINVAL);
    let mut names = at.components();
    if names.next() != Some(Component::RootDir) {
        return Err(refused());
    }
    let mut held: OwnedFd = File::open("/")?.into();
    let mut names = names.peekable();
    while let Some(Component::Normal(name)) = names.next() {
        if names.peek().is_none() {
            return Ok((held, name));
        }
        held = openat(&held, name, PASSED, Mode::empty())?;
    }
    Err(refused())
}

/// Every file one session was logged to, by where it is under [`where_kept`], in order.
///
/// `profile` is that of its harness, which says what it logs, and `home` where its CLI keeps its
/// own on this machine. None for a harness that logs nothing, for logs that have gone, and for a
/// session kept outside of an epic that was brought here from elsewhere.
pub fn logs(epic: &Path, session: &Kept, profile: &Profile, home: &Path) -> Vec<(String, PathBuf)> {
    let kept = where_kept(epic, session);
    let (Ok(at), Ok(root)) = (kept.canonicalize(), epic.canonicalize()) else {
        return Vec::new();
    };
    let local = || session.at.starts_with('/') || of_here(epic);
    if !at.starts_with(&root) && !local() {
        return Vec::new();
    }
    let mut held = Vec::new();
    if kept == epic.join(SESSIONS).join(&session.name) {
        // A link per log, as an early release kept them, made where no agent writes.
        let mut inside = vec![root];
        if local() {
            inside.extend(home.canonicalize());
        }
        for one in entries(&at) {
            if let Ok(source) = one.canonicalize()
                && inside.iter().any(|at| source.starts_with(at))
                && reached(&source)
            {
                held.push((name_of(&one), source));
            }
        }
        return held;
    }
    for pattern in logged(profile, &session.ident) {
        let mut found = Vec::new();
        matching(&at, &pattern, &mut found);
        found.sort();
        found.dedup();
        for one in found.into_iter().filter(|one| reached(one)) {
            let under = one.strip_prefix(&at).unwrap_or(&one);
            let under = under.to_string_lossy().into_owned();
            if !held.iter().any(|(said, _)| *said == under) {
                held.push((under, one));
            }
        }
    }
    held
}

/// Whether what a record says outside its directory is this machine's: it was not imported.
fn of_here(epic: &Path) -> bool {
    let file = |at: &Path| at.symlink_metadata().is_ok_and(|one| one.is_file());
    let record = journal(epic);
    if file(&epic.join(MANIFEST)) {
        return false;
    }
    if file(&record) {
        let imported = |one: &Event| is(one, "imported");
        return !recorded(&record).is_ok_and(|read| read.events.iter().any(imported));
    }
    record.symlink_metadata().is_err()
}

/// What one session is logged to under its CLI's home, each a pattern by directory: None for any
/// number of directories.
fn logged(profile: &Profile, ident: &str) -> Vec<Vec<Option<Regex>>> {
    let spelled = if profile.encodes == Some(true) {
        BASE64_URL_SAFE_NO_PAD.encode(ident)
    } else {
        ident.to_owned()
    };
    if ["", ".", ".."].contains(&spelled.as_str()) || spelled.contains(['\0', '/']) {
        return Vec::new();
    }
    let component = |said: &str| {
        if said == "**" {
            return Some(None);
        }
        let mut pattern = String::from("^(?s:");
        for (at, plain) in said.split("{ident}").enumerate() {
            if at > 0 {
                pattern.push_str(&regex::escape(&spelled));
            }
            for one in plain.chars() {
                match one {
                    '*' => pattern.push_str(".*"),
                    '?' => pattern.push('.'),
                    one => pattern.push_str(&regex::escape(&one.to_string())),
                }
            }
        }
        pattern.push_str(")$");
        Regex::new(&pattern).ok().map(Some)
    };
    let patterns = profile.logs.iter();
    patterns
        .filter_map(|one| one.split('/').map(component).collect())
        .collect()
}

fn entries(at: &Path) -> Vec<PathBuf> {
    let all = std::fs::read_dir(at).into_iter().flatten().flatten();
    let mut all: Vec<PathBuf> = all.map(|one| one.path()).collect();
    all.sort();
    all
}

/// Every path beneath one that a pattern matches, looked for through no link.
fn matching(at: &Path, pattern: &[Option<Regex>], found: &mut Vec<PathBuf>) {
    let Some((first, rest)) = pattern.split_first() else {
        return;
    };
    if first.is_none() {
        matching(at, rest, found);
    }
    for one in entries(at) {
        let within = one.symlink_metadata().is_ok_and(|one| one.is_dir());
        match first {
            None if within => matching(&one, pattern, found),
            None => {}
            Some(name) if !name.is_match(&name_of(&one)) => {}
            Some(_) if rest.is_empty() => found.push(one),
            Some(_) if within => matching(&one, rest, found),
            Some(_) => {}
        }
    }
}
