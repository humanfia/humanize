//! What a program of a session is given beside what it is started with: somebody who answers what
//! it calls back, and who copies what its CLI keeps on another machine.

use std::sync::Arc;

use serde_json::{Value, json};

use super::answering::Answered;
use super::tailing::{self, Copies, Tail, Told};
use super::{Programs, broken};
use crate::coganchor::turns::Taking;
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Profile};

/// What a program has of these, which goes with it. One of no session has none.
#[derive(Default)]
pub(super) struct Attending {
    pub answered: Option<Answered>,
    pub tail: Option<Arc<Tail>>,
}

impl Attending {
    /// Answers nothing more, and copies all there is: the program has ended.
    pub async fn ends(&self) {
        if let Some(answered) = &self.answered {
            answered.ends();
        }
        if let Some(tail) = &self.tail {
            tail.ends().await;
        }
    }
}

impl Programs {
    /// Has a program that is about to be started answered and copied for as one of its session,
    /// `calls` being whether it has callbacks. Refused where the settings of its project would have
    /// it act on another machine than the project's.
    pub(super) async fn attends(
        &self,
        session: &str,
        calls: bool,
        profile: &Arc<Profile>,
        taking: &mut Taking,
    ) -> Result<Attending, Fault> {
        let none = || ErrorKind::NotFound.fault(format!("There is no session {session}."));
        let route = self.routes.finds(session).ok_or_else(none)?;
        route.crosses().await.map_err(|why| {
            let kind = ErrorKind::ALL
                .into_iter()
                .find(|one| one.as_str() == why.kind);
            kind.copied()
                .unwrap_or(ErrorKind::HarnessUnrecoverable)
                .fault(why.message)
        })?;
        let controller = self.session().await?;
        let mut attending = Attending::default();
        if calls {
            let answered = Answered::of(session.to_owned(), self.routes.clone(), controller);
            let answered = answered.await.map_err(broken)?;
            let offers = route.offers();
            let preloads = profile.preloads.clone().filter(|one| !one.is_empty());
            taking.callbacks = Some(answered.handle().to_owned());
            taking.clis = offers.clis;
            // Where nobody listens, the runtime is as it always is.
            taking.preload = preloads.filter(|_| offers.gated);
            attending.answered = Some(answered);
        }
        if let Some(afar) = route.afar().filter(|_| !profile.logs.is_empty()) {
            let told = moves(profile, taking).then(Told::made);
            let told = told.transpose().map_err(|why| {
                let why = format!("Nothing can be told where its home is moved to: {why:#}");
                ErrorKind::HarnessUnrecoverable.fault(why)
            })?;
            if let Some(told) = &told {
                let at = told.at().to_string_lossy().into_owned();
                taking.cog.insert("tell".to_owned(), at.into());
                let brings = taking.cog.entry("bring").or_insert_with(|| json!([]));
                if let Value::Array(brings) = brings {
                    let more = tailing::brings(profile, &afar.kept).into_iter();
                    brings.extend(more.map(Value::from));
                }
            }
            let copies = self.copies(session, profile);
            attending.tail = Some(Tail::of(copies, controller.clone(), told));
        }
        Ok(attending)
    }

    /// What copies the conversations of a session, the same for all its programs.
    fn copies(&self, session: &str, profile: &Arc<Profile>) -> Arc<Copies> {
        let mut state = lock(&self.state);
        state
            .copies
            .retain(|one, _| self.routes.finds(one).is_some());
        let made = || Copies::of(session.to_owned(), self.routes.clone(), profile.clone());
        let copies = state.copies.entry(session.to_owned());
        copies.or_insert_with(made).clone()
    }

    /// Whether a session's CLI has ended before it was known what conversation to copy.
    pub fn is_behind(&self, session: &str) -> bool {
        let state = lock(&self.state);
        state.copies.get(session).is_some_and(|one| one.is_behind())
    }

    /// Copies that conversation, which was named only now.
    pub async fn catches_up(&self, session: &str) {
        let copies = lock(&self.state).copies.get(session).cloned();
        if let (Some(copies), Some(controller)) = (copies, self.session.get()) {
            copies.catches_up(controller).await;
        }
    }
}

/// Whether an account moves the home of its CLI over there into a directory of the turn's own.
fn moves(profile: &Profile, taking: &Taking) -> bool {
    let projects = taking.cog.get("project").and_then(Value::as_array);
    let mut projects = projects.into_iter().flatten();
    taking.cog.get("native") == Some(&json!(true))
        && !profile.home_var.is_empty()
        && projects.any(|one| {
            let said = one.as_str().and_then(|one| one.split_once('='));
            said.is_some_and(|(name, _)| name == profile.home_var)
        })
}
