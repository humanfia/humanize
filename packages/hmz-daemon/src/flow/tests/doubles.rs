//! Doubles of what an epic is made with that `seam::fake` has none of.

use std::collections::{BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::harness::Anchor;
use async_trait::async_trait;
use tokio_util::sync::CancellationToken;

use crate::flow::journal::RESUME;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Opening, Rung};
use crate::seam::env::{Command, Entry, EnvDriver, Hardware, Placement, Pty, Ran};
use crate::seam::fake::{FakeAgent, FakeRecord, placed};
use crate::seam::flow::{Flows, Found, NamedBy};
use crate::seam::reach::{Agents, Driving, Envs as OpensEnvs, Need};
use crate::seam::record::{ChatBegins, EpicBegins, Record, Records};
use crate::session::lock;

/// Opens the one agent it holds, and remembers what each session of it was opened with, and how
/// it was to be driven.
pub struct Opens(
    pub Arc<FakeAgent>,
    pub Arc<Mutex<Vec<Opening>>>,
    pub Arc<Mutex<Vec<Driving>>>,
    pub Arc<Opened>,
);

/// How the agent is opened.
#[derive(Default)]
pub struct Opened {
    /// Whether it is a model called directly, which works in no environment.
    pub is_direct: AtomicBool,
    /// What the next session opened waits for before it is.
    pub waits: Mutex<Option<CancellationToken>>,
    /// How many turns it was asked of whether it takes their effort.
    pub weighed: AtomicU64,
    /// What the next of those waits for before it is answered.
    pub weighs: Mutex<Option<CancellationToken>>,
}

struct Opener(Arc<FakeAgent>, Arc<Mutex<Vec<Opening>>>, Arc<Opened>);

impl Opener {
    fn is_direct(&self) -> bool {
        self.2.is_direct.load(Ordering::Relaxed)
    }
}

#[async_trait]
impl Agents for Opens {
    async fn open(&self, _: &str, driven: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        lock(&self.2).push(driven);
        let opener = Opener(self.0.clone(), self.1.clone(), self.3.clone());
        Ok(Arc::new(opener))
    }
}

#[async_trait]
impl AgentDriver for Opener {
    fn name(&self) -> &str {
        self.0.name()
    }
    fn harness(&self) -> &str {
        if self.is_direct() {
            "litellm"
        } else {
            self.0.harness()
        }
    }
    fn needs_environment(&self) -> bool {
        !self.is_direct()
    }
    fn model(&self) -> &str {
        self.0.model()
    }
    fn effort(&self) -> &str {
        self.0.effort()
    }
    fn provider(&self) -> &str {
        self.0.provider()
    }
    fn capabilities(&self) -> BTreeSet<String> {
        self.0.capabilities()
    }
    fn reflective(&self) -> BTreeSet<String> {
        let mut takes = self.0.reflective();
        takes.retain(|one| !self.is_direct() || one == "mcp");
        takes
    }
    async fn words(&self, effort: &str) -> Result<(), Failure> {
        self.0.words(effort).await
    }
    async fn reaches(&self, asked: &Rung) -> Result<(), Failure> {
        self.2.weighed.fetch_add(1, Ordering::Relaxed);
        let weighs = lock(&self.2.weighs).take();
        if let Some(weighs) = weighs {
            weighs.cancelled().await;
        }
        self.0.reaches(asked).await
    }
    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        lock(&self.1).push(opening.clone());
        let waits = lock(&self.2.waits).take();
        if let Some(waits) = waits {
            waits.cancelled().await;
        }
        self.0.open(opening).await
    }
    async fn close(&self) {
        self.0.close().await;
    }
}

/// Every environment mixin a machine with everything serves.
const ALL: [&str; 9] = [
    "ShellEnvMixin",
    "BashEnvMixin",
    "FilesEnvMixin",
    "SubdirEnvMixin",
    "GitEnvMixin",
    "GitWorktreeEnvMixin",
    "TemporaryClonedDirEnvMixin",
    "ScratchDirEnvMixin",
    "RewindableEnvMixin",
];

/// What the environments of one [`Envs`] share.
#[derive(Default)]
struct Shared {
    /// The home of whoever is signed in on the other machine.
    home: PathBuf,
    /// Everything done, in order: `opened <where>`, `closed <where>` and so on.
    log: Mutex<Vec<String>>,
    /// What a destroy waits for before it is done, where it does.
    holds: Mutex<Option<CancellationToken>>,
    /// What making one waits for before it is made, where it does.
    makes: Mutex<Option<CancellationToken>>,
    /// Whether the other machine starts nothing any more, and does not say so.
    stalls: AtomicBool,
    /// Which directory made under which id there is.
    made: Mutex<HashMap<String, Arc<dyn EnvDriver>>>,
}

