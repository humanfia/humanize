//! What a target holds, and an epic of it brought in here.

use std::io::{self, Read};
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use super::git::Clone;
use super::{Backups, Target, configured, plain};
use crate::store::beneath;
use crate::store::bundle::placed;
use crate::store::epics::framed::{framed, parsed, text};
use crate::store::epics::{CHATTED, JOURNAL, Kind, MANIFEST, kind_of, name_of, reason};

/// Why a target could not be asked, or what it was asked for is not to be had.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Failed {
    /// There is no such target or epic, or it cannot be put here.
    Refused(String),
    /// What git said.
    Unreached(String),
}

impl From<io::Error> for Failed {
    fn from(why: io::Error) -> Self {
        Self::Unreached(reason(&why))
    }
}

/// One epic or chat a target holds, as its manifest there says it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Stored {
    /// Where it is there: `<machine>/<workspace>/<epic>`.
    pub key: String,
    pub machine: String,
    /// Where it says it ran, on that machine.
    pub workspace: String,
    pub epic: String,
    /// The flow it ran, or "" for a chat.
    pub flow: String,
    pub task: String,
    pub began: String,
    /// "" for one that had not ended as it was backed up, and so for how it did.
    pub ended: String,
    pub how: String,
    /// The commit its workspace was on.
    pub head: String,
    pub chat: bool,
}

impl Stored {
    /// As it is answered, `here` where this machine has it.
    pub fn told(&self, here: bool) -> Value {
        json!({
            "key": self.key, "machine": self.machine, "workspace": self.workspace,
            "epic": self.epic, "flow": self.flow, "task": self.task, "began": self.began,
            "ended": self.ended, "how": self.how, "head": self.head, "chat": self.chat,
            "here": here,
        })
    }
}

/// Where in a repository an epic goes: `<machine>/<workspace>/<epic>`.
pub fn goes(epic: &Path) -> String {
    let machine = nix::unistd::gethostname().unwrap_or_default();
    let machine = machine.to_string_lossy();
    let kept = epic.parent().map(name_of).unwrap_or_default();
    format!("{}/{kept}/{}", flat(&machine), name_of(epic))
}

/// A machine's name as a directory is named, a dash for what else is in it.
fn flat(machine: &str) -> String {
    let own = |one: char| one.is_ascii_alphanumeric() || matches!(one, '.' | '_' | '-');
    let mut said = String::new();
    let mut odd = false;
    for one in machine.split('.').next().unwrap_or("").chars() {
        if own(one) {
            said.push(one);
        } else if !odd {
            said.push('-');
        }
        odd = !own(one);
    }
    if said.is_empty() {
        "machine".into()
    } else {
        said
    }
}

impl Backups {
    fn target(&self, name: &str) -> Result<Target, Failed> {
        let (targets, _) = configured(&self.places);
        let found = targets.into_iter().find(|one| one.name == name);
        found.ok_or_else(|| Failed::Refused(format!("no backup target is named {name}")))
    }

    /// Every epic and chat a target holds, fetched now, by name, which is when each began.
    pub fn stored(&self, name: &str) -> Result<Vec<Stored>, Failed> {
        let clone = Clone::of(&self.places, &self.target(name)?)?;
        clone.fetches()?;
        let mut found = Vec::new();
        for machine in within(&clone.at) {
            for workspace in within(&machine) {
                found.extend(within(&workspace).iter().filter_map(|at| stored(at)));
            }
        }
        found.sort_by(|one, other| (&one.epic, &one.key).cmp(&(&other.epic, &other.key)));
        Ok(found)
    }

    /// Brings one epic or chat a target holds in here: where it is now.
    pub fn pulled(&self, name: &str, key: &str) -> Result<PathBuf, Failed> {
        let target = self.target(name)?;
        let parts: Vec<&str> = key.split('/').collect();
        let odd = |one: &&str| one.is_empty() || one.starts_with('.') || one.contains(['\\', '\0']);
        if parts.len() != 3 || parts.iter().any(odd) {
            let why = format!("{key} is not <machine>/<workspace>/<epic>");
            return Err(Failed::Refused(why));
        }
        let clone = Clone::of(&self.places, &target)?;
        clone.fetches()?;
        let epic = clone.at.join(key);
        let recorded = |name| beneath::opened(&epic.join(name)).is_ok();
        if !clone.holds(key) || !(recorded(JOURNAL) || recorded(CHATTED)) {
            return Err(Failed::Refused(format!("{name} holds no epic at {key}")));
        }
        // Said with nothing signed into it: whoever reads the epic reads this.
        let origin = format!("{key} on {name} ({})", plain(&target.url));
        placed(&self.places, &epic, &origin).map_err(|why| Failed::Refused(why.to_string()))
    }
}

/// The directories in one, no link and nothing hidden among them.
fn within(at: &Path) -> Vec<PathBuf> {
    let listed = std::fs::read_dir(at).into_iter().flatten().flatten();
    let own = listed.filter(|one| {
        let named = one
            .file_name()
            .to_str()
            .is_some_and(|one| !one.starts_with('.'));
        named && one.file_type().is_ok_and(|one| one.is_dir())
    });
    own.map(|one| one.path()).collect()
}

/// One epic of a clone, or None for a directory that is none.
fn stored(at: &Path) -> Option<Stored> {
    let read = |name: &str| {
        let mut said = Vec::new();
        beneath::opened(&at.join(name))
            .ok()?
            .read_to_end(&mut said)
            .ok()?;
        Some(said)
    };
    let (record, said) = match read(JOURNAL) {
        Some(said) => (JOURNAL, said),
        None => (CHATTED, read(CHATTED)?),
    };
    let (events, _) = framed(&said);
    let began = events
        .iter()
        .find(|one| one.get("event") == Some(&json!("began")));
    let chat = kind_of(
        &at.join(record),
        began.unwrap_or(&crate::store::epics::Event::new()),
    ) == Kind::Chat;
    let manifest = parsed(&read(MANIFEST)?).filter(Value::is_object)?;
    let (run, ran_in) = (&manifest["run"], &manifest["workspace"]);
    let of = |said: &Value, name: &str| text(said.get(name));
    let ended = of(run, "ended");
    let above = |at: &Path| at.parent().map(Path::to_owned).unwrap_or_default();
    let (epic, workspace) = (name_of(at), above(at));
    let machine = name_of(&above(&workspace));
    Some(Stored {
        key: format!("{machine}/{}/{epic}", name_of(&workspace)),
        machine,
        workspace: of(ran_in, "at"),
        epic,
        // A chat is of no flow, whatever an earlier version said of it.
        flow: if chat { String::new() } else { of(run, "flow") },
        task: of(run, "task"),
        began: of(run, "began"),
        how: if ended.is_empty() {
            String::new()
        } else {
            of(run, "how")
        },
        ended,
        head: of(ran_in, "head"),
        chat,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_machine_is_named_as_a_directory() {
        assert_eq!(flat("big box!!.lan"), "big-box-");
        assert_eq!(flat("a_b-1.c"), "a_b-1");
        assert_eq!(flat(""), "machine");
    }
}
