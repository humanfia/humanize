//! One epic as a host drives it: its flow run once it has begun, and all it made let go of.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::{Duration, Instant};

use crate::wire::Fault;
use crate::wire::flow::{ErrorKind, FlowRunResult, WorkerCall, method};
use async_trait::async_trait;
use futures_util::future::join_all;
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::calls::REAP;
use super::declares::reads;
use super::epic::Epic;
use super::failing::{answered, failure};
use super::loading::refused;
use super::ready::Reloads;
use super::sessions::{KEPT, MEMORY};
use super::spare::After;
use super::starting::labeled;
use super::steps::Steps;
use super::tree::Call;
use super::worker::{Launch as WorkerLaunch, Worker};
use super::workers::Workers;
use crate::host::Board;
use crate::lifecycle::logs;
use crate::plugins::waited;
use crate::run::ending::ending;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::money::{Counting, Usage};
use crate::seam::reach::Controller;
use crate::seam::record::Ending;
use crate::seam::run::{Derived, HeldEnv, LiveCall, Outcome, Running, Told, apart};
use crate::session::lock;
use crate::trace::own;
use crate::trace::sampler::Sampler;

/// How long a flow that is forced is given to unwind.
const UNWINDING: Duration = Duration::from_secs(15);

/// One epic, loaded.
pub struct Flowing {
    pub(super) epic: Arc<Epic>,
    pub(super) controller: Option<Arc<dyn Controller>>,
    pub(super) workers: Arc<Workers>,
    /// Set as its flow is to unwind with no agent, and in no more than [`UNWINDING`].
    forced: CancellationToken,
    /// When it was first forced, which its time is counted from.
    forced_at: OnceLock<Instant>,
    /// Set once its flow is not waited for any more.
    given_up: CancellationToken,
    begun: AtomicBool,
    /// What becomes of what its worker prints until it has loaded the flow, where that was told.
    pub(super) reloads: OnceLock<Arc<Reloads>>,
}

impl Flowing {
    pub fn new(
        epic: Arc<Epic>,
        controller: Option<Arc<dyn Controller>>,
        workers: Arc<Workers>,
    ) -> Arc<Self> {
        Arc::new(Self {
            epic,
            controller,
            workers,
            forced: CancellationToken::new(),
            forced_at: OnceLock::new(),
            given_up: CancellationToken::new(),
            begun: AtomicBool::new(false),
            reloads: OnceLock::new(),
        })
    }

    /// Runs the flow, once it is loaded and its record is in place, until it answers or is not
    /// waited for any more.
    async fn flows(&self, at: String) -> Result<Outcome, Failure> {
        let epic = &self.epic;
        let run = epic
            .talk()
            .starts(WorkerCall::FlowRun(Box::new(self.hands(at))));
        let id = run.id.clone();
        epic.arms(epic.root.get().expect("begun"));
        let answer = epic.talk().waits(run);
        let had_its_time = self.had_its_time();
        tokio::pin!(answer, had_its_time);
        let (mut told, mut shut) = (false, false);
        let said: Result<Value, Fault> = loop {
            tokio::select! {
                biased;
                said = &mut answer => break said,
                () = self.given_up.cancelled() => break Err(Fault::cancelled()),
                () = epic.stopping.cancelled(), if !told => {
                    told = true;
                    epic.talk().cancels(&id);
                }
                // Told to stop first: it unwinds by that, and not by what its turns fail with.
                () = self.forced.cancelled(), if !shut => {
                    shut = true;
                    if !told {
                        told = true;
                        epic.talk().cancels(&id);
                    }
                    epic.quiets();
                }
                () = &mut had_its_time => self.gives_up(),
            }
        };
        match said {
            Ok(said) => {
                let said: FlowRunResult = reads(method::FLOW_RUN, said)?;
                Ok(Outcome::Done(said.value))
            }
            // What its flow makes of its calls being refused is no failure of its own.
            Err(_) if self.given_up.is_cancelled() => Ok(Outcome::Stopped),
            Err(why) => {
                let why = answered(why);
                if why.is_cancelled() {
                    return Ok(Outcome::Stopped);
                }
                Err(why)
            }
        }
    }

