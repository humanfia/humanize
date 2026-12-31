//! One working directory on one machine, which flows, chats and the desk all work in.

use std::collections::BTreeSet;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::harness;
use async_trait::async_trait;

use super::failure::Failure;

/// Where an agent's turn works, which is all an environment tells an agent.
#[derive(Debug, Clone, PartialEq)]
pub struct Placement {
    /// What a harness driver is told of it.
    pub wire: harness::Placement,
    /// The environment as `-e` spells one, or "" for a directory of this machine.
    pub env: String,
    /// The machine itself, where it is known: its id, and the user there.
    pub machine: Option<(String, u32)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EntryKind {
    File,
    Dir,
    Link,
    Other,
}

impl EntryKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::File => "file",
            Self::Dir => "dir",
            Self::Link => "link",
            Self::Other => "other",
        }
    }
}

/// One path as it is, a link not followed.
#[derive(Debug, Clone, PartialEq)]
pub struct Entry {
    pub name: String,
    pub kind: EntryKind,
    pub size: u64,
    /// Seconds since the epoch.
    pub mtime: f64,
    /// Where a link points.
    pub target: Option<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Ran {
    pub status: i32,
    pub stdout: String,
    pub stderr: String,
}

/// What is run: a program, or a script of bash's.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Command {
    Argv(Vec<String>),
    Script(String),
}

/// What a machine has. 0 for what is not known.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Hardware {
    pub cpus: u32,
    pub memory: u64,
    pub gpus: u32,
    /// Of the smallest GPU, in bytes.
    pub gpu_memory: u64,
}

/// A program on a terminal of its own.
#[async_trait]
pub trait Pty: Send + Sync {
    /// What it wrote next, as soon as there is any; nothing once it has ended and all is read.
    async fn read(&self) -> Vec<u8>;
    /// Types at it. Dropped once it has ended.
    async fn write(&self, data: &[u8]);
    async fn resize(&self, cols: u16, rows: u16);
    /// Its exit status once it ends, 128 + N for one killed by signal N.
    async fn wait(&self) -> i32;
    /// Kills it and everything on its terminal.
    async fn kill(&self);
}

/// One working directory on one machine.
///
/// Paths are taken from the working directory. What is held beneath the workspace is a relative
/// path of [`read`](Self::read), [`write`](Self::write) and [`subdir`](Self::subdir): one that
/// leads out of it as it is used, through a link too, is refused with `EnvPermissionDenied`, and
/// for `subdir` one that is written to lead out with `ValueError`. Nothing else is: not an absolute
/// or a `~/...` path, nor any path of `list`, `stat`, `mkdir`, `rename` and `remove`, whose caller
/// confines them where they are to be. Failures are those of `hmz.flows`' `EnvError`, by name.
#[async_trait]
pub trait EnvDriver: Send + Sync {
    /// The driver's id: `local`, `ssh`, `docker` and so on.
    fn driver(&self) -> &str;
    /// Which of its machines, or "" for this one.
    fn provider(&self) -> &str;
    /// Absolute, or `~/...` under the home of whoever is signed in there.
    fn workdir(&self) -> &str;
    /// The environment as `-e` spells one.
    fn spelled(&self) -> String;
    /// The environment mixins it serves, by the names of `hmz.flows`.
    fn capabilities(&self) -> BTreeSet<String>;
    fn hardware(&self) -> Hardware;
    /// The same without its GPUs, which may be long to learn of: what is said of them is nothing.
    fn hardware_but_gpus(&self) -> Hardware {
        self.hardware()
    }
    /// Whether the machine was reachable and the directory there, as last seen.
    fn available(&self) -> bool;
    fn placement(&self) -> Placement;

    /// Runs something in the working directory; `EnvCommandTimeout` where it outlasts `limit`,
    /// which kills it. A variable of `env` that is None is unset.
    async fn exec(
        &self,
        command: Command,
        limit: Option<Duration>,
        env: &[(String, Option<String>)],
    ) -> Result<Ran, Failure>;

    async fn read(&self, path: &str) -> Result<Vec<u8>, Failure>;
    /// Writes a file whole, making the directories above it.
    async fn write(&self, path: &str, data: &[u8]) -> Result<(), Failure>;
    /// What a directory holds, directories first and then by name.
    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure>;
    async fn stat(&self, path: &str) -> Result<Entry, Failure>;
    async fn mkdir(&self, path: &str) -> Result<(), Failure>;
    /// Moves something to where nothing is.
    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure>;
    /// Removes a file, a link, or a directory and everything in it.
    async fn remove(&self, path: &str) -> Result<(), Failure>;
    /// Starts a program, or a shell, on a terminal of its own.
    async fn pty(
        &self,
        argv: Option<Vec<String>>,
        cols: u16,
        rows: u16,
    ) -> Result<Arc<dyn Pty>, Failure>;

    /// The directory at a path under this one, made where it is missing.
    async fn subdir(&self, path: &str) -> Result<Arc<dyn EnvDriver>, Failure>;
    /// A new git worktree of the repository this is in, at `git_ref` and in `dir` where said.
    async fn worktree(
        &self,
        git_ref: Option<&str>,
        dir: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure>;
    /// A temporary copy, held by `holder` alone under that id.
    async fn temp_clone(&self, id: &str, holder: &str) -> Result<Arc<dyn EnvDriver>, Failure>;
    async fn destroy_temp_clone(&self, id: &str) -> Result<(), Failure>;
    /// An empty directory on the same machine, the same one for the same id.
    async fn scratch(&self, id: &str) -> Result<Arc<dyn EnvDriver>, Failure>;
    async fn destroy_scratch(&self, id: &str) -> Result<(), Failure>;

    /// Keeps the git worktree as it is as `refs/hmz/snapshots/<name>`, or by the moment for none,
    /// and answers the ref.
    async fn snapshot(&self, name: Option<&str>) -> Result<String, Failure>;
    /// Puts it back as a ref has it. What a partial clone left out of that is fetched from the
    /// server it names where this `fetches`, as it always was for a flow, and else refused.
    async fn rewind(&self, git_ref: &str, fetches: bool) -> Result<(), Failure>;
    /// The refs of the snapshots kept, the oldest first.
    async fn snapshots(&self) -> Result<Vec<String>, Failure>;

    /// The flow let go of it: what is held open for it alone is let go of.
    async fn released(&self);
    /// Lets go of the machine, and of what still runs there. Again, it does nothing.
    async fn close(&self);
}
