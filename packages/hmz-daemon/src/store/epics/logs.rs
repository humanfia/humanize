//! Every file a session was logged to by its harness.

use std::collections::BTreeMap;
use std::ffi::OsString;
use std::path::{Path, PathBuf};

use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use regex::Regex;

use super::framed::framed;
use super::read::{Session, brought};
use super::{MANIFEST, journal};
use crate::epic::SESSIONS;
use crate::store::beneath;

/// How deep under a session's home its logs are looked for.
const DEEP: usize = 32;

/// Where a harness logs the sessions it takes turns of.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Harness {
    /// The name of its own, which is the program it is run by too.
    pub name: String,
    /// Its own home on this machine.
    pub home: PathBuf,
    /// Globs under that home, `{ident}` in them the session's id.
    pub globs: Vec<String>,
    /// Whether it names a session's files by the id in base64.
    pub encodes: bool,
}

/// The harnesses there are, as their drivers say.
pub trait Harnesses: Send + Sync {
    /// The harness of a name or an alias: None where there is none, and why where its driver
    /// does not say.
    fn named(&self, name: &str) -> Result<Option<Harness>, String>;
}

/// The directory a session of an epic is kept in, laid out as its harness lays out its home.
pub fn kept_at(at: &Path, session: &Session) -> PathBuf {
    if session.place.is_empty() {
        at.join(SESSIONS).join(&session.name)
    } else {
        at.join(&session.place)
    }
}

/// Every file a session was logged to, each by where it is under [`kept_at`]: regular files
/// reached through no link, since an agent may write where they are. One brought in by an
/// import has files inside the epic alone.
pub fn logs(at: &Path, session: &Session, harness: Option<&Harness>) -> BTreeMap<String, PathBuf> {
    let kept = kept_at(at, session);
    let (Ok(home), Ok(root)) = (kept.canonicalize(), at.canonicalize()) else {
        return BTreeMap::new();
    };
    let local = || {
        if Path::new(&session.place).is_absolute() {
            return true;
        }
        let regular = |one: &Path| one.symlink_metadata().is_ok_and(|one| one.is_file());
        if regular(&at.join(MANIFEST)) {
            return false;
        }
        std::fs::read(journal(at)).is_ok_and(|data| brought(&framed(&data).0) == 0)
    };
    if !home.starts_with(&root) && !local() {
        return BTreeMap::new();
    }
    if kept == at.join(SESSIONS).join(&session.name) {
        // Links Humanize itself made to each log, where no agent writes: followed into the
        // epic, or into the harness's own home.
        let own = harness.filter(|_| local());
        let own = own.and_then(|one| one.home.canonicalize().ok());
        let inside = |one: &Path| {
            one.starts_with(&root) || own.as_ref().is_some_and(|own| one.starts_with(own))
        };
        let listed = std::fs::read_dir(&home).into_iter().flatten().flatten();
        return listed
            .filter_map(|one| {
                let source = one.path().canonicalize().ok()?;
                let name = one.file_name().into_string().ok()?;
                let there = inside(&source) && beneath::opened(&source).is_ok();
                there.then_some((name, source))
            })
            .collect();
    }
    let Some(harness) = harness else {
        return BTreeMap::new();
    };
    let ident = if harness.encodes {
        URL_SAFE_NO_PAD.encode(&session.ident)
    } else {
        session.ident.clone()
    };
    let mut held = BTreeMap::new();
    if matches!(&*ident, "" | "." | "..") || ident.contains(['/', '\0']) {
        return held;
    }
    for glob in &harness.globs {
        for one in globbed(&home, glob, &ident) {
            let source = home.join(&one);
            if beneath::opened(&source).is_ok() {
                held.insert(one, source);
            }
        }
    }
    held
}

/// Every path under a directory a glob matches, `{ident}` in it taken for itself. No link is
/// gone into.
fn globbed(root: &Path, glob: &str, ident: &str) -> Vec<String> {
    let steps: Option<Vec<Option<Regex>>> = glob
        .split('/')
        .filter(|step| !step.is_empty())
        .map(|step| match step {
            "**" => Some(None),
            step => component(step, ident).map(Some),
        })
        .collect();
    let mut found = Vec::new();
    if let Some(steps) = steps {
        walks(root, &mut Vec::new(), &steps, &mut found);
    }
    found.sort();
    found.dedup();
    found
}

