//! The epics, or the chats, of every workspace, each read again once it has changed.

use std::collections::HashMap;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use serde_json::json;

use super::{Kind, absent, looked_up, name_of, under};
use crate::api::workspace::resolved;
use crate::epic::{Had, chats, every, read, records, strerror};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::lock;

/// One as last read, and the stamp of what it was read off.
type Read = (Vec<i64>, Option<Arc<Had>>);

/// The epics, or chats, there are, as last read.
pub struct Runs {
    places: Places,
    kind: Kind,
    read: Mutex<HashMap<PathBuf, Read>>,
}

impl Runs {
    pub fn new(places: Places, kind: Kind) -> Self {
        Self {
            places,
            kind,
            read: Mutex::default(),
        }
    }

    /// One of them, or None for a directory that holds none of the kind. An error is kept for no
    /// reading after: a record made readable again may keep the stamp it had.
    pub fn read(&self, at: &Path) -> io::Result<Option<Arc<Had>>> {
        let stamp = stamp(at);
        if let Some((held, ran)) = lock(&self.read).get(at)
            && !stamp.is_empty()
            && *held == stamp
        {
            return Ok(ran.clone());
        }
        let ran = read(&self.places, at)?.filter(|ran| ran.chat == (self.kind == Kind::Chat));
        let ran = ran.map(Arc::new);
        // One whose sessions could not all be read is read again: nothing may say it changed.
        if !stamp.is_empty() && ran.as_ref().is_none_or(|ran| ran.unread.is_empty()) {
            lock(&self.read).insert(at.to_owned(), (stamp, ran.clone()));
        }
        Ok(ran)
    }

    /// Every one that can be read, newest first: of one workspace, or of all.
    pub fn all(&self, workspace: Option<&str>) -> Vec<Arc<Had>> {
        let mut ran_in = RanIn::default();
        let every = match self.kind {
            Kind::Epic => every(&self.places),
            Kind::Chat => chats(&self.places, None),
        };
        let mut held: Vec<Arc<Had>> = every
            .iter()
            .rev()
            .filter_map(|at| self.read(at).ok().flatten())
            .collect();
        self.keeps(&held);
        held.retain(|ran| workspace.is_none_or(|one| ran_in.of(ran) == one));
        held
    }

    /// Every one, newest first, and the names of those that cannot be read, oldest first: of all
    /// workspaces as far as each can be listed, or of one -- an error where that cannot be --
    /// with those kept where its own are, whose workspace nothing says.
    pub fn inventory(&self, workspace: Option<&str>) -> io::Result<(Vec<Arc<Had>>, Vec<String>)> {
        let own = workspace.map(|one| under(&self.places, self.kind, one));
        let kept = std::fs::read_dir(self.kind.kept(&self.places));
        let mut kept: Vec<PathBuf> = kept
            .into_iter()
            .flatten()
            .flatten()
            .map(|one| one.path())
            .collect();
        kept.extend(own.clone().filter(|own| !kept.contains(own)));
        let mut ran_in = RanIn::default();
        let (mut held, mut unreadable) = (Vec::new(), Vec::new());
        for place in kept {
            let is_own = own.as_ref() == Some(&place);
            let listed: io::Result<Vec<_>> = std::fs::read_dir(&place).and_then(Iterator::collect);
            let listed = match listed {
                Ok(listed) => listed,
                Err(why) if is_own && why.kind() != io::ErrorKind::NotFound => return Err(why),
                Err(_) => continue,
            };
            for one in listed {
                let at = one.path();
                let name = name_of(&at);
                if name.starts_with('.') {
                    continue;
                }
                let ran =
                    std::fs::metadata(at.join(self.kind.record())).and_then(|_| self.read(&at));
                match ran {
                    Ok(ran) => held.extend(ran),
                    Err(why) if absent(&why) => {}
                    Err(_) if own.is_none() || is_own => unreadable.push(name),
                    Err(_) => {}
                }
            }
        }
        held.sort_by_cached_key(|one| std::cmp::Reverse((one.name(), one.at.clone())));
        self.keeps(&held);
        held.retain(|ran| workspace.is_none_or(|one| ran_in.of(ran) == one));
        unreadable.sort();
        Ok((held, unreadable))
    }

    /// The one of a name, of whichever workspace: 404 where there is none, and 503 where one is
    /// there and cannot be read.
    pub fn named(&self, name: &str) -> Result<Arc<Had>, RpcError> {
        let word = self.kind.word();
        let found = looked_up(&self.places, self.kind, name)
            .and_then(|at| at.map_or(Ok(None), |at| self.read(&at)));
        match found {
            Ok(Some(ran)) => Ok(ran),
            Ok(None) => Err(RpcError::not_found(format!("There is no {word} {name}."))),
            Err(why) => {
                let why = format!(
                    "The record of {word} {name} cannot be read: {}.",
                    strerror(&why)
                );
                Err(unreadable(why))
            }
        }
    }

