//! A working directory on a machine: the environment itself, the same whichever machine it is on.

use std::collections::BTreeSet;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use jiff::Timestamp;
use jiff::tz::TimeZone;
use serde_json::json;

use super::holds::{self, Claim};
use super::machine::{self, Machine, Running, script, text};
use super::trouble::{error, kind, leads_out, unavailable};
use super::work::{Begun, Work, Works};
use super::{names, paths, scripts, words};
use crate::seam::Failure;
use crate::seam::env::{Command, Entry, EntryKind, EnvDriver, Hardware, Placement, Pty, Ran};
use crate::session::lock;

/// How long a machine is given to take away what a script that was given up left.
const CLEARED_WITHIN: Duration = Duration::from_secs(5);
/// The mixins of `hmz.flows` served, each with the program of the machine's it is served by.
const SERVED: [(&str, Option<&str>); 8] = [
    ("ShellEnvMixin", None),
    ("BashEnvMixin", Some("bash")),
    ("FilesEnvMixin", None),
    ("GitEnvMixin", Some("git")),
    ("GitWorktreeEnvMixin", Some("git")),
    ("TemporaryClonedDirEnvMixin", None),
    ("ScratchDirEnvMixin", None),
    ("SubdirEnvMixin", None),
];

/// An environment as `-e` spells one: `<driver>[@<provider>][/<workdir>]`.
pub fn spelled(driver: &str, provider: &str, workdir: &str) -> String {
    let at = if provider.is_empty() { "" } else { "@" };
    let workdir = match workdir.trim_start_matches('/') {
        "" if workdir.is_empty() => String::new(),
        workdir => format!("/{workdir}"),
    };
    format!("{driver}{at}{provider}{workdir}")
}

/// One is made for each environment opened, which is the root, and one for each derived from it;
/// all of them share its machine. Closing the root ends the commands of every one, lets go of
/// the copies held through them, and of the machine. Closing a derived one ends its own commands.
pub struct Env {
    machine: Arc<dyn Machine>,
    workdir: String,
    /// The directory a relative path stays beneath: the workdir, or for a subdirectory the
    /// workspace of the environment it was derived from.
    workspace: String,
    /// Whether the workspace is this environment's own, whatever its path says.
    own: bool,
    root: bool,
    /// The commands and the terminals of this one alone.
    works: Arc<Works>,
    /// What is being done for this one, last, and for each it is derived from.
    asked: Vec<Arc<Works>>,
    /// Whether the workdir was there when it was last looked for.
    seen: Mutex<Option<bool>>,
}

impl Env {
    pub fn new(machine: Arc<dyn Machine>, workdir: String, seen: Option<bool>) -> Arc<Self> {
        Self::make(machine, workdir, None, &[], seen)
    }

    fn make(
        machine: Arc<dyn Machine>,
        workdir: String,
        workspace: Option<String>,
        above: &[Arc<Works>],
        seen: Option<bool>,
    ) -> Arc<Self> {
        Arc::new(Self {
            machine,
            own: workspace.is_none(),
            workspace: workspace.unwrap_or_else(|| workdir.clone()),
            workdir,
            root: above.is_empty(),
            works: Arc::default(),
            asked: above.iter().cloned().chain([Arc::default()]).collect(),
            seen: Mutex::new(seen),
        })
    }

    async fn derived(&self, workdir: String, workspace: Option<String>) -> Arc<dyn EnvDriver> {
        // It is there all the same where the machine went just now, and is looked at again as it
        // is next derived. Until then it is mirrored as one that cannot be told from here.
        let _ = self.settles(&workdir).await;
        let machine = self.machine.clone();
        Self::make(machine, workdir, workspace, &self.asked, Some(true))
    }

    /// Has the machine learn where agents here are to work for a workdir that is there.
    async fn settles(&self, workdir: &str) -> Result<(), Failure> {
        let (machine, workdir) = (self.machine.clone(), workdir.to_owned());
        let learns = |work: Arc<Work>| async move { machine.settles(&work, &workdir).await };
        self.begins(false).does(learns).await
    }

    /// The machine, while it may still be asked for something.
    fn open(&self) -> Result<&Arc<dyn Machine>, Failure> {
        if self.machine.shared().is_closed() {
            return Err(self.closed());
        }
        Ok(&self.machine)
    }

