//! A machine an env driver brings up the first time anything is asked of it: this one, where its
//! sandbox says so, or another reached through an anchor. Closing it takes down what the driver
//! brought up.

use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, SystemTime};

use crate::wire::env::{Capability, Config, Need, OpenRequest, Sandbox};
use async_trait::async_trait;
use tokio::time::timeout;
use tokio_util::sync::CancellationToken;

use super::drivers::Host;
use super::far::{Far, Link};
use super::here::{Here, LOCAL, placed};
use super::holds::Claim;
use super::machine::{Env, Machine, Running, Shared, Terminal, runs, script};
use super::making::Making;
use super::trouble::error;
use super::work::Work;
use super::{driver, names, paths, same};
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::env::{Entry, Hardware, Placement};
use crate::seam::reach::{Controller, Need as Asked};
use crate::session::lock;
use crate::walking::walk;

/// How long a machine's mirrors are left holding nothing before they are taken for ones a run
/// that died left: far longer than an agent takes to mirror something there.
const IDLE: Duration = Duration::from_secs(3600);

/// How long a directory of this machine is looked at, which a server may have.
const LOOKED_WITHIN: Duration = Duration::from_secs(10);

/// What a machine is brought up from.
pub struct Bringing {
    pub host: Host,
    /// Which machine of the driver's, "" for its defaults, or an address in brackets.
    pub provider: String,
    pub config: Config,
    /// The address of a machine nobody saved, whose settings its driver is asked for.
    pub address: Option<String>,
    /// Absolute, or `~/...`, tidied.
    pub workdir: String,
    pub controller: Option<Arc<dyn Controller>>,
    /// Humanize's state directory here.
    pub state: String,
}

pub struct Brought {
    from: Bringing,
    request: OpenRequest,
    shared: Arc<Shared>,
    here: Arc<Here>,
    state: Mutex<State>,
    given_up: CancellationToken,
    /// Where the agents working on it keep their mirrors of it.
    mirrors: String,
    /// The workspaces looked at, and where each is mirrored here.
    mirrored: Mutex<HashMap<String, Mirrored>>,
    me: Weak<Self>,
}

#[derive(Default)]
struct State {
    opening: Option<Making<Arc<Up>>>,
    up: Option<Arc<Up>>,
}

/// The machine once it is up.
struct Up {
    sandbox: Sandbox,
    /// What is worked on: this machine, or the one its target names.
    on: Arc<dyn Machine>,
    /// Whether none of its driver's machines can fence, where that is declared.
    unfenced: Option<bool>,
    identity: String,
}

impl Up {
    fn is_here(&self) -> bool {
        self.sandbox.target == LOCAL
    }
}

impl Brought {
    /// A machine that is not up yet.
    pub fn new(from: Bringing, asked: &Asked) -> Arc<Self> {
        let id = &from.host.plugin.manifest.id;
        let machine = match from.address {
            // One nobody saved is no machine of the settings, whatever `-e` wrote.
            Some(_) => String::new(),
            None => from.provider.clone(),
        };
        let request = OpenRequest {
            name: named(id, &from.provider, &asked.role),
            machine,
            role: asked.role.clone(),
            workdir: from.workdir.clone(),
            cpu_count: Some(asked.cpu_count),
            memory: Some(asked.memory),
            gpu_count: Some(asked.gpu_count),
            gpu_memory: Some(asked.gpu_memory),
            image: Some(asked.image.clone()),
            // A harness may be put there to supervise what runs in it.
            needs: Some(vec![Need::Ptrace]),
            labels: None,
        };
        let shared = Arc::<Shared>::default();
        Arc::new_cyclic(|me| Self {
            here: Arc::new(Here::new(Path::new(&from.state), shared.clone())),
            mirrors: names::mirrors(&from.state, &request.name),
            state: Mutex::default(),
            mirrored: Mutex::default(),
            given_up: CancellationToken::new(),
            request,
            shared,
            from,
            me: me.clone(),
        })
    }