    /// Lets go of what the disk no longer has.
    fn keeps(&self, held: &[Arc<Had>]) {
        let there: std::collections::HashSet<&PathBuf> = held.iter().map(|one| &one.at).collect();
        lock(&self.read).retain(|at, _| there.contains(at));
    }
}

/// What a call is refused with where what it asks for is there, and cannot be read now.
pub fn unreadable(why: String) -> RpcError {
    RpcError::with_data(503, why, json!({"unreadable": true}))
}

/// The workspaces runs were run in, every link in each followed once.
#[derive(Default)]
pub struct RanIn(HashMap<String, String>);

impl RanIn {
    pub fn of(&mut self, ran: &Had) -> &str {
        let said = &ran.workspace;
        self.0.entry(said.clone()).or_insert_with(|| match &**said {
            "" => String::new(),
            said => resolved(Path::new(said)),
        })
    }
}

/// What says a run's records have changed: its directory's times, and each record's with its
/// size. Nothing where that cannot be looked at.
fn stamp(at: &Path) -> Vec<i64> {
    let looked = || -> io::Result<Vec<i64>> {
        let of = |at: &Path| -> io::Result<_> {
            let said = at.symlink_metadata()?;
            let times = [
                said.mtime(),
                said.mtime_nsec(),
                said.ctime(),
                said.ctime_nsec(),
            ];
            Ok((said.ino().cast_signed(), times, said.size().cast_signed()))
        };
        let (ino, times, _) = of(at)?;
        let mut stamp = vec![ino];
        stamp.extend(times);
        for one in &records(at) {
            let (ino, times, size) = of(one)?;
            stamp.extend([ino, size]);
            stamp.extend(times);
        }
        Ok(stamp)
    };
    looked().unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::JOURNAL;

    fn begins(places: &Places, kind: Kind, workspace: &str, name: &str) -> PathBuf {
        let at = under(places, kind, workspace).join(name);
        std::fs::create_dir_all(&at).unwrap();
        let said = format!(
            "{{\"event\": \"began\", \"at\": \"2026-01-01T00:00:00Z\", \"workspace\": \"{workspace}\"}}\n"
        );
        std::fs::write(at.join(kind.record()), said).unwrap();
        at
    }

    /// One whose records cannot all be listed is read again each time: nothing says it changed.
    #[test]
    fn a_run_whose_records_cannot_be_listed_is_kept_for_no_reading() {
        use std::os::unix::fs::PermissionsExt;

        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let runs = Runs::new(places.clone(), Kind::Epic);
        let one = begins(&places, Kind::Epic, "/w", "1");
        let may = |mode| std::fs::set_permissions(&one, PermissionsExt::from_mode(mode)).unwrap();
        may(0o300);
        if std::fs::read_dir(&one).is_ok() {
            // Not asked: whoever runs this may read anywhere.
            return;
        }
        let read = || runs.read(&one).unwrap().unwrap();
        let (first, second) = (read(), read());
        may(0o755);
        assert!(
            first.unread.contains("cannot be listed"),
            "{}",
            first.unread
        );
        assert!(!Arc::ptr_eq(&first, &second));
        assert_eq!(read().unread, "");
    }

    /// REQ-DAEMON-036: what cannot be read is named, and what changed is read again.
    #[test]
    fn a_run_is_read_again_once_it_changes() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let runs = Runs::new(places.clone(), Kind::Epic);
        let one = begins(&places, Kind::Epic, "/w/one", "1");
        let two = begins(&places, Kind::Epic, "/w/two", "2");
        let names = |(held, unread): (Vec<Arc<Had>>, Vec<String>)| {
            let held: Vec<String> = held.iter().map(|one| one.name()).collect();
            (held, unread)
        };
        let (none, no): (Vec<String>, [&str; 0]) = (Vec::new(), []);
        let all = names(runs.inventory(None).unwrap());
        assert_eq!(all, (vec!["2".into(), "1".into()], none.clone()));
        let first = runs.read(&one).unwrap().unwrap();
        assert!(Arc::ptr_eq(&first, &runs.read(&one).unwrap().unwrap()));
        assert_eq!(runs.all(Some("/w/two")).len(), 1);

        let record = one.join(JOURNAL);
        let ended = "{\"event\": \"ended\", \"at\": \"x\", \"how\": \"done\"}\n";
        let said = std::fs::read_to_string(&record).unwrap();
        std::fs::write(&record, said + ended).unwrap();
        assert_eq!(runs.read(&one).unwrap().unwrap().how, "done");
        std::fs::write(two.join(JOURNAL), "no\n").unwrap();
        let held = names(runs.inventory(None).unwrap());
        assert_eq!(held, (vec!["1".into()], vec!["2".into()]));
        assert_eq!(names(runs.inventory(Some("/w/one")).unwrap()).1, no);
        assert_eq!(names(runs.inventory(Some("/w/two")).unwrap()).1, ["2"]);
        assert_eq!(runs.named("2").unwrap_err().code, 503);
        for gone in ["3", "", "..", "../1", ".hidden"] {
            assert_eq!(runs.named(gone).unwrap_err().code, 404, "{gone}");
        }
    }
}
