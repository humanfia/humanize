//! One program started for a harness driver, from its start until none of its processes is left.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::json;
use tokio::sync::{Semaphore, mpsc, oneshot, watch};
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use super::attending::Attending;
use super::tree::{Marks, Tree};
use super::{LEAVING, Of, Task, Tasks, broken};
use crate::coganchor::running::{Running, Status, Stream};
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::session::lock;
use crate::trace::own::Hosted;
use crate::wire::harness::{
    ErrorKind, Looked, OUTPUT, ProcessExitedParams, ProcessLookResult, ProcessOutputParams,
    ProcessRunResult, ProcessStopResult, ProcessWriteResult, Reach, Written, method,
};
use crate::wire::{Call, Fault, Peer};

/// The most of what a program wrote that is sent and not acknowledged, both streams together.
const UNACKNOWLEDGED: usize = 1 << 20;
/// What a message counts for at the least, so that a program that writes a byte at a time does
/// not have a million of them on their way.
const LEAST: usize = 1 << 10;
/// The most `process.run` answers of what a program wrote, both streams together.
const RAN: usize = 64 << 20;
/// How long a program that is stopped has to end by itself, where nothing says.
pub(super) const GRACE: Duration = Duration::from_secs(5);
/// How long is waited between two looks at what is left of one.
const AGAIN: Duration = Duration::from_millis(20);
/// How long what was killed is waited for before that is said to have failed.
const KILLED: Duration = Duration::from_secs(20);
/// How long a program that was just started is asked for what tells its processes: a Mac never says
/// it of a program that comes with the system.
const LEARNING: Duration = Duration::from_millis(if cfg!(target_os = "macos") { 200 } else { 500 });

/// What is typed at a program: some bytes, and whether its input then ends.
struct Typed {
    data: Vec<u8>,
    eof: bool,
    /// Whoever asked gives it up: what is left of it then is not typed.
    given_up: CancellationToken,
    /// Told once the program took it, or never will: whether it still runs.
    taken: oneshot::Sender<bool>,
}

/// Which of its processes a signal is for.
enum Whom {
    Program,
    All,
    These(Vec<i64>),
}

pub(super) struct Program {
    pub id: String,
    /// The session it is of, where it is of one.
    pub of: Option<Of>,
    pub running: Arc<Running>,
    /// Its processes, or None where they are not of this machine.
    tree: Option<Arc<Mutex<Tree>>>,
    /// Counts it among what the run started, until it has ended.
    hosted: Mutex<Option<Hosted>>,
    types: mpsc::UnboundedSender<Typed>,
    /// When what is left of it is killed, once it is being stopped.
    due: watch::Sender<Option<Instant>>,
    /// How stopping it came out, once it has.
    stopped: watch::Sender<Option<Result<Status, String>>>,
    /// Whether its end was told and taken: it is known from then on only to be asked about.
    told: AtomicBool,
    tasks: Tasks,
    attending: Arc<Attending>,
}

impl Program {
    pub fn new(
        (id, of): (String, Option<Of>),
        running: Running,
        (tree, hosted): (Option<Tree>, Option<Hosted>),
        tasks: Tasks,
        attending: Attending,
    ) -> Self {
        let (types, typed) = mpsc::unbounded_channel();
        let running = Arc::new(running);
        // Ends with whoever types at it, which is no later than this.
        tokio::spawn(typing(running.clone(), typed));
        Self {
            id,
            of,
            running,
            tree: tree.map(|tree| Arc::new(Mutex::new(tree))),
            hosted: Mutex::new(hosted),
            types,
            due: watch::Sender::new(None),
            stopped: watch::Sender::new(None),
            told: AtomicBool::new(false),
            tasks,
            attending: Arc::new(attending),
        }
    }

    /// Answers nothing of it more, and has all there is copied, as it has ended.
    fn lets_go(&self) {
        drop(lock(&self.hosted).take());
        self.attending.ending(&self.tasks);
    }

    /// Waits for that, once it was stopped, for as long as it takes to copy what little is left.
    pub async fn is_attended(&self) {
        let _ = tokio::time::timeout(KILLED, self.attending.ends(&self.tasks)).await;
    }