    fn id(&self) -> &str {
        &self.from.host.plugin.manifest.id
    }

    fn is_up(&self) -> Option<Arc<Up>> {
        lock(&self.state).up.clone()
    }

    /// The machine, brought up where it is not yet, once however many ask at once.
    async fn up(&self) -> Result<Arc<Up>, Failure> {
        let opening = {
            let mut state = lock(&self.state);
            if let Some(up) = &state.up {
                return Ok(up.clone());
            }
            if self.shared.is_closed() {
                return Err(self.was_closed());
            }
            let me = self.me.upgrade().expect("held by whoever calls it");
            let brings = || Making::of(async move { me.brings().await });
            state.opening.get_or_insert_with(brings).clone()
        };
        opening.wait().await
    }

    fn was_closed(&self) -> Failure {
        let identity = self.identity();
        error(format!("the {identity} environment was closed"))
    }

    async fn on(&self) -> Result<Arc<dyn Machine>, Failure> {
        Ok(self.up().await?.on.clone())
    }

    async fn brings(&self) -> Result<Arc<Up>, Failure> {
        let up = self.opens().await;
        let (up, is_kept) = {
            let mut state = lock(&self.state);
            // Asked again, one that would not come up is tried again.
            state.opening = None;
            let up = up?;
            let is_kept = !self.given_up.is_cancelled();
            if is_kept {
                state.up = Some(up.clone());
            }
            (up, is_kept)
        };
        if is_kept {
            return Ok(up);
        }
        if up.sandbox.is_managed() {
            self.from.host.closes(&up.sandbox).await;
        }
        Err(self.was_closed())
    }

    async fn opens(&self) -> Result<Arc<Up>, Failure> {
        let host = &self.from.host;
        // Dropped where it is given up, which gives the call going on up too.
        let before = async {
            let config = match &self.from.address {
                Some(address) => host.address(address).await?,
                None => self.from.config.clone(),
            };
            if host.can(Capability::Sweep).await? {
                host.sweep(&config).await?;
            }
            Ok::<_, Failure>(config)
        };
        let config = tokio::select! {
            config = before => config?,
            () = self.given_up.cancelled() => return Err(self.was_closed()),
        };
        let mirrors = names::mirrors(&self.from.state, "");
        let _ = tokio::task::spawn_blocking(move || sweeps(Path::new(&mirrors))).await;
        let identity = self.identity();
        let told = Arc::new(move |line: &str| logs(format_args!("{identity}: {line}")));
        let sandbox = host
            .open(&config, &self.request, told, &self.given_up)
            .await?;
        let up = self.reaches(&config, &sandbox).await;
        if up.is_err() && sandbox.is_managed() {
            host.closes(&sandbox).await;
        }
        up
    }

    async fn reaches(&self, config: &Config, sandbox: &Sandbox) -> Result<Arc<Up>, Failure> {
        let id = self.id();
        let host = &self.from.host;
        let unfenced = match host.can(Capability::Unfenced).await {
            Ok(true) => host.unfenced(config).await,
            _ => None,
        };
        let (on, identity): (Arc<dyn Machine>, _) = if sandbox.target == LOCAL {
            // What is held of it is held of the one machine, whichever driver's it is.
            (self.here.clone(), LOCAL.to_owned())
        } else {
            let Some(controller) = self.from.controller.clone() else {
                let why = format!(
                    "{id} machines are reached through coganchor, which this process has none of"
                );
                return Err(super::trouble::unavailable(why));
            };
            let (provider, target) = (&self.from.provider, host.target(sandbox)?);
            let link = Link::new(controller, self.shared.clone(), id, provider, &target);
            // One the driver did not bring up is the same machine whoever opens it, and known
            // by where it is.
            let identity = match sandbox.is_managed() {
                true => self.identity(),
                false => format!("{id}:{target}"),
            };
            (Arc::new(Far(link)), identity)
        };
        Ok(Arc::new(Up {
            sandbox: sandbox.clone(),
            on,
            unfenced,
            identity,
        }))
    }

