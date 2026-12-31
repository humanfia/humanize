//! Epics backed up to git repositories, behind whatever else is going on.

mod following;
mod git;
mod keeping;
mod stored;
mod targets;

use std::collections::HashMap;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use serde_json::{Map, json};

use crate::api::{DaemonApp, Part};
use crate::epic::{MANIFEST, journal, note, strerror};
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::session::lock;
use crate::store::backends::Backends;
use crate::store::beneath;
use crate::store::bundle::{Laying, laid_out, plain};
use crate::store::epics::{Harnesses, name_of};

pub use keeping::Keeping;
pub use stored::{Failed, Stored};
pub use targets::configured;

use git::Clone;

/// The backups of this process: a queue and a thread to each target, so that two to one
/// repository never race in its clone.
pub struct Backups {
    places: Places,
    harnesses: Arc<dyn Harnesses>,
    queued: Mutex<HashMap<String, Queue>>,
    done: Condvar,
    /// Set once nobody waits any longer, which ends the git that is running.
    left: Arc<AtomicBool>,
}

/// What one target is still to be given.
#[derive(Default)]
struct Queue {
    going: Option<Waiting>,
    waiting: Vec<Waiting>,
}

#[derive(Clone)]
struct Waiting {
    epic: PathBuf,
    why: String,
}

/// How long a git told to end may take to, with all it started: they are stopped and then killed,
/// and nobody else would kill what is left stopped by a runner that went. On a machine with too much
/// to do that takes a while; a runner that is not done when it has to be is killed with all of them.
const ENDING: Duration = Duration::from_secs(30);

/// The one a daemon keeps, of the epics backed up as it is asked.
pub struct Kept(pub Arc<Backups>);

impl Part for Kept {
    fn new(app: &DaemonApp) -> Self {
        let drivers = (*app.part::<Drivers>()).clone();
        Self(Backups::of(&app.places, drivers))
    }
}

impl Backups {
    /// Those of this process, laid out by the harnesses installed, which are asked in the
    /// processes of `drivers`, on the runtime it is called on.
    pub fn of(places: &Places, drivers: Drivers) -> Arc<Self> {
        let runtime = tokio::runtime::Handle::current();
        let harnesses = Backends::new(places.clone(), drivers, runtime);
        Self::new(places.clone(), Arc::new(harnesses))
    }

    pub fn new(places: Places, harnesses: Arc<dyn Harnesses>) -> Arc<Self> {
        Arc::new(Self {
            places,
            harnesses,
            queued: Mutex::default(),
            done: Condvar::new(),
            left: Arc::default(),
        })
    }

    pub fn harnesses(&self) -> &dyn Harnesses {
        &*self.harnesses
    }

    /// The targets an epic is backed up to, each once: those named, or the defaults. Refused
    /// for a name none has.
    pub fn chosen(&self, names: Option<&[String]>) -> Result<Vec<String>, String> {
        let (targets, defaults) = configured(&self.places);
        let Some(names) = names else {
            return Ok(defaults);
        };
        let mut named: Vec<String> = Vec::new();
        for one in names {
            if !named.contains(one) {
                named.push(one.clone());
            }
        }
        let unknown = |one: &&String| targets.iter().all(|other| other.name != **one);
        let missing: Vec<&str> = named.iter().filter(unknown).map(|one| &**one).collect();
        if missing.is_empty() {
            Ok(named)
        } else {
            let missing = missing.join(", ");
            Err(format!("no backup target is named {missing}"))
        }
    }