    /// The machine, once what was given up here, or where this is derived from, is dead: whoever
    /// gives up a command and goes on finds it gone, as where giving up is waiting for that. Not
    /// what was given up in another environment of the machine, which holds up nobody here. So it is
    /// where this is being closed, before that is said.
    async fn ready(&self) -> Result<&Arc<dyn Machine>, Failure> {
        for one in &self.asked {
            one.buries().await;
        }
        self.open()
    }

    /// Begins something done for this one, which its closing ends where it `ends` with it.
    fn begins(&self, ends: bool) -> Begun {
        let own = ends.then_some(&self.works);
        self.machine
            .shared()
            .begins(self.asked.last().into_iter().chain(own))
    }

    fn closed(&self) -> Failure {
        error(format!("the environment at {} is closed", self.workdir))
    }

    /// Reaches the machine, learns what it has, and checks the workdir is there. One it cannot
    /// look at, or into where a driver brought the machine up, is none it can work in, whatever
    /// the machine has against it.
    pub async fn probe(&self) -> Result<(), Failure> {
        let machine = self.open()?;
        machine.probe().await?;
        let workdir = machine.absolute(&self.workdir).await?;
        let looks = async {
            let there = machine.is_dir(&workdir).await?;
            if there && machine.is_brought_apart() {
                machine.list(&workdir).await?;
            }
            Ok(there)
        };
        let there: Result<bool, Failure> = looks.await;
        let there = there.map_err(|why| match why.kind.as_str() {
            kind::CONNECTION => why,
            _ => unavailable(why.message),
        })?;
        *lock(&self.seen) = Some(there);
        if !there {
            let named = match machine.provider() {
                "" => machine.driver(),
                named => named,
            };
            let why = format!("the workdir {} is not there on {named}", self.workdir);
            return Err(unavailable(why));
        }
        self.settles(&self.workdir).await
    }

    /// The workdir, absolute as the machine says it, and what is in it.
    pub async fn listed(&self) -> Result<(String, Vec<Entry>), Failure> {
        let machine = self.ready().await?;
        let whole = machine.absolute(&self.workdir).await?;
        let found = machine.list(&whole).await?;
        Ok((whole, found))
    }

    /// The home of the user of its machine.
    pub async fn home(&self) -> Result<String, Failure> {
        let machine = self.ready().await?;
        machine.absolute("~").await
    }

    /// Marks the workdir gone where that is why something failed.
    fn unseen(&self, why: Failure) -> Failure {
        if why.kind == kind::UNAVAILABLE {
            *lock(&self.seen) = Some(false);
        }
        why
    }

    /// A path as it was given, on the machine: relative to the workdir, absolute, or `~/...`.
    async fn at(&self, machine: &Arc<dyn Machine>, path: &str) -> Result<String, Failure> {
        whole(path)?;
        let path = if paths::is_whole(path) {
            paths::pure(path)
        } else {
            paths::join(&self.workdir, path)
        };
        machine.absolute(&path).await
    }

    /// Where a file a flow names is, and the workspace it stays beneath: none for a path that is
    /// absolute or `~/...`, which is the flow's own choice.
    async fn beneath(
        &self,
        machine: &Arc<dyn Machine>,
        path: &str,
        doing: &str,
    ) -> Result<(String, Option<String>), Failure> {
        whole(path)?;
        if paths::is_whole(path) {
            return Ok((machine.absolute(&paths::pure(path)).await?, None));
        }
        let workspace = paths::normal(&machine.absolute(&self.workspace).await?);
        let workdir = machine.absolute(&self.workdir).await?;
        let landing = paths::normal(&paths::join(&workdir, path));
        if !paths::is_under(&landing, &workspace) {
            let doing = format!("could not {doing} {path}");
            return Err(leads_out(&doing, &workspace));
        }
        Ok((landing, Some(workspace)))
    }

