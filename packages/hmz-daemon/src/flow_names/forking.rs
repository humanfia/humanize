//! A flow copied among somebody's own, to be changed.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use super::finding::Place;
use super::naming::{LOCAL, USER, called, keyed, plain};
use super::shelves::{Held, Manifest};

/// What an installed flow says of the release it is of, and what Python writes beside a module.
const LEFT: [&str; 2] = [".installed.json", "__pycache__"];

/// What only an earlier installation's home holds.
const HOME: [&str; 12] = [
    "providers",
    "flowverses",
    "identity",
    "ai",
    "history.jsonl",
    "web-port",
    "epics",
    "chats",
    "local",
    "server.json",
    "settings.yaml",
    "envs",
];

/// Copies a flow into the workspace's own flows, and answers where it is and what it is called.
/// A workspace whose `.hmz` is an earlier installation's home has it among the user's instead.
pub fn fork(place: &Place<'_>, user: &Path, named: &str) -> Result<(PathBuf, String), String> {
    let shown = plain(named);
    let found = place
        .at(named)
        .ok_or_else(|| format!("there is no flow called {shown} to copy"))?;
    let id = match place.shelves.read(&found) {
        Ok(Manifest::Flow(flow)) => flow.id,
        Ok(Manifest::Ref { .. }) => return Err(format!("{shown} is a ref, not a flow to copy")),
        Ok(Manifest::Other(kind)) => {
            return Err(format!("{shown} is a {kind}, not a flow to copy"));
        }
        Err(why) => return Err(format!("{shown} is no flow to copy: {why}")),
    };
    let project = place.workspace.join(".hmz");
    let (verse, mine) = if is_earlier_home(&project) {
        (USER, user.to_owned())
    } else {
        (LOCAL, project.join("flows"))
    };
    let Held { flows, .. } = place.shelves.held(&mine, true);
    if let Some((at, _)) = flows.iter().find(|one| one.1.id == id) {
        let at = at.display();
        return Err(format!(
            "there is already a flow of your own called {id}, at {at}"
        ));
    }
    let at = mine.join(&id);
    if fs::symlink_metadata(&at).is_ok() {
        return Err(format!(
            "there is already a flow of your own at {}",
            at.display()
        ));
    }
    let key = keyed(named).1;
    let name = if key.is_empty() {
        id.clone()
    } else {
        format!("{id}:{key}")
    };
    copied(&found, &mine, &id, &at).map_err(|why| why.to_string())?;
    Ok((at, called(verse, &name)))
}

/// Copies beside its place and moves it there whole, so that half of one is never left.
fn copied(from: &Path, mine: &Path, id: &str, at: &Path) -> io::Result<()> {
    fs::create_dir_all(mine)?;
    let held = tempdir(mine, id)?;
    let staged = held.join(id);
    let copying = fs::canonicalize(from).and_then(|root| {
        Ok(Copying {
            root,
            held: fs::canonicalize(&held)?,
        })
    });
    let done = copying
        .and_then(|copying| copying.directory(from, &staged, &mut Vec::new()))
        .and_then(|()| fs::rename(&staged, at));
    let _ = fs::remove_dir_all(&held);
    done
}

fn tempdir(mine: &Path, id: &str) -> io::Result<PathBuf> {
    let at = mine.join(format!(".{id}.{}", uuid::Uuid::new_v4().simple()));
    crate::places::ensure_private_dir(&at).map_err(io::Error::other)?;
    Ok(at)
}

/// What a flow is copied out of, and where the copy is made.
struct Copying {
    root: PathBuf,
    held: PathBuf,
}

impl Copying {
    /// Copies files and directories, each link within the flow as what it leads to. One that
    /// leads out of the flow is refused: what is there is not the flow's to hand on.
    fn directory(&self, from: &Path, to: &Path, above: &mut Vec<PathBuf>) -> io::Result<()> {
        let real = fs::canonicalize(from)?;
        if above.contains(&real) {
            let why = format!("{} is a link to a directory it is in", from.display());
            return Err(io::Error::other(why));
        }
        fs::create_dir(to)?;
        above.push(real);
        for entry in fs::read_dir(from)? {
            let entry = entry?;
            if LEFT.iter().any(|one| entry.file_name() == *one) {
                continue;
            }
            let (source, target) = (entry.path(), to.join(entry.file_name()));
            let real = fs::canonicalize(&source)?;
            if !real.starts_with(&self.root) {
                let why = format!("{} is a link out of the flow", source.display());
                return Err(io::Error::other(why));
            }
            // A flow whose directory is what the copy is made in does not hold the copy.
            if real == self.held {
                continue;
            }
            let kind = fs::metadata(&real)?;
            if kind.is_dir() {
                self.directory(&source, &target, above)?;
            } else if kind.is_file() {
                fs::copy(&real, &target)?;
            } else {
                let why = format!("{} is neither a file nor a directory", source.display());
                return Err(io::Error::other(why));
            }
        }
        above.pop();
        fs::set_permissions(to, fs::metadata(from)?.permissions())
    }
}

/// Whether a workspace's own directory is what an earlier installation kept everything in.
fn is_earlier_home(project: &Path) -> bool {
    let real = |at: &Path| PathBuf::from(crate::api::workspace::resolved(at));
    let project = real(project);
    let configured = std::env::var_os("HUMANIZE_HOME").filter(|one| !one.is_empty());
    let configured = configured.and_then(|one| std::path::absolute(one).ok());
    if configured.is_some_and(|one| real(&one) == project) {
        return true;
    }
    let Some(default) = std::env::home_dir().map(|home| home.join(".hmz")) else {
        return false;
    };
    real(&default) == project
        && (default.is_symlink()
            || HOME
                .iter()
                .any(|one| fs::symlink_metadata(default.join(one)).is_ok()))
}