    /// Queues an epic to be backed up to each of some targets, and waits for none. `why` is
    /// what for, which its commit says.
    pub fn push(self: &Arc<Self>, epic: &Path, names: &[String], why: &str) {
        let epic = epic.canonicalize().unwrap_or_else(|_| epic.to_owned());
        let mut unworked = Vec::new();
        let mut queued = lock(&self.queued);
        for name in names {
            let waits = Waiting {
                epic: epic.clone(),
                why: why.to_owned(),
            };
            let Some(queue) = queued.get_mut(name) else {
                let queue = Queue {
                    waiting: vec![waits],
                    ..Queue::default()
                };
                queued.insert(name.clone(), queue);
                let (this, target) = (self.clone(), name.clone());
                let works = std::thread::Builder::new().name("hmz-backup".into());
                if let Err(why) = works.spawn(move || this.works(&target)) {
                    queued.remove(name);
                    unworked.push((name, strerror(&why)));
                }
                continue;
            };
            // One waiting carries whatever has happened since, said as the later reason.
            match queue.waiting.iter_mut().find(|one| one.epic == epic) {
                Some(one) => *one = waits,
                None => queue.waiting.push(waits),
            }
        }
        drop(queued);
        for (name, error) in unworked {
            went(&epic, name, &error, why);
        }
    }

    /// Whether nothing is being backed up, nor waits to be.
    pub fn idle(&self) -> bool {
        lock(&self.queued).is_empty()
    }

    /// Waits for every backup queued, for so long at most: whether none is left.
    pub fn wait(&self, most: Duration) -> bool {
        let held = lock(&self.queued);
        let waited = self
            .done
            .wait_timeout_while(held, most, |queued| !queued.is_empty());
        waited.is_ok_and(|(_, timed)| !timed.timed_out())
    }

    /// Waits for every backup queued, for so long at most, and then for none: each left is said to
    /// have failed, and its git is ended.
    pub fn leaves(&self, most: Duration) {
        if self.wait(most) {
            return;
        }
        let mut left = Vec::new();
        for (name, queue) in lock(&self.queued).iter_mut() {
            let queue = std::mem::take(queue);
            let all = queue.going.into_iter().chain(queue.waiting);
            left.extend(all.map(|one| (name.clone(), one)));
        }
        self.left.store(true, Ordering::Relaxed);
        for (name, one) in left {
            let why = "its runner went before it was done";
            went(&one.epic, &name, why, &one.why);
        }
        self.wait(ENDING);
    }

    /// Works through one target's queue, and goes once it is empty.
    fn works(&self, name: &str) {
        loop {
            let next = {
                let mut queued = lock(&self.queued);
                let queue = queued.get_mut(name).filter(|one| !one.waiting.is_empty());
                let Some(queue) = queue else {
                    queued.remove(name);
                    self.done.notify_all();
                    return;
                };
                queue.going.insert(queue.waiting.remove(0)).clone()
            };
            let backs_up = || self.backs_up(name, &next);
            let done = std::panic::catch_unwind(std::panic::AssertUnwindSafe(backs_up));
            let error = match done {
                Ok(Ok(())) => String::new(),
                Ok(Err(why)) => strerror(&why),
                Err(_) => "it failed unexpectedly".to_owned(),
            };
            // Said already where nobody waited for it.
            let going = lock(&self.queued)
                .get_mut(name)
                .and_then(|one| one.going.take());
            if going.is_some() {
                went(&next.epic, name, &error, &next.why);
            }
        }
    }

    /// Commits one epic to one target and pushes it, once more where another push came first.
    fn backs_up(&self, name: &str, waiting: &Waiting) -> io::Result<()> {
        let (targets, _) = configured(&self.places);
        let target = targets.into_iter().find(|one| one.name == name);
        let target =
            target.ok_or_else(|| io::Error::other(format!("no backup target is named {name}")))?;
        let epic = &waiting.epic;
        let clone = Clone::until(&self.places, &target, &self.left)?;
        let into = stored::goes(epic);
        let message = format!("Back up epic {} ({})", name_of(epic), waiting.why);
        let with = Laying {
            places: &self.places,
            harnesses: self.harnesses(),
        };
        let sends = || {
            clone.fetches()?;
            if !clone.holds(&into) {
                let why = format!("{into} is not a plain directory in the backup");
                return Err(io::Error::other(why));
            }
            let at = clone.at.join(&into);
            if at.exists() {
                std::fs::remove_dir_all(&at)?;
            }
            laid_out(&with, epic, &at)?;
            unbacked(&at)?;
            Ok(())
        };
        sends()?;
        clone.sends(&into, MANIFEST, &message).or_else(|_| {
            sends()?;
            clone.sends(&into, MANIFEST, &message)
        })
    }
}

