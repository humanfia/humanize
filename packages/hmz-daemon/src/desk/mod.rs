//! What a frontend does in each environment a run holds: its files, its terminals, its git.
//!
//! Everything goes through the environment's own driver, and is offered by what that driver
//! serves rather than by what the role holding it declared. A path a person names is theirs to
//! name: given whole to the driver, it may lead out of the working directory, as a flow's may
//! not. What `hosts.env.*` does is held inside it.

mod discarding;
mod files;
mod git;
pub(crate) mod outside;
mod repository;
mod rewinding;
mod said;
mod search;
mod terms;

use std::collections::{BTreeSet, HashMap};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::runtime::Handle;
use tokio_util::sync::CancellationToken;

use crate::seam::Failure;
use crate::seam::env::{Command, EnvDriver, Ran};
use crate::seam::run::HeldEnv;
use crate::session::lock;
pub use rewinding::Working;
pub(crate) use rewinding::{Machine, new_hold, worked_by};
use said::{data, decoded, encoded, flag, int, is_under, joined, members, named, normal, path};

/// What each environment mixin serves, by the names a frontend knows them by.
const SERVES: &[(&str, &[&str])] = &[
    ("FilesEnvMixin", &["files"]),
    ("ShellEnvMixin", &["shell"]),
    ("BashEnvMixin", &["shell", "bash"]),
    ("GitEnvMixin", &["git", "rewind"]),
    ("GitWorktreeEnvMixin", &["git", "git_worktree", "rewind"]),
    ("RewindableEnvMixin", &["rewind"]),
    ("ScratchDirEnvMixin", &["scratch"]),
    ("TemporaryClonedDirEnvMixin", &["temp_clone"]),
    ("WorkspaceEnvMixin", &["files", "shell"]),
    ("RepoEnvMixin", &["files", "shell", "git", "rewind"]),
];

/// Every one of those, in the order they are listed.
const CAPS: [&str; 8] = [
    "files",
    "shell",
    "bash",
    "git",
    "git_worktree",
    "rewind",
    "scratch",
    "temp_clone",
];

/// How long one operation of a driver may take before it is given up on.
const PATIENCE: Duration = Duration::from_secs(120);
/// How much longer a command is waited for than it is given, for the driver to have killed it.
const KILLING: Duration = Duration::from_secs(5);

/// How much of a file git itself reads to call it binary, in bytes.
const SNIFFED: usize = 8000;

const CLOSED: &str = "That environment has closed.";

/// Where the desk says what it does, and asks what it must know of the host it is one of.
pub(crate) trait Tells: Send + Sync {
    /// Says a message to one frontend alone.
    fn tells(&self, client: &str, message: Value);
    /// Writes what a frontend did into the run's history.
    fn used(&self, said: Value);
    fn is_attached(&self, client: &str) -> bool;
    /// Has every turn about to begin on a machine wait for a rewind there, by its name; and
    /// answers the ones open already.
    fn holds(&self, hold: &str, on: Option<Machine>) -> Vec<Working>;
    /// Lets them begin.
    fn unholds(&self, hold: &str);
}

pub(crate) type Answered = Result<Map<String, Value>, Failure>;

fn no(why: impl Into<String>) -> Failure {
    Failure::refused(409, why)
}

fn caps_of(mixins: &BTreeSet<String>) -> Vec<&'static str> {
    let served = |cap: &&str| {
        let mut serving = SERVES.iter().filter(|one| one.1.contains(cap));
        serving.any(|one| mixins.contains(one.0))
    };
    CAPS.into_iter().filter(served).collect()
}

/// How an environment is labelled, which changes as a role takes it.
struct Label {
    role: String,
    /// Its role and what derived it.
    chain: String,
    declared: Vec<&'static str>,
}

/// One environment listed.
struct Env {
    id: String,
    run: u64,
    parent: Option<String>,
    driver: Arc<dyn EnvDriver>,
    caps: Vec<&'static str>,
    facts: Value,
    label: Mutex<Label>,
    closed: CancellationToken,
    /// The root of the repository its working directory is in, once asked for.
    top: Mutex<Option<String>>,
    /// Held as one commits: git keeps what a commit is to say in one file of the repository.
    committing: tokio::sync::Mutex<()>,
    /// Held as one stages, unstages or discards: a discard looks at what it would lose first, which
    /// another of them may change. A commit changes none of it, and may be long at its hooks.
    changing: tokio::sync::Mutex<()>,
    /// The home of whoever is signed in there, once asked for.
    home: Mutex<Option<String>>,
    /// What is held as a file is written, from the look at what it replaces on, by its path.
    writing: Mutex<HashMap<String, Weak<tokio::sync::Mutex<()>>>>,
}

