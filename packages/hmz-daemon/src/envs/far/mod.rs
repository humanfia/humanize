//! Another machine, reached through an anchor the coganchor controller opens there.
//!
//! The anchor exports the whole of it. A path a flow names relative to its workdir goes through
//! one more, opened the first time one is, which exports the workspace alone and so refuses a
//! path that leads out of it.

mod anchor;
mod facts;
mod pty;
mod run;

use std::collections::HashMap;
use std::sync::{Arc, Mutex, Weak};

use crate::wire::harness;
use async_trait::async_trait;
use nix::errno::Errno;
use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::holds::Claim;
use super::machine::{Env, Machine, Running, Shared, Terminal, removes};
use super::making::Making;
use super::trouble::{Trouble, kind, unavailable};
use super::work::Work;
use super::{driver, paths};
use crate::seam::Failure;
use crate::seam::env::{Entry, EntryKind, Hardware, Placement};
use crate::seam::reach::Controller;
use crate::session::lock;

use anchor::Anchor;
pub use facts::Facts;
use pty::FarPty;
use run::FarRun;

/// What the anchor of a workspace has it as: its own path may hold what an exported one may not.
const WORKSPACE: &str = "/workspace";
/// How many links are followed before they are taken for a loop.
const HOPS: u32 = 40;

type Connected = (Arc<Anchor>, Arc<Facts>);

/// The way to a machine: made the first time it is asked for, and again once it is found gone.
pub struct Link {
    /// The env driver it is of, and which of its machines it is.
    pub driver: String,
    pub provider: String,
    /// The coganchor target it is reached at.
    pub target: String,
    controller: Arc<dyn Controller>,
    shared: Arc<Shared>,
    state: Mutex<State>,
    /// Once it is closed for good, which gives up what is being opened.
    closed: CancellationToken,
    me: Weak<Self>,
}

#[derive(Default)]
struct State {
    anchor: Option<Arc<Anchor>>,
    /// What it said when it was last reached.
    facts: Option<Arc<Facts>>,
    opening: Option<Making<Connected>>,
    reached: bool,
    broken: bool,
    /// The anchors of workspaces, by the workspace, open or opening.
    scopes: HashMap<String, Scope>,
    scoped: u64,
    /// Every one of them open, one let go of that a call still goes through among them.
    open: Vec<Weak<Anchor>>,
}

#[derive(Clone)]
struct Scope {
    id: u64,
    opening: Making<Arc<Anchor>>,
}

impl Link {
    pub fn new(
        controller: Arc<dyn Controller>,
        shared: Arc<Shared>,
        driver: &str,
        provider: &str,
        target: &str,
    ) -> Arc<Self> {
        Arc::new_cyclic(|me| Self {
            driver: driver.to_owned(),
            provider: provider.to_owned(),
            target: target.to_owned(),
            controller,
            shared,
            state: Mutex::default(),
            closed: CancellationToken::new(),
            me: me.clone(),
        })
    }

    fn me(&self) -> Arc<Self> {
        self.me.upgrade().expect("held by whoever calls it")
    }

    /// Marks the connection an anchor is of gone, so that the next ask makes another. One that
    /// was made since is left alone, with what runs over it.
    pub fn breaks(&self, over: &Arc<Anchor>) {
        let mut state = lock(&self.state);
        if state
            .anchor
            .as_ref()
            .is_some_and(|one| Arc::ptr_eq(one, over))
        {
            state.broken = true;
        }
    }

    fn named(&self) -> &str {
        match self.provider.as_str() {
            "" => "the machine",
            named => named,
        }
    }

    fn was_closed(&self) -> Failure {
        let why = format!("the connection to {} was closed", self.named());
        Failure::new(kind::CONNECTION, why)
    }

    /// What opening something comes to, given up as the link is closed: the machine may never
    /// answer it.
    async fn while_open<T>(
        &self,
        opens: impl Future<Output = Result<T, Failure>>,
    ) -> Result<T, Failure> {
        tokio::select! {
            biased;
            () = self.closed.cancelled() => Err(self.was_closed()),
            opened = opens => opened,
        }
    }