    /// A path under a `~/...` workdir, under the absolute one the sandbox says that is.
    ///
    /// The `~` asked for may be the home of this machine's user, whose directory a container
    /// holds, rather than that of whoever the container runs commands as.
    fn there(&self, up: &Up, path: &str) -> String {
        let (asked, given) = (&self.request.workdir, &up.sandbox.workdir);
        if paths::under_home(asked).is_none() || !given.starts_with('/') {
            return path.to_owned();
        }
        match paths::relative(path, asked) {
            Some(within) => paths::join(given, &within),
            None => path.to_owned(),
        }
    }
}

/// Whether its mirrors are apart from the path it has a workspace at, whatever is there.
fn is_apart(sandbox: &Sandbox) -> bool {
    sandbox.is_managed() || sandbox.is_mirrored()
}

/// Where a workspace of a machine no driver says anything of is mirrored here.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Mirrored {
    /// At its own path: it is certain to be another directory than the one there, if any is.
    There,
    /// Apart from it, since it may be that one.
    Apart,
    /// At its own path, where it is refused as any directory that holds files is: it may be the
    /// one there, and a mirror kept apart would be in it, and hold itself without end.
    Nowhere,
}

/// Looks where a workspace of a machine is to be mirrored, whose mirrors are kept in `mirrors`.
async fn looked(
    on: &dyn Machine,
    work: &Arc<Work>,
    workspace: &str,
    mirrors: &str,
) -> Result<Mirrored, Failure> {
    let (at, within) = (workspace.to_owned(), mirrors.to_owned());
    let looks = move || (same::looks(&at), same::holds(&at, &within));
    let looking = timeout(LOOKED_WITHIN, tokio::task::spawn_blocking(looks));
    let here = work.while_wanted(async { Ok(looking.await) }).await?;
    // What a server does not answer for in time cannot be told.
    let unknown = || (same::Here::Unknown, paths::is_under(mirrors, workspace));
    let (here, is_within) = here.ok().and_then(Result::ok).unwrap_or_else(unknown);
    let is_another = match here {
        same::Here::Another => true,
        same::Here::Unknown => false,
        same::Here::Seen { at, number } => {
            let (status, said, _) = runs(on, work, &script(same::LOOK, &[&at]), "/").await?;
            status == 0 && same::is_another(number, &said)
        }
    };
    Ok(match (is_another, is_within) {
        (true, _) => Mirrored::There,
        (false, false) => Mirrored::Apart,
        (false, true) => Mirrored::Nowhere,
    })
}

/// A sandbox's own name, which is no other's: opening is idempotent by it.
pub fn named(id: &str, provider: &str, role: &str) -> String {
    let runtime = if provider.is_empty() { id } else { provider };
    let role = if role.is_empty() { "env" } else { role };
    let mut said = String::new();
    for one in format!("{runtime}-{role}").to_lowercase().chars() {
        if one.is_ascii_lowercase() || one.is_ascii_digit() || one == '-' {
            said.push(one);
        } else if !said.ends_with('\0') {
            said.push('\0');
        }
    }
    let said = said.replace('\0', "-");
    let said = said.trim_matches('-');
    let said = &said[..said.len().min(40)];
    format!("hmz-{said}-{}", names::random::<4>())
}

/// Takes away the mirrors that runs that died left, those that hold no file and have not changed
/// for an hour. One that holds a file is an agent's still, or somebody's to look at.
fn sweeps(root: &Path) {
    let stale = SystemTime::now() - IDLE;
    for one in std::fs::read_dir(root).into_iter().flatten().flatten() {
        let there = one.path().symlink_metadata();
        let is_stale = |one: &std::fs::Metadata| one.modified().is_ok_and(|at| at <= stale);
        if !there.is_ok_and(|one| one.is_dir() && is_stale(&one)) {
            continue;
        }
        let mut held = walk(one.path()).into_iter();
        if held.all(|each| each.is_ok_and(|each| each.file_type().is_dir())) {
            let _ = std::fs::remove_dir_all(one.path());
        }
    }
}