/// A directory of this machine, or one that says it is another machine's.
pub struct Dir {
    at: PathBuf,
    target: Option<String>,
    capabilities: BTreeSet<String>,
    hardware: Hardware,
    shared: Arc<Shared>,
}

impl Dir {
    fn under(&self, at: PathBuf) -> Arc<dyn EnvDriver> {
        std::fs::create_dir_all(&at).unwrap();
        Arc::new(Self {
            at,
            target: self.target.clone(),
            capabilities: self.capabilities.clone(),
            hardware: self.hardware,
            shared: self.shared.clone(),
        })
    }

    fn says(&self, what: &str, of: &str) {
        lock(&self.shared.log).push(format!("{what} {of}"));
    }

    fn named(&self) -> String {
        self.at.file_name().unwrap().to_string_lossy().into_owned()
    }

    async fn makes(&self, kind: &str, id: &str) -> Arc<dyn EnvDriver> {
        let waits = lock(&self.shared.makes).clone();
        if let Some(waits) = waits {
            waits.cancelled().await;
        }
        let id = &id.replace('/', "-");
        let key = format!("{kind} {id}");
        let mut made = lock(&self.shared.made);
        let one = made.entry(key).or_insert_with(|| {
            self.says("made", &format!("{kind} {id}"));
            self.under(self.at.join(format!(".{kind}-{id}")))
        });
        one.clone()
    }

    async fn unmakes(&self, kind: &str, id: &str) -> Result<(), Failure> {
        let holds = lock(&self.shared.holds).clone();
        if let Some(holds) = holds {
            holds.cancelled().await;
        }
        let id = &id.replace('/', "-");
        lock(&self.shared.made).remove(&format!("{kind} {id}"));
        self.says("destroyed", &format!("{kind} {id}"));
        Ok(())
    }
}

fn missing(why: std::io::Error) -> Failure {
    Failure::new("EnvFileNotFound", why.to_string())
}

/// A command that is given up with all it started, its number for as long as nobody waited for it.
struct Whole(Option<u32>);

impl Drop for Whole {
    fn drop(&mut self) {
        if let Some(pid) = self.0 {
            // SAFETY: a plain system call, on the group of what was started here.
            unsafe { libc::killpg(pid as i32, libc::SIGKILL) };
        }
    }
}

fn unserved<T>() -> Result<T, Failure> {
    Err(Failure::new("EnvError", "This double does not do that."))
}

#[async_trait]
impl EnvDriver for Dir {
    fn driver(&self) -> &str {
        if self.target.is_some() {
            "ssh"
        } else {
            "local"
        }
    }
    fn provider(&self) -> &str {
        ""
    }
    fn workdir(&self) -> &str {
        self.at.to_str().unwrap()
    }
    fn spelled(&self) -> String {
        format!("{}@{}", self.driver(), self.at.display())
    }
    fn capabilities(&self) -> BTreeSet<String> {
        self.capabilities.clone()
    }
    fn hardware(&self) -> Hardware {
        self.hardware
    }
    fn available(&self) -> bool {
        true
    }
    fn placement(&self) -> Placement {
        let mut at = placed(self.workdir());
        self.driver().clone_into(&mut at.wire.driver);
        at.wire.anchor = self.target.clone().map(|target| Anchor {
            target,
            workspace: Some(self.workdir().to_owned()),
            remote_path: None,
            shadow: None,
            target_paths: None,
        });
        at
    }

    async fn exec(
        &self,
        command: Command,
        _limit: Option<Duration>,
        env: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        if self.target.is_some() && self.shared.stalls.load(Ordering::Relaxed) {
            std::future::pending::<()>().await;
        }
        let mut argv = match command {
            Command::Argv(argv) => argv,
            Command::Script(script) => vec!["/bin/sh".to_owned(), "-c".to_owned(), script],
        }
        .into_iter();
        let mut child = tokio::process::Command::new(argv.next().unwrap());
        child.args(argv).current_dir(&self.at).process_group(0);
        child
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        crate::lifecycle::apart(child.as_std_mut());
        // A machine of its own has a home of its own.
        if self.target.is_some() {
            child
                .env("HOME", &self.shared.home)
                .env_remove("XDG_CACHE_HOME");
        }
        for (name, value) in env {
            match value {
                Some(value) => child.env(name, value),
                None => child.env_remove(name),
            };
        }
        let child = child.spawn().map_err(missing)?;
        let mut whole = Whole(child.id());
        let ran = child.wait_with_output().await.map_err(missing)?;
        whole.0 = None;
        Ok(Ran {
            status: ran.status.code().unwrap_or(1),
            stdout: String::from_utf8_lossy(&ran.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&ran.stderr).into_owned(),
        })
    }

