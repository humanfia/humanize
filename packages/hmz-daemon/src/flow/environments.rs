//! What a flow does with the environments it is handed: runs commands, moves files, and makes
//! others of them.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Weak};
use std::time::Duration;

use crate::wire::flow::{
    Amount, Bytes, Derivation, Destroyed, EnvExecParams, EnvHandle, EnvSetenvParams, ErrorKind,
    ExecResult,
};
use crate::wire::pyjson::quoted;
use async_trait::async_trait;
use serde_json::json;
use tokio::sync::oneshot;

use super::epic::Epic;
use super::failing::failure;
use super::held::{Env, Listed, Place, View};
use super::letting::{Handed, lets_go};
use super::mixins::{self, Granted};
use super::tree::{Call, Releasable};
use crate::envs::taken_now;
use crate::seam::Failure;
use crate::seam::env::{Command, EnvDriver};
use crate::session::lock;

/// A temporary copy or a scratch directory, removed through what it was made through.
struct Made {
    me: Weak<Self>,
    epic: Weak<Epic>,
    call: Arc<Call>,
    through: Arc<Place>,
    kind: Destroyed,
    name: String,
    /// What its environment knows it by.
    id: String,
    place: Arc<Place>,
    /// Whether it was removed: once is enough, and an error is not to be tried again.
    gone: AtomicBool,
}

/// A subdirectory or a worktree, of which nothing was made that is to be removed.
struct Derived {
    epic: Weak<Epic>,
    place: Arc<Place>,
}

fn said(kind: Destroyed) -> &'static str {
    match kind {
        Destroyed::TempClone => "temp_clone",
        Destroyed::Scratch => "scratch",
    }
}

async fn destroys(at: &dyn EnvDriver, kind: Destroyed, id: &str) -> Result<(), Failure> {
    match kind {
        Destroyed::TempClone => at.destroy_temp_clone(id).await,
        Destroyed::Scratch => at.destroy_scratch(id).await,
    }
}

#[async_trait]
impl Releasable for Made {
    async fn release(&self) -> Result<(), Failure> {
        if self.gone.swap(true, Ordering::SeqCst) {
            return Ok(());
        }
        self.place.gone();
        if let Some(me) = self.me.upgrade() {
            let me: Arc<dyn Releasable> = me;
            self.call.drops(&me);
        }
        destroys(&*self.through.driver, self.kind, &self.id).await?;
        if let Some(epic) = self.epic.upgrade() {
            lock(&epic.held).forgets(self.through.number, said(self.kind), &self.name);
            epic.changed();
        }
        Ok(())
    }

    fn is_of(&self, through: u64, kind: &str, name: &str) -> bool {
        self.through.number == through && said(self.kind) == kind && self.name == name
    }
}

#[async_trait]
impl Releasable for Derived {
    async fn release(&self) -> Result<(), Failure> {
        self.place.gone();
        if let Some(epic) = self.epic.upgrade() {
            lock(&epic.held).drops(&self.place);
            epic.changed();
        }
        self.place.driver.released().await;
        Ok(())
    }
}

/// What a scratch directory typed for less is granted: it is no git repository.
fn typed(role: &str, granted: &Granted, asked: &[String]) -> Result<Granted, Failure> {
    let mut left = granted.clone();
    left.retain(|one| one != mixins::GIT && one != mixins::GIT_WORKTREE);
    let asked = mixins::declared(asked);
    let Some(names) = mixins::lacking(&asked, &left) else {
        return Ok(asked);
    };
    let why = format!(
        "{role}: a scratch directory cannot be {names}: it is no git repository, and has only \
         what its environment was granted"
    );
    Err(failure(ErrorKind::CapabilityMissing, why))
}

