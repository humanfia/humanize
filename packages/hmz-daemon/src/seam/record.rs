//! What a run writes down as it happens: an epic, or a chat.

use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{Map, Value};

use super::failure::Failure;
use super::money::Cap;

/// How a record that ends says it ended.
#[derive(Debug, Clone, PartialEq)]
pub enum Ending {
    Done,
    Stopped,
    /// Stopped by what it was allowed to spend: with the error that says which limit.
    Exceeded(String),
    /// With what the epic says of why.
    Failed(String),
}

/// One session, as its line in a record says it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct SessionLine {
    /// The agent's own name, not the role it fills.
    pub agent: String,
    pub backend: String,
    /// The account its turns run as, or "" for this machine's own.
    pub provider: String,
    pub ident: String,
    /// The conversation it was forked from, or "".
    pub parent: String,
    /// The directory it is kept under, or None for the record's own directory for its CLI.
    pub kept: Option<PathBuf>,
    /// Where its harness ran, for work on another machine, or "".
    pub harness: String,
    /// What holds it to its permission: a `Holder` of `protocol/harnessdriver`.
    pub holder: Option<Value>,
}

/// One epic's or chat's record, held by this process until it ends.
pub trait Record: Send + Sync {
    /// The directory it is kept in, whose name is the epic's or the chat's.
    fn path(&self) -> &Path;

    /// The file its lines are written to: the epic's or the chat's own, or a called flow's. Its
    /// directory where they are written nowhere.
    fn file(&self) -> PathBuf {
        self.path().to_owned()
    }

    /// Appends one line. `said` follows `event` and `at` in the order given.
    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()>;

    /// Appends one line that lasts a crash of the machine.
    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()>;

    /// Writes down a session its CLI has just named.
    fn session(&self, line: &SessionLine) -> io::Result<()>;

    /// Writes down that something else now holds a session.
    fn held(&self, line: &SessionLine) -> io::Result<()>;

    /// The record of a flow this one called, kept beside it.
    /// `files`: of a flow named by a path, the digest of its files as this call found them.
    fn called(
        &self,
        flow: &str,
        task: &str,
        resumable: bool,
        files: Option<&str>,
    ) -> io::Result<Arc<dyn Record>>;

    /// Writes how it ended and lets go of it. Once: again, it does nothing.
    fn end(&self, how: Ending) -> io::Result<()>;
}

/// What a chat's record begins with.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct ChatBegins {
    pub task: String,
    pub workspace: PathBuf,
    /// The assistant, as a record says an agent: role, spec, name, backend, provider, model...
    pub agent: Value,
    pub backup: Vec<String>,
    pub ai: bool,
    pub prefer: Option<String>,
    pub permission: Option<String>,
    pub workdir: String,
    pub env: String,
}

/// What an epic's record begins with, in the order its `began` says it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct EpicBegins {
    pub flow: String,
    pub task: String,
    pub workspace: PathBuf,
    pub git_ref: String,
    pub attempt: String,
    pub agents: Vec<Value>,
    pub envs: Vec<String>,
    /// Where each environment was put, where that is not as it was given.
    pub used: Option<Vec<String>>,
    pub params: Value,
    pub budget: Option<Value>,
    pub resumable: bool,
    pub profile_flow: bool,
    pub profile_environment: bool,
    pub backup: Vec<String>,
    pub ai: bool,
    /// The epic this one picks up, whose journal and spending it goes on from.
    pub resumes: Option<PathBuf>,
    /// What it may spend over the line of that one, looked at again as it is picked up.
    pub cap: Cap,
    /// The commit of each repository it fetched a flow of: `repository`, `version` and `commit`.
    pub commits: Vec<Value>,
    /// Of a flow named by a path: the digest of its files as the epic found them.
    pub files: Option<String>,
}

/// Where records are made.
pub trait Records: Send + Sync {
    /// Makes a new chat's record.
    fn chat(&self, begins: ChatBegins) -> Result<Arc<dyn Record>, Failure>;
    /// Goes on in a chat's record: refused 409 where another process holds it.
    fn reopen(&self, chat: &Path, task: &str) -> Result<Arc<dyn Record>, Failure>;
    /// Makes a new epic's record: refused where what it picks up cannot be picked up, or
    /// leaves nothing of its cost limit, and sets what is left of that.
    fn epic(&self, begins: EpicBegins) -> Result<Arc<dyn Record>, Failure>;
}
