//! What an epic's records say that its trace is made of.

use std::collections::BTreeSet;
use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

use crate::epic::{self, Had, SESSIONS, looked_up, records, where_kept};
use crate::places::Places;

/// An epic of a plain name, of whichever workspace it ran in. None for none, and an error for one
/// whose record cannot be read, or that may be there and cannot be told of.
pub fn find(places: &Places, name: &str) -> io::Result<Option<Had>> {
    if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) {
        return Ok(None);
    }
    match looked_up(places, name, false)? {
        Some(at) => read(places, &at),
        None => Ok(None),
    }
}

/// The epic of a directory. One an earlier release wrote for a chat is none.
pub fn read(places: &Places, at: &Path) -> io::Result<Option<Had>> {
    Ok(epic::read(places, at)?.filter(|one| !one.chat))
}

/// The sessions each agent opened, by the ids their CLIs gave them, in the order the agents
/// first opened one.
pub fn opened(ran: &Had) -> Vec<(String, Vec<String>)> {
    let mut held: Vec<(String, Vec<String>)> = Vec::new();
    for one in &ran.sessions {
        match held.iter_mut().find(|(agent, _)| *agent == one.agent) {
            Some((_, opened)) => opened.push(one.ident.clone()),
            None => held.push((one.agent.clone(), vec![one.ident.clone()])),
        }
    }
    held
}

/// Where Humanize kept an epic's sessions, each with a directory per CLI laid out as that CLI's
/// home is: its own, and those of other runs an agent of it went on in. Not a CLI's home.
pub fn kept(ran: &Had, data: &Path) -> Vec<PathBuf> {
    let mut held = BTreeSet::from([ran.at.join(SESSIONS)]);
    for one in &ran.sessions {
        let at = where_kept(&ran.at, one);
        if at.file_name().is_some_and(|name| *name == *one.backend) && at.starts_with(data) {
            held.extend(at.parent().map(Path::to_owned));
        }
    }
    held.into_iter().collect()
}

/// What says an epic's records have changed: the times of its directory, and of each record of
/// it with its size. None where they cannot be looked at.
pub fn stamp(epic: &Path) -> Option<Vec<i64>> {
    let mut stamp = Vec::new();
    let mut looks = |at: &Path| {
        let said = fs::symlink_metadata(at).ok()?;
        let times = [
            said.mtime(),
            said.mtime_nsec(),
            said.ctime(),
            said.ctime_nsec(),
        ];
        stamp.push(said.ino() as i64);
        stamp.extend(times);
        // A directory grows with what is kept beside its records, which says nothing of them.
        stamp.extend(said.is_file().then_some(said.len() as i64));
        Some(())
    };
    looks(epic)?;
    looks(&epic::journal(epic))?;
    for at in records(epic) {
        looks(&at)?;
    }
    Some(stamp)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::Kept;

    /// One an agent went on in from another run is read where that run keeps it. One written down
    /// as anywhere else, which a CLI's own home may be, is no place to read.
    #[test]
    fn sessions_are_read_of_this_run_and_of_the_others_it_went_on_from() {
        let session = |backend: &str, at: &str| Kept {
            backend: backend.into(),
            at: at.into(),
            ..Kept::default()
        };
        let ran = Had {
            at: "/data/epics/w/2".into(),
            sessions: vec![
                session("claude", "/data/epics/w/1/sessions/claude"),
                session("codex", "sessions/codex"),
                session("codex", "/somewhere/codex"),
                // Not laid out by harness.
                session("claude", "/data/epics/w/0/sessions/ada-1"),
            ],
            ..Had::default()
        };
        assert_eq!(
            kept(&ran, Path::new("/data")),
            [
                PathBuf::from("/data/epics/w/1/sessions"),
                PathBuf::from("/data/epics/w/2/sessions"),
            ]
        );
    }
}
