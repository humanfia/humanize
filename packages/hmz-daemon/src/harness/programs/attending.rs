//! What a program of a session is given beside what it is started with: somebody who answers what
//! it calls back, and who copies what its CLI keeps on another machine.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::answering::Answered;
use super::tailing::{self, Copies, LAST, Tail, Told};
use super::{Programs, Tasks, broken};
use crate::coganchor::turns::Taking;
use crate::harness::process::Route;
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
    of: Option<Of>,
    ending: AtomicBool,
    ended: CancellationToken,
}

/// The session of a program, and what started that for it.
#[derive(Clone)]
struct Of {
    programs: Weak<Programs>,
    session: String,
}

impl Of {
    fn route(&self) -> Option<Arc<dyn Route>> {
        self.programs.upgrade()?.routes.finds(&self.session)
    }

    /// Whether this is the turn in flight.
    fn is_turning(&self, turn: &str) -> bool {
        let turning = self.route().and_then(|one| one.turning(&self.session));
        turning.is_some_and(|one| one.turn_id == turn)
    }

    /// Waits until a turn is given up, and answers which that is.
    async fn gives_up(&self) -> String {
        loop {
            if let Some(turn) = self.route().and_then(|one| one.turning(&self.session)) {
                turn.over.cancelled().await;
                // One that was answered is in flight no more.
                if self.is_turning(&turn.turn_id) {
                    return turn.turn_id;
                }
            }
            tokio::time::sleep(LOOKING).await;
        }
    }

    /// Waits until nobody has waited for a last copy for as long as it may go on then: its session
    /// is closed, or its turn was given up.
    async fn lapses(self) {
        let closed = async {
            while self.route().is_some() {
                tokio::time::sleep(LOOKING).await;
            }
        };
        tokio::select! {
            () = closed => {}
            _ = self.gives_up() => {}
        }
        tokio::time::sleep(LAST).await;
    }

