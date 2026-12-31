//! What a program of a session is given beside what it is started with: somebody who answers what
//! it calls back, and who copies what its CLI keeps on another machine.

use std::sync::Arc;

use serde_json::{Value, json};
use tokio::sync::OnceCell;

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
    ended: OnceCell<()>,
}

impl Attending {
    /// Answers nothing more, and copies all there is: the program has ended. Whoever is told of
    /// that after it waits for the same.
    pub async fn ends(&self) {
        let ends = async || {
            if let Some(answered) = &self.answered {
                answered.ends();
            }
            if let Some(tail) = &self.tail {
                tail.ends().await;
            }
        };
        self.ended.get_or_init(ends).await;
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
            let kind = ErrorKind::ALL.iter().find(|one| one.as_str() == why.kind);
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
                    let more = tailing::brings(profile, told, &afar.kept).into_iter();
                    brings.extend(more.map(Value::from));
                }
            }
            let copies = self.copies(session, profile);
            attending.tail = Some(Tail::of(copies, controller.clone(), afar, told));
        }
        Ok(attending)
    }

    /// What copies the conversations of a session, the same for all its programs.
    fn copies(&self, session: &str, profile: &Arc<Profile>) -> Arc<Copies> {
        let mut state = lock(&self.state);
        state
            .copies
            .retain(|one, _| self.routes.finds(one).is_some());
        let made = || Copies::of(profile.clone());
        let copies = state.copies.entry(session.to_owned());
        copies.or_insert_with(made).clone()
    }

    /// Takes in what a session's CLI said its conversation is called, and says whether that CLI
    /// has ended by now, so that it is yet to be copied.
    pub fn names(&self, session: &str, conversation: &str) -> bool {
        let state = lock(&self.state);
        state.copies.get(session).is_some_and(|copies| {
            copies.names(conversation);
            copies.is_behind()
        })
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

/// Does all that to a program of a session of such a route.
#[cfg(test)]
pub(in crate::harness) async fn attended(
    route: &Arc<dyn crate::harness::process::Route>,
    profile: &Arc<Profile>,
    taking: &mut Taking,
) -> Result<(), Fault> {
    use crate::coganchor::fake::{Does, FakeController};
    use crate::wire::blob::Blobs;
    let routes = Arc::<crate::harness::process::Routes>::default();
    routes.holds("s", Arc::downgrade(route));
    let far = FakeController::new(|_| Does::Echoes);
    let programs = Programs::new(Some(far), Arc::new(Blobs::new(1 << 20)), routes);
    programs.attends("s", true, profile, taking).await.map(drop)
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::path::Path;

    use super::*;
    use crate::harness::process::Afar;

    fn profile(home_in: &str) -> Arc<Profile> {
        let profile = json!({
            "name": "x", "aliases": ["x"], "home_var": "X_HOME", "home_dir": ".x",
            "home_in": home_in, "efforts": [],
            "logs": ["a/{ident}/log.jsonl", "a/{ident}/meta.json"],
        });
        Arc::new(serde_json::from_value(profile).unwrap())
    }

    /// REQ-DAEMON-105: what a CLI keeps in a home that goes with its turn is brought back as that
    /// ends, to where the CLI's own home lays it out, and nothing else that came with it.
    #[tokio::test]
    async fn req_daemon_105_what_a_moved_home_kept_is_brought_back() {
        let at = tempfile::tempdir().unwrap();
        let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
        assert_eq!(
            tailing::brings(&profile(""), &told, &kept),
            [format!("X_HOME/a={}", kept.display())]
        );
        let of = profile("in");
        let brings = tailing::brings(&of, &told, &kept);
        let (named, into) = brings[0].split_once('=').unwrap();
        assert_eq!(named, "X_HOME/in/a");
        // As the controller unpacks it.
        let brought = Path::new(into).join("in/a");
        for (name, text) in [
            ("c/log.jsonl", "one\ntwo"),
            ("c/meta.json", "{}"),
            ("d/log.jsonl", ""),
        ] {
            let to = brought.join(name);
            fs::create_dir_all(to.parent().unwrap()).unwrap();
            fs::write(to, text).unwrap();
        }
        let far = crate::coganchor::fake::FakeController::new(|_| {
            crate::coganchor::fake::Does::ends(0, "")
        });
        let session = crate::seam::reach::Controller::open(&*far).await.unwrap();
        let afar = Afar {
            target: "ssh://box".to_owned(),
            home: "/home/x".to_owned(),
            kept: kept.clone(),
            conversation: Some("c".to_owned()),
        };
        Tail::of(Copies::of(of), session, afar, Some(told))
            .ends()
            .await;
        let has = |name: &str| fs::read_to_string(kept.join("a").join(name)).ok();
        assert_eq!(has("c/log.jsonl").as_deref(), Some("one\ntwo"));
        assert_eq!(has("c/meta.json").as_deref(), Some("{}"));
        assert_eq!(has("d/log.jsonl"), None);
    }

    /// Only an account that names the CLI's own home moves it, and only over there.
    #[test]
    fn a_home_is_moved_where_an_account_names_it() {
        let moved = |cog: Value| {
            let cog = cog.as_object().unwrap().clone();
            moves(
                &profile(""),
                &Taking {
                    cog,
                    ..Taking::default()
                },
            )
        };
        assert!(moved(
            json!({"native": true, "project": ["A=/b", "X_HOME=/a"]})
        ));
        assert!(!moved(json!({"native": true, "project": ["X_HOMES=/a"]})));
        assert!(!moved(json!({"project": ["X_HOME=/a"]})));
        assert!(!moved(json!({"native": true})));
    }
}
