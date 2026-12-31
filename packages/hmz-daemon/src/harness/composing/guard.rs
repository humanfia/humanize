//! What a driver may name for a program of a session, which is nothing that Humanize keeps to
//! itself: REQ-HRNDRV-052.

use std::path::{Path, PathBuf};

use super::paths::{Entry, entry, real};
use crate::accounts::profile::normal;
use crate::places::Places;
use crate::wire::Fault;
use crate::wire::harness::ErrorKind;

/// The directories that Humanize keeps its settings, secrets, records, accounts and sockets in,
/// and what of those a session has.
#[derive(Debug, Clone)]
pub struct Guard {
    kept: Vec<Kept>,
    own: Vec<PathBuf>,
}

/// One of those, by each name it has, and as itself: another may lead to it with no link.
#[derive(Debug, Clone)]
struct Kept {
    named: [PathBuf; 2],
    /// It, and each directory it is in.
    entries: Vec<Entry>,
}

fn entries(path: &Path) -> impl Iterator<Item = Entry> {
    path.ancestors().filter_map(entry)
}

impl Guard {
    /// `own` is what of them is the session's: its conversations, its account, its directories.
    pub fn new(places: &Places, own: Vec<PathBuf>) -> Self {
        let all = [
            &places.config,
            &places.data,
            &places.state,
            &places.cache,
            &places.machine,
        ];
        let kept = all.map(|one| {
            let to = real(one);
            Kept {
                entries: entries(&to).collect(),
                named: [normal(one), to],
            }
        });
        Self {
            kept: kept.into(),
            own: own
                .iter()
                .flat_map(|one| [normal(one), real(one)])
                .collect(),
        }
    }

    /// Refuses a path that is one of them, holds one or leads to one, as it leads now. `also` is
    /// more that is the session's by now: the homes it has open.
    pub fn refuses(&self, what: &str, path: &Path, also: &[PathBuf]) -> Result<(), Fault> {
        let leads = real(path);
        let also = also.iter().map(|one| real(one));
        let own = self.own.iter().cloned().chain(also);
        let own: Vec<_> = own.filter(|one| leads.starts_with(one)).collect();
        let itself = entry(&leads);
        let is_kept = |kept: &Kept| {
            // What is the session's in it. One that is in what is the session's stays kept: a
            // session may work in the user's home.
            if own.iter().any(|one| one.starts_with(&kept.named[1])) {
                return false;
            }
            let mut named = kept.named.iter();
            let is_named = named.any(|kept| {
                let overlaps = |one: &Path| one.starts_with(kept) || kept.starts_with(one);
                overlaps(&leads) || overlaps(&normal(path))
            });
            let is_in = || {
                let first = kept.entries.first();
                let there = first.filter(|_| entry(&kept.named[1]).is_some());
                there.is_some_and(|kept| entries(&leads).any(|one| one == *kept))
            };
            is_named || itself.is_some_and(|one| kept.entries.contains(&one)) || is_in()
        };
        if self.kept.iter().any(is_kept) {
            let why = format!(
                "{what} names {}, which Humanize keeps to itself",
                path.display()
            );
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::symlink;

    use super::*;

    /// REQ-HRNDRV-052.
    #[test]
    fn nothing_humanize_keeps_is_named_whatever_leads_there() {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().canonicalize().unwrap();
        let places = Places::under(&root);
        let accounts = places.data.join("providers/claude");
        for one in ["work", "home"] {
            std::fs::create_dir_all(accounts.join(one)).unwrap();
        }
        std::fs::create_dir_all(root.join("free/inner")).unwrap();
        symlink(places.secrets_json(), root.join("secrets")).unwrap();
        symlink(&places.data, root.join("free/data")).unwrap();
        symlink(accounts.join("home"), accounts.join("work/other")).unwrap();
        let guard = Guard::new(&places, vec![accounts.join("work")]);
        let refused = |path: &Path| guard.refuses("needs.read", path, &[]).is_err();
        for one in [
            accounts.join("home"),
            accounts.clone(),
            accounts.join("work/other/token"),
            root.join("secrets"),
            root.join("free/data/providers/claude/home"),
            root.join("free/../data"),
            places.daemon_sock(),
            places.machine.clone(),
            places.settings_toml(),
            places.epics_dir(),
            root.clone(),
            PathBuf::from("/"),
        ] {
            assert!(refused(&one), "{}", one.display());
        }
        for one in [
            accounts.join("work/home/auth.json"),
            root.join("free"),
            root.join("free/inner/none/yet"),
        ] {
            assert!(!refused(&one), "{}", one.display());
        }
        // Whoever works in the user's home has none of it there either.
        let guard = Guard::new(&places, vec![root.clone(), accounts.join("work")]);
        let refused = |path: &Path| guard.refuses("needs.read", path, &[]).is_err();
        for one in [
            accounts.join("home"),
            root.join("secrets"),
            places.secrets_json(),
            root.clone(),
        ] {
            assert!(refused(&one), "{}", one.display());
        }
        assert!(!refused(&accounts.join("work/home/auth.json")));
        assert!(!refused(&root.join("free")));
    }
}