    async fn read(&self, path: &str) -> Result<Vec<u8>, Failure> {
        std::fs::read(self.at.join(path)).map_err(missing)
    }
    async fn write(&self, path: &str, data: &[u8]) -> Result<(), Failure> {
        std::fs::write(self.at.join(path), data).map_err(missing)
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

    async fn subdir(&self, path: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.under(self.at.join(path)))
    }
    async fn worktree(
        &self,
        git_ref: Option<&str>,
        _: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.under(
            self.at
                .join(format!(".worktree-{}", git_ref.unwrap_or("head"))),
        ))
    }
    async fn temp_clone(&self, id: &str, _holder: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.makes("temp_clone", id).await)
    }
    async fn destroy_temp_clone(&self, id: &str) -> Result<(), Failure> {
        self.unmakes("temp_clone", id).await
    }
    async fn scratch(&self, id: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.makes("scratch", id).await)
    }
    async fn destroy_scratch(&self, id: &str) -> Result<(), Failure> {
        self.unmakes("scratch", id).await
    }

    async fn snapshot(&self, name: Option<&str>) -> Result<String, Failure> {
        Ok(format!("refs/{}", name.unwrap_or("1")))
    }
    async fn rewind(&self, git_ref: &str, fetches: bool) -> Result<(), Failure> {
        assert!(fetches, "a flow has what it asks for");
        self.says("rewound", git_ref);
        Ok(())
    }
    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        Ok(vec!["refs/1".to_owned()])
    }

    async fn released(&self) {
        self.says("released", &self.named());
    }
    async fn close(&self) {
        if self.named().starts_with("stuck") {
            std::future::pending::<()>().await;
        }
        if self.named().starts_with("lingers") {
            self.says("closing", &self.named());
            let holds = lock(&self.shared.holds).clone();
            holds.expect("a hold on it").cancelled().await;
        }
        self.says("closed", &self.named());
    }
}

/// Opens a directory for every environment asked for, by its name.
pub struct Envs {
    under: PathBuf,
    shared: Arc<Shared>,
    count: AtomicU64,
    pub capabilities: Mutex<Vec<&'static str>>,
    pub hardware: Mutex<Hardware>,
    /// What one of a name has instead.
    pub sized: Mutex<HashMap<&'static str, Hardware>>,
    /// Those of a name that serve no mixin.
    pub bare: Mutex<Vec<&'static str>>,
    /// The target every environment but the workspace is reached at.
    pub target: Mutex<Option<String>>,
    /// The target of one of a name instead.
    pub targets: Mutex<HashMap<&'static str, &'static str>>,
}

impl Envs {
    pub fn under(home: &Path) -> Arc<Self> {
        Arc::new(Self {
            under: home.join("there"),
            shared: Arc::new(Shared {
                home: home.join("there"),
                ..Shared::default()
            }),
            count: AtomicU64::new(0),
            capabilities: Mutex::new(ALL.into()),
            hardware: Mutex::default(),
            sized: Mutex::default(),
            bare: Mutex::default(),
            target: Mutex::default(),
            targets: Mutex::default(),
        })
    }

    pub fn log(&self) -> Vec<String> {
        lock(&self.shared.log).clone()
    }

    /// Has the other machine start nothing any more, with its connection still there.
    pub fn stalls(&self) {
        self.shared.stalls.store(true, Ordering::Relaxed);
    }

    /// Has every destroy, and the closing of what lingers, wait until this is let go on.
    pub fn holds(&self) -> CancellationToken {
        let holds = CancellationToken::new();
        *lock(&self.shared.holds) = Some(holds.clone());
        holds
    }

    /// Has everything made wait until this is let go on.
    pub fn makes_wait(&self) -> CancellationToken {
        let makes = CancellationToken::new();
        *lock(&self.shared.makes) = Some(makes.clone());
        makes
    }

    /// Has what is made from now on wait for nothing.
    pub fn makes_at_once(&self) {
        lock(&self.shared.makes).take();
    }