    async fn connected(&self) -> Result<Connected, Failure> {
        let opening = {
            let mut state = lock(&self.state);
            if !state.broken
                && let (Some(anchor), Some(facts)) = (&state.anchor, &state.facts)
            {
                return Ok((anchor.clone(), facts.clone()));
            }
            if self.shared.is_closed() {
                return Err(self.was_closed());
            }
            let me = self.me();
            let opens = || Making::of(async move { me.opens().await });
            state.opening.get_or_insert_with(opens).clone()
        };
        opening.wait().await
    }

    async fn opens(&self) -> Result<Connected, Failure> {
        let stale = lock(&self.state).anchor.take();
        if let Some(stale) = stale {
            stale.close().await;
            // Opened over the connection that went, those of the workspaces went with it.
            self.cuts().await;
        }
        let opened = self.while_open(self.reaches()).await;
        let mut state = lock(&self.state);
        state.opening = None;
        match opened {
            Err(why) => {
                state.reached = false;
                Err(why)
            }
            // Dropped, which lets go of it.
            Ok(_) if self.closed.is_cancelled() => Err(self.was_closed()),
            Ok((anchor, facts)) => {
                state.anchor = Some(anchor.clone());
                state.facts = Some(facts.clone());
                (state.reached, state.broken) = (true, false);
                Ok((anchor, facts))
            }
        }
    }

    async fn reaches(&self) -> Result<Connected, Failure> {
        let unreached = |why: &Trouble| {
            let (named, driver) = (self.named(), &self.driver);
            let why = format!("could not reach {named} over the {driver} driver: {why}");
            Failure::new(kind::CONNECTION, why)
        };
        let opened = Anchor::open(&*self.controller, &self.target, "/", "/").await;
        let anchor = opened.map_err(|why| {
            let said = why.to_string();
            let nowhere = ["Could not resolve hostname", "Name or service not known"];
            // Another's host, such as that of a container's daemon, is none the user named.
            let is_host = self.target.starts_with("ssh://");
            if is_host && nowhere.iter().any(|one| said.contains(one)) {
                return unavailable(format!("there is no ssh host {}: {said}", self.provider));
            }
            unreached(&why)
        })?;
        let said = facts::asked(&anchor).await.map_err(|why| unreached(&why))?;
        let facts = Facts::read(&said).map_err(|why| unreached(&Trouble::gone(why.message)))?;
        Ok((anchor, Arc::new(facts)))
    }

    /// The error one ask of an anchor came to, None where there was none to ask. Only the
    /// controller finding the connection gone breaks it, since connecting again ends everything
    /// running there, and not for an ask of the anchor of one workspace.
    pub fn failed(
        &self,
        why: &Trouble,
        doing: &str,
        missing: bool,
        beneath: Option<&str>,
        over: Option<&Arc<Anchor>>,
    ) -> Failure {
        let doing = format!("{doing} on {}", self.provider);
        let failed = why.failure(&doing, missing, beneath);
        if let Some(over) = over
            && failed.kind == kind::CONNECTION
        {
            self.breaks(over);
        }
        failed
    }

    /// The anchor of a workspace, opened once however many ask at once.
    async fn scoped(&self, root: &str) -> Result<(u64, Arc<Anchor>), Failure> {
        self.connected().await?;
        let scope = {
            let mut state = lock(&self.state);
            if let Some(scope) = state.scopes.get(root) {
                scope.clone()
            } else {
                state.scoped += 1;
                let id = state.scoped;
                let (me, root) = (self.me(), root.to_owned());
                let within = root.clone();
                let opening = Making::of(async move { me.scopes(&within, id).await });
                let scope = Scope { id, opening };
                state.scopes.insert(root, scope.clone());
                scope
            }
        };
        Ok((scope.id, scope.opening.wait().await?))
    }

