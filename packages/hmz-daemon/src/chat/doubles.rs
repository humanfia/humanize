//! Doubles of an assistant's conversation and of where it works, for the tests of a `!` command:
//! each does only what one is asked for.

use std::collections::BTreeSet;
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::harness::{Anchor, Kept, NativeCommand};
use async_trait::async_trait;
use serde_json::{Map, Value};

use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Answer, TurnRequest};
use crate::seam::env::{Command, Entry, EnvDriver, Hardware, Placement, Pty, Ran};
use crate::seam::fake::{FakeAgent, placed};
use crate::seam::money::{Usage, UsageSink};
use crate::session::lock;

fn unserved<T>() -> Result<T, Failure> {
    Err(Failure::new("EnvError", "This double does not do that."))
}

/// A conversation held to a fence, to nothing, or to what it cannot say.
pub struct Fenced(pub Result<Option<Map<String, Value>>, Failure>);

#[async_trait]
impl AgentSession for Fenced {
    fn id(&self) -> Option<String> {
        None
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }
    async fn turn(&self, _: TurnRequest, _: Arc<dyn UsageSink>) -> Result<Answer, Failure> {
        unserved()
    }
    async fn steer(&self, _: &str, _: bool) -> Result<(), Failure> {
        unserved()
    }
    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steer(text, true).await
    }
    async fn keep(&self, _: &Path) -> Result<Kept, Failure> {
        unserved()
    }
    async fn relocate(&self, _: Placement) -> Result<bool, Failure> {
        unserved()
    }
    fn placement(&self) -> Option<Placement> {
        None
    }
    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        Ok(Vec::new())
    }
    fn runs_at(&self) -> (String, String) {
        <(String, String)>::default()
    }
    fn set_to(&self) -> String {
        self.runs_at().0
    }
    fn forks(&self) -> bool {
        false
    }
    fn copies(&self, name: &str) -> Arc<dyn AgentDriver> {
        FakeAgent::serving(name, &[], Vec::new())
    }
    async fn fence(&self) -> Result<Option<Map<String, Value>>, Failure> {
        self.0.clone()
    }
    fn interrupt(&self) {}
    async fn rests(&self) {}
    async fn close(&self) {}
}

/// An environment of a driver, which remembers every script it ran, and how often it was closed.
pub struct Here {
    driver: &'static str,
    /// What reaches the machine it is on, where that is another.
    target: Option<&'static str>,
    ran: Mutex<Vec<String>>,
    closed: AtomicUsize,
}

impl Here {
    /// One of `<driver>`, or, on another machine, of `<driver>@<target>`.
    pub fn new(at: &'static str) -> Arc<Self> {
        let (driver, target) = match at.split_once('@') {
            Some((driver, target)) => (driver, Some(target)),
            None => (at, None),
        };
        let ran = Mutex::default();
        Arc::new(Self {
            driver,
            target,
            ran,
            closed: AtomicUsize::new(0),
        })
    }

    pub fn closed(&self) -> usize {
        self.closed.load(Ordering::SeqCst)
    }

    pub fn ran(&self) -> Vec<String> {
        lock(&self.ran).clone()
    }
}

#[async_trait]
impl EnvDriver for Here {
    fn driver(&self) -> &str {
        self.driver
    }
    fn provider(&self) -> &str {
        ""
    }
    fn workdir(&self) -> &str {
        "/work"
    }
    fn spelled(&self) -> String {
        format!("{}/work", self.driver)
    }
    fn capabilities(&self) -> BTreeSet<String> {
        BTreeSet::new()
    }
    fn hardware(&self) -> Hardware {
        Hardware::default()
    }
    fn available(&self) -> bool {
        true
    }
    fn placement(&self) -> Placement {
        let mut at = placed(self.workdir());
        at.wire.anchor = self.target.map(|target| Anchor {
            target: target.to_owned(),
            ..Anchor::default()
        });
        at
    }
    async fn exec(
        &self,
        command: Command,
        _: Option<Duration>,
        _: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        lock(&self.ran).push(match command {
            Command::Argv(argv) => argv.join(" "),
            Command::Script(script) => script,
        });
        Ok(Ran {
            status: 0,
            stdout: "here\n".to_owned(),
            stderr: String::new(),
        })
    }
    async fn read(&self, _: &str) -> Result<Vec<u8>, Failure> {
        unserved()
    }
    async fn write(&self, _: &str, _: &[u8]) -> Result<(), Failure> {
        unserved()
    }
    async fn list(&self, _: &str) -> Result<Vec<Entry>, Failure> {
        unserved()
    }
    async fn stat(&self, _: &str) -> Result<Entry, Failure> {
        unserved()
    }
    async fn mkdir(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn rename(&self, _: &str, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn remove(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn pty(&self, _: Option<Vec<String>>, _: u16, _: u16) -> Result<Arc<dyn Pty>, Failure> {
        unserved()
    }
    async fn subdir(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn worktree(
        &self,
        _: Option<&str>,
        _: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn temp_clone(&self, _: &str, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn destroy_temp_clone(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn scratch(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn destroy_scratch(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn snapshot(&self, _: Option<&str>) -> Result<String, Failure> {
        unserved()
    }
    async fn rewind(&self, _: &str, _: bool) -> Result<(), Failure> {
        unserved()
    }
    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        unserved()
    }
    async fn released(&self) {}
    async fn close(&self) {
        self.closed.fetch_add(1, Ordering::SeqCst);
    }
}
