//! What a program of a session is given beside what it is started with: somebody who answers what
//! it calls back, and who copies what its CLI keeps on another machine.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::answering::Answered;
use super::tailing::{self, Copies, Tail, Told};
use super::{Programs, Tasks, broken};
use crate::coganchor::turns::Taking;
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Profile};

/// How long the end of a program may still wait for the last copy once its turn was given up: well
/// under what the driver is given to answer that turn, which may wait for that end.
const LATE: Duration = Duration::from_secs(if cfg!(test) { 1 } else { 20 });
/// How often is looked whether the program's session has a turn in flight.
const LOOKING: Duration = Duration::from_millis(500);

/// What a program has of these until it has ended. One of no session has none.
#[derive(Default)]
pub(super) struct Attending {
    answered: Mutex<Option<Answered>>,
    tail: Mutex<Option<Arc<Tail>>>,
    /// The session, and what started the program for it.
    of: Option<(Weak<Programs>, String)>,
    ending: AtomicBool,
    ended: CancellationToken,
}

impl Attending {
    /// Whether what the program calls back is answered.
    pub fn answers(&self) -> bool {
        lock(&self.answered).is_some()
    }

    /// How many callbacks wait to be answered.
    pub fn waiting(&self) -> usize {
        lock(&self.answered).as_ref().map_or(0, Answered::waiting)
    }

    /// Answers nothing more, and has all there is copied, whether or not anybody waits: the program
    /// has ended. After that nothing of it is held.
    pub fn ending(self: &Arc<Self>, tasks: &Tasks) {
        if self.ending.swap(true, Ordering::SeqCst) {
            return;
        }
        // Closes its handle.
        drop(lock(&self.answered).take());
        let tail = lock(&self.tail).take();
        let Some(tail) = tail else {
            return self.ended.cancel();
        };
        let last = tail.leaves();
        let (me, ended) = (self.clone(), self.ended.clone().drop_guard());
        tasks.runs(async move {
            tail.ends(last).await;
            // With what was brought here, which may be much to be removed.
            let _ = tokio::task::spawn_blocking(move || drop(tail)).await;
            if let Some((programs, session)) = &me.of
                && let Some(programs) = programs.upgrade()
            {
                programs.lets_go(session);
            }
            drop(ended);
        });
    }

    /// The same, waited for to its end.
    pub async fn ends(self: &Arc<Self>, tasks: &Tasks) {
        self.ending(tasks);
        self.ended.cancelled().await;
    }

    /// Waits until the turn in flight is one that was given up a while ago, whose driver has not
    /// answered it yet: it may be waiting for the end of this program.
    pub async fn given_up(&self) {
        let turning = || {
            let (programs, session) = self.of.as_ref()?;
            let route = programs.upgrade()?.routes.finds(session)?;
            route.turning(session)
        };
        loop {
            if let Some(turn) = turning() {
                turn.over.cancelled().await;
                tokio::time::sleep(LATE).await;
                if turning().is_some_and(|one| one.turn_id == turn.turn_id) {
                    return;
                }
            }
            tokio::time::sleep(LOOKING).await;
        }
    }
}

impl Programs {
    /// Has a program that is about to be started answered and copied for as one of its session,
    /// `calls` being whether it has callbacks, and `is_cli` whether it may be the CLI. Refused where
    /// the settings of its project would have it act on another machine than the project's.
    pub(super) async fn attends(
        &self,
        session: &str,
        (calls, is_cli): (bool, bool),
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
        let mut attending = Attending {
            of: Some((self.me.clone(), session.to_owned())),
            ..Attending::default()
        };
        if calls {
            let answered = Answered::of(session.to_owned(), self.routes.clone(), controller);
            let answered = answered.await.map_err(broken)?;
            let offers = route.offers();
            let preloads = profile.preloads.clone().filter(|one| !one.is_empty());
            taking.callbacks = Some(answered.handle().to_owned());
            taking.clis = offers.clis;
            // Where nobody listens, the runtime is as it always is.
            taking.preload = preloads.filter(|_| offers.gated);
            attending.answered = Mutex::new(Some(answered));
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
            if is_cli {
                copies.settles().await;
            }
            let tail = Tail::of(copies, controller.clone(), afar, told, is_cli);
            attending.tail = Mutex::new(Some(tail));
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

    /// Lets go of what copied the conversations of a session that is closed, once none of its
    /// programs is left.
    fn lets_go(&self, session: &str) {
        let mut state = lock(&self.state);
        let copies = state.copies.get(session);
        if copies.is_some_and(|one| one.is_idle()) && self.routes.finds(session).is_none() {
            state.copies.remove(session);
        }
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
        let tail = Tail::of(Copies::of(of), session, afar, Some(told), true);
        tail.ends(tail.leaves()).await;
        let has = |name: &str| fs::read_to_string(kept.join("a").join(name)).ok();
        assert_eq!(has("c/log.jsonl").as_deref(), Some("one\ntwo"));
        assert_eq!(has("c/meta.json").as_deref(), Some("{}"));
        assert_eq!(has("d/log.jsonl"), None);
    }

    /// REQ-DAEMON-105: a database brought back by a CLI whose home is moved has nothing beside it of
    /// the one that was here before, whoever puts it there.
    #[tokio::test]
    async fn req_daemon_105_what_is_brought_back_has_nothing_of_an_older_beside_it() {
        for within in ["", "in"] {
            let at = tempfile::tempdir().unwrap();
            let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
            let of = profile(within);
            let brings = tailing::brings(&of, &told, &kept);
            let into = Path::new(brings[0].split_once('=').unwrap().1).join(within);
            fs::create_dir_all(kept.join("a/c")).unwrap();
            fs::create_dir_all(into.join("a/c")).unwrap();
            for name in ["meta.json", "meta.json-wal"] {
                fs::write(kept.join("a/c").join(name), "old").unwrap();
            }
            std::thread::sleep(Duration::from_millis(50));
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
            let tail = Tail::of(Copies::of(of), session, afar, Some(told), true);
            std::thread::sleep(Duration::from_millis(50));
            fs::write(into.join("a/c/meta.json"), "new").unwrap();
            tail.ends(tail.leaves()).await;
            let has = |name: &str| fs::read_to_string(kept.join("a/c").join(name)).ok();
            assert_eq!(has("meta.json").as_deref(), Some("new"), "{within}");
            assert_eq!(has("meta.json-wal"), None, "{within}");
        }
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