/// What one derivation is: what it takes, how it is said, and what is made of it, if anything
/// is.
fn step(
    how: &Derivation,
) -> (
    &'static str,
    &'static str,
    String,
    Option<(Destroyed, &str)>,
) {
    let text = |one: &Option<String>| one.clone().unwrap_or_default();
    match how {
        Derivation::Subdir { subdir } => (
            mixins::SUBDIR,
            "derive_subdir",
            format!("subdir({subdir})"),
            None,
        ),
        Derivation::Worktree { r#ref, dir } => (
            mixins::GIT_WORKTREE,
            "derive_worktree",
            format!("worktree({},{})", text(r#ref), text(dir)),
            None,
        ),
        Derivation::TempClone { id } => (
            mixins::TEMPORARY_CLONE,
            "derive_temp_clone",
            format!("temp_clone({id})"),
            Some((Destroyed::TempClone, id)),
        ),
        Derivation::Scratch { id, .. } => (
            mixins::SCRATCH,
            "derive_scratch",
            format!("scratch({id})"),
            Some((Destroyed::Scratch, id)),
        ),
    }
}

impl Epic {
    fn origin(&self) -> &str {
        self.origin.get().map_or("", String::as_str)
    }

    /// What an environment knows a temporary copy or a scratch directory by that a flow calls so:
    /// one of its line's alone. No epic's name has a `/` in it.
    fn of_line(&self, name: &str) -> String {
        format!("{name}/{}", self.origin())
    }

    /// Keeps a snapshot among those of its line.
    pub async fn snapshot(&self, id: &str, name: Option<&str>) -> Result<String, Failure> {
        let env = self.granted(id, mixins::GIT, "snapshot")?;
        let name = name.map_or_else(taken_now, str::to_owned);
        let name = format!("{}/{name}", self.origin());
        env.view.place.driver.snapshot(Some(&name)).await
    }

    /// An environment a flow may do something with: one granted it, of a call that goes on.
    pub fn granted(&self, id: &str, mixin: &str, what: &str) -> Result<Arc<Env>, Failure> {
        let env = self.env(id)?;
        env.view.needs(mixin, what)?;
        env.call.goes_on()?;
        Ok(env)
    }

    /// What the machine of an environment has of one thing, as last measured.
    pub async fn amount(&self, id: &str, of: Amount) -> Result<u64, Failure> {
        let driver = self.env(id)?.view.place.driver.clone();
        // The first to ask for the GPUs of this machine waits for `nvidia-smi`.
        let measured = tokio::task::spawn_blocking(move || match of {
            Amount::CpuCount => driver.hardware_but_gpus().cpus.into(),
            Amount::Memory => driver.hardware_but_gpus().memory,
            Amount::GpuCount => driver.hardware().gpus.into(),
            Amount::GpuMemory => driver.hardware().gpu_memory,
        });
        let unmeasured = |_| failure(ErrorKind::InternalError, "The machine was not measured.");
        measured.await.map_err(unmeasured)
    }

    pub async fn executes(&self, said: EnvExecParams) -> Result<ExecResult, Failure> {
        let refused = |why: &str| Err(failure(ErrorKind::InvalidParams, why));
        let (command, mixin, what) = match (said.argv, said.script) {
            (Some(argv), None) if !argv.is_empty() => (Command::Argv(argv), mixins::SHELL, "exec"),
            (None, Some(script)) => (Command::Script(script), mixins::BASH, "a script exec"),
            _ => return refused("exec takes one command: an argv, or a script"),
        };
        let limit = match said.timeout {
            None | Some(0.0) => None,
            Some(limit) => match Duration::try_from_secs_f64(limit) {
                Ok(limit) => Some(limit),
                Err(_) => return refused("a timeout is 0 seconds or more"),
            },
        };
        let env = self.granted(&said.env, mixin, what)?;
        let place = &env.view.place;
        let variables = lock(&place.variables).clone();
        let ran = place.driver.exec(command, limit, &variables).await?;
        Ok(ExecResult {
            returncode: ran.status.into(),
            stdout: ran.stdout,
            stderr: ran.stderr,
        })
    }

    pub fn sets(&self, said: EnvSetenvParams) -> Result<(), Failure> {
        let EnvSetenvParams { env, name, value } = said;
        let refused = |why| Err(failure(ErrorKind::ValueError, why));
        if name.is_empty() || name.contains(['=', '\0']) {
            return refused(format!("{} is not a variable's name", quoted(&name)));
        }
        if value.as_ref().is_some_and(|one| one.contains('\0')) {
            return refused(format!("the value of {name} is not a string without NUL"));
        }
        let env = self.granted(&env, mixins::SHELL, "setenv")?;
        let mut variables = lock(&env.view.place.variables);
        match variables.iter_mut().find(|one| one.0 == name) {
            Some(held) => held.1 = value,
            None => variables.push((name, value)),
        }
        Ok(())
    }

    pub async fn reads(&self, id: &str, path: &str) -> Result<Bytes, Failure> {
        let env = self.granted(id, mixins::FILES, "read")?;
        let read = env.view.place.driver.read(path).await?;
        Ok(Bytes::of(&read))
    }

    pub async fn writes(&self, id: &str, path: &str, data: &Bytes) -> Result<(), Failure> {
        let env = self.granted(id, mixins::FILES, "write")?;
        let data = data
            .decode()
            .map_err(|why| failure(ErrorKind::InvalidParams, why.to_string()))?;
        env.view.place.driver.write(path, &data).await
    }

    /// Makes another environment of one, which goes on whoever gives up waiting for it: only
    /// once it is made is there something to let go of.
    pub async fn derives(&self, id: &str, how: Derivation) -> Result<EnvHandle, Failure> {
        let (mixin, what, ..) = step(&how);
        let env = self.env(id)?;
        env.view.needs(mixin, what)?;
        let granted = match &how {
            Derivation::Scratch {
                capabilities: Some(asked),
                ..
            } => Arc::new(typed(&env.view.role, &env.view.granted, asked)?),
            _ => env.view.granted.clone(),
        };
        env.call.goes_on()?;
        let (tells, told) = oneshot::channel();
        let me = self.own();
        self.reaps(async move {
            let made = me.makes(&env, &how, granted).await;
            let _ = tells.send(made.map(|(handle, by)| Handed::new(me.clone(), handle, by)));
        });
        let made = told
            .await
            .map_err(|_| failure(ErrorKind::InternalError, "The environment was not made."))??;
        Ok(made.takes())
    }

    /// Makes one, and answers what is to be let go of where nobody waits for it any more.
    async fn makes(
        &self,
        env: &Env,
        how: &Derivation,
        granted: Arc<Granted>,
    ) -> Result<(EnvHandle, Option<Arc<dyn Releasable>>), Failure> {
        let (view, call) = (&env.view, &env.call);
        let through = &view.place;
        let driver = match how {
            Derivation::Subdir { subdir } => through.driver.subdir(subdir).await?,
            Derivation::Worktree { r#ref, dir } => {
                let at = through.driver.worktree(r#ref.as_deref(), dir.as_deref());
                at.await?
            }
            Derivation::TempClone { id } => {
                let run = self.record.get().and_then(|one| one.path().file_name());
                let run = run.map(|one| one.to_string_lossy()).unwrap_or_default();
                let holder = format!("{run}/{}", env.id);
                through
                    .driver
                    .temp_clone(&self.of_line(id), &holder)
                    .await?
            }
            Derivation::Scratch { id, .. } => through.driver.scratch(&self.of_line(id)).await?,
        };
        let (_, _, step, made) = step(how);
        let known = lock(&self.held).of(&driver);
        // What was there before goes on, whatever becomes of who asked for it once more.
        let fresh = known.is_none();
        let place = known.unwrap_or_else(|| {
            lock(&self.derived).push(driver.clone());
            Place::new(self.number(), driver)
        });
        let variables = lock(&through.variables).clone();
        *lock(&place.variables) = variables;
        let derived = View {
            place: place.clone(),
            granted,
            role: view.role.clone(),
            chain: format!("{}#{step}", view.chain),
        };
        let through_it =
            made.map(|(kind, name)| (through.number, said(kind).to_owned(), name.to_owned()));
        self.holds(Listed {
            place: place.clone(),
            role: derived.role.clone(),
            chain: derived.chain.clone(),
            parent: Some(view.chain.clone()),
            declared: view.granted.clone(),
            made: through_it,
            named: true,
        });
        let by: Arc<dyn Releasable> = match made {
            None => Arc::new(Derived {
                epic: self.me.clone(),
                place: place.clone(),
            }),
            Some((kind, name)) => Arc::new_cyclic(|me| Made {
                me: me.clone(),
                epic: self.me.clone(),
                call: call.clone(),
                through: through.clone(),
                kind,
                name: name.to_owned(),
                id: self.of_line(name),
                place: place.clone(),
                gone: AtomicBool::new(false),
            }),
        };
        place.is_let_go_by(by.clone());
        let keeps = made.is_some() && self.journal.get().is_some();
        let held = match (made, self.journal.get()) {
            (None, _) => true,
            // Kept, for the epic to be picked up in.
            (Some((kind, name)), Some(journal)) => {
                journal.notes(&json!({
                    "t": "tmp",
                    "id": call.journaled,
                    "env": derived.role,
                    "kind": said(kind),
                    "name": name,
                    "chain": derived.chain,
                    "workdir": place.driver.workdir(),
                }));
                true
            }
            (Some((kind, name)), None) => {
                // The same one made again is one thing to remove.
                call.unmakes(through.number, said(kind), name);
                call.holds(by.clone())
            }
        };
        if !held {
            lets_go(&*by).await;
            call.goes_on()?;
        }
        let gives_back = (fresh && !keeps).then_some(by);
        Ok((self.hands_env(&derived, call), gives_back))
    }

    pub async fn destroys(&self, id: &str, kind: Destroyed, name: &str) -> Result<(), Failure> {
        let (mixin, what) = match kind {
            Destroyed::TempClone => (mixins::TEMPORARY_CLONE, "destroy_temp_clone"),
            Destroyed::Scratch => (mixins::SCRATCH, "destroy_scratch"),
        };
        let env = self.granted(id, mixin, what)?;
        let me = self.own();
        let name = name.to_owned();
        let destroyed = self.does(async move {
            let through = &env.view.place;
            destroys(&*through.driver, kind, &me.of_line(&name)).await?;
            env.call.unmakes(through.number, said(kind), &name);
            lock(&me.held).forgets(through.number, said(kind), &name);
            me.changed();
            Ok(())
        });
        destroyed.await
    }

    /// Lets go of an environment the flow acquired or derived. Done already, it does nothing.
    pub async fn releases(&self, id: &str) -> Result<(), Failure> {
        let env = self.env(id)?;
        let Some(by) = env.view.place.lets_go(&env.view.role)? else {
            return Ok(());
        };
        env.call.drops(&by);
        self.does(async move { by.release().await }).await
    }

    /// Waits for something that goes on where whoever asked for it gives it up.
    pub async fn does<T: Send + 'static>(
        &self,
        work: impl Future<Output = Result<T, Failure>> + Send + 'static,
    ) -> Result<T, Failure> {
        let (tells, told) = oneshot::channel();
        self.reaps(async move {
            let _ = tells.send(work.await);
        });
        told.await
            .unwrap_or_else(|_| Err(failure(ErrorKind::InternalError, "It was not carried out.")))
    }
}
