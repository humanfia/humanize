//! Conversations kept in the state of a call, and carried on from there: by this epic, or by one
//! that goes on from it.

use std::path::{Component, Path, PathBuf};

use crate::wire::flow::{ErrorKind, Kept};
use crate::wire::harness;

use super::epic::Epic;
use super::failing::failure;
use crate::epic::{SESSIONS, predecessor};
use crate::seam::Failure;
use crate::session::lock;

/// Where a path leads, as far as there is anything there; None for one that does not say.
fn leads(at: &Path) -> Option<PathBuf> {
    if !at.is_absolute() || at.components().any(|one| one == Component::ParentDir) {
        return None;
    }
    let (there, held) = at
        .ancestors()
        .find_map(|one| Some((one, one.canonicalize().ok()?)))?;
    let rest = at.strip_prefix(there).ok()?;
    // What is missing past a link that leads nowhere is not where it seems.
    let first = rest.components().next();
    if first.is_some_and(|one| there.join(one).is_symlink()) {
        return None;
    }
    Some(held.join(rest))
}

/// An epic, and every one it goes on from, the newest first.
fn line(epic: &Path) -> Vec<PathBuf> {
    let mut all = vec![epic.to_owned()];
    while let Some(last) = all.last()
        && let Some(kept) = last.parent()
        && let Ok(Some(before)) = predecessor(last, kept)
        && !all.contains(&before)
    {
        all.push(before);
    }
    all
}

impl Epic {
    /// What a session is to carry on, held to what was kept: a worker says it, and may say
    /// anything.
    pub fn carried(&self, role: &str, kept: &Kept) -> Result<harness::Kept, Failure> {
        let refused = |why: &str| failure(ErrorKind::SessionError, format!("{}: {why}", kept.role));
        if kept.role != *role {
            return Err(refused("no agent of this flow call carries the session on"));
        }
        let picked = self.launch.resume.as_deref();
        let before = self
            .before
            .get_or_init(|| picked.map_or_else(Vec::new, line));
        let at = leads(Path::new(&kept.at));
        let within = |sessions: PathBuf| {
            let (at, sessions) = (at.as_deref(), leads(&sessions));
            at.zip(sessions)
                .is_some_and(|(at, under)| at.starts_with(under))
        };
        let mut all = before.iter().map(|one| one.join(SESSIONS));
        if !within(self.sessions()) && !all.any(within) {
            return Err(refused(
                "the session to carry on is not kept by this epic, or by one it goes on from",
            ));
        }
        Ok(harness::Kept {
            harness: kept.harness.clone(),
            id: kept.id.clone(),
            at: kept.at.clone(),
        })
    }

    /// Where the conversations of the epic are kept.
    pub fn sessions(&self) -> PathBuf {
        let at = self.record.get().map(|one| one.path().to_owned());
        at.unwrap_or_default().join(SESSIONS)
    }

    /// A conversation as it stands, for the state of a call to hold.
    pub async fn keeps(&self, call: &str, id: &str) -> Result<Kept, Failure> {
        let call = self.call(call)?;
        let refused = |why: String| failure(ErrorKind::StateNotSerializable, why);
        let Ok(session) = self.session(id) else {
            self.asking(id)?;
            let why = "an outworlder's session cannot be kept in a flow's state";
            return Err(refused(why.to_owned()));
        };
        let role = session.role();
        if session.agent.call.number != call.number {
            let why = "a session is kept only in the state of the flow call it is of";
            return Err(refused(format!("{role}: {why}")));
        }
        let (inner, carried) = {
            let state = lock(&session.state);
            if state.closed {
                return Err(refused(format!("{role}: the session to keep is over")));
            }
            if state.busy {
                let why = "a turn of the session to keep is under way";
                return Err(refused(format!("{role}: {why}")));
            }
            (state.inner.clone(), state.carry_on.clone())
        };
        let kept = match (inner, carried) {
            (Some(inner), _) => {
                let kept = inner.keep(&self.sessions()).await;
                kept.map_err(|why| match why.kind.as_str() {
                    "UnsupportedOperation" | "SessionError" => refused(format!("{role}: {why}")),
                    _ => why,
                })?
            }
            (None, Some(carried)) => carried,
            (None, None) => {
                let why = "the session to keep has taken no turn to carry on from";
                return Err(refused(format!("{role}: {why}")));
            }
        };
        Ok(Kept {
            harness: kept.harness,
            id: kept.id,
            at: kept.at,
            role: role.to_owned(),
        })
    }
}