    fn opens(&self, at: PathBuf, target: Option<String>) -> Arc<dyn EnvDriver> {
        std::fs::create_dir_all(&at).unwrap();
        let name = at.file_name().unwrap().to_string_lossy().into_owned();
        let sized = lock(&self.sized);
        let sized = sized.iter().find(|one| name.starts_with(*one.0));
        let sized = sized.map(|one| *one.1);
        let bare = lock(&self.bare).iter().any(|one| name.starts_with(*one));
        let serves = lock(&self.capabilities).clone();
        let serves = serves.iter().filter(|_| !bare);
        let one = Dir {
            at,
            target,
            capabilities: serves.map(|one| (*one).into()).collect(),
            hardware: sized.unwrap_or(*lock(&self.hardware)),
            shared: self.shared.clone(),
        };
        one.says("opened", &one.named());
        Arc::new(one)
    }
}

#[async_trait]
impl OpensEnvs for Envs {
    async fn local(&self, workdir: &Path) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.opens(workdir.to_owned(), None))
    }

    async fn open(&self, spec: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        if spec == "nowhere" {
            return Err(Failure::new(
                "EnvConnectionError",
                "nowhere cannot be reached",
            ));
        }
        assert_ne!(spec, "panics", "its driver is broken");
        if spec == "broken" {
            return Err(Failure::new("InternalError", "its driver went wrong"));
        }
        let waits = lock(&self.shared.makes).clone();
        if let Some(waits) = waits.filter(|_| spec == "slow") {
            waits.cancelled().await;
        }
        let count = self.count.fetch_add(1, Ordering::Relaxed);
        // One that is the same whenever it is opened, as a directory of a machine is.
        let at = match spec {
            "same" => self.under.join(spec),
            "workspace" => self.under.with_file_name("work"),
            _ => self.under.join(format!("{spec}-{count}")),
        };
        let own = lock(&self.targets).get(spec).map(|one| (*one).to_owned());
        let target = own.or_else(|| lock(&self.target).clone());
        Ok(self.opens(at, target))
    }

    async fn open_for(
        &self,
        spec: &str,
        need: &Need,
        moved: &(dyn Fn(String, String) + Send + Sync),
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        let env = self.open(spec).await?;
        if spec == "moves" {
            moved(format!("{}: moved", need.role), env.spelled());
        }
        Ok(env)
    }
}

/// Records whose directories are there.
pub struct Kept {
    under: PathBuf,
    pub begins: Mutex<Vec<EpicBegins>>,
    pub made: Mutex<Vec<Arc<FakeRecord>>>,
}

impl Kept {
    pub fn under(at: PathBuf) -> Arc<Self> {
        Arc::new(Self {
            under: at,
            begins: Mutex::default(),
            made: Mutex::default(),
        })
    }
}

impl Records for Kept {
    fn chat(&self, _: ChatBegins) -> Result<Arc<dyn Record>, Failure> {
        unserved()
    }
    fn reopen(&self, _: &Path, _: &str) -> Result<Arc<dyn Record>, Failure> {
        unserved()
    }
    fn epic(&self, begins: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        if begins.task == "refused" {
            return Err(Failure::refused(409, "It cannot be picked up."));
        }
        if begins.task == "unwritable" {
            return Err(Failure::new("InternalError", "No space left on device"));
        }
        assert_ne!(begins.task, "panics", "over the record");
        let unjournaled = begins.task == "unjournaled";
        lock(&self.begins).push(begins);
        let mut made = lock(&self.made);
        let at = self.under.join(format!("run-{}", made.len() + 1));
        std::fs::create_dir(&at).unwrap();
        if unjournaled {
            // Where its journal would go.
            std::fs::create_dir(at.join(RESUME)).unwrap();
        }
        made.push(FakeRecord::at(at));
        Ok(made.last().unwrap().clone())
    }
}

/// Finds the flows it was told of.
#[derive(Default)]
pub struct Installed(
    pub Mutex<HashMap<String, PathBuf>>,
    pub Mutex<Vec<(String, Option<PathBuf>)>>,
);

#[async_trait]
impl Flows for Installed {
    async fn find(&self, _: &Path, named: &str, by: NamedBy<'_>) -> Result<Found, Failure> {
        lock(&self.1).push((named.to_owned(), by.from().map(Path::to_owned)));
        let at = lock(&self.0).get(named).cloned();
        let at = at.ok_or_else(|| Failure::new("FlowNotFound", format!("no flow {named}")))?;
        Ok(Found {
            named: named.to_owned(),
            at,
            entry: "SUB".to_owned(),
            format: "1".to_owned(),
            ..Found::default()
        })
    }
    async fn offered(&self, _: &Path) -> Vec<(String, String)> {
        Vec::new()
    }
}
