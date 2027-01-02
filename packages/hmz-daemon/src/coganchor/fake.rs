//! A double of the controller, for the tests of whatever reaches machines through it.
//!
//! One machine, kept in memory, which every target is: files that are read and written as an
//! anchor serves them, and commands that do what the test says. It remembers every call.
//!
//! ```text
//! let far = FakeController::new(|run| match run.argv[0].as_str() {
//!     "uname" => Does::ends(0, "Linux\n"),
//!     _ => Does::Echoes,
//! });
//! far.puts("/work/note", b"kept");
//! ```

use std::collections::{BTreeMap, HashMap, VecDeque};
use std::sync::{Arc, Mutex, Weak};

use async_trait::async_trait;
use serde_json::Value;
use tokio::sync::Semaphore;
use tokio_util::sync::CancellationToken;

use super::failure;
use super::fake_files::Files;
pub use super::fake_session::FakeSession;
use crate::seam::Failure;
use crate::seam::reach::{Answers, Asked, Controller, ControllerSession};
use crate::session::lock;

/// What is asked to run: by `exec.start`, `turns.start` or `flows.start`, as `method` says.
#[derive(Debug, Clone)]
pub struct Asks {
    pub method: String,
    pub argv: Vec<String>,
    /// Where on the machine itself, or "" where none was said.
    pub cwd: String,
    pub env: BTreeMap<String, String>,
    pub tty: bool,
}

/// What a command does.
#[derive(Debug, Clone)]
pub enum Does {
    /// Writes these and exits.
    Ends(i32, Vec<u8>, Vec<u8>),
    /// Writes back what it is typed until its input ends, or a signal ends it.
    Echoes,
    /// The same, but that it sees every signal through, except `SIGKILL`.
    Outlives,
    /// Writes each of these to the stream it is of, 1 or 2, one after the other and only while it
    /// is not held, and exits. A signal ends it amid them.
    Writes(Vec<(u8, Vec<u8>)>, i32),
    /// Writes this and exits, both once that is cancelled.
    Late(CancellationToken, i32, Vec<u8>),
    /// Cannot be started, by this `errno`.
    Fails(i32),
}

impl Does {
    pub fn ends(code: i32, stdout: &str) -> Self {
        Self::Ends(code, stdout.into(), Vec::new())
    }
}

type Script = Box<dyn Fn(&Asks) -> Does + Send + Sync>;

/// The controller, and the one machine it reaches.
pub struct FakeController {
    me: Weak<Self>,
    pub(super) script: Script,
    pub(super) files: Mutex<Files>,
    pub(super) calls: Mutex<Vec<(String, Value)>>,
    pub(super) failing: Mutex<HashMap<String, VecDeque<Failure>>>,
    pub(super) unfenced: Mutex<bool>,
    pub(super) untold: Mutex<bool>,
    pub(super) numbering: Mutex<Option<i32>>,
    pub(super) saying: Mutex<HashMap<String, Value>>,
    pub(super) keeping: Mutex<HashMap<String, Arc<Semaphore>>>,
    pub(super) answering: Mutex<HashMap<String, Arc<dyn Answers>>>,
    sessions: Mutex<Vec<Weak<FakeSession>>>,
    names: Mutex<u64>,
}