    async fn scopes(&self, root: &str, id: u64) -> Result<Arc<Anchor>, Failure> {
        let opens = async {
            let opened = Anchor::open(&*self.controller, &self.target, WORKSPACE, root).await;
            let doing = format!("could not open {root}");
            opened.map_err(|why| self.failed(&why, &doing, false, Some(root), None))
        };
        match self.while_open(opens).await {
            Err(why) => {
                self.unscopes(root, id); // asked again, it is opened again
                Err(why)
            }
            Ok(anchor) => {
                let mut state = lock(&self.state);
                if self.closed.is_cancelled() {
                    return Err(self.was_closed());
                }
                state.open.retain(|one| one.strong_count() > 0);
                state.open.push(Arc::downgrade(&anchor));
                Ok(anchor)
            }
        }
    }

    fn unscopes(&self, root: &str, id: u64) {
        let mut state = lock(&self.state);
        if state.scopes.get(root).is_some_and(|one| one.id == id) {
            state.scopes.remove(root);
        }
    }

    /// Closes the anchor of every workspace now, and the calls going through it.
    async fn cuts(&self) {
        let open = {
            let mut state = lock(&self.state);
            state.scopes.clear();
            std::mem::take(&mut state.open)
        };
        for one in open {
            if let Some(anchor) = one.upgrade() {
                anchor.close().await;
            }
        }
    }

    fn facts(&self) -> Option<Arc<Facts>> {
        lock(&self.state).facts.clone()
    }
}

/// What one ask of a path does.
enum Ask {
    Read,
    Write(Vec<u8>),
    Mkdir,
}

/// A machine at the end of a [`Link`].
pub struct Far(pub Arc<Link>);

impl Far {
    /// Asks a path of the anchor it goes through: that of the workspace it is to stay beneath,
    /// or the one of the whole machine.
    async fn asks(
        &self,
        path: &str,
        beneath: Option<&str>,
        ask: Ask,
        doing: &str,
    ) -> Result<Vec<u8>, Failure> {
        let (scope, anchor, at) = match beneath {
            None => (None, self.0.connected().await?.0, path.to_owned()),
            Some(root) => {
                let within = paths::relative(path, root).unwrap_or_default();
                let (id, anchor) = self.0.scoped(root).await?;
                (Some((root, id)), anchor, paths::join(WORKSPACE, &within))
            }
        };
        let done = match &ask {
            Ask::Read => anchor.read(&at).await,
            Ask::Write(data) => anchor.write(&at, data).await.map(|()| Vec::new()),
            Ask::Mkdir => {
                let made = anchor.fs("mkdir", &at, json!({"parents": true})).await;
                made.map(|_| Vec::new())
            }
        };
        done.map_err(|why| {
            let missing = matches!(ask, Ask::Read);
            let failed = self.0.failed(&why, doing, missing, beneath, Some(&anchor));
            if let Some((root, id)) = scope
                && failed.kind == kind::CONNECTION
            {
                self.0.unscopes(root, id);
            }
            failed
        })
    }

    /// Whether a directory is at a path there, its links followed.
    async fn leads_to_dir(anchor: &Anchor, path: &str) -> Result<bool, Trouble> {
        let mut path = path.to_owned();
        for _ in 0..HOPS {
            let said = anchor.fs("stat", &path, Value::Null).await?;
            if said["kind"] != "link" {
                return Ok(said["kind"] == "dir");
            }
            // The link is where the anchor looked, which is the path as it folds it.
            let held = paths::key(&path).to_owned();
            let target = said["target"].as_str().unwrap_or("");
            let aimed = paths::normal(&paths::join(&paths::parent(&held), target));
            if aimed != held && paths::key(&aimed) == held {
                // A Mac's `/tmp` leads to `/private/tmp`, which the anchor folds back: no path
                // names what is behind it, so the machine follows the link itself. A link to
                // itself is not that, and runs out of hops as any loop does.
                anchor.fs("listdir", &path, Value::Null).await?;
                return Ok(true);
            }
            path = aimed;
        }
        Ok(false)
    }
}