    /// Waits until it was forced, and has had all the time that it is given then.
    async fn had_its_time(&self) {
        self.forced.cancelled().await;
        let clock = &self.epic.parts.clock;
        let until = *self.forced_at.get().expect("set before it is forced") + UNWINDING;
        let left = until.saturating_duration_since(clock.now());
        // Even a wait for nothing is not over at once, and whoever asks would go on meanwhile.
        if !left.is_zero() {
            clock.sleep(left).await;
        }
    }

    /// Lets go of what its calls made. Its worker, which hooks and tools of its flow are asked
    /// of meanwhile, is ended beside that once it had its time: it may answer nothing any more.
    async fn settles(&self, worker: &mut Option<Worker>) {
        let settles = self.epic.settles();
        tokio::pin!(settles);
        tokio::select! {
            biased;
            () = self.had_its_time() => {}
            () = &mut settles => return,
        }
        self.gives_up();
        let mut steps = Steps::default();
        let ends = async {
            if let Some(worker) = worker.take() {
                steps.takes(worker.ends(true)).await;
            }
        };
        // It is told first, so that nothing more is asked of it.
        tokio::join!(biased; ends, settles);
        steps.goes_on();
    }

    /// Ends it without waiting for its flow, whose every call is refused from here on.
    fn gives_up(&self) {
        self.epic.stopping.cancel();
        self.given_up.cancel();
        self.epic.ending.cancel();
    }

    /// Closes what was opened through the epic, and then its journal.
    async fn closes_made(&self) {
        let epic = &self.epic;
        let derived = std::mem::take(&mut *lock(&epic.derived));
        let clock = epic.parts.clock.clone();
        let closes = async move {
            for one in derived.into_iter().rev() {
                // One that hangs is let hang, and keeps none after it open.
                let closing = tokio::spawn(async move { one.close().await });
                tokio::select! {
                    _ = closing => {}
                    () = clock.sleep(REAP) => {}
                }
            }
        };
        self.waits(closes, "closing what a run made").await;
        if let Some(journal) = epic.journal.get().cloned() {
            let _ = tokio::task::spawn_blocking(move || journal.close()).await;
        }
    }

    /// What ends the epic where its own finite cost could not count what was spent, whatever
    /// the flow made of that.
    fn uncounted(&self) -> Option<Failure> {
        let epic = &self.epic;
        let cost = epic
            .launch
            .may_spend()
            .cost
            .filter(|one| one.most.is_finite())?;
        if epic.strict == Counting::Unknown || epic.usage().counting >= epic.strict {
            return None;
        }
        let kept = lock(&epic.uncounted).clone();
        Some(kept.unwrap_or_else(|| {
            let why = format!(
                "{}: what the run spent cannot be counted, so cost={} cannot hold it",
                epic.canonical(),
                super::budget::general(cost.most)
            );
            failure(ErrorKind::CostUnknown, why)
        }))
    }

    /// Marks what refused the epic: what its flow was never called for, or what Humanize would
    /// not let it go on spending for.
    fn judged(&self, why: Failure) -> Failure {
        let called = self.epic.is_called();
        let kind = why.kind.as_str();
        let unmet = matches!(
            kind,
            "RequirementError"
                | "MissingRole"
                | "CapabilityMissing"
                | "PermissionTooNarrow"
                | "ResourceUnmet"
                | "HarnessMismatch"
                | "ParamsError"
                | "FlowDefinitionError"
        );
        if (unmet && !called) || kind == "CostUnknown" {
            return refused(why);
        }
        why
    }