/// Writes in an epic how a backup of it went, `error` being "" for one that worked, and said
/// without a credential.
fn went(epic: &Path, name: &str, error: &str, why: &str) {
    let mut said = Map::new();
    said.insert("to".into(), json!(name));
    said.insert("ok".into(), json!(error.is_empty()));
    said.insert("error".into(), json!(plain(error)));
    said.insert("why".into(), json!(why));
    // One that has gone meanwhile has nowhere to say it.
    let _ = note(epic, "backed", said);
}

/// Takes out of an epic's or a chat's copy how it was backed up, which is its own to say: carried,
/// it would have every copy differ from the last.
fn unbacked(at: &Path) -> io::Result<()> {
    let at = journal(at);
    let Ok(file) = beneath::opened(&at) else {
        return Ok(());
    };
    let said = io::read_to_string(file)?;
    let backed = |line: &&str| line.starts_with(r#"{"event": "backed""#);
    let kept: String = said
        .split_inclusive('\n')
        .filter(|one| !backed(one))
        .collect();
    std::fs::write(at, kept)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::{CHATTED, JOURNAL, chatted};
    use crate::store::epics::Harness;
    use crate::store::running::Program;

    struct NoHarness;

    impl Harnesses for NoHarness {
        fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
            Ok(None)
        }
    }

    fn git(at: &Path, said: &[&str]) -> String {
        match Program::git(at).args(said).runs(Duration::from_secs(60)) {
            Ok(crate::store::running::Ended::Done(said, _)) => String::from_utf8(said).unwrap(),
            went => panic!("{went:?}"),
        }
    }

    /// REQ-DAEMON-037: how a backup went is no change of what is backed up, of an epic as of a
    /// chat: unchanged, it is committed once, and says nothing there of its backups.
    #[test]
    fn what_has_not_changed_is_committed_once() {
        for record in [JOURNAL, CHATTED] {
            let root = tempfile::tempdir().unwrap();
            let places = Places::under(root.path());
            let kept = root.path().join("kept.git");
            std::fs::create_dir(&kept).unwrap();
            git(&kept, &["init", "-q", "--bare"]);
            std::fs::create_dir_all(&places.config).unwrap();
            let said = format!(
                "[[backup.targets]]\nname = \"own\"\nurl = \"{}\"\n",
                kept.display()
            );
            std::fs::write(places.settings_toml(), said).unwrap();
            let chat = record == CHATTED;
            let within = if chat {
                places.chats_dir()
            } else {
                places.epics_dir()
            };
            let epic = within.join("-w/20260102T000000.000Z-aaaaaa");
            std::fs::create_dir_all(&epic).unwrap();
            let (kind, flow) = if chat {
                ("chat", "")
            } else {
                ("flow", "ralph")
            };
            let began = json!({"event": "began", "at": "2026-01-02T00:00:00Z", "kind": kind,
                               "flow": flow, "workspace": "/w"});
            std::fs::write(epic.join(record), format!("{began}\n")).unwrap();
            assert_eq!(chatted(&epic), chat);
            let backups = Backups::new(places, Arc::new(NoHarness));
            for many in 1..=3 {
                backups.push(&epic, &["own".to_owned()], "interval");
                assert!(backups.wait(Duration::from_secs(60)));
                let said = std::fs::read_to_string(epic.join(record)).unwrap();
                assert_eq!(said.matches(r#""ok": true"#).count(), many, "{said}");
            }
            assert_eq!(git(&kept, &["rev-list", "--count", "main"]).trim(), "1");
            let at = format!("main:{}/{record}", stored::goes(&epic));
            let said = git(&kept, &["show", &at]);
            assert!(said.contains("began") && !said.contains("backed"), "{said}");
        }
    }
}
