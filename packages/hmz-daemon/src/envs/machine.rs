//! What an environment does its work on: one machine, and one connection to it, shared by the
//! environment opened there and every one derived from it.

use std::collections::{BTreeSet, HashMap};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use async_trait::async_trait;

use super::holds::{Claim, Key};
use super::trouble::{error, kind};
use super::{scripts, words};
use crate::seam::Failure;
use crate::seam::env::{Entry, Hardware, Placement, Pty};
use crate::session::lock;

/// Variables laid over a machine's own: a value, or None to unset one.
pub type Env = [(String, Option<String>)];

/// How a command ended, and what it wrote.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Ended {
    /// 128 + N for one killed by signal N.
    pub status: i32,
    pub out: Vec<u8>,
    pub err: Vec<u8>,
}

/// One program started on a machine.
#[async_trait]
pub trait Running: Send + Sync {
    /// Waits for it to end. Killed, it ends this wait too, however long the program takes to go.
    async fn finished(&self) -> Result<Arc<Ended>, Failure>;
    /// Starts killing it and everything it started, once however many ask.
    fn kills(&self);
    /// Kills it, and waits a while for it to be gone.
    async fn kill(&self);
}

/// A command an environment runs, and whether the environment was closed under it.
pub struct Held {
    pub running: Arc<dyn Running>,
    closing: AtomicBool,
}

impl Held {
    pub fn is_closing(&self) -> bool {
        self.closing.load(Ordering::SeqCst)
    }

    pub async fn closes(&self) {
        self.closing.store(true, Ordering::SeqCst);
        self.running.kill().await;
    }
}

/// Commands running, which whoever ends them all finds here.
#[derive(Default)]
pub struct Commands(Mutex<HashMap<u64, Arc<Held>>>);

impl Commands {
    pub fn insert(&self, held: &Arc<Held>) -> u64 {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        lock(&self.0).insert(id, held.clone());
        id
    }

    pub fn remove(&self, id: u64) {
        lock(&self.0).remove(&id);
    }

    pub async fn close(&self) {
        let held: Vec<Arc<Held>> = lock(&self.0).values().cloned().collect();
        for one in &held {
            one.closing.store(true, Ordering::SeqCst);
            one.running.kills();
        }
        for one in held {
            one.running.kill().await;
        }
    }
}

/// What every environment on a machine shares of it.
#[derive(Default)]
pub struct Shared {
    pub running: Commands,
    /// The temporary copies held through it.
    pub holding: Mutex<BTreeSet<Key>>,
    closed: AtomicBool,
}

impl Shared {
    /// Whether the environment opened here was closed, after which nothing more is done here.
    pub fn is_closed(&self) -> bool {
        self.closed.load(Ordering::SeqCst)
    }

    pub fn closes(&self) {
        self.closed.store(true, Ordering::SeqCst);
    }

    /// Registers a command, killed where the machine was closed as it was being started: closing
    /// kills what it finds running, and this was not among it.
    pub async fn runs<'a>(
        &'a self,
        also: Option<&'a Commands>,
        running: Arc<dyn Running>,
    ) -> Run<'a> {
        let held = Arc::new(Held {
            running,
            closing: AtomicBool::new(false),
        });
        let within = [Some(&self.running), also].into_iter().flatten();
        let run = Run {
            ids: within.map(|one| (one, one.insert(&held))).collect(),
            held,
            over: false,
        };
        if self.is_closed() {
            run.held.closes().await;
        }
        run
    }
}

/// A command being waited on, killed where whoever waits is gone before it is over.
pub struct Run<'a> {
    pub held: Arc<Held>,
    ids: Vec<(&'a Commands, u64)>,
    over: bool,
}

impl Run<'_> {
    pub async fn finished(&mut self) -> Result<Arc<Ended>, Failure> {
        let said = self.held.running.finished().await;
        self.over = true;
        said
    }
}

impl Drop for Run<'_> {
    fn drop(&mut self) {
        for (commands, id) in &self.ids {
            commands.remove(*id);
        }
        if !self.over {
            self.held.running.kills();
        }
    }
}

/// A terminal as an environment hands it out, and as what is killed with the environment.
pub type Terminal = (Arc<dyn Pty>, Arc<dyn Running>);

/// Paths handed to a machine are absolute there, but for a leading `~` that
/// [`Machine::absolute`] resolves. A file named relative to a workdir is reached `beneath` its
/// workspace: from the workspace held open, one name at a time, a link followed only while it
/// stays there, and refused with `EnvPermissionDenied` where one would lead out.
#[async_trait]
pub trait Machine: Send + Sync {
    fn shared(&self) -> &Arc<Shared>;
    fn driver(&self) -> &str;
    fn provider(&self) -> &str;
    /// What tells this machine from others for as long as this process runs.
    fn identity(&self) -> String;

    // What is known without asking the machine.

    /// `gpus` is whether they are asked about, which may be dear to learn; without, what is said
    /// of them may be nothing.
    fn hardware(&self, gpus: bool) -> Hardware;
    /// `seen` is whether the environment at the workdir last found it there, if it looked.
    fn available(&self, workdir: &str, seen: Option<bool>) -> bool;
    fn placement(&self, workdir: &str) -> Placement;
    /// Whether a program is on its PATH, or None before anything has looked.
    fn has(&self, tool: &str) -> Option<bool>;