fn entry(said: &Value, name: &str) -> Entry {
    let kind = match said["kind"].as_str() {
        Some("file") => EntryKind::File,
        Some("dir") => EntryKind::Dir,
        Some("link") => EntryKind::Link,
        _ => EntryKind::Other,
    };
    let target = said["target"].as_str().filter(|_| kind == EntryKind::Link);
    Entry {
        name: name.to_owned(),
        kind,
        size: said["size"].as_u64().unwrap_or(0),
        mtime: said["mtime_ns"].as_i64().unwrap_or(0) as f64 / 1e9,
        target: target.map(str::to_owned),
    }
}

#[async_trait]
impl Machine for Far {
    fn shared(&self) -> &Arc<Shared> {
        &self.0.shared
    }

    fn driver(&self) -> &str {
        &self.0.driver
    }

    fn provider(&self) -> &str {
        &self.0.provider
    }

    fn identity(&self) -> String {
        format!("{}:{}", self.0.driver, self.0.target)
    }

    fn hardware(&self, _gpus: bool) -> Hardware {
        let least = Hardware {
            cpus: 1,
            ..Hardware::default()
        };
        self.0.facts().map_or(least, |facts| facts.hardware)
    }

    fn available(&self, _workdir: &str, seen: Option<bool>) -> bool {
        let state = lock(&self.0.state);
        state.reached && !state.broken && seen == Some(true)
    }

    /// Named by its absolute path once the machine said where its home is, and before that as
    /// the machine's own path.
    fn placement(&self, workdir: &str) -> Placement {
        let facts = self.0.facts();
        let named = match (paths::under_home(workdir), &facts) {
            (None, _) => Some(workdir.to_owned()),
            (Some(within), Some(facts)) => Some(paths::join(&facts.home, &within)),
            (Some(_), None) => None,
        };
        let (machine_id, uid) = match &facts {
            Some(facts) => (facts.machine_id.clone(), facts.uid),
            None => (None, None),
        };
        Placement {
            wire: harness::Placement {
                driver: self.0.driver.clone(),
                provider: self.0.provider.clone(),
                workdir: workdir.to_owned(),
                anchor: Some(harness::Anchor {
                    target: self.0.target.clone(),
                    remote_path: named.is_none().then(|| workdir.to_owned()),
                    workspace: named,
                    ..harness::Anchor::default()
                }),
                env: None,
                harness: None,
                unfenced: None,
                machine_id: machine_id.clone(),
                uid: uid.map(u64::from),
            },
            env: driver::spelled(&self.0.driver, &self.0.provider, workdir),
            machine: machine_id.zip(uid),
        }
    }

    fn has(&self, tool: &str) -> Option<bool> {
        self.0.facts()?.has(tool)
    }

    async fn probe(&self) -> Result<(), Failure> {
        self.0.connected().await?;
        Ok(())
    }

    async fn absolute(&self, path: &str) -> Result<String, Failure> {
        match paths::under_home(path) {
            None => Ok(path.to_owned()),
            Some(within) => {
                let (_, facts) = self.0.connected().await?;
                Ok(paths::join(&facts.home, &within))
            }
        }
    }

    async fn state(&self) -> Result<String, Failure> {
        Ok(self.0.connected().await?.1.state.clone())
    }

    async fn start(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        env: &Env,
    ) -> Result<Arc<dyn Running>, Failure> {
        let (anchor, _) = work.while_wanted(self.0.connected()).await?;
        let run = FarRun::start(self.0.clone(), anchor, work, argv, cwd, env).await?;
        Ok(Arc::new(run))
    }

    async fn read(&self, path: &str, beneath: Option<&str>) -> Result<Vec<u8>, Failure> {
        let doing = format!("could not read {path}");
        self.asks(path, beneath, Ask::Read, &doing).await
    }

    async fn write(&self, path: &str, data: Vec<u8>, beneath: Option<&str>) -> Result<(), Failure> {
        let doing = format!("could not write {path}");
        let wrote = self.asks(path, beneath, Ask::Write(data), &doing).await;
        wrote.map(drop)
    }

    async fn mkdir(&self, path: &str, beneath: Option<&str>) -> Result<(), Failure> {
        let doing = format!("could not make the directory {path}");
        self.asks(path, beneath, Ask::Mkdir, &doing).await.map(drop)
    }