    /// Closes the agents the epic was given and the environments that came up for it. One that
    /// takes longer than what a call made may is closed all the same, and not waited for.
    async fn closes_given(&self) {
        let epic = self.epic.clone();
        let closes = async move {
            // At once: one that hangs keeps no other open.
            let agents = epic.loaded.agents.iter().flat_map(|one| &one.1);
            join_all(agents.map(|one| one.close())).await;
            let brought = std::mem::take(&mut *lock(&epic.brought));
            let brought = join_all(brought.iter().rev().map(|one| one.close()));
            // One that ended as it was brought up may be closing what fell short still: what
            // had begun has waited for all that already.
            let fell_short = async {
                if epic.root.get().is_none() {
                    epic.are_reaped(|| true).await;
                }
            };
            tokio::join!(brought, fell_short);
            if epic.record.get().is_some() && !epic.launch.spec.resumable {
                let sessions = epic.sessions();
                let _ = tokio::task::spawn_blocking(move || forgets(&sessions)).await;
            }
        };
        self.waits(closes, "closing what a run was given").await;
    }

    /// Carries something out to its end, and waits for that no longer than for what a call made.
    async fn waits(&self, work: impl Future<Output = ()> + Send + 'static, what: &str) {
        tokio::select! {
            _ = tokio::spawn(work) => {}
            () = self.epic.parts.clock.sleep(REAP) => {
                logs(format_args!("{what} took longer than 30 s; it goes on"));
            }
        }
    }

    /// Runs the flow until it is over, and leaves the worker it runs in, and what samples the
    /// programs it starts, for whoever ends them.
    async fn runs(
        &self,
        told: Arc<dyn Told>,
        (started, sampler): (&mut Option<Worker>, &mut Option<Sampler>),
    ) -> Result<Outcome, Failure> {
        let epic = &self.epic;
        let _ = epic.told.set(told.clone());
        let opened = tokio::select! {
            biased;
            () = epic.stopping.cancelled() => return Ok(Outcome::Stopped),
            opened = epic.brings_all_up() => opened.map_err(refused)?,
        };
        let _ = epic.opened.set(opened);
        // Stopped as it starts, it is let start and ended: dropped halfway, what it had started
        // would be left behind.
        let ready = match self.starts().await {
            Ok((worker, at)) => {
                let worker = started.insert(worker);
                let ready = async {
                    let params = async {
                        worker.takes().await?;
                        self.params(&at).await
                    };
                    let params = params.await;
                    if let Some(reloads) = self.reloads.get() {
                        let clock = &*epic.parts.clock;
                        reloads.ends(worker, clock, params.is_ok()).await;
                    }
                    Ok((params?, at))
                };
                tokio::select! {
                    biased;
                    () = epic.stopping.cancelled() => None,
                    ready = ready => Some(ready),
                }
            }
            // What was being put on another machine for it was cut short.
            Err(_) if epic.stopping.is_cancelled() => None,
            Err(why) => return Err(why),
        };
        // Made to its end, a stop come meanwhile or not: one let go of halfway is nobody's to end.
        let made = match ready {
            Some(Ok((params, at))) => self.records(params).await.map(|()| Some(at)),
            Some(Err(why)) => Err(why),
            // Stopped before its worker was ready, it is there as one that was stopped.
            None => {
                let params = epic.launch.admitted.params.clone();
                self.records(params).await.map(|()| None)
            }
        };
        // Of one whose journal could not be made too: it is there, and ends as any other.
        if let Some(record) = epic.record.get() {
            if epic.launch.profile_environment {
                *sampler = Some(Sampler::start(record.path(), own::roots));
            }
            told.began(record.path());
        }
        let at = made?;
        match (at, &epic.up().lacks) {
            (None, _) => Ok(Outcome::Stopped),
            (Some(_), Some(why)) => Err(why.clone()),
            (Some(at), None) => match self.flows(at).await {
                // Told to stop, it went without a word, or was signalled with this process's group.
                Err(_) if epic.stopping.is_cancelled() && epic.talk().is_lost() => {
                    Ok(Outcome::Stopped)
                }
                ran => ran,
            },
        }
    }