impl Env {
    fn new(id: String, run: u64, parent: Option<String>, held: &HeldEnv, label: Label) -> Self {
        let driver = held.driver.clone();
        let has = driver.hardware();
        let known = |one: u64| (one > 0).then_some(one);
        let facts = json!({
            "cpu": known(has.cpus.into()), "memory": known(has.memory),
            "gpu_count": has.gpus, "gpu_memory": has.gpu_memory,
        });
        Self {
            id,
            run,
            parent,
            caps: caps_of(&driver.capabilities()),
            driver,
            facts,
            label: Mutex::new(label),
            closed: CancellationToken::new(),
            top: Mutex::default(),
            committing: tokio::sync::Mutex::default(),
            changing: tokio::sync::Mutex::default(),
            home: Mutex::default(),
            writing: Mutex::default(),
        }
    }

    fn described(&self) -> Value {
        let (label, open) = (lock(&self.label), !self.closed.is_cancelled());
        json!({
            "id": self.id, "role": label.role, "chain": label.chain, "parent": self.parent,
            "run": self.run, "driver": self.driver.driver(), "provider": self.driver.provider(),
            "workdir": self.driver.workdir(), "available": open && self.driver.available(),
            "open": open, "caps": self.caps, "declared": label.declared, "facts": self.facts,
        })
    }

    fn role(&self) -> String {
        lock(&self.label).role.clone()
    }

    fn has(&self, cap: &str) -> bool {
        self.caps.contains(&cap)
    }

    fn lacks(&self, cap: &str) -> Failure {
        no(format!("{}: this environment has no {cap}.", self.role()))
    }

    fn needs(&self, cap: &str) -> Result<(), Failure> {
        if self.has(cap) {
            return Ok(());
        }
        Err(self.lacks(cap))
    }

    /// Waits for something of its driver's, until it closes or takes too long.
    async fn on<T>(
        &self,
        work: impl Future<Output = Result<T, Failure>>,
        patience: Duration,
    ) -> Result<T, Failure> {
        tokio::select! {
            biased;
            () = self.closed.cancelled() => Err(no(CLOSED)),
            done = work => done,
            () = tokio::time::sleep(patience) => {
                let why = format!("{}: the environment did not answer in time", self.role());
                Err(no(why))
            }
        }
    }

    /// Runs a script of the desk's own there. What a frontend said is its arguments, never code.
    async fn runs(&self, script: &str, args: &[&str]) -> Result<Ran, Failure> {
        let command = scripted(script, args);
        let ran = self.driver.exec(command, Some(PATIENCE), &[]);
        self.on(ran, PATIENCE + KILLING).await
    }
}

fn scripted(script: &str, args: &[&str]) -> Command {
    let argv = ["/bin/sh", "-c", script, "sh"]
        .into_iter()
        .chain(args.iter().copied());
    Command::Argv(argv.map(str::to_owned).collect())
}

/// Every environment one host's run holds, and what its frontends do in them.
pub(crate) struct Desk {
    tells: Weak<dyn Tells>,
    runtime: Handle,
    /// Held while the environments are looked over and listed, so that a list made before a run
    /// ended is never said after the one made as it did.
    pub listing: Mutex<()>,
    envs: Mutex<Vec<Arc<Env>>>,
    closed: AtomicBool,
    files: files::Kept,
    terms: terms::Terms,
}

impl Desk {
    /// One listing nothing yet. In a runtime, which its terminals are read on.
    pub fn new(tells: Weak<dyn Tells>) -> Self {
        Self {
            tells,
            runtime: Handle::current(),
            listing: Mutex::default(),
            envs: Mutex::default(),
            closed: AtomicBool::new(false),
            files: files::Kept::default(),
            terms: terms::Terms::default(),
        }
    }

    /// Lists what a run holds now, and closes what it no longer does. `held` is None for a run
    /// going that cannot say, whose environments are as they were; and one that is over is listed
    /// as it last stood, closed.
    pub fn refresh(&self, run: u64, held: Option<Vec<HeldEnv>>, going: bool) -> Vec<Value> {
        let going = going && !self.closed.load(Ordering::Relaxed);
        let before = lock(&self.envs).clone();
        let of_run = |one: &&Arc<Env>| one.run == run;
        let mut fresh = match held {
            Some(held) if going => looked_over(run, &held, &before),
            _ if going => {
                return before
                    .iter()
                    .filter(of_run)
                    .map(|one| one.described())
                    .collect();
            }
            _ => Vec::new(),
        };
        for one in &before {
            if !fresh.iter().any(|kept| Arc::ptr_eq(kept, one)) {
                one.closed.cancel();
                self.files.drops(&one.id);
                if !going && one.run == run {
                    fresh.push(one.clone());
                }
            }
        }
        lock(&self.envs).clone_from(&fresh);
        self.hangs_up();
        fresh.iter().map(|one| one.described()).collect()
    }

    /// Closes every environment as the host does, and waits a while for its terminals to go.
    pub async fn closes(&self) {
        self.closed.store(true, Ordering::Relaxed);
        for one in lock(&self.envs).iter() {
            one.closed.cancel();
        }
        let _ = tokio::time::timeout(
            terms::KILLED,
            futures_util::future::join_all(self.hangs_up()),
        )
        .await;
    }

    fn env(&self, said: &Map<String, Value>) -> Result<Arc<Env>, Failure> {
        let key = said.get("env").and_then(Value::as_str).unwrap_or("");
        let envs = lock(&self.envs);
        let env = envs.iter().find(|one| one.id == key);
        let env = env.ok_or_else(|| no(format!("There is no environment {key}.")))?;
        if env.closed.is_cancelled() {
            return Err(no(CLOSED));
        }
        Ok(env.clone())
    }