    /// Runs one of the scripts over the worktree the workdir is in, for what it printed; and one
    /// that takes away what it left, with what that is given, where it is given up.
    async fn git(
        &self,
        (git, clears): (&str, Option<(&str, &str)>),
        given: &[&str],
        doing: &str,
    ) -> Result<String, Failure> {
        let machine = self.ready().await?.clone();
        let cwd = machine.absolute(&self.workdir).await?;
        let argv = script(git, given);
        let clears = clears.map(|(one, given)| script(one, &[given]));
        let ran = self.begins(false).does(|work| async move {
            let ran = machine::runs_git(&*machine, &work, &argv, &cwd).await;
            // By this daemon, or by somebody else, as the kernel does where there is no room.
            let is_killed = ran
                .as_ref()
                .is_ok_and(|(status, ..)| !(0..=128).contains(status));
            if let (true, Some(clears)) = (is_killed || work.is_called_off(), clears) {
                let work = Arc::default();
                let clearing = machine::runs(&*machine, &work, &clears, &cwd);
                let _ = tokio::time::timeout(CLEARED_WITHIN, clearing).await;
            }
            ran
        });
        let (status, out, err) = ran.await?;
        if status != 0 {
            let said = words::said(status, &out, &err);
            let why = format!("could not {doing} {}: {said}", self.workdir);
            return Err(Failure::new(kind::REWIND, why));
        }
        Ok(out)
    }
}

/// Waits for a command, killed for its limit, for how it ended and what it wrote.
async fn waited(
    work: &Work,
    running: &dyn Running,
    shown: &str,
    workdir: &str,
    limit: Option<Duration>,
) -> Result<Arc<machine::Ended>, Failure> {
    let ending = work.waits(running, shown);
    let Some(limit) = limit else {
        return ending.await;
    };
    if let Ok(said) = tokio::time::timeout(limit, ending).await {
        return said;
    }
    running.kill().await;
    let seconds = words::general(limit.as_secs_f64());
    let shown = words::shown(shown.to_owned());
    let why = format!("{shown} ran past its timeout of {seconds}s in {workdir}, and was killed");
    // Killed, its wait ends at once: with what it wrote, where it was seen to end.
    let wrote = running.finished().await.unwrap_or_default();
    Err(Failure::new(kind::TIMEOUT, why)
        .with("stdout", json!(text(&wrote.out)))
        .with("stderr", json!(text(&wrote.err))))
}

/// Refuses a path no system takes.
fn whole(path: &str) -> Result<(), Failure> {
    if path.contains('\0') {
        return Err(Failure::new(kind::VALUE, "embedded null byte"));
    }
    Ok(())
}

/// Refuses what no system takes as a program's words or variables.
fn sound(argv: &[String], env: &machine::Env) -> Result<(), Failure> {
    let given = env.iter().filter_map(|one| one.1.as_ref());
    for one in argv.iter().chain(given) {
        whole(one)?;
    }
    for (name, _) in env {
        whole(name)?;
        if name.is_empty() || name.contains('=') {
            let why = "illegal environment variable name";
            return Err(Failure::new(kind::VALUE, why));
        }
    }
    Ok(())
}

/// A failure of one kind in place of another, but for a machine that cannot be reached.
fn scratch(why: Failure, doing: &str) -> Failure {
    if why.kind == kind::CONNECTION || !why.kind.starts_with("Env") {
        return why;
    }
    Failure::new(kind::SCRATCH, format!("could not {doing}: {why}"))
}

/// The hold of a copy being made, let go of where it does not come to be, or nobody takes it.
struct Making(Option<holds::Key>);

impl Drop for Making {
    fn drop(&mut self) {
        if let Some(key) = &self.0 {
            holds::drops(key);
        }
    }
}

#[async_trait]
impl EnvDriver for Env {
    fn driver(&self) -> &str {
        self.machine.driver()
    }

    fn provider(&self) -> &str {
        self.machine.provider()
    }

    fn workdir(&self) -> &str {
        &self.workdir
    }

    fn spelled(&self) -> String {
        spelled(self.driver(), self.provider(), &self.workdir)
    }

    fn capabilities(&self) -> BTreeSet<String> {
        let has = |tool: Option<&str>| tool.is_none_or(|one| self.machine.has(one) != Some(false));
        let served = SERVED.iter().filter(|(_, tool)| has(*tool));
        served.map(|one| one.0.to_owned()).collect()
    }

    fn hardware(&self) -> Hardware {
        self.machine.hardware(true)
    }

    fn hardware_but_gpus(&self) -> Hardware {
        self.machine.hardware(false)
    }

    fn available(&self) -> bool {
        let seen = *lock(&self.seen);
        !self.machine.shared().is_closed() && self.machine.available(&self.workdir, seen)
    }

    fn placement(&self) -> Placement {
        self.machine.placement(&self.workdir)
    }