    /// Lets go of all a run made, and has its record say how it ended.
    async fn ends(
        &self,
        ran: Option<Result<Outcome, Failure>>,
        (mut worker, sampler): (Option<Worker>, Option<Sampler>),
        steps: &mut Steps,
    ) -> Result<Outcome, Failure> {
        let epic = &self.epic;
        let crashed = || Err(failure(ErrorKind::InternalError, "It panicked."));
        let mut ran = ran.unwrap_or_else(crashed);
        let has_begun = epic.root.get().is_some();
        if has_begun {
            steps.takes(self.settles(&mut worker)).await;
        }
        if let Some(worker) = worker {
            // One that nobody waits for any more was told nothing before.
            let had_its_time = self.forced.is_cancelled() && self.given_up.is_cancelled();
            steps.takes(worker.ends(had_its_time)).await;
        }
        if has_begun {
            self.closes_made().await;
            let accounted = steps.takes(async { self.accounts(ran) }).await;
            ran = accounted.unwrap_or_else(crashed);
        }
        // Before the record says it ended: whoever reads it then finds all of its profile.
        if let Some(sampler) = sampler {
            sampler.stop().await;
        }
        if steps.has_panicked() {
            // As whoever watches it is told, whatever it came to before.
            ran = crashed();
        }
        if let Some(record) = epic.record.get()
            && let Err(why) = record.end(recorded(&ran))
        {
            logs(format_args!(
                "how the run ended could not be written down: {why}"
            ));
        }
        if has_begun {
            ran.map_err(|why| self.judged(why))
        } else {
            ran
        }
    }

    /// Has the worker of the next epic be started ahead, where this process may have another: for
    /// one of the same flow, which is all that is known of it. Where the flow of this one did not
    /// answer, neither may the next.
    fn readies_next(&self, again: WorkerLaunch) {
        let epic = &self.epic;
        // Put elsewhere than in the workspace, no other is asked there what its flow declares.
        let is_here = epic.launch.flow_env.is_none();
        let has_answered = epic.is_called() && !epic.talk().is_lost();
        if is_here && has_answered && self.workers.starts_after(After::Epics) {
            let (places, clock) = (&epic.installed.places, epic.parts.clock.clone());
            self.workers.starts_ahead(again, places, clock);
        }
    }

    /// Says what the run spent, and what it came to in the light of that.
    fn accounts(&self, ran: Result<Outcome, Failure>) -> Result<Outcome, Failure> {
        let epic = &self.epic;
        let ran = match ran {
            Ok(Outcome::Stopped) => Ok(Outcome::Stopped),
            ran => match self.uncounted() {
                Some(why) => Err(why),
                None => ran,
            },
        };
        waited(|| {
            let settled = *lock(&epic.turning) == 0;
            epic.says_spent("usage", settled);
        });
        epic.accounted_for.store(true, Ordering::Relaxed);
        ran
    }
}

/// Removes what is of use only to whatever picks an epic up, where nothing can: what its roles
/// remembered, and what was kept of their conversations beside those of each harness.
fn forgets(sessions: &Path) {
    let _ = std::fs::remove_dir_all(sessions.join(MEMORY));
    for of in std::fs::read_dir(sessions).into_iter().flatten().flatten() {
        let _ = std::fs::remove_dir_all(of.path().join(KEPT));
    }
}

/// How a record says a run ended: as whoever watches it is told, by the same reading.
fn recorded(ran: &Result<Outcome, Failure>) -> Ending {
    let end = ending(ran.clone());
    match end.how {
        "done" => Ending::Done,
        "stopped" => Ending::Stopped,
        // Stopped by what it was allowed to spend, and not by any fault of its own.
        "budget" => Ending::Exceeded(end.error),
        _ => Ending::Failed(end.error),
    }
}

/// Has an epic end once nobody waits for it. One that is over already is not changed by it.
struct Abandoned(Arc<Flowing>);

impl Drop for Abandoned {
    fn drop(&mut self) {
        self.0.gives_up();
    }
}

fn live(call: &Call) -> Option<LiveCall> {
    let flow = call.flow.as_ref()?;
    let above = call.parent.as_ref().filter(|one| one.flow.is_some());
    let live = lock(&call.live);
    Some(LiveCall {
        number: call.number,
        id: call.journaled,
        parent: above.map(|one| one.number),
        canonical: flow.canonical.clone(),
        name: flow.name.clone(),
        depth: call.depth,
        since: call.began,
        done: live.done,
        total: live.total,
    })
}

