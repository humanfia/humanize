//! Where the files of a conversation are: with those of its run, whatever its CLI calls them. What
//! the harness says of itself names them, and this has each answered from there: a driver names no
//! pattern of its own.

use std::path::{Path, PathBuf};

use super::paths::{real, text};
use crate::harness::programs::expanded;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Profile};

/// What a CLI keeps of its conversations.
#[derive(Debug, Default)]
pub struct Served {
    /// Each path or pattern of the CLI's own, with what answers it.
    pub pairs: Vec<(String, String)>,
    /// Each path that there is by now of those that answer.
    pub there: Vec<PathBuf>,
}

/// Refuses what is no path beneath a home, or no pattern that the controller has.
fn within(name: &str) -> Result<(), Fault> {
    let is_odd = |one: &str| matches!(one, "" | "." | "..") || one.contains(['\0', '?', '[']);
    if name.split('/').any(is_odd) {
        let why = format!("The harness keeps its sessions in {name:?}, which cannot be served.");
        return Err(ErrorKind::HarnessUnrecoverable.fault(why));
    }
    Ok(())
}

/// All of them, from a CLI's own `home` to where its run keeps them, each judged by `refuses` as it
/// is named and by all that it names now.
pub fn served(
    profile: &Profile,
    home: &Path,
    kept: &Path,
    refuses: &dyn Fn(&str) -> Result<(), Fault>,
) -> Result<Served, Fault> {
    let mut found = Served::default();
    if profile.told == Some(true) {
        // Its driver has its CLI keep them there by itself.
        return Ok(found);
    }
    // A program that settles a path before it opens it names it without the links in it.
    let settled = Some(real(home)).filter(|one| one != home);
    let homes: Vec<_> = std::iter::once(home.to_owned()).chain(settled).collect();
    for name in profile.sessions.iter().flatten() {
        within(name)?;
        let to = kept.join(name);
        for home in &homes {
            let from = home.join(name);
            found.pairs.push((text(&from)?, text(&to)?));
            for one in expanded(home, name) {
                refuses(&text(&home.join(one))?)?;
            }
        }
        found
            .there
            .extend(expanded(kept, name).iter().map(|one| kept.join(one)));
    }
    for (from, to) in &found.pairs {
        refuses(from)?;
        refuses(to)?;
    }
    for one in &found.there {
        refuses(&text(one)?)?;
    }
    Ok(found)
}