    async fn exec(
        &self,
        command: Command,
        limit: Option<Duration>,
        env: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        let (argv, shown) = match command {
            Command::Argv(argv) => {
                let shown = words::joined(&argv);
                (argv, shown)
            }
            Command::Script(said) => {
                let shown = format!("the script {}", words::repr(&said));
                (["bash".into(), "-c".into(), said].into(), shown)
            }
        };
        if argv.is_empty() {
            let why = "a command to run is at least a program";
            return Err(Failure::new(kind::VALUE, why));
        }
        sound(&argv, env)?;
        let machine = self.ready().await?.clone();
        let cwd = machine.absolute(&self.workdir).await?;
        let (env, workdir) = (env.to_vec(), self.workdir.clone());
        let limit = limit.filter(|one| !one.is_zero());
        let begun = self.begins(true);
        let ran = begun.does(|work| async move {
            let running = machine::starts(&*machine, &work, &argv, &cwd, &env, &shown).await?;
            waited(&work, &*running, &shown, &workdir, limit).await
        });
        let said = ran.await.map_err(|why| self.unseen(why))?;
        *lock(&self.seen) = Some(true);
        Ok(Ran {
            status: said.status,
            stdout: text(&said.out),
            stderr: text(&said.err),
        })
    }

    async fn read(&self, path: &str) -> Result<Vec<u8>, Failure> {
        let machine = self.ready().await?;
        let (at, beneath) = self.beneath(machine, path, "read").await?;
        machine.read(&at, beneath.as_deref()).await
    }

    async fn write(&self, path: &str, data: &[u8]) -> Result<(), Failure> {
        let machine = self.ready().await?;
        let (at, beneath) = self.beneath(machine, path, "write").await?;
        machine.write(&at, data.to_vec(), beneath.as_deref()).await
    }

    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure> {
        let machine = self.ready().await?;
        let mut held = machine.list(&self.at(machine, path).await?).await?;
        held.sort_by(|one, other| {
            let file = |entry: &Entry| entry.kind != EntryKind::Dir;
            (file(one), &one.name).cmp(&(file(other), &other.name))
        });
        Ok(held)
    }

    async fn stat(&self, path: &str) -> Result<Entry, Failure> {
        let machine = self.ready().await?;
        machine.stat(&self.at(machine, path).await?).await
    }

    async fn mkdir(&self, path: &str) -> Result<(), Failure> {
        let machine = self.ready().await?;
        machine.mkdir(&self.at(machine, path).await?, None).await
    }

    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure> {
        let machine = self.ready().await?;
        let source = self.at(machine, path).await?;
        let target = self.at(machine, to).await?;
        machine.stat(&source).await?;
        if paths::normal(&source) == paths::normal(&target) {
            return Ok(());
        }
        match machine.stat(&target).await {
            Err(why) if why.kind == kind::NOT_FOUND => {}
            Err(why) => return Err(why),
            Ok(_) => {
                let why = format!("could not move {source}: {target} is already there");
                return Err(error(why));
            }
        }
        match machine.rename(&source, &target).await {
            // The source was just looked at, so it is the directory of the target that is not
            // there.
            Err(why) if why.kind == kind::NOT_FOUND => Err(error(why.message)),
            done => done,
        }
    }

    async fn remove(&self, path: &str) -> Result<(), Failure> {
        let machine = self.ready().await?;
        let target = paths::normal(&self.at(machine, path).await?);
        let workdir = paths::normal(&machine.absolute(&self.workdir).await?);
        if paths::is_under(&workdir, &target) {
            let workdir = &self.workdir;
            let why = format!("will not remove {target}: the workdir {workdir} is in it");
            return Err(error(why));
        }
        machine.stat(&target).await?;
        let (machine, begun) = (machine.clone(), self.begins(false));
        let done = begun.does(|work| async move { machine.remove(&work, &target).await });
        done.await
    }

