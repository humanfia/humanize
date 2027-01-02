//! What a driver may name for a program of a session, which is nothing that Humanize keeps to
//! itself: REQ-HRNDRV-052.

use std::fs::File;
use std::path::{Path, PathBuf};

use super::paths::{Entry, entry, held, is_there, real};
use crate::accounts::profile::normal;
use crate::places::Places;
use crate::wire::Fault;
use crate::wire::harness::ErrorKind;

/// The directories that Humanize keeps its settings, secrets, records, accounts and sockets in,
/// and what of those a session has.
#[derive(Debug, Clone)]
pub struct Guard {
    kept: Vec<Kept>,
    /// Each store by its name, which a file of another name may be too.
    stores: Vec<PathBuf>,
    own: Vec<PathBuf>,
}

/// One of those, by each name it has, and as itself: another may lead to it with no link.
#[derive(Debug, Clone)]
struct Kept {
    named: [PathBuf; 2],
    /// It, and each directory it is in.
    entries: Vec<Entry>,
    /// It alone, where it was there as the guard was made.
    itself: Option<Entry>,
}

fn entries(path: &Path) -> impl Iterator<Item = Entry> {
    path.ancestors().filter_map(entry)
}

/// What of a directory of Humanize's a fence keeps out by its name too, as it may lead elsewhere.
const CONFIG: &[&str] = &["settings.toml"];
const DATA: &[&str] = &[
    "providers",
    "secrets.json",
    "identity",
    "epics",
    "chats",
    "ai",
];
const STATE: &[&str] = &["history.jsonl", "navigator.json", "litellm", "shadows"];
/// What earlier releases kept in the home of the user besides their own directory there.
const FORMER: [&str; 2] = [".cache/humanize/litellm", ".cache/humanize/shadows"];
const FORMER_HOME: &str = ".hmz";

/// What the application keeps in the home of the user of a Mac: its settings first.
const MAC: &[&str] = match cfg!(target_os = "macos") {
    true => &[
        "Library/Application Support/ai.humanfia.hmz",
        "Library/WebKit/ai.humanfia.hmz",
        "Library/Caches/ai.humanfia.hmz",
    ],
    false => &[],
};
/// Those settings themselves.
const MAC_FILE: &str = "Library/Application Support/ai.humanfia.hmz/config.json";

/// What earlier releases kept their settings, accounts and mirrors in, where any of it is left:
/// the same that the controller keeps out of every fence, with the application's settings.
fn former(home: Option<PathBuf>, moved: Option<PathBuf>) -> Vec<PathBuf> {
    let moved = moved.filter(|one| one.is_absolute());
    let named = [FORMER_HOME].into_iter().chain(FORMER);
    let named = named.chain(MAC.first().copied());
    let within = home
        .iter()
        .flat_map(|home| named.clone().map(|one| home.join(one)));
    let all: Vec<_> = within.chain(moved).collect();
    all.into_iter().filter(|one| is_there(one)).collect()
}

/// Where an earlier release was told to keep all of its own.
fn moved() -> Option<PathBuf> {
    std::env::var_os("HUMANIZE_HOME").map(PathBuf::from)
}

/// The stores of Humanize's there are on this machine, as this process finds them: what the
/// controller is told to keep out of a fence besides those that it and what it starts find by
/// environments of their own, which may name others.
///
/// Each by its name alone. Where that leads is the controller's to find as it puts the fence up,
/// and by the two together it knows what of a store is the session's own: named by where it leads
/// besides, a store reached by a link would have the session's own account refused.
pub fn stores(places: &Places) -> Result<Vec<String>, Fault> {
    stores_of(places, crate::places::home(), moved())
}

/// What Humanize keeps now, each directory followed by what of it is a store itself.
fn named(places: &Places) -> Vec<PathBuf> {
    let kinds: [(&PathBuf, &[&str]); 5] = [
        (&places.config, CONFIG),
        (&places.data, DATA),
        (&places.state, STATE),
        (&places.cache, &[]),
        (&places.machine, &[]),
    ];
    let mut all: Vec<PathBuf> = Vec::new();
    for (root, named) in kinds {
        all.push(root.clone());
        all.extend(named.iter().map(|one| root.join(one)));
    }
    all
}

fn stores_of(
    places: &Places,
    home: Option<PathBuf>,
    moved: Option<PathBuf>,
) -> Result<Vec<String>, Fault> {
    let mut all = named(places);
    let of_mac = home.iter().filter(|_| !MAC.is_empty());
    let of_mac = of_mac.flat_map(|home| {
        let named = MAC.iter().copied().chain([MAC_FILE]);
        named.map(|one| home.join(one))
    });
    all.extend(of_mac);
    all.extend(former(home, moved));
    let mut found = Vec::new();
    for one in all.into_iter().filter(|one| is_there(one)) {
        let one = one.to_str().ok_or_else(|| {
            let why = format!("{} cannot be said to the controller", one.display());
            ErrorKind::HarnessSandboxed.fault(why)
        })?;
        if !found.iter().any(|seen| seen == one) {
            found.push(one.to_owned());
        }
    }
    Ok(found)
}

impl Guard {
    /// `own` is what of them is the session's: its conversations, its account, its directories.
    pub fn new(places: &Places, own: Vec<PathBuf>) -> Self {
        Self::of(places, own, former(crate::places::home(), moved()))
    }