#[async_trait]
impl Running for Flowing {
    fn kind(&self) -> &'static str {
        "flow"
    }

    fn flow(&self) -> &str {
        &self.epic.launch.flow.named
    }

    /// Of what a run says of itself, what only its agents, once they are open, say: `names`.
    /// All else is what it was admitted with, which whoever had it loaded holds.
    fn about(&self) -> Map<String, Value> {
        let names = self.epic.loaded.agents.iter().flat_map(|(role, drivers)| {
            let many = self.is_many(role);
            let drivers = drivers.iter().enumerate();
            drivers.map(move |(at, one)| (labeled(role, at, many), json!(one.name())))
        });
        let names: Map<String, Value> = names.collect();
        Map::from_iter([("names".to_owned(), Value::Object(names))])
    }

    fn budget(&self) -> Option<Value> {
        Some(self.epic.launch.told())
    }

    fn usage(&self) -> Usage {
        self.epic.usage()
    }

    fn at(&self) -> Option<PathBuf> {
        self.epic.record.get().map(|one| one.path().to_owned())
    }

    fn envs(&self) -> Vec<HeldEnv> {
        let held = lock(&self.epic.held);
        let mut ids: Vec<String> = Vec::new();
        let all = held.iter().map(|one| {
            let mut id = one.chain.clone();
            let mut count = 1;
            while ids.contains(&id) {
                count += 1;
                id = format!("{}~{count}", one.chain);
            }
            ids.push(id.clone());
            HeldEnv {
                id,
                role: one.role.clone(),
                driver: one.place.driver.clone(),
                derived: Derived {
                    chain: one.chain.clone(),
                    parent: one.parent.clone(),
                    declared: (*one.declared).clone(),
                },
            }
        });
        all.collect()
    }

    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        lock(&self.epic.held).roots()
    }

    fn calls(&self) -> Vec<LiveCall> {
        self.epic
            .going()
            .iter()
            .filter_map(|one| live(one))
            .collect()
    }

    fn board(&self) -> Option<Arc<Board>> {
        None
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        self.begun.store(true, Ordering::Relaxed);
        let _abandoned = Abandoned(self.clone());
        // A task of its own: whoever waits may go, and the worker is still ended, and what the
        // calls made still let go of.
        apart(async move {
            // One that panics lets go of all it made and was given too.
            let (mut steps, mut worker, mut sampler) = (Steps::default(), None, None);
            let ran = if self.epic.stopping.is_cancelled() {
                Some(Ok(Outcome::Stopped))
            } else {
                steps
                    .takes(self.runs(told, (&mut worker, &mut sampler)))
                    .await
            };
            let again = worker.as_ref().and_then(Worker::again);
            let ran = self.ends(ran, (worker, sampler), &mut steps).await;
            if let Some(ready) = &self.epic.launch.admitted.ready {
                ready.lets_go();
            }
            self.closes_given().await;
            if let Some(again) = again {
                self.readies_next(again);
            }
            steps.goes_on();
            ran
        })
        .await
    }

    fn stop(&self) {
        self.epic.stopping.cancel();
    }

    fn force(&self) {
        let _ = self.forced_at.set(self.epic.parts.clock.now());
        // Known to be forced before it is told to stop: its flow takes no other turn between.
        self.forced.cancel();
        self.epic.stopping.cancel();
    }
}

impl Drop for Flowing {
    /// Closes what one never run was given.
    fn drop(&mut self) {
        if self.begun.load(Ordering::Relaxed) {
            return;
        }
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let never = Self {
            epic: self.epic.clone(),
            controller: None,
            workers: self.workers.clone(),
            forced: CancellationToken::new(),
            forced_at: OnceLock::new(),
            given_up: CancellationToken::new(),
            begun: AtomicBool::new(true),
            reloads: OnceLock::new(),
        };
        runtime.spawn(async move { never.closes_given().await });
    }
}