    /// Has what tells its processes be known, which only the program itself says, just as it was
    /// started: it may say anything later.
    pub async fn learns(&self, marks: Marks) {
        if let Some(tree) = &self.tree {
            learns(tree, marks).await;
        }
    }

    pub fn is_told(&self) -> bool {
        self.told.load(Ordering::SeqCst)
    }

    /// Types at it, after all that was typed before, and answers the call that asked for it: once
    /// the program took it, or it is given up.
    pub fn types(&self, data: Vec<u8>, eof: bool, call: Option<Call>) {
        let given_up = call.as_ref().map(|call| call.cancelled.clone());
        let given_up = given_up.unwrap_or_default();
        let (taken, took) = oneshot::channel();
        let typed = Typed {
            data,
            eof,
            given_up: given_up.clone(),
            taken,
        };
        // Its reader goes only with this.
        let _ = self.types.send(typed);
        let Some(call) = call else { return };
        tokio::spawn(async move {
            // Apart from what is typed before it, which may wait for as long as the program runs.
            let open = tokio::select! {
                biased;
                open = took => open.ok(),
                () = given_up.cancelled() => None,
            };
            match open {
                Some(open) => call.answer(json!(ProcessWriteResult { open })),
                None => call.fail(Fault::cancelled()),
            }
        });
    }

    /// Sends the driver all it writes, and then how it ended.
    pub async fn tells(self: Arc<Self>, to: Peer) {
        let budget = Arc::new(Semaphore::new(UNACKNOWLEDGED));
        while let Some((stream, data)) = self.running.read_most(OUTPUT).await {
            let size = data.len().max(LEAST) as u32;
            let room = budget.clone().acquire_many_owned(size).await;
            let room = room.expect("never closed");
            let output = ProcessOutputParams {
                process: self.id.clone(),
                stream: match stream {
                    Stream::Out => Written::Stdout,
                    Stream::Err => Written::Stderr,
                },
                data: STANDARD.encode(data),
            };
            // One whose driver is gone is being stopped.
            let Ok(mut asked) = to.request(method::PROCESS_OUTPUT, json!(output)) else {
                return;
            };
            tokio::spawn(async move {
                // An error acknowledges it as well: sent again, it would be there twice.
                let _ = asked.wait().await;
                drop(room);
            });
        }
        let _all = budget.acquire_many(UNACKNOWLEDGED as u32).await;
        let (code, signal) = ended(self.running.wait().await);
        self.lets_go();
        // What is not here by then still comes.
        tokio::select! {
            () = self.attending.ends(&self.tasks) => {}
            () = self.attending.given_up() => {}
        }
        let exited = ProcessExitedParams {
            process: self.id.clone(),
            code,
            signal,
        };
        let _ = to.call(method::PROCESS_EXITED, json!(exited)).await;
        self.told.store(true, Ordering::SeqCst);
    }

    /// Reads it to its end, or stops it: as its time is over, where the call is given up, or as
    /// it writes more than is answered.
    pub async fn runs(
        self: Arc<Self>,
        within: Option<Duration>,
        given_up: impl Future<Output = ()>,
    ) -> Result<ProcessRunResult, Fault> {
        let mut said = [Vec::new(), Vec::new()];
        let mut reads = async || {
            while let Some((stream, data)) = self.running.read_most(OUTPUT).await {
                said[usize::from(stream == Stream::Err)].extend(data);
                if said[0].len() + said[1].len() > RAN {
                    return false;
                }
            }
            true
        };
        let over = async {
            match within {
                Some(within) => tokio::time::sleep(within).await,
                None => std::future::pending().await,
            }
        };
        tokio::pin!(over, given_up);
        let timed_out = tokio::select! {
            fits = reads() => {
                if !fits {
                    self.stops(Duration::ZERO).await?;
                    let why = format!("The program wrote more than {RAN} bytes.");
                    return Err(ErrorKind::TooLarge.fault(why));
                }
                false
            }
            () = &mut over => true,
            () = &mut given_up => {
                self.stops(GRACE).await?;
                return Err(Fault::cancelled());
            }
        };
        if timed_out {
            // What it says as it ends is read as well, for it not to wait on that.
            let (stopped, fits) = tokio::join!(self.stops(GRACE), reads());
            stopped?;
            if !fits {
                let why = format!("The program wrote more than {RAN} bytes.");
                return Err(ErrorKind::TooLarge.fault(why));
            }
        }
        let (code, signal) = ended(self.running.wait().await);
        // It may have been the CLI, whose log its driver reads next. One whose time is over, or whom
        // nobody waits for, does not wait for that either, and it comes all the same.
        self.lets_go();
        if !timed_out {
            tokio::select! {
                () = self.attending.ends(&self.tasks) => {}
                () = &mut over => {}
                () = &mut given_up => return Err(Fault::cancelled()),
            }
        }
        let [out, err] = said.map(|one| STANDARD.encode(one));
        Ok(ProcessRunResult {
            code,
            signal,
            out,
            err,
            timed_out,
        })
    }