    fn used(&self, env: &Env, by: &str, what: &str, path: Option<&str>) {
        let mut said = json!({"run": env.run, "env": env.id, "by": by, "what": what});
        if let Some(path) = path {
            said["path"] = json!(path);
        }
        if let Some(tells) = self.tells.upgrade() {
            tells.used(said);
        }
    }

    /// Does one `env.*` a frontend asked for: `client` is its id, and `by` its name.
    pub async fn asked(
        &self,
        client: &str,
        by: &str,
        method: &str,
        said: &Map<String, Value>,
    ) -> Answered {
        let done = match method.strip_prefix("env.").unwrap_or("") {
            "list" => self.list(said).await,
            "stat" => self.stat(said).await,
            "read" => self.read(said).await,
            "write" => self.write(by, said).await,
            "mkdir" => self.mkdir(by, said).await,
            "rename" => self.rename(by, said).await,
            "remove" => self.remove(by, said).await,
            "find" => self.find(said).await,
            "search" => self.search(said).await,
            "term.open" => self.term_open(client, by, said).await,
            "term.input" => self.term_input(said).await,
            "term.resize" => self.term_resize(said).await,
            "term.ack" => self.term_ack(client, said),
            "term.close" => self.term_close(said).await,
            "term.list" => self.term_list(said),
            "git.status" => self.git_status(said).await,
            "git.diff" => self.git_diff(said).await,
            "git.log" => self.git_log(said).await,
            "git.stage" => self.git_changes(by, said, git::STAGE, "staged").await,
            "git.unstage" => self.git_changes(by, said, git::UNSTAGE, "unstaged").await,
            "git.discard" => self.git_discard(by, said).await,
            "git.commit" => self.git_commit(by, said).await,
            "git.snapshots" => self.git_snapshots(said).await,
            "git.rewind" => self.git_rewind(by, said).await,
            _ => Err(no(format!("no such request: '{method}'"))),
        };
        done.map_err(plainly)
    }
}

/// A failure as the panels are told it: in its words alone.
fn plainly(why: Failure) -> Failure {
    Failure {
        message: match why.message.trim() {
            "" => why.kind.clone(),
            _ => why.message,
        },
        fields: Box::default(),
        ..why
    }
}

/// The environments held now: those listed before kept as they are, and the rest made. One is one
/// driver: two may share a chain, as two worktrees of one ref do, and two roles may share one.
fn looked_over(run: u64, held: &[HeldEnv], before: &[Arc<Env>]) -> Vec<Arc<Env>> {
    let at = |driver: &Arc<dyn EnvDriver>| Arc::as_ptr(driver).cast::<()>();
    let known: HashMap<_, _> = before
        .iter()
        .filter(|one| one.run == run && !one.closed.is_cancelled())
        .map(|one| (at(&one.driver), one))
        .collect();
    let chain = |held: &HeldEnv| {
        let driver = &held.driver;
        match held.derived.chain.as_str() {
            "" => format!(
                "{}@{}{}",
                driver.driver(),
                driver.provider(),
                driver.workdir()
            ),
            chain => chain.to_owned(),
        }
    };
    let above: HashMap<String, Option<&str>> = held
        .iter()
        .map(|one| (chain(one), one.derived.parent.as_deref()))
        .collect();
    let mut fresh: Vec<Arc<Env>> = Vec::new();
    let mut ids: HashMap<String, String> = HashMap::new();
    let mut taken: BTreeSet<String> = held
        .iter()
        .filter_map(|one| Some(known.get(&at(&one.driver))?.id.clone()))
        .collect();
    for one in held {
        if fresh.iter().any(|had| at(&had.driver) == at(&one.driver)) {
            continue;
        }
        let chain = chain(one);
        let mut root = chain.as_str();
        while let Some(Some(next)) = above.get(root).filter(|_| root.contains('#')) {
            match above.contains_key(*next) && next.len() < root.len() {
                true => root = next,
                false => break,
            }
        }
        let label = Label {
            role: one.role.clone(),
            chain: format!("{}{}", one.role, chain.get(root.len()..).unwrap_or("")),
            declared: caps_of(&one.derived.declared),
        };
        let env = if let Some(was) = known.get(&at(&one.driver)) {
            *lock(&was.label) = label;
            (*was).clone()
        } else {
            let id = (1..)
                .map(|n| match n {
                    1 => format!("{run}:{chain}"),
                    n => format!("{run}:{chain}~{n}"),
                })
                .find(|id| !taken.contains(id))
                .expect("one is free");
            taken.insert(id.clone());
            let parent = one.derived.parent.as_ref();
            let parent = parent.and_then(|parent| ids.get(parent).cloned());
            Arc::new(Env::new(id, run, parent, one, label))
        };
        ids.entry(chain).or_insert_with(|| env.id.clone());
        fresh.push(env);
    }
    fresh
}

#[cfg(test)]
mod tests;
