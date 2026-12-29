//! Which epics and chats this machine keeps, and which of them a search, a run picking one up or
//! a start of a name finds.

use std::fs::Metadata;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::Value;

use super::files::strerror;
use super::json::object;
use super::lineage::{first, named, unread};
use super::reading::{Event, Had, chat_began, is};
use super::taking::{Uncarried, listed, saved};
use super::{CHATTED, JOURNAL, Liveness, liveness, name_of, under};
use crate::api::workspace::resolved;
use crate::places::Places;

/// How one is said that may be going, whatever its record says already.
pub const RUNNING: &str = "running";
/// How one is said that has not ended and does not go: killed where it stood.
pub const UNFINISHED: &str = "unfinished";
/// Every way one can have gone.
pub const ENDINGS: [&str; 5] = [RUNNING, "done", "failed", "stopped", UNFINISHED];

/// How one went, as a list of them is found by: one of [`ENDINGS`].
pub fn ending(had: &Had, going: bool) -> &str {
    match had.how.as_str() {
        _ if going => RUNNING,
        "" => UNFINISHED,
        how => how,
    }
}

/// The epics run in one workspace, oldest first.
pub fn epics(places: &Places, workspace: &Path) -> Vec<PathBuf> {
    let here = resolved(workspace);
    holding(&[under(&places.epics_dir(), Path::new(&here))], JOURNAL)
}

/// The epics run in every workspace, oldest first.
pub fn every(places: &Places) -> Vec<PathBuf> {
    let workspaces = within(&places.epics_dir()).unwrap_or_default();
    holding(&workspaces, JOURNAL)
}

/// The chats had in one workspace, or in every one, oldest first.
pub fn chats(places: &Places, workspace: Option<&Path>) -> Vec<PathBuf> {
    let kept = places.chats_dir();
    let workspaces = match workspace {
        Some(workspace) => vec![under(&kept, Path::new(&resolved(workspace)))],
        None => within(&kept).unwrap_or_default(),
    };
    holding(&workspaces, CHATTED)
}

fn within(at: &Path) -> io::Result<Vec<PathBuf>> {
    std::fs::read_dir(at)?.map(|one| Ok(one?.path())).collect()
}

/// The directories in some that hold a record of a name, by their own names: that of the moment
/// each began. One that cannot be looked at is passed over.
fn holding(kept: &[PathBuf], record: &str) -> Vec<PathBuf> {
    let all = kept.iter().flat_map(|at| within(at).unwrap_or_default());
    let mut found: Vec<PathBuf> = all.filter(|one| one.join(record).is_file()).collect();
    found.sort_by_cached_key(|one| name_of(one));
    found
}

/// The directory of every epic and chat of a workspace with what is known of its record's file,
/// or what cannot be looked at, and why. One with no record is passed over.
pub(super) fn every_record(
    places: &Places,
    workspace: &Path,
) -> Vec<Result<(PathBuf, Metadata), (PathBuf, io::Error)>> {
    let here = resolved(workspace);
    let mut all = Vec::new();
    for (kept, record) in [(places.epics_dir(), JOURNAL), (places.chats_dir(), CHATTED)] {
        let kept = under(&kept, Path::new(&here));
        match within(&kept) {
            Ok(there) => all.extend(there.into_iter().map(|one| {
                let at = one.join(record);
                let about = std::fs::metadata(&at);
                about.map(|about| (one, about)).map_err(|why| (at, why))
            })),
            Err(why) => all.push(Err((kept, why))),
        }
    }
    // A link that leads round to itself is no file either.
    let none = |why: &io::Error| {
        matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
            || why.raw_os_error() == Some(libc::ELOOP)
    };
    all.retain(|one| match one {
        Ok((_, about)) => about.is_file(),
        Err((_, why)) => !none(why),
    });
    all
}

/// The epic of a plain name, or the `chat`, of whichever workspace. None for none, as of a name
/// longer than any file's, and an error where one may be there and cannot be told of.
pub fn looked_up(places: &Places, name: &str, chat: bool) -> io::Result<Option<PathBuf>> {
    let (kept, record) = if chat {
        (places.chats_dir(), CHATTED)
    } else {
        (places.epics_dir(), JOURNAL)
    };
    let absent =
        |why: &io::Error| matches!(why.kind(), ErrorKind::NotFound | ErrorKind::InvalidFilename);
    let workspaces = match within(&kept) {
        Err(why) if absent(&why) => return Ok(None),
        workspaces => workspaces?,
    };
    for workspace in workspaces {
        let at = workspace.join(name);
        match std::fs::metadata(at.join(record)) {
            Err(why) if absent(&why) || why.kind() == ErrorKind::NotADirectory => {}
            there => return there.map(|_| Some(at)),
        }
    }
    Ok(None)
}

/// The directory of a chat of a workspace, by its name.
pub fn find_chat(chats: &Path, workspace: &Path, name: &str) -> Option<PathBuf> {
    let plain = !name.is_empty() && !name.starts_with('.') && !name.contains(['/', '\\', '\0']);
    let at = under(chats, workspace).join(name);
    (plain && at.join(CHATTED).is_file()).then_some(at)
}