/// One name of a glob: `*`, `?` and `[...]` are what they are to a shell.
fn component(step: &str, ident: &str) -> Option<Regex> {
    let mut said = String::from("(?s)^");
    let mut rest = step;
    while let Some(one) = rest.chars().next() {
        let mut cut = one.len_utf8();
        if rest.starts_with("{ident}") {
            said.push_str(&regex::escape(ident));
            cut = "{ident}".len();
        } else if one == '*' {
            said.push_str(".*");
        } else if one == '?' {
            said.push('.');
        } else if one == '['
            && let Some(end) = rest.get(2..).and_then(|rest| Some(rest.find(']')? + 2))
        {
            let class = rest[1..end].replace('\\', "\\\\").replace('[', "\\[");
            let (not, class) = match class.strip_prefix('!') {
                Some(class) => ("^", class.to_owned()),
                None => ("", class),
            };
            said.push_str(&format!("[{not}{class}]"));
            cut = end + 1;
        } else {
            said.push_str(&regex::escape(&rest[..cut]));
        }
        rest = &rest[cut..];
    }
    Regex::new(&(said + "$")).ok()
}

fn walks(at: &Path, way: &mut Vec<OsString>, steps: &[Option<Regex>], found: &mut Vec<String>) {
    let Some((step, rest)) = steps.split_first() else {
        return;
    };
    if way.len() > DEEP {
        return;
    }
    if step.is_none() {
        // Of any depth, none among them.
        walks(at, way, rest, found);
    }
    for one in std::fs::read_dir(at).into_iter().flatten().flatten() {
        let (Ok(kind), name) = (one.file_type(), one.file_name()) else {
            continue;
        };
        let Some(said) = name.to_str() else { continue };
        if step.as_ref().is_some_and(|step| !step.is_match(said)) {
            continue;
        }
        way.push(name.clone());
        match step {
            None if kind.is_dir() => walks(&one.path(), way, steps, found),
            Some(_) if rest.is_empty() => {
                let way: PathBuf = way.iter().collect();
                found.extend(way.to_str().map(ToOwned::to_owned));
            }
            Some(_) if kind.is_dir() => walks(&one.path(), way, rest, found),
            _ => {}
        }
        way.pop();
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::symlink;

    use super::*;

    fn holds(root: &Path, names: &[&str]) {
        for one in names {
            std::fs::create_dir_all(root.join(one).parent().unwrap()).unwrap();
            std::fs::write(root.join(one), "{}").unwrap();
        }
    }

    #[test]
    fn a_glob_matches_what_a_shell_does() {
        let root = tempfile::tempdir().unwrap();
        let root = root.path();
        holds(
            root,
            &[
                "p/a/s[1].jsonl",
                "p/a/s1.jsonl",
                "p/a/s[1]/inner/x.jsonl",
                "p/a/s[1]/inner/deep/er/y.jsonl",
                "q/s[1].jsonl",
            ],
        );
        let found = |glob| globbed(root, glob, "s[1]");
        assert_eq!(found("p/*/{ident}.jsonl"), ["p/a/s[1].jsonl"]);
        assert_eq!(
            found("p/*/{ident}/inner/**/*.jsonl"),
            ["p/a/s[1]/inner/deep/er/y.jsonl", "p/a/s[1]/inner/x.jsonl"]
        );
        assert_eq!(found("p/a/s?.jsonl"), ["p/a/s1.jsonl"]);
        assert_eq!(found("[!p]/**/*.jsonl"), ["q/s[1].jsonl"]);
    }

    #[test]
    fn a_link_an_agent_left_is_no_log() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("e");
        holds(&at, &["sessions/c/p/one.jsonl"]);
        std::fs::write(at.join("epic.jsonl"), "{\"event\": \"began\"}\n").unwrap();
        std::fs::write(root.path().join("secret"), "s").unwrap();
        std::fs::create_dir_all(at.join("sessions/c/q")).unwrap();
        symlink(
            root.path().join("secret"),
            at.join("sessions/c/q/one.jsonl"),
        )
        .unwrap();
        symlink(at.join("sessions/c/p"), at.join("sessions/c/r")).unwrap();
        let session = Session {
            ident: "one".into(),
            place: "sessions/c".into(),
            ..Session::default()
        };
        let harness = Harness {
            globs: vec!["*/{ident}.jsonl".into()],
            ..Harness::default()
        };
        let held = logs(&at, &session, Some(&harness));
        assert_eq!(held.keys().collect::<Vec<_>>(), ["p/one.jsonl"]);
        // Kept outside of the epic, by one brought in: nothing of this machine's is read.
        std::fs::write(at.join(MANIFEST), "{}").unwrap();
        let session = Session {
            place: "../e2".into(),
            ..session
        };
        holds(&root.path().join("e2"), &["p/one.jsonl"]);
        assert!(logs(&at, &session, Some(&harness)).is_empty());
    }
}