#[async_trait]
impl Machine for Brought {
    fn shared(&self) -> &Arc<Shared> {
        &self.shared
    }

    fn driver(&self) -> &str {
        self.id()
    }

    fn provider(&self) -> &str {
        &self.from.provider
    }

    fn identity(&self) -> String {
        if let Some(up) = self.is_up() {
            return up.identity.clone();
        }
        let (provider, name) = (&self.from.provider, &self.request.name);
        format!("{}:{provider}/{name}", self.id())
    }

    /// What the driver says the machine was given, and what it is found to have of the rest: a
    /// container given no CPU limit has every CPU of its host.
    fn hardware(&self, gpus: bool) -> Hardware {
        let Some(up) = self.is_up() else {
            return Hardware {
                cpus: 1,
                ..Hardware::default()
            };
        };
        let given = up.sandbox.resources.unwrap_or_default();
        let asks = gpus && (given.gpu_count.is_none() || given.gpu_memory.is_none());
        let seen = up.on.hardware(asks);
        let count = |given: Option<u64>, seen: u32| {
            given.map_or(seen, |one| one.try_into().unwrap_or(u32::MAX))
        };
        Hardware {
            cpus: count(given.cpu_count, seen.cpus),
            memory: given.memory.unwrap_or(seen.memory),
            gpus: count(given.gpu_count, seen.gpus),
            gpu_memory: given.gpu_memory.unwrap_or(seen.gpu_memory),
        }
    }

    fn available(&self, workdir: &str, seen: Option<bool>) -> bool {
        self.is_up().is_some_and(|up| {
            let there = self.there(&up, workdir);
            up.on.available(&there, seen)
        })
    }

    fn placement(&self, workdir: &str) -> Placement {
        let up = self.is_up().filter(|up| !up.is_here());
        let Some(up) = up else {
            return placed(self.id(), self.provider(), workdir);
        };
        let sandbox = &up.sandbox;
        let mut placement = up.on.placement(&self.there(&up, workdir));
        placement.env = driver::spelled(self.id(), self.provider(), workdir);
        placement.spot.unfenced = up.unfenced;
        if let Some(anchor) = &mut placement.spot.anchor {
            let is_apart = |workspace: &String| {
                let mirrored = lock(&self.mirrored).get(workspace).copied();
                let is_apart = is_apart(sandbox) || mirrored == Some(Mirrored::Apart);
                // One that could not be looked at may be this machine's own, and hold the mirrors.
                is_apart || mirrored.is_none() && !paths::is_under(&self.mirrors, workspace)
            };
            if let Some(workspace) = &anchor.workspace
                && is_apart(workspace)
            {
                // Kept with the machine, whose target is its own: one kept between turns by the
                // target would outlive it. So is one the driver says is mirrored apart, whose
                // mirror at the same path here would be the very directory it holds, and one that
                // may be that directory for all that is known. Any other is mirrored at its own
                // path, where a CLI finds what it kept of a conversation it had there.
                anchor.shadow = Some(paths::join(&self.mirrors, &names::digest(workspace)));
            }
            anchor.target_paths = sandbox.path.clone().filter(|one| !one.is_empty());
        }
        placement
    }

    fn is_brought_apart(&self) -> bool {
        let up = self.is_up();
        up.is_some_and(|up| !up.is_here() && up.sandbox.is_managed())
    }

    fn has(&self, tool: &str) -> Option<bool> {
        self.is_up()?.on.has(tool)
    }

    async fn probe(&self) -> Result<(), Failure> {
        self.on().await?.probe().await
    }