/// Whether the record one directory holds is a chat's, wherever the directory is.
pub fn chatted(at: &Path) -> bool {
    if !at.join(JOURNAL).is_file() {
        return at.join(CHATTED).is_file();
    }
    let data = std::fs::read(at.join(JOURNAL)).unwrap_or_default();
    let text = String::from_utf8_lossy(&data);
    // However damaged the record is: which list it belongs in is all this says.
    let mut said = text.lines().filter_map(|line| object(line.as_bytes()));
    let began = said.find(|one| is(one, "began"));
    began.as_ref().is_some_and(chat_began)
}

/// Whether one is among those a search of a list finds: of a way to have gone (`went` is how it
/// did), of a flow, `chat` for a chat, and holding a text in its task, flow or name, in any case.
/// Each is "" for any.
pub fn found(had: &Had, went: &str, how: &str, flow: &str, text: &str) -> bool {
    // A chat is of no flow, and is found as what it is.
    let named = if had.chat { had.kind() } else { &had.flow };
    (how.is_empty() || went == how)
        && (flow.is_empty() || named == flow)
        && (text.is_empty() || {
            let wanted = folded(text);
            [&had.task, named, &had.name()]
                .iter()
                .any(|one| folded(one).contains(&wanted))
        })
}

/// Text with its letters' cases taken out of it as Unicode's full case folding does: through the
/// upper case, which alone writes a sharp s and the ligatures out.
pub fn folded(said: &str) -> String {
    let mut folded = String::new();
    for one in said.chars() {
        match one {
            // Its upper case is that of the dotted one, which it is no case of.
            'ı' => {
                folded.push(one);
                continue;
            }
            // Already an upper case, and so never written out by it.
            'ẞ' => {
                folded.push_str("ss");
                continue;
            }
            _ => {}
        }
        let lower = one.to_uppercase().flat_map(char::to_lowercase);
        folded.extend(lower.map(|one| if one == 'ς' { 'σ' } else { one }));
    }
    folded
}

/// The newest epic of each line of a resumable flow in a workspace, newest first. `flow` is its
/// canonical reference, or as it was named.
///
/// An epic picks up one older than itself, so that whatever could have picked one up has been
/// read by the time it is come to. One whose first line cannot be read is passed over.
pub fn newest<'a>(
    places: &Places,
    flow: &'a str,
    workspace: &Path,
) -> impl Iterator<Item = PathBuf> + use<'a> {
    let here = resolved(workspace);
    let all = epics(places, Path::new(&here));
    let mut taken: Vec<String> = Vec::new();
    all.into_iter().rev().filter(move |epic| {
        let Ok(Some(began)) = first(epic) else {
            return false;
        };
        let said = |name: &str| began.get(name).and_then(Value::as_str);
        if said("workspace") != Some(&here) {
            return false;
        }
        taken.push(named(began.get("picked_up")).to_owned());
        // One that says not plainly whether it can be picked up is refused as it is, and never
        // passed over for an older one.
        !matches!(began.get("resumable"), None | Some(Value::Bool(false)))
            && (said("ref") == Some(flow) || said("flow") == Some(flow))
            && !taken.contains(&name_of(epic))
    })
}

/// The epic the next run of a resumable flow picks up from: the newest of its line, passing over
/// one that is going and one that saved nothing. What else stands in its way is said as it is
/// picked up, never an older one taken in its place.
pub fn resumed(places: &Places, flow: &str, workspace: &Path) -> Option<PathBuf> {
    newest(places, flow, workspace).find(|epic| {
        if liveness(epic) == Liveness::Running {
            return false;
        }
        let began = first(epic).ok().flatten();
        let plain = began
            .is_some_and(|began| matches!(began.get("resumable"), None | Some(Value::Bool(_))));
        !plain || !matches!(saved(epic, true), Err(Uncarried::Unsaved(_)))
    })
}

/// The epics of a workspace one start made, each with its `began`, oldest first, and why any one
/// kept there could not be read: that it made none is known only where there is no such reason.
pub fn attempted(
    places: &Places,
    attempt: &str,
    workspace: &Path,
) -> (Vec<(PathBuf, Event)>, Vec<String>) {
    let kept = under(&places.epics_dir(), workspace);
    let listed = match listed(&kept) {
        Ok(listed) => listed,
        Err(why) if why.kind() == ErrorKind::NotFound => return Default::default(),
        Err(why) => {
            let why = format!("{} cannot be listed ({})", kept.display(), strerror(&why));
            return (Vec::new(), vec![why]);
        }
    };
    let (mut made, mut unreadable) = (Vec::new(), Vec::new());
    for one in listed {
        let name = name_of(&one);
        match first(&one) {
            Err(why) => {
                unreadable.push(format!("{name} cannot be read ({})", unread(&why, &one)));
            }
            // Every epic is put in place with its `began` written: one without is damaged.
            Ok(None) if one.is_dir() => {
                unreadable.push(format!("{name} says nothing of an epic in {JOURNAL}"));
            }
            Ok(None) => {}
            Ok(Some(began)) => {
                let said = |name: &str| began.get(name).and_then(Value::as_str);
                if said("attempt") == Some(attempt)
                    && said("workspace") == Some(&*workspace.to_string_lossy())
                {
                    made.push((one, began));
                }
            }
        }
    }
    (made, unreadable)
}