    async fn pty(
        &self,
        argv: Option<Vec<String>>,
        cols: u16,
        rows: u16,
    ) -> Result<Arc<dyn Pty>, Failure> {
        let argv = argv.unwrap_or_else(|| script(scripts::LOGIN, &[]));
        if argv.is_empty() {
            let why = "a program to run on a terminal is at least a program";
            return Err(Failure::new(kind::VALUE, why));
        }
        if cols < 1 || rows < 1 {
            let why = format!("a terminal of {cols}x{rows} has no room");
            return Err(Failure::new(kind::VALUE, why));
        }
        sound(&argv, &[])?;
        let machine = self.ready().await?.clone();
        let cwd = machine.absolute(&self.workdir).await?;
        // Killed with this environment and with its machine until it ends, and where whoever opens
        // it is gone before it is theirs.
        let begun = self.begins(true);
        let given_up = begun.given_up();
        let (ready, opened) = tokio::sync::oneshot::channel();
        tokio::spawn(async move {
            let work = begun.work();
            let opening = machine.pty(work, &argv, &cwd, cols, rows);
            let (opened, running) = match work.while_open(opening).await {
                Ok(opened) => opened,
                Err(_) if work.is_called_off() => return drop(ready),
                Err(why) => return drop(ready.send(Err(why))),
            };
            if work.is_called_off() {
                running.kill().await;
                return drop(ready);
            }
            let _ = ready.send(Ok(opened));
            work.ends(&*running).await;
        });
        let opened = opened.await.unwrap_or_else(|_| Err(self.closed()));
        let opened = opened.map_err(|why| self.unseen(why))?;
        given_up.disarm();
        Ok(opened)
    }

    async fn subdir(&self, path: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        whole(path)?;
        let under = paths::normal(path);
        if under.starts_with('/') || under == ".." || under.starts_with("../") {
            let path = words::repr(path);
            let why = format!("{path} is not a directory under {}", self.workdir);
            return Err(Failure::new(kind::VALUE, why));
        }
        let workdir = paths::join(&self.workdir, &under);
        let machine = self.ready().await?;
        let at = paths::normal(&machine.absolute(&workdir).await?);
        let workspace = paths::normal(&machine.absolute(&self.workspace).await?);
        machine.mkdir(&at, Some(&workspace)).await?;
        Ok(self.derived(workdir, Some(self.workspace.clone())).await)
    }

    async fn worktree(
        &self,
        git_ref: Option<&str>,
        dir: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        if let Some(named) = git_ref
            && !is_ref(named)
        {
            let why = format!("{} is not a ref to check out", words::repr(named));
            return Err(Failure::new(kind::WORKTREE, why));
        }
        let machine = self.ready().await?.clone();
        let source = machine.absolute(&self.workdir).await?;
        let target = match dir {
            None => names::worktree_dir(&machine.state().await?, &source, git_ref),
            Some(dir) => paths::normal(&self.at(&machine, dir).await?),
        };
        let (at, git_ref) = (target.clone(), git_ref.map(str::to_owned));
        let added = self.begins(false).does(|work| async move {
            machine::adds_worktree(&*machine, &work, &source, &at, git_ref.as_deref()).await
        });
        added.await?;
        Ok(self.derived(target, None).await)
    }

    async fn temp_clone(&self, id: &str, holder: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        let machine = self.ready().await?.clone();
        let source = machine.absolute(&self.workdir).await?;
        let target = names::clone_dir(&machine.state().await?, &source, id);
        if paths::is_under(&target, &source) {
            return Err(error(format!(
                "a temporary copy of {source} would be made inside it, at {target}: Humanize's \
                 home is under the workdir"
            )));
        }
        let key = (machine.identity(), target.clone());
        // Asked first so that another holder is refused at once, rather than after the copy
        // being made for the first one.
        holds::held(&key, holder)?;
        let turn = holds::turn(&key).await;
        self.open()?;
        if holds::held(&key, holder)? {
            return Ok(self.derived(target, None).await);
        }
        let (at, holder) = (target.clone(), holder.to_owned());
        let made = self.begins(false).does(|work| async move {
            let turn = turn;
            let claim = machine.claim(&at).await?;
            holds::takes(&key, &holder, machine.shared(), claim);
            let making = Making(Some(key));
            machine::copies(&*machine, &work, &source, &at).await?;
            // In the order they are let go of, where nobody is there to take them.
            Ok((making, turn))
        });
        let (mut making, _turn) = made.await?;
        let copy = self.derived(target, None).await;
        making.0 = None;
        Ok(copy)
    }

