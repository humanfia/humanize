//! What an environment does its work on: one machine, and one connection to it, shared by the
//! environment opened there and every one derived from it.

use std::collections::BTreeSet;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;

use super::holds::{self, Claim, Key};
use super::trouble::{error, kind};
use super::work::{Begun, Work, Works};
use super::{scripts, words};
use crate::seam::Failure;
use crate::seam::env::{Entry, Hardware, Placement, Pty};

/// How often git is asked again for a worktree where it found another half made, and how long after.
/// That one is whole at once, unless what was making it is gone.
const ASKED_AGAIN: usize = 20;
const ASKED_AFTER: Duration = Duration::from_millis(50);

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
    /// Asks it and everything it started to end, on which git takes its locks away and what it
    /// made half. What cannot be asked is killed.
    fn asks(&self) {
        self.kills();
    }
    /// Starts killing it and everything it started, once however many ask.
    fn kills(&self);
    /// Kills it, and waits a while for it to be gone.
    async fn kill(&self);
}

/// What every environment on a machine shares of it.
#[derive(Default)]
pub struct Shared {
    pub works: Arc<Works>,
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

    /// Begins something done here, called off at once where the machine was closed: closing calls
    /// off what it finds begun, and this may not have been among it.
    pub fn begins<'a>(&'a self, also: impl IntoIterator<Item = &'a Arc<Works>>) -> Begun {
        let begun = Works::begins([&self.works].into_iter().chain(also));
        if self.is_closed() {
            begun.closes();
        }
        begun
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
    /// Whether its driver brought it up, and it is reached as another machine is: one nobody has
    /// worked on yet, whose workdir may be there and shut to whoever is to work in it.
    fn is_brought_apart(&self) -> bool {
        false
    }
    /// Whether a program is on its PATH, or None before anything has looked.
    fn has(&self, tool: &str) -> Option<bool>;

    // What takes asking it.

    /// Reaches it, and learns what it has.
    async fn probe(&self) -> Result<(), Failure>;
    /// Learns of a workdir what [`placement`](Self::placement) says of where it is mirrored here.
    async fn settles(&self, _work: &Arc<Work>, _workdir: &str) -> Result<(), Failure> {
        Ok(())
    }
    async fn absolute(&self, path: &str) -> Result<String, Failure>;
    /// Humanize's state directory there.
    async fn state(&self) -> Result<String, Failure>;
    /// Starts a program with nothing on its standard input, in a process group of its own; none
    /// once the work it is a part of is called off, however long the machine took to be reached.
    async fn start(
        &self,
        work: &Arc<Work>,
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
    /// As [`start`](Self::start), on a terminal of its own.
    async fn pty(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        cols: u16,
        rows: u16,
    ) -> Result<Terminal, Failure>;
    /// Holds a temporary copy against other processes there, or None where it cannot.
    async fn claim(&self, path: &str) -> Result<Option<Claim>, Failure>;
    /// Removes a tree; one that is not there is removed already. What it takes a command to do is
    /// killed with the work it is a part of.
    async fn remove(&self, work: &Arc<Work>, path: &str) -> Result<(), Failure>;
    /// Lets go of what is held open for the workspaces in a directory.
    async fn let_go_of(&self, under: &str);
    /// Lets go of the connection. Again, it does nothing.
    async fn close(&self);
}

/// Runs a program to its end, for its status and what it wrote.
pub async fn runs(
    machine: &dyn Machine,
    work: &Arc<Work>,
    argv: &[String],
    cwd: &str,
) -> Result<(i32, String, String), Failure> {
    let shown = words::joined(argv);
    let running = starts(machine, work, argv, cwd, &[], &shown).await?;
    let said = work.waits(&*running, &shown).await?;
    Ok((said.status, text(&said.out), text(&said.err)))
}

/// Runs git, or a script that is all git, as [`runs`] does. Called off, it is asked to end before
/// it is killed: killed at once it leaves `index.lock` in the user's repository, and every git
/// there refuses to go on until somebody removes it.
pub async fn runs_git(
    machine: &dyn Machine,
    work: &Arc<Work>,
    argv: &[String],
    cwd: &str,
) -> Result<(i32, String, String), Failure> {
    let shown = words::joined(argv);
    let running = starts(machine, work, argv, cwd, &[], &shown).await?;
    let said = work.waits_asking(&*running, &shown).await?;
    Ok((said.status, text(&said.out), text(&said.err)))
}

/// Starts a program, for work that is not called off.
pub async fn starts(
    machine: &dyn Machine,
    work: &Arc<Work>,
    argv: &[String],
    cwd: &str,
    env: &Env,
    shown: &str,
) -> Result<Arc<dyn Running>, Failure> {
    work.goes_on().map_err(|_| killed(shown))?;
    let started = work.while_open(machine.start(work, argv, cwd, env)).await;
    started.map_err(|why| {
        if work.is_called_off() {
            killed(shown)
        } else {
            why
        }
    })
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
pub async fn removes(machine: &dyn Machine, work: &Arc<Work>, path: &str) -> Result<(), Failure> {
    let (status, _, err) = runs(machine, work, &script(scripts::REMOVE, &[path]), "/").await?;
    if status != 0 {
        let why = said(status, &err);
        return Err(error(format!("could not remove {path}: {why}")));
    }
    Ok(())
}

/// Copies a tree to where it is not, or finds the copy already made there.
pub async fn copies(
    machine: &dyn Machine,
    work: &Arc<Work>,
    source: &str,
    target: &str,
) -> Result<(), Failure> {
    let argv = script(scripts::CLONE, &[source, target]);
    let (status, _, err) = runs(machine, work, &argv, "/").await?;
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

/// What tells the repository a directory is in from every other of its machine, whichever of its
/// worktrees that is in.
async fn repository(machine: &dyn Machine, work: &Arc<Work>, source: &str) -> Result<Key, Failure> {
    let argv = script(scripts::REPOSITORY, &[source]);
    let at = match runs_git(machine, work, &argv, "/").await? {
        (0, out, _) => out,
        // In none, of which git says more as it is asked for a worktree.
        _ => source.to_owned(),
    };
    Ok((machine.identity(), at))
}

/// Whether git failed for a worktree of the repository that is half made: it reads what each of
/// them says of itself as it adds another, and one being added has that empty for an instant.
fn is_half_made(err: &str) -> bool {
    let mut lines = err.lines();
    lines.any(|one| one.contains("worktrees/") && one.contains("/commondir"))
}

/// Adds a worktree of the repository a directory is in, detached: one at a time of each repository.
pub async fn adds_worktree(
    machine: &dyn Machine,
    work: &Arc<Work>,
    source: &str,
    target: &str,
    git_ref: Option<&str>,
) -> Result<(), Failure> {
    // Where it cannot be made git says why.
    let parent = super::paths::parent(target);
    let _ = work.while_wanted(machine.mkdir(&parent, None)).await;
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
    let key = repository(machine, work, source).await?;
    let mut again = ASKED_AGAIN;
    let ran = loop {
        let ran = {
            let turn = async { Ok(holds::turn(&key).await) };
            let _turn = work.while_wanted(turn).await?;
            runs_git(machine, work, &argv, "/").await
        };
        // Another process's, or the user's own, which take no turns with this one.
        let is_met = |err: &str| again > 0 && is_half_made(err);
        if !ran.as_ref().is_ok_and(|one| one.0 != 0 && is_met(&one.2)) {
            break ran;
        }
        again -= 1;
        let after = async {
            tokio::time::sleep(ASKED_AFTER).await;
            Ok(())
        };
        work.while_wanted(after).await?;
    };
    match ran {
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