impl FakeController {
    /// One whose machine holds nothing but `/`, and whose commands do as the script says.
    pub fn new(script: impl Fn(&Asks) -> Does + Send + Sync + 'static) -> Arc<Self> {
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            script: Box::new(script),
            files: Mutex::default(),
            calls: Mutex::default(),
            failing: Mutex::default(),
            unfenced: Mutex::default(),
            untold: Mutex::default(),
            numbering: Mutex::default(),
            saying: Mutex::default(),
            keeping: Mutex::default(),
            answering: Mutex::default(),
            sessions: Mutex::default(),
            names: Mutex::default(),
        })
    }

    /// Puts a file on the machine, with the directories above it.
    pub fn puts(&self, path: &str, data: &[u8]) {
        lock(&self.files).puts(path, data);
    }

    /// Makes a directory on the machine, with those above it.
    pub fn makes(&self, path: &str) {
        lock(&self.files).makes(path);
    }

    /// What a file on the machine holds, or None for no file.
    pub fn holds(&self, path: &str) -> Option<Vec<u8>> {
        lock(&self.files).holds(path)
    }

    /// Every call made, by its method and what it was made with.
    pub fn calls(&self) -> Vec<(String, Value)> {
        lock(&self.calls).clone()
    }

    /// How many calls of a method were made.
    pub fn called(&self, method: &str) -> usize {
        lock(&self.calls)
            .iter()
            .filter(|one| one.0 == method)
            .count()
    }

    /// Fails the next call of a method there is no failure waiting for.
    pub fn fails(&self, method: &str, why: Failure) {
        let mut failing = lock(&self.failing);
        failing.entry(method.to_owned()).or_default().push_back(why);
    }

    /// Answers a method so from now on, and does nothing for it.
    pub fn says(&self, method: &str, answer: Value) {
        lock(&self.saying).insert(method.to_owned(), answer);
    }

    /// Puts no fence up from now on around a turn that is to have one, and says so.
    pub fn unfences(&self) {
        *lock(&self.unfenced) = true;
    }

    /// Says nothing from now on of what holds a turn elsewhere, as its machine does of one that
    /// failed first.
    pub fn leaves_untold(&self) {
        *lock(&self.untold) = true;
    }

    /// Says a pid from now on of a turn of this machine, as is so of one that was started: one
    /// that no process ever has.
    pub fn numbers(&self) {
        self.numbers_as(i32::MAX);
    }

    /// The same of a process there is.
    pub fn numbers_as(&self, pid: i32) {
        *lock(&self.numbering) = Some(pid);
    }

    /// Keeps the answers of a method to itself from now on, though what is asked is done: each is
    /// said for one permit that is added. Of `session.hello`, every session that is opened.
    pub fn keeps(&self, method: &str) -> Arc<Semaphore> {
        let kept = Arc::new(Semaphore::new(0));
        lock(&self.keeping).insert(method.to_owned(), kept.clone());
        kept
    }

    /// Ends every connection open, as the controller's end does: what ran is lost and its
    /// handles are gone, and the next call of a session is served over another.
    pub fn cuts(&self) {
        let mut sessions = lock(&self.sessions);
        sessions.retain(|one| one.strong_count() > 0);
        for session in sessions.iter().filter_map(Weak::upgrade) {
            session.cut();
        }
    }

    /// Sends a line back to a callbacks handle, as a worker (`flow`) or a turn's command does.
    pub async fn asks(
        &self,
        callbacks: &str,
        of: &str,
        kind: &str,
        line: &str,
    ) -> Result<Option<String>, Failure> {
        let answering = lock(&self.answering).get(callbacks).cloned();
        let answering = answering.ok_or_else(|| failure::unreadable("callbacks.call"))?;
        let asked = Asked {
            of: of.to_owned(),
            kind: kind.to_owned(),
            line: line.to_owned(),
            cancelled: CancellationToken::new(),
        };
        answering.answer(asked).await
    }

    pub(super) fn names(&self, kind: &str) -> String {
        let mut names = lock(&self.names);
        *names += 1;
        format!("{kind}-{names}")
    }
}

#[async_trait]
impl Controller for FakeController {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        let hello = "session.hello";
        lock(&self.calls).push((hello.to_owned(), Value::Null));
        let kept = lock(&self.keeping).get(hello).cloned();
        if let Some(kept) = kept {
            kept.acquire().await.expect("never closed").forget();
        }
        let far = self.me.upgrade().expect("held by whoever asks it");
        let session = Arc::new(FakeSession::of(far));
        lock(&self.sessions).push(Arc::downgrade(&session));
        Ok(session)
    }
}