    async fn destroy_temp_clone(&self, id: &str) -> Result<(), Failure> {
        let machine = self.ready().await?.clone();
        let source = machine.absolute(&self.workdir).await?;
        let target = names::clone_dir(&machine.state().await?, &source, id);
        let key = (machine.identity(), target.clone());
        let turn = holds::turn(&key).await;
        self.open()?;
        let done = self.begins(false).does(|work| async move {
            let _turn = turn;
            let claim: Option<Claim> = match holds::drops(&key) {
                Some(claim) => claim,
                None if !work.while_wanted(machine.is_dir(&target)).await? => return Ok(()),
                None => match machine.claim(&target).await {
                    Ok(claim) => claim,
                    // Another process's, and so not this run's to remove.
                    Err(why) if why.kind == kind::BUSY => return Ok(()),
                    Err(why) => return Err(why),
                },
            };
            machine.remove(&work, &target).await?;
            if let Some(claim) = claim {
                claim.forgets();
            }
            Ok(())
        });
        done.await
    }

    async fn scratch(&self, id: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        let machine = self.ready().await?.clone();
        let source = machine.absolute(&self.workdir).await?;
        let target = names::scratch_dir(&machine.state().await?, &source, id);
        let turn = holds::turn(&(machine.identity(), target.clone())).await;
        self.open()?;
        let at = target.clone();
        let made = self.begins(false).does(|work| async move {
            let _turn = turn;
            // Reached first, which may take long and is not to be waited for once it is given up.
            work.while_wanted(machine.state()).await?;
            work.goes_on()?;
            work.while_open(machine.mkdir(&at, None)).await
        });
        let made = made.await;
        made.map_err(|why| scratch(why, &format!("make {target}")))?;
        Ok(self.derived(target, None).await)
    }

    async fn destroy_scratch(&self, id: &str) -> Result<(), Failure> {
        let machine = self.ready().await?.clone();
        let source = machine.absolute(&self.workdir).await?;
        let target = names::scratch_dir(&machine.state().await?, &source, id);
        let turn = holds::turn(&(machine.identity(), target.clone())).await;
        self.open()?;
        let at = target.clone();
        let done = self.begins(false).does(|work| async move {
            let _turn = turn;
            machine.remove(&work, &at).await
        });
        let done = done.await;
        done.map_err(|why| scratch(why, &format!("remove {target}")))
    }

    async fn snapshot(&self, name: Option<&str>) -> Result<String, Failure> {
        let name = name.map_or_else(taken_now, str::to_owned);
        whole(&name)?;
        let said = self
            .git((scripts::SNAPSHOT, None), &[&name], "snapshot")
            .await?;
        Ok(said.trim().to_owned())
    }

    async fn rewind(&self, git_ref: &str, fetches: bool) -> Result<(), Failure> {
        whole(git_ref)?;
        if !is_ref(git_ref) {
            let why = format!("{} is not a ref to rewind to", words::repr(git_ref));
            return Err(Failure::new(kind::REWIND, why));
        }
        // By which its end is told from that of another, which nobody may have seen.
        let asked_as = names::random::<6>();
        let given = [git_ref, if fetches { "fetches" } else { "" }, &asked_as];
        let clears = Some((scripts::FREES, asked_as.as_str()));
        self.git((scripts::REWIND, clears), &given, "rewind")
            .await?;
        Ok(())
    }

    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        let doing = "list the snapshots of";
        let said = self.git((scripts::SNAPSHOTS, None), &[], doing).await?;
        let kept = said.lines().filter(|one| !one.is_empty());
        Ok(kept.map(str::to_owned).collect())
    }

    async fn released(&self) {
        if self.root || !self.own || self.machine.shared().is_closed() {
            return;
        }
        if let Ok(workspace) = self.machine.absolute(&self.workspace).await {
            self.machine.let_go_of(&paths::normal(&workspace)).await;
        }
    }

    /// Copies and scratch directories stay where they are: removing them is for whoever derived
    /// them. The holds of copies are let go of once the copying in flight is stopped, so that
    /// nobody else takes a copy half made.
    async fn close(&self) {
        if !self.root {
            self.works.close().await;
            return self.released().await;
        }
        let shared = self.machine.shared();
        shared.closes();
        shared.works.close().await;
        holds::drops_all(shared);
        self.machine.close().await;
    }
}

fn is_ref(named: &str) -> bool {
    !named.trim().is_empty() && !named.starts_with('-')
}

/// A name for a snapshot taken now, which sorts in the order they were.
pub fn taken_now() -> String {
    let now = Timestamp::now().to_zoned_datetime(TimeZone::UTC);
    let micros = now.subsec_nanosecond() / 1000;
    let day = now.strftime("%Y%m%dT%H%M%S");
    format!("{day}.{micros:06}Z-{}", names::random::<2>())
}