    // What takes asking it.

    /// Reaches it, and learns what it has.
    async fn probe(&self) -> Result<(), Failure>;
    async fn absolute(&self, path: &str) -> Result<String, Failure>;
    /// Humanize's state directory there.
    async fn state(&self) -> Result<String, Failure>;
    /// Starts a program with nothing on its standard input, in a process group of its own.
    async fn start(
        &self,
        argv: &[String],
        cwd: &str,
        env: &Env,
    ) -> Result<Arc<dyn Running>, Failure>;
    async fn read(&self, path: &str, beneath: Option<&str>) -> Result<Vec<u8>, Failure>;
    /// Replaces a file whole, making the directories above it. A link at the path is followed.
    async fn write(&self, path: &str, data: Vec<u8>, beneath: Option<&str>) -> Result<(), Failure>;
    async fn mkdir(&self, path: &str, beneath: Option<&str>) -> Result<(), Failure>;
    async fn is_dir(&self, path: &str) -> Result<bool, Failure>;
    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure>;
    async fn stat(&self, path: &str) -> Result<Entry, Failure>;
    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure>;
    async fn pty(
        &self,
        argv: &[String],
        cwd: &str,
        cols: u16,
        rows: u16,
    ) -> Result<Terminal, Failure>;
    /// Holds a temporary copy against other processes there, or None where it cannot.
    async fn claim(&self, path: &str) -> Result<Option<Claim>, Failure>;
    /// Removes a tree; one that is not there is removed already.
    async fn remove(&self, path: &str) -> Result<(), Failure>;
    /// Lets go of what is held open for the workspaces in a directory.
    async fn let_go_of(&self, under: &str);
    /// Lets go of the connection. Again, it does nothing.
    async fn close(&self);
}

/// Runs a program to its end, killed where the caller goes or the machine is closed.
pub async fn runs(
    machine: &dyn Machine,
    argv: &[String],
    cwd: &str,
) -> Result<(i32, String, String), Failure> {
    let running = machine.start(argv, cwd, &[]).await?;
    let mut run = machine.shared().runs(None, running).await;
    let said = run.finished().await?;
    if run.held.is_closing() {
        return Err(killed(&words::joined(argv)));
    }
    Ok((said.status, text(&said.out), text(&said.err)))
}

pub fn killed(command: &str) -> Failure {
    let shown = words::shown(command.to_owned());
    error(format!("{shown} was killed: its environment was closed"))
}

pub fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

/// Runs a script of sh's with what it is given.
pub fn script(script: &str, given: &[&str]) -> Vec<String> {
    let argv = ["/bin/sh", "-c", script, "humanize"];
    let argv = argv.iter().chain(given).map(|one| (*one).to_owned());
    argv.collect()
}

/// Removes a tree with a script, as is done on any machine but this one.
pub async fn removes(machine: &dyn Machine, path: &str) -> Result<(), Failure> {
    let (status, _, err) = runs(machine, &script(scripts::REMOVE, &[path]), "/").await?;
    if status != 0 {
        let why = said(status, &err);
        return Err(error(format!("could not remove {path}: {why}")));
    }
    Ok(())
}

/// Copies a tree to where it is not, or finds the copy already made there.
pub async fn copies(machine: &dyn Machine, source: &str, target: &str) -> Result<(), Failure> {
    let argv = script(scripts::CLONE, &[source, target]);
    let (status, _, err) = runs(machine, &argv, "/").await?;
    if status != 0 {
        let why = said(status, &err);
        return Err(error(format!("could not copy {source} to {target}: {why}")));
    }
    Ok(())
}

fn said(status: i32, err: &str) -> String {
    match err.trim() {
        "" => format!("exit {status}"),
        err => err.to_owned(),
    }
}

/// Adds a worktree of the repository a directory is in, detached.
pub async fn adds_worktree(
    machine: &dyn Machine,
    source: &str,
    target: &str,
    git_ref: Option<&str>,
) -> Result<(), Failure> {
    // Where it cannot be made git says why.
    let _ = machine.mkdir(&super::paths::parent(target), None).await;
    let argv = [
        // No hook of the repository, and no file system monitor, is run while it is added.
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-C",
        source,
        "worktree",
        "add",
        "--quiet",
        "--detach",
        target,
    ];
    let argv = argv.into_iter().chain(git_ref).map(str::to_owned);
    let argv: Vec<String> = argv.collect();
    let failed = |why: String| Failure::new(kind::WORKTREE, why);
    match runs(machine, &argv, "/").await {
        Ok((0, ..)) => Ok(()),
        Ok((status, out, err)) => {
            let why = words::said(status, &out, &err);
            Err(failed(format!("git worktree add {target}: {why}")))
        }
        Err(why) if why.kind == kind::NOT_FOUND => {
            Err(failed(format!("git is not installed: {why}")))
        }
        Err(why) => Err(why),
    }
}