    /// Sends it a signal, all it started, or these of them. What has ended is passed over.
    pub async fn signals(
        &self,
        signal: i32,
        to: Reach,
        pids: Option<Vec<i64>>,
    ) -> Result<(), Fault> {
        let is = match (pids, to, &self.tree) {
            (Some(_), _, None) => {
                let why = "The program runs on another machine, whose processes are not its own.";
                return Err(ErrorKind::UnsupportedOperation.fault(why));
            }
            (None, to, None) => {
                let sent = self.running.sends(signal, to == Reach::Tree).await;
                return sent.map_err(broken);
            }
            (Some(pids), _, Some(_)) => Whom::These(pids),
            (None, Reach::Tree, Some(_)) => Whom::All,
            // The controller would tell all of its process group.
            (None, Reach::Program, Some(_)) => Whom::Program,
        };
        self.looks(move |tree| {
            for (one, _) in tree.looks() {
                let is = match &is {
                    Whom::Program => tree.is_root(&one),
                    Whom::All => true,
                    Whom::These(pids) => pids.contains(&one.pid.into()),
                };
                if is {
                    tree.sends(&one, signal);
                }
            }
        })
        .await;
        Ok(())
    }

    async fn looks<T: Send + 'static>(
        &self,
        asks: impl FnOnce(&mut Tree) -> T + Send + 'static,
    ) -> Option<T> {
        looks(self.tree.as_ref()?, asks).await
    }

    pub async fn looked(&self) -> ProcessLookResult {
        let tree = self.looks(Tree::looks).await;
        let looked = tree.map(|all| {
            let of = all.into_iter().map(|(one, about)| Looked {
                pid: one.pid.into(),
                parent: one.ppid.into(),
                started: about.began,
                cpu_ms: (about.cpu * 1000.0) as i64,
            });
            of.collect()
        });
        let waiting = self.attending.waiting().try_into();
        ProcessLookResult {
            running: self.running.status().is_none(),
            waiting: waiting.unwrap_or_default(),
            tree: looked,
        }
    }

    /// Ends it with all it started, and answers how it ended once none of them is left: each is
    /// asked to end, and killed once `grace` is over. Asked again, the earlier end counts.
    pub async fn stops(self: &Arc<Self>, grace: Duration) -> Result<ProcessStopResult, Fault> {
        let due = Instant::now() + grace;
        let mut first = false;
        self.due.send_if_modified(|held| {
            first = held.is_none();
            let sooner = held.is_none_or(|held| due < held);
            if sooner {
                *held = Some(due);
            }
            sooner
        });
        if first {
            let me = self.clone();
            // Whether or not whoever asked still waits.
            self.tasks.runs(async move {
                let how = me.ends().await;
                // Its driver may be gone, and nobody else see to that; or start the next at once.
                me.lets_go();
                me.stopped.send_replace(Some(how));
            });
        }
        let mut stopped = self.stopped.subscribe();
        let how = stopped.wait_for(Option::is_some).await;
        let how = how
            .ok()
            .and_then(|how| how.clone())
            .expect("just waited for");
        let (code, signal) = ended(how.map_err(|why| ErrorKind::InternalError.fault(why))?);
        Ok(ProcessStopResult { code, signal })
    }

    /// Ends one that nobody asks of any more, `starting` being held until it has.
    pub fn leaves(self: Arc<Self>, starting: Option<Task>) {
        self.tasks.clone().runs(async move {
            let _starting = starting;
            if let Err(why) = self.stops(LEAVING).await {
                logs(format_args!("a program that was given up: {why}"));
            }
        });
    }

    async fn ends(&self) -> Result<Status, String> {
        let mut due = self.due.subscribe();
        let over = |due: Option<Instant>| due.is_none_or(|due| Instant::now() >= due);
        if self.tree.is_none() {
            // Where its processes are not to be seen, whoever started it sees to them.
            let _ = self.running.sends(libc::SIGTERM, true).await;
            while self.running.status().is_none() && !over(*due.borrow()) {
                tokio::select! {
                    _ = self.running.wait() => {}
                    () = tokio::time::sleep(AGAIN) => {}
                }
            }
            if self.running.status().is_none() {
                let _ = self.running.kill().await;
            }
            return self.ended().await;
        }
        let mut asked = std::collections::HashSet::new();
        // One that is just becoming another program is not to be told from anybody's: there are
        // none left only once there were none twice.
        let mut none = 0;
        loop {
            let kills = over(*due.borrow_and_update());
            let mut before = std::mem::take(&mut asked);
            // Each is asked once: some take a second time for being told to hurry.
            let (left, before) = self
                .looks(move |tree| {
                    let all = tree.looks();
                    for (one, _) in &all {
                        if before.insert((one.pid, one.started)) {
                            tree.sends(one, libc::SIGTERM);
                        }
                        if kills {
                            tree.sends(one, libc::SIGKILL);
                        }
                    }
                    (all.len(), before)
                })
                .await
                .ok_or("its processes cannot be looked at")?;
            asked = before;
            none = if left == 0 { none + 1 } else { 0 };
            if none == 2 {
                break;
            }
            let late = due
                .borrow()
                .is_some_and(|due| Instant::now() > due + KILLED);
            if late {
                return Err(format!("{left} of its processes do not end"));
            }
            tokio::time::sleep(AGAIN).await;
        }
        self.ended().await
    }

    /// How it ended, once none of its processes is left. What it wrote last may still be held.
    async fn ended(&self) -> Result<Status, String> {
        self.running.lets_go();
        let ended = tokio::time::timeout(KILLED, self.running.wait());
        ended
            .await
            .map_err(|_| "its end was not told of".to_owned())
    }
}