    /// Lets go of what is held for the session, where that is closed.
    fn lets_go(&self) {
        if let Some(programs) = self.programs.upgrade() {
            programs.lets_go(&self.session);
        }
    }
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
            match me.of.clone() {
                Some(of) => tail.ends(last, of.lapses()).await,
                None => tail.ends(last, std::future::pending()).await,
            }
            // With what was brought here, which may be much to be removed.
            let _ = tokio::task::spawn_blocking(move || drop(tail)).await;
            if let Some(of) = &me.of {
                of.lets_go();
            }
            drop(ended);
        });
    }

    /// Is of no program, as the one it was made for was not started: what the CLI before that kept
    /// is copied after all, where that was stopped for this one.
    pub fn unstarted(self, tasks: &Tasks) {
        let tail = lock(&self.tail).take();
        if let (Some(tail), Some(of)) = (tail, self.of)
            && tail.is_for_nothing()
        {
            tasks.runs(async move {
                tail.makes_up(of.clone().lapses()).await;
                of.lets_go();
            });
        }
    }

    /// The same, waited for to its end.
    pub async fn ends(self: &Arc<Self>, tasks: &Tasks) {
        self.ending(tasks);
        self.ended.cancelled().await;
    }

    /// Waits until the turn in flight is one that was given up a while ago, whose driver has not
    /// answered it yet: it may be waiting for the end of this program.
    pub async fn given_up(&self) {
        let Some(of) = &self.of else {
            return std::future::pending().await;
        };
        loop {
            let turn = of.gives_up().await;
            tokio::time::sleep(LATE).await;
            if of.is_turning(&turn) {
                return;
            }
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
            of: Some(self.of_session(session)),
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
                    let more = tailing::brings(profile, told).into_iter();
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

    fn of_session(&self, session: &str) -> Of {
        Of {
            programs: self.me.clone(),
            session: session.to_owned(),
        }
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
            let lapses = self.of_session(session).lapses();
            copies.catches_up(controller, lapses).await;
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

    fn afar(kept: &Path) -> Afar {
        Afar {
            target: "ssh://box".to_owned(),
            home: "/home/x".to_owned(),
            kept: kept.to_owned(),
            conversation: Some("c".to_owned()),
        }
    }

    async fn tail(of: &Arc<Profile>, kept: &Path, told: Option<Told>) -> Arc<Tail> {
        let far = crate::coganchor::fake::FakeController::new(|_| {
            crate::coganchor::fake::Does::ends(0, "")
        });
        let session = crate::seam::reach::Controller::open(&*far).await.unwrap();
        Tail::of(Copies::of(of.clone()), session, afar(kept), told, true)
    }

    /// What a CLI keeps in a home that goes with its turn is brought back as that
    /// ends, to where the CLI's own home lays it out, and nothing else that came with it.
    #[tokio::test]
    async fn what_a_moved_home_kept_is_brought_back() {
        let at = tempfile::tempdir().unwrap();
        let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
        let into = told.at().join("brought");
        assert_eq!(
            tailing::brings(&profile(""), &told),
            [format!("X_HOME/a={}", into.display())]
        );
        let of = profile("in");
        let brings = tailing::brings(&of, &told);
        let (named, into) = brings[0].split_once('=').unwrap();
        assert_eq!(named, "X_HOME/in/a");
        // As the controller unpacks it.
        let brought = Path::new(into).join("in/a");
        for (name, text) in [
            ("c/log.jsonl", "one\ntwo"),
            ("c/meta.json", "{}"),
            ("d/log.jsonl", "of an agent it had"),
            ("../auth.json", "secret"),
        ] {
            let to = brought.join(name);
            fs::create_dir_all(to.parent().unwrap()).unwrap();
            fs::write(to, text).unwrap();
        }
        let tail = tail(&of, &kept, Some(told)).await;
        tail.ends(tail.leaves(), std::future::pending()).await;
        let has = |name: &str| fs::read_to_string(kept.join("a").join(name)).ok();
        assert_eq!(has("c/log.jsonl").as_deref(), Some("one\ntwo"));
        assert_eq!(has("c/meta.json").as_deref(), Some("{}"));
        assert_eq!(has("d/log.jsonl").as_deref(), Some("of an agent it had"));
        assert_eq!(has("../auth.json"), None);
    }

    /// Where an account moves the home of a CLI, its conversation is copied as it runs from each
    /// home its turns say they were given, and from no other: nothing is asked of the machine
    /// before one is said.
    #[tokio::test]
    async fn each_home_that_is_told_of_is_followed_and_no_other() {
        let at = tempfile::tempdir().unwrap();
        let text = |name: &str| at.path().join(name).to_str().unwrap().to_owned();
        for name in ["first/in/a/c", "second/in/a/c", "third/in/a/c"] {
            fs::create_dir_all(at.path().join(name)).unwrap();
        }
        // What a turn put a link in place of is not followed.
        std::os::unix::fs::symlink(text("third"), text("linked")).unwrap();
        fs::write(text("first/in/a/c/log.jsonl"), "one\n").unwrap();
        fs::write(text("second/in/a/c/more.jsonl"), "{}\n").unwrap();
        for name in ["log", "linked"] {
            let at = text(&format!("third/in/a/c/{name}.jsonl"));
            fs::write(at, "nobody told of it\n").unwrap();
        }
        let asked = Arc::<Mutex<Vec<Vec<String>>>>::default();
        let asks = asked.clone();
        let far = crate::coganchor::fake::FakeController::new(move |one| {
            lock(&asks).push(one.argv.clone());
            let ran = std::process::Command::new(&one.argv[0])
                .args(&one.argv[1..])
                .output();
            let ran = ran.unwrap();
            let code = ran.status.code().unwrap_or(-1);
            crate::coganchor::fake::Does::Ends(code, ran.stdout, ran.stderr)
        });
        let mut of = (*profile("in")).clone();
        let more = ["a/{ident}/more.jsonl", "a/{ident}/linked.jsonl"];
        of.logs.extend(more.map(str::to_owned));
        let tails = async |told: Told, kept: &Path| {
            let session = crate::seam::reach::Controller::open(&*far).await.unwrap();
            let copies = Copies::of(Arc::new(of.clone()));
            Tail::of(copies, session, afar(kept), Some(told), true)
        };
        let kept = at.path().join("none");
        let tail = tails(Told::at_all(at.path().join("unsaid")), &kept).await;
        tail.ends(tail.leaves(), std::future::pending()).await;
        assert!(lock(&asked).is_empty() && !kept.exists());

        let kept = at.path().join("kept");
        let told = Told::at_all(at.path().join("told"));
        for (turn, home) in [("1", "first"), ("2", "linked"), ("3", "second")] {
            let said = format!("OTHER={}\nX_HOME={}\n", text("third"), text(home));
            fs::write(told.at().join(turn), said).unwrap();
        }
        let tail = tails(told, &kept).await;
        let has = |name: &str| fs::read_to_string(kept.join("a/c").join(name)).ok();
        let since = std::time::Instant::now();
        while has("log.jsonl").is_none() || has("more.jsonl").is_none() {
            assert!(
                since.elapsed() < Duration::from_secs(20),
                "it was not followed"
            );
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        tail.ends(tail.leaves(), std::future::pending()).await;
        assert_eq!(has("log.jsonl").as_deref(), Some("one\n"));
        assert_eq!(has("more.jsonl").as_deref(), Some("{}\n"));
        assert_eq!(has("linked.jsonl"), None);
        let homes = [text("first"), text("linked"), text("second")];
        for one in &*lock(&asked) {
            assert!(homes.iter().any(|home| one.contains(home)), "{one:?}");
        }
    }

    /// The databases other CLIs work in, in the same directory of a run, are let be
    /// with all that is beside them, as the home of one that ends is brought back.
    #[tokio::test]
    async fn what_is_brought_back_is_in_no_other_ones_way() {
        for within in ["", "in"] {
            let at = tempfile::tempdir().unwrap();
            let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
            let of = profile(within);
            let brings = tailing::brings(&of, &told);
            let into = Path::new(brings[0].split_once('=').unwrap().1).join(within);
            let live = ["db", "db-shm", "db-wal", "db-journal"];
            fs::create_dir_all(kept.join("a/live")).unwrap();
            fs::create_dir_all(into.join("a/live")).unwrap();
            fs::create_dir_all(into.join("a/c")).unwrap();
            for name in live {
                fs::write(kept.join("a/live").join(name), "SQLite format 3\0").unwrap();
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
            let tail = tail(&of, &kept, Some(told)).await;
            tokio::time::sleep(Duration::from_millis(50)).await;
            fs::write(kept.join("a/live/db"), "SQLite format 3\0live").unwrap();
            fs::write(into.join("a/live/db"), "SQLite format 3\0other").unwrap();
            fs::write(into.join("a/c/log.jsonl"), "own").unwrap();
            tail.ends(tail.leaves(), std::future::pending()).await;
            let has = |name: &str| fs::read_to_string(kept.join("a").join(name)).ok();
            assert_eq!(has("c/log.jsonl").as_deref(), Some("own"), "{within}");
            assert_eq!(has("live/db").as_deref(), Some("SQLite format 3\0live"));
            for name in &live[1..] {
                assert!(has(&format!("live/{name}")).is_some(), "{within} {name}");
            }
        }
    }

    /// What is brought back is not kept twice, so that each file needs room for
    /// itself alone, and what does not fit is said and leaves the others be.
    #[tokio::test]
    async fn what_is_brought_back_makes_room_for_what_comes_after_it() {
        let at = tempfile::tempdir().unwrap();
        let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
        let of = profile("");
        let into = told.at().join("brought/a");
        for (name, long) in [("c", 60), ("d", 60), ("e", 200)] {
            fs::create_dir_all(into.join(name)).unwrap();
            fs::write(into.join(name).join("db"), vec![1; long]).unwrap();
        }
        fs::write(into.join("c/db-wal"), "beside").unwrap();
        let on = uuid::Uuid::new_v4().as_u64_pair().0;
        lock(&super::super::FREE).insert(kept.clone(), (on, 100));
        let tail = tail(&of, &kept, Some(told)).await;
        tail.ends(tail.leaves(), std::future::pending()).await;
        for name in ["c/db", "c/db-wal", "d/db"] {
            assert!(kept.join("a").join(name).exists(), "{name}");
            assert!(!into.join(name).exists(), "{name}");
        }
        assert!(!kept.join("a/e/db").exists());
        let said = lock(&super::super::SAYS);
        let mut said = said.iter().filter(|one| one.0 == kept);
        assert!(said.any(|one| one.1.contains("200 bytes")));
    }

    /// A last copy that was stopped for a CLI that is not started, and cannot be made
    /// again as the home it was of is gone, is said not to have been made.
    #[tokio::test]
    async fn a_copy_stopped_for_nothing_is_said() {
        let at = tempfile::tempdir().unwrap();
        let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
        let of = profile("");
        let far = crate::coganchor::fake::FakeController::new(|_| {
            crate::coganchor::fake::Does::ends(0, "")
        });
        let session = crate::seam::reach::Controller::open(&*far).await.unwrap();
        let copies = Copies::of(of);
        let told = Some(told);
        let first = Tail::of(copies.clone(), session.clone(), afar(&kept), told, true);
        let last = first.leaves();
        let next = Tail::of(copies, session, afar(&kept), None, true);
        assert!(next.is_for_nothing());
        next.makes_up(std::future::pending()).await;
        let said = lock(&super::super::SAYS).iter().any(|one| one.0 == kept);
        assert!(said);
        drop(last);
    }

    /// A database brought back by a CLI whose home is moved has nothing beside it of
    /// the one that was here before, whoever puts it there.
    #[tokio::test]
    async fn what_is_brought_back_has_nothing_of_an_older_beside_it() {
        for within in ["", "in"] {
            let at = tempfile::tempdir().unwrap();
            let (told, kept) = (Told::at_all(at.path().join("told")), at.path().join("kept"));
            let of = profile(within);
            let brings = tailing::brings(&of, &told);
            let into = Path::new(brings[0].split_once('=').unwrap().1).join(within);
            fs::create_dir_all(kept.join("a/c")).unwrap();
            fs::create_dir_all(into.join("a/c")).unwrap();
            for name in ["meta.json", "meta.json-wal"] {
                fs::write(kept.join("a/c").join(name), "old").unwrap();
            }
            std::thread::sleep(Duration::from_millis(50));
            let tail = tail(&of, &kept, Some(told)).await;
            std::thread::sleep(Duration::from_millis(50));
            fs::write(into.join("a/c/meta.json"), "new").unwrap();
            tail.ends(tail.leaves(), std::future::pending()).await;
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