    async fn settles(&self, work: &Arc<Work>, workdir: &str) -> Result<(), Failure> {
        let Some(up) = self.is_up().filter(|up| !up.is_here()) else {
            return Ok(());
        };
        if is_apart(&up.sandbox) {
            return Ok(());
        }
        let anchor = up.on.placement(&self.there(&up, workdir)).spot.anchor;
        let Some(workspace) = anchor.and_then(|one| one.workspace) else {
            return Ok(());
        };
        if lock(&self.mirrored).contains_key(&workspace) {
            return Ok(());
        }
        let mirrored = looked(&*up.on, work, &workspace, &self.mirrors).await?;
        let why = match mirrored {
            Mirrored::There => None,
            Mirrored::Apart => Some("what agents here work in is kept apart from it"),
            Mirrored::Nowhere => {
                Some("no agent here can work in it, since Humanize's own state is in it")
            }
        };
        if let Some(why) = why {
            logs(format_args!(
                "{}: {workspace} may be this machine's own directory: {why}",
                up.identity
            ));
        }
        lock(&self.mirrored).insert(workspace, mirrored);
        Ok(())
    }

    async fn absolute(&self, path: &str) -> Result<String, Failure> {
        let up = self.up().await?;
        up.on.absolute(&self.there(&up, path)).await
    }

    async fn state(&self) -> Result<String, Failure> {
        self.on().await?.state().await
    }

    async fn start(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        env: &Env,
    ) -> Result<Arc<dyn Running>, Failure> {
        let on = work.while_wanted(self.on()).await?;
        on.start(work, argv, cwd, env).await
    }

    async fn read(&self, path: &str, beneath: Option<&str>) -> Result<Vec<u8>, Failure> {
        self.on().await?.read(path, beneath).await
    }

    async fn write(&self, path: &str, data: Vec<u8>, beneath: Option<&str>) -> Result<(), Failure> {
        self.on().await?.write(path, data, beneath).await
    }

    async fn mkdir(&self, path: &str, beneath: Option<&str>) -> Result<(), Failure> {
        self.on().await?.mkdir(path, beneath).await
    }

    async fn is_dir(&self, path: &str) -> Result<bool, Failure> {
        self.on().await?.is_dir(path).await
    }

    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure> {
        self.on().await?.list(path).await
    }

    async fn stat(&self, path: &str) -> Result<Entry, Failure> {
        self.on().await?.stat(path).await
    }

    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure> {
        self.on().await?.rename(path, to).await
    }

    async fn pty(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        cols: u16,
        rows: u16,
    ) -> Result<Terminal, Failure> {
        let on = work.while_wanted(self.on()).await?;
        on.pty(work, argv, cwd, cols, rows).await
    }

    async fn claim(&self, path: &str) -> Result<Option<Claim>, Failure> {
        self.on().await?.claim(path).await
    }

    async fn remove(&self, work: &Arc<Work>, path: &str) -> Result<(), Failure> {
        let on = work.while_wanted(self.on()).await?;
        on.remove(work, path).await
    }

    async fn let_go_of(&self, under: &str) {
        if let Some(up) = self.is_up() {
            up.on.let_go_of(under).await;
        }
    }

    /// One still being brought up is given up, and closed if it comes up regardless.
    async fn close(&self) {
        self.given_up.cancel();
        let (opening, up) = {
            let mut state = lock(&self.state);
            (state.opening.take(), state.up.take())
        };
        if let Some(opening) = opening {
            let _ = opening.wait().await;
        }
        let (host, mirrors) = (self.from.host.clone(), self.mirrors.clone());
        let drivers = self.from.host.drivers.clone();
        // To its end though this is given up: nobody else knows the sandbox any more.
        let closing = drivers.later(async move {
            if let Some(up) = up {
                up.on.close().await;
                if up.sandbox.is_managed() {
                    host.closes(&up.sandbox).await;
                }
            }
            let gone = move || std::fs::remove_dir_all(mirrors);
            let _ = tokio::task::spawn_blocking(gone).await;
        });
        let _ = closing.await;
    }
}