    fn of(places: &Places, own: Vec<PathBuf>, former: Vec<PathBuf>) -> Self {
        let all = [
            &places.config,
            &places.data,
            &places.state,
            &places.cache,
            &places.machine,
        ];
        let kept = all.into_iter().chain(&former).map(|one| {
            let to = real(one);
            Kept {
                entries: entries(&to).collect(),
                itself: entry(&to),
                named: [normal(one), to],
            }
        });
        Self {
            kept: kept.collect(),
            stores: named(places),
            own: own
                .iter()
                .flat_map(|one| [normal(one), real(one)])
                .collect(),
        }
    }

    /// Refuses a path that is one of them, holds one or leads to one, as it leads now. `also` is
    /// more that is the session's by now: the homes it has open.
    pub fn refuses(&self, what: &str, path: &Path, also: &[PathBuf]) -> Result<(), Fault> {
        self.judges(what, path, entry(&real(path)), also)
    }

    /// The same of a file that was opened, by what it is as well as by the path it was found at.
    pub fn refuses_opened(&self, what: &str, file: &File, at: &Path) -> Result<(), Fault> {
        self.judges(what, at, held(file), &[])
    }

    fn judges(
        &self,
        what: &str,
        path: &Path,
        itself: Option<Entry>,
        also: &[PathBuf],
    ) -> Result<(), Fault> {
        let leads = real(path);
        let home = crate::places::home();
        // Nothing of these is looked at here, nor is one that holds them taken for one of them.
        let of_mac = MAC.iter().filter_map(|one| Some(home.as_ref()?.join(one)));
        // As a Mac names files, in whatever case.
        let small = |one: &Path| PathBuf::from(one.to_string_lossy().to_lowercase());
        let named = [small(&leads), small(&normal(path))];
        let is_of_mac = { of_mac }.any(|one| {
            let kept = small(&one);
            named.iter().any(|one| one.starts_with(&kept))
        });
        let also = also.iter().map(|one| real(one));
        let own = self.own.iter().cloned().chain(also);
        let own: Vec<_> = own.filter(|one| leads.starts_with(one)).collect();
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
            // As it was, and as it is now: one made since is no directory it was made in.
            let is_in = || {
                let Some(now) = entry(&kept.named[1]) else {
                    return false;
                };
                let mut those = [kept.itself, Some(now)].into_iter().flatten();
                those.any(|kept| entries(&leads).any(|one| one == kept))
            };
            is_named || itself.is_some_and(|one| kept.entries.contains(&one)) || is_in()
        };
        let is_store = || itself.is_some() && self.stores.iter().any(|one| entry(one) == itself);
        if is_of_mac || self.kept.iter().any(is_kept) || is_store() {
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

    /// REQ-HRNDRV-052: a directory of Humanize's that is made after the guard was keeps out what
    /// is in it, and nothing of the directory it was made in.
    #[test]
    fn a_directory_made_since_keeps_out_itself_alone() {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().canonicalize().unwrap();
        let places = Places::under(&root);
        let chat = places.data.join("chats/one/sessions");
        std::fs::create_dir_all(chat.join("projects")).unwrap();
        assert!(!places.cache.exists());
        let guard = Guard::new(&places, vec![chat.clone()]);
        std::fs::create_dir_all(places.cache.join("flows")).unwrap();
        let refused = |path: &Path| guard.refuses("sessions", path, &[]).is_err();
        assert!(!refused(&chat.join("projects")));
        assert!(refused(&places.cache.join("flows")));
    }

    /// REQ-HRNDRV-052: a fence is told of each store there is by its name, and of
    /// none that is not there.
    #[test]
    fn what_a_fence_is_to_keep_out_is_what_there_is() {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().canonicalize().unwrap();
        let places = Places::under(&root);
        let home = root.join("user");
        let some = [
            places.settings_toml(),
            places.data.join("providers"),
            places.secrets_json(),
            home.join(".hmz"),
            home.join(".cache/humanize/shadows"),
            root.join("moved"),
        ];
        for one in &some {
            std::fs::create_dir_all(one).unwrap();
        }
        symlink("/nonexistent", places.data.join("ai")).unwrap();
        let found = stores_of(&places, Some(home), Some(root.join("moved"))).unwrap();
        let mut found: Vec<_> = found.into_iter().map(PathBuf::from).collect();
        let mut all = some.to_vec();
        all.extend([
            places.config.clone(),
            places.data.clone(),
            places.data.join("ai"),
            places.machine.clone(),
        ]);
        found.sort();
        all.sort();
        assert_eq!(found, all);
    }

    /// REQ-HRNDRV-052: nor what an earlier release left.
    #[test]
    fn what_an_earlier_release_kept_is_not_named_either() {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().canonicalize().unwrap();
        for one in [
            "home/.hmz/providers",
            "home/.cache/humanize/shadows",
            "moved",
        ] {
            std::fs::create_dir_all(root.join(one)).unwrap();
        }
        let left = former(Some(root.join("home")), Some(root.join("moved")));
        assert_eq!(left.len(), 3);
        let guard = Guard::of(&Places::under(&root.join("own")), Vec::new(), left);
        let refused = |one: &str| guard.refuses("needs.read", &root.join(one), &[]).is_err();
        for one in [
            "home/.hmz/providers/a",
            "home/.cache/humanize/shadows",
            "moved",
            "home",
        ] {
            assert!(refused(one), "{one}");
        }
        for one in ["home/.cache/other", "home/work"] {
            assert!(!refused(one), "{one}");
        }
    }
}