/// Asks something of the processes of a program, which reads files of the system's.
async fn looks<T: Send + 'static>(
    tree: &Arc<Mutex<Tree>>,
    asks: impl FnOnce(&mut Tree) -> T + Send + 'static,
) -> Option<T> {
    let tree = tree.clone();
    let looks = tokio::task::spawn_blocking(move || asks(&mut lock(&tree)));
    looks.await.ok()
}

/// Asks a program that was just started for what tells its processes, for as long as it may be on
/// its way to being that program.
pub(super) async fn learns(tree: &Arc<Mutex<Tree>>, marks: Marks) {
    let until = Instant::now() + LEARNING;
    loop {
        let marks = marks.clone();
        let learns = looks(tree, move |tree| tree.learns(&marks)).await;
        if learns != Some(false) || Instant::now() > until {
            return;
        }
        tokio::time::sleep(AGAIN).await;
    }
}

/// How a program ended, as this wire says it: by an exit code, by a signal, or, where nobody
/// knows, by neither.
fn ended(status: Status) -> (Option<i64>, Option<i64>) {
    match status {
        Status::Exited(code) => (Some(code.into()), None),
        Status::Signaled(signal) => (None, Some(signal.into())),
        Status::Stopped => (None, Some(libc::SIGKILL.into())),
        Status::Lost => (None, None),
    }
}

/// Types what it is told to, in that order.
async fn typing(running: Arc<Running>, mut typed: mpsc::UnboundedReceiver<Typed>) {
    while let Some(one) = typed.recv().await {
        let types = async {
            if !one.data.is_empty() {
                running.write(&one.data).await?;
            }
            if one.eof {
                running.finish().await?;
            }
            Ok::<_, Failure>(())
        };
        // What a program that has ended, or closed its input, no longer reads is dropped.
        let done = one.given_up.run_until_cancelled(types).await;
        if done.is_some() {
            let _ = one.taken.send(running.status().is_none());
        }
    }
}