    async fn is_dir(&self, path: &str) -> Result<bool, Failure> {
        let (anchor, _) = self.0.connected().await?;
        match Self::leads_to_dir(&anchor, path).await {
            Err(why) if [Errno::ENOENT as i32, Errno::ENOTDIR as i32].contains(&why.errno) => {
                Ok(false)
            }
            Err(why) => {
                let doing = format!("could not look at {path}");
                Err(self.0.failed(&why, &doing, false, None, Some(&anchor)))
            }
            Ok(there) => Ok(there),
        }
    }

    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure> {
        let (anchor, _) = self.0.connected().await?;
        let said = anchor.fs("listdir", path, Value::Null).await;
        let doing = format!("could not list {path}");
        let said = said.map_err(|why| self.0.failed(&why, &doing, false, None, Some(&anchor)))?;
        let held = said["entries"].as_array().into_iter().flatten();
        let held = held.map(|one| entry(one, one["name"].as_str().unwrap_or("")));
        Ok(held.collect())
    }

    async fn stat(&self, path: &str) -> Result<Entry, Failure> {
        let (anchor, _) = self.0.connected().await?;
        let said = anchor.fs("stat", path, Value::Null).await;
        let doing = format!("could not look at {path}");
        let said = said.map_err(|why| self.0.failed(&why, &doing, true, None, Some(&anchor)))?;
        Ok(entry(&said, paths::name(path)))
    }

    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure> {
        let (anchor, _) = self.0.connected().await?;
        let moved = anchor
            .fs("rename", "", json!({"src": path, "dst": to}))
            .await;
        let doing = format!("could not move {path} to {to}");
        moved.map_err(|why| self.0.failed(&why, &doing, false, None, Some(&anchor)))?;
        Ok(())
    }

    async fn pty(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        cols: u16,
        rows: u16,
    ) -> Result<Terminal, Failure> {
        if !work.while_wanted(self.is_dir(cwd)).await? {
            return Err(unavailable(format!("the workdir {cwd} is not there")));
        }
        let (anchor, _) = work.while_wanted(self.0.connected()).await?;
        let window = (cols, rows);
        let opened = FarPty::start(self.0.clone(), anchor, work, argv, cwd, window).await?;
        let opened = Arc::new(opened);
        Ok((opened.clone(), opened))
    }

    /// Nothing there marks a copy for other processes: a hold is this process's alone.
    async fn claim(&self, _path: &str) -> Result<Option<Claim>, Failure> {
        Ok(None)
    }

    /// The anchors of the workspaces in it are let go of first.
    async fn remove(&self, work: &Arc<Work>, path: &str) -> Result<(), Failure> {
        self.let_go_of(path).await;
        match work.while_wanted(self.stat(path)).await {
            Err(why) if why.kind == kind::NOT_FOUND => return Ok(()),
            Err(why) => return Err(why),
            Ok(there) if there.kind == EntryKind::Dir => {
                return removes(self, work, path).await;
            }
            Ok(_) => {}
        }
        let (anchor, _) = work.while_wanted(self.0.connected()).await?;
        work.goes_on()?;
        let unlinks = async {
            match anchor.fs("unlink", path, Value::Null).await {
                Err(why) if why.errno != Errno::ENOENT as i32 => {
                    let doing = format!("could not remove {path}");
                    Err(self.0.failed(&why, &doing, false, None, Some(&anchor)))
                }
                _ => Ok(()),
            }
        };
        work.while_open(unlinks).await
    }

    /// Each is closed once no call goes through it any more. The next relative path under one of
    /// the workspaces has it opened again.
    async fn let_go_of(&self, under: &str) {
        let mut state = lock(&self.0.state);
        state.scopes.retain(|root, _| !paths::is_under(root, under));
    }

    async fn close(&self) {
        // First, so that whatever is opened meanwhile is not kept.
        self.0.closed.cancel();
        let anchor = lock(&self.0.state).anchor.take();
        if let Some(anchor) = anchor {
            anchor.close().await;
        }
        self.0.cuts().await;
    }
}
