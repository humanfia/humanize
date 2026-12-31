//! What the driver of a harness has this process start for it, where it says that its owner
//! starts its CLIs: `process.*`, `home.*` and `work.read` of the contract.
//!
//! Every program is a turn of one session with the coganchor controller, which the driver's
//! process has to itself: opened as the first is started, and closed, with whatever is left of
//! them, once that process is gone. Nothing is started here in any other way.
//!
//! - `starting` composes what a program is started with, from what is asked and its account;
//! - `homes` holds what a home is made of, and says it to the controller;
//! - `program` is one that runs: what it writes, is typed and sent, and its end;
//! - `tree` knows its processes, for them to be looked at and ended;
//! - `attending` has one of a session answered what it calls back (`answering`), its tools over
//!   MCP (`mcp`), and what its CLI keeps on another machine copied here (`tailing`).
//!
//! What names a session is refused: nothing holds a program to a session's permission here yet.

mod answering;
mod attending;
mod homes;
mod mcp;
mod program;
mod starting;
mod tailing;
mod tree;

use std::collections::HashMap;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio::sync::{OnceCell, oneshot, watch};

use super::process::{READING, Routes, dumps, read};
use crate::coganchor::failure::{errno, is_gone};
use crate::coganchor::homes::Home as Kept;
use crate::coganchor::running::Running;
use crate::coganchor::turns::{Taking, Turn};
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};
use crate::session::lock;
use crate::wire::blob::{Blobs, names};
use crate::wire::fault::code;
use crate::wire::harness::{
    Account, DriverInfo, ErrorKind, HomeCloseParams, HomeOpenParams, HomeOpenResult,
    HomeWriteParams, PIECE, ProcessLookParams, ProcessRunParams, ProcessSignalParams,
    ProcessStartParams, ProcessStartResult, ProcessStopParams, ProcessWriteParams, Profile, Reach,
    Starts, WorkReadParams, method,
};
use crate::wire::line::longest;
use crate::wire::shape::Contract;
use crate::wire::{Call, Fault, Peer};
use attending::Attending;
use homes::{Home, Use};
use program::Program;
use starting::Asked;
#[cfg(test)]
pub(super) use tailing::{FREE, SAYS};
use tree::Tree;

/// The variable every program is told by, and all it starts: what a command under it reaches its
/// turn by where that has callbacks. Nothing answers at the one said here.
pub(super) const MARK: &str = "HMZ_CALLBACK";
/// How long the programs of a driver that is gone have to end by themselves.
const LEAVING: Duration = Duration::from_secs(2);
/// How long a driver is given to say what its harness is.
const DESCRIBING: Duration = Duration::from_secs(60);
/// How long the home of a driver that is gone is given to be written back.
const LONGEST: Duration = Duration::from_secs(10);
/// How long a home is tried to be closed whose program has just ended, and between two tries.
const CLOSING: Duration = Duration::from_secs(5);
const AGAIN: Duration = Duration::from_millis(20);

/// How long those being started, and those being ended, are waited for once the driver is gone.
const STARTING: Duration = Duration::from_secs(30);

/// Whether a method is one of these.
pub(super) fn serves(method: &str) -> bool {
    [
        method::HOME_OPEN,
        method::HOME_WRITE,
        method::HOME_CLOSE,
        method::PROCESS_START,
        method::PROCESS_RUN,
        method::PROCESS_WRITE,
        method::PROCESS_SIGNAL,
        method::PROCESS_STOP,
        method::PROCESS_LOOK,
        method::WORK_READ,
    ]
    .contains(&method)
}

/// What is under way, which the end of all waits for.
#[derive(Clone, Default)]
struct Tasks(Arc<watch::Sender<usize>>);

struct Task(Tasks);

impl Drop for Task {
    fn drop(&mut self) {
        self.0.0.send_modify(|count| *count -= 1);
    }
}

impl Tasks {
    fn runs(&self, does: impl Future<Output = ()> + Send + 'static) {
        self.0.send_modify(|count| *count += 1);
        let task = Task(self.clone());
        tokio::spawn(async move {
            does.await;
            drop(task);
        });
    }

    async fn end(&self) {
        let _ = self.0.subscribe().wait_for(|count| *count == 0).await;
    }
}

/// A program that is all but started.
struct Composed {
    id: String,
    mark: String,
    taking: Taking,
    home: Option<Use>,
    attending: Attending,
}

/// A program just started, which is ended where nobody takes it.
struct Begun {
    program: Option<Arc<Program>>,
    pid: Option<i32>,
}

impl Begun {
    fn taken(mut self) -> Arc<Program> {
        self.program.take().expect("it is taken once")
    }
}

impl Drop for Begun {
    fn drop(&mut self) {
        let runtime = tokio::runtime::Handle::try_current();
        if let (Some(program), Ok(_)) = (self.program.take(), runtime) {
            program.leaves();
        }
    }
}

/// The programs and the homes of one driver's process.
pub(super) struct Programs {
    me: Weak<Self>,
    controller: Option<Arc<dyn Controller>>,
    /// Whether its programs are of this machine, as all are that are of no session.
    here: bool,
    blobs: Arc<Blobs>,
    routes: Arc<Routes>,
    /// Whether the driver has its owner start its CLIs, once it said hello.
    starts: watch::Sender<Option<bool>>,
    session: OnceCell<Arc<dyn ControllerSession>>,
    about: OnceCell<Arc<Profile>>,
    state: Mutex<State>,
    tasks: Tasks,
    /// What the mark of each of its programs without callbacks begins with.
    mark: String,
    /// The marks of those with callbacks, which the controller gives them.
    marks: tree::Marks,
    /// Whether nothing is left of it.
    over: watch::Sender<bool>,
    /// Has the tests start what is of a session, for what is done beside it to be tested.
    #[cfg(test)]
    pub of_sessions: std::sync::atomic::AtomicBool,
}

#[derive(Default)]
struct State {
    ended: bool,
    homes: HashMap<String, Arc<Home>>,
    programs: HashMap<String, Arc<Program>>,
    copies: HashMap<String, Arc<tailing::Copies>>,
}

fn name() -> String {
    uuid::Uuid::new_v4().simple().to_string()
}

fn unsupported(why: &str) -> Fault {
    ErrorKind::UnsupportedOperation.fault(why)
}

/// What the controller refused, as this wire says it.
fn broken(why: Failure) -> Fault {
    let kind = match why.code {
        _ if is_gone(&why) => ErrorKind::HarnessDropped,
        _ if why.is_cancelled() => ErrorKind::Cancelled,
        Some(code::REFUSED | code::INVALID_PARAMS) => ErrorKind::InvalidParams,
        _ => ErrorKind::HarnessUnrecoverable,
    };
    kind.fault(why.message)
}

/// The same of a program that was not started.
fn unstarted(why: Failure) -> Fault {
    let none = [libc::ENOENT, libc::EACCES, libc::ENOEXEC, libc::ENOTDIR];
    match errno(&why) {
        Some(number) if none.contains(&number) => ErrorKind::HarnessNotInstalled.fault(why.message),
        _ => broken(why),
    }
}

/// Does something that waits for the machine's files.
async fn blocks<T: Send + 'static>(
    does: impl FnOnce() -> Result<T, Fault> + Send + 'static,
) -> Result<T, Fault> {
    let done = tokio::task::spawn_blocking(does).await;
    done.unwrap_or_else(|why| Err(broken(Failure::unanswered(&why))))
}

/// The account a call of no session names, which it is to do though it be none.
fn named(account: Option<&Option<Account>>) -> Result<Option<&Account>, Fault> {
    let said = account.map(Option::as_ref);
    said.ok_or_else(|| {
        ErrorKind::InvalidParams.fault("Without a session, `account` says whose it is, or null.")
    })
}

/// Why a program that never ran did not, as whoever was to start it wrote.
async fn last_said(running: &Running) -> String {
    let mut said = Vec::new();
    let reads = async {
        while let Some((_, more)) = running.read().await {
            said.extend(more);
        }
    };
    let _ = tokio::time::timeout(CLOSING, reads).await;
    said.truncate(4096);
    let said = String::from_utf8_lossy(&said);
    format!("The program could not be started: {}", said.trim())
}

impl Programs {
    /// Refuses what names a session.
    fn sessionless(&self, session: Option<&String>) -> Result<(), Fault> {
        #[cfg(test)]
        if self.of_sessions.load(std::sync::atomic::Ordering::Relaxed) {
            return Ok(());
        }
        let why = "This Humanize starts no program and opens no home of a session yet.";
        session.map_or(Ok(()), |_| Err(unsupported(why)))
    }

    pub fn new(
        controller: Option<Arc<dyn Controller>>,
        blobs: Arc<Blobs>,
        routes: Arc<Routes>,
    ) -> Arc<Self> {
        Self::of(controller, true, blobs, routes)
    }

    #[cfg(test)]
    pub fn elsewhere(
        controller: Arc<dyn Controller>,
        blobs: Arc<Blobs>,
        routes: Arc<Routes>,
    ) -> Arc<Self> {
        Self::of(Some(controller), false, blobs, routes)
    }

    fn of(
        controller: Option<Arc<dyn Controller>>,
        here: bool,
        blobs: Arc<Blobs>,
        routes: Arc<Routes>,
    ) -> Arc<Self> {
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            controller,
            here,
            blobs,
            routes,
            starts: watch::Sender::new(None),
            session: OnceCell::new(),
            about: OnceCell::new(),
            state: Mutex::default(),
            tasks: Tasks::default(),
            mark: name(),
            marks: tree::Marks::default(),
            over: watch::Sender::new(false),
            #[cfg(test)]
            of_sessions: std::sync::atomic::AtomicBool::default(),
        })
    }

    /// Takes in what the driver answered as it was said hello to.
    pub fn greeted(&self, starts: Option<Starts>) {
        self.starts.send_replace(Some(starts.is_some()));
    }

    /// Whether the driver has its owner start its CLIs.
    pub fn starts(&self) -> bool {
        *self.starts.borrow() == Some(true)
    }

    /// Set once nothing is left of what was started, after the driver's process is gone.
    pub fn over(&self) -> watch::Receiver<bool> {
        self.over.subscribe()
    }

    /// Takes a call of one of these methods.
    pub fn takes(&self, call: Call) {
        let said = *self.starts.borrow();
        match said {
            Some(true) => self.does(call),
            Some(false) => call.fail(unsupported(
                "Only a driver that says `starts` as it is said hello to has its owner do this.",
            )),
            // Its answer to that is on its way up, or it asks before it said anything.
            None => {
                let Some(me) = self.me.upgrade() else {
                    return;
                };
                tokio::spawn(async move {
                    let mut starts = me.starts.subscribe();
                    tokio::select! {
                        _ = starts.wait_for(Option::is_some) => {}
                        () = call.cancelled.cancelled() => return call.fail(Fault::cancelled()),
                    }
                    me.takes(call);
                });
            }
        }
    }

    /// What is asked of a program is done in the order it was asked in.
    fn does(&self, mut call: Call) {
        let params = std::mem::take(&mut call.params);
        let Some(me) = self.me.upgrade() else {
            return;
        };
        let does = call.method.clone();
        match does.as_str() {
            method::PROCESS_WRITE => {
                if let Err((call, why)) = self.types(read(params), call) {
                    call.fail(why);
                }
            }
            method::PROCESS_START => self.tasks.runs(async move {
                let started = me.starts_one(read(params), &call);
                match tokio::select! {
                    started = started => started,
                    () = call.cancelled.cancelled() => Err(Fault::cancelled()),
                } {
                    Ok((said, program)) => {
                        let to = call.peer.clone();
                        // Before anything is said of it.
                        call.answer(json!(said));
                        tokio::spawn(program.tells(to));
                    }
                    Err(why) => call.fail(why),
                }
            }),
            method::PROCESS_RUN => self.tasks.runs(async move {
                let ran = me.runs_one(read(params), &call).await;
                call.settled(ran.map(|ran| me.fits(method::PROCESS_RUN, ran)));
            }),
            _ => self.tasks.runs(async move {
                let answering = async {
                    match does.as_str() {
                        method::HOME_OPEN => {
                            let asked = read(params)?;
                            me.blobs.room(READING).await?;
                            let opened = me.opens(asked, &call.peer).await?;
                            Ok(me.fits(method::HOME_OPEN, json!(opened)))
                        }
                        method::HOME_WRITE => me.writes(read(params)?).await,
                        method::HOME_CLOSE => me.closes(read(params)?).await,
                        method::PROCESS_SIGNAL => {
                            let asked: ProcessSignalParams = read(params)?;
                            let program = me.program(&asked.process, false)?;
                            let to = asked.to.unwrap_or(Reach::Program);
                            program.signals(asked.signal, to, asked.pids).await?;
                            Ok(json!({}))
                        }
                        method::PROCESS_STOP => {
                            let asked: ProcessStopParams = read(params)?;
                            let program = me.program(&asked.process, true)?;
                            let grace = asked.grace_ms.map(Duration::from_millis);
                            let how = program.stops(grace.unwrap_or(program::GRACE)).await?;
                            Ok(json!(how))
                        }
                        method::PROCESS_LOOK => {
                            let asked: ProcessLookParams = read(params)?;
                            let program = me.program(&asked.process, true)?;
                            Ok(json!(program.looked().await))
                        }
                        _ => {
                            let asked: WorkReadParams = read(params)?;
                            me.sessionless(Some(&asked.session_id))?;
                            Ok(json!({}))
                        }
                    }
                };
                let answer = tokio::select! {
                    answer = answering => answer,
                    () = call.cancelled.cancelled() => Err(Fault::cancelled()),
                };
                call.settled(answer);
            }),
        }
    }

    /// An answer as a line holds it: let go of by its reader, which closes what it names.
    fn fits(&self, method: &str, mut answer: Value) -> Value {
        let shape = Contract::harness().result(method);
        let room = longest::DRIVER - super::process::AROUND;
        self.blobs.fit(&mut answer, shape, room, dumps);
        answer
    }

    /// Waits until the driver has let go of enough it was answered for one more long answer.
    async fn room(&self, call: &Call) -> Result<(), Fault> {
        tokio::select! {
            there = self.blobs.room(READING) => there,
            () = call.cancelled.cancelled() => Err(Fault::cancelled()),
        }
    }

    /// A program by its id: of one whose end was told, only what became of it is still asked.
    fn program(&self, id: &str, ended: bool) -> Result<Arc<Program>, Fault> {
        let found = lock(&self.state).programs.get(id).cloned();
        let found = found.filter(|one| ended || !one.is_told());
        found.ok_or_else(|| ErrorKind::NotFound.fault(format!("There is no process {id}.")))
    }

    #[expect(clippy::result_large_err, reason = "the call goes back to be failed")]
    fn types(
        &self,
        asked: Result<ProcessWriteParams, Fault>,
        call: Call,
    ) -> Result<(), (Call, Fault)> {
        let typed = asked.and_then(|asked| {
            let program = self.program(&asked.process, false)?;
            let data = STANDARD.decode(asked.data.unwrap_or_default());
            let data = data.map_err(|why| ErrorKind::InvalidParams.fault(why.to_string()))?;
            if data.len() as u64 > PIECE {
                let why = format!("More than {PIECE} bytes are written at once.");
                return Err(ErrorKind::InvalidParams.fault(why));
            }
            Ok((program, data, asked.eof == Some(true)))
        });
        match typed {
            Ok((program, data, eof)) => {
                program.types(data, eof, Some(call));
                Ok(())
            }
            Err(why) => Err((call, why)),
        }
    }

    async fn session(&self) -> Result<&Arc<dyn ControllerSession>, Fault> {
        let opens = async || {
            let none = || {
                let why = "There is no coganchor controller to start a program by.";
                ErrorKind::HarnessDropped.fault(why)
            };
            let controller = self.controller.as_ref().ok_or_else(none)?;
            controller.open().await.map_err(broken)
        };
        self.session.get_or_try_init(opens).await
    }

    /// What the driver says of its harness, asked of it once.
    async fn about(&self, peer: &Peer) -> Result<Arc<Profile>, Fault> {
        let asks = async || {
            let failed = |why: String| {
                let why = format!("The driver did not say what its harness is: {why}");
                ErrorKind::HarnessUnrecoverable.fault(why)
            };
            let asked = peer.call(method::DRIVER_INFO, json!({}));
            let said = tokio::time::timeout(DESCRIBING, asked).await;
            let said = said.map_err(|_| failed("it takes too long".to_owned()))?;
            let mut said = said.map_err(|why| failed(why.to_string()))?;
            let named = names(&said);
            let shape = Contract::harness().result(method::DRIVER_INFO);
            let restored = self.blobs.restore(&mut said, shape);
            named.iter().for_each(|id| self.blobs.close(id));
            restored?;
            let info: DriverInfo =
                serde_json::from_value(said).map_err(|why| failed(why.to_string()))?;
            Ok(Arc::new(info.profile))
        };
        self.about.get_or_try_init(asks).await.cloned()
    }

    /// Starts a program.
    async fn begins(&self, asked: Asked, peer: &Peer) -> Result<Begun, Fault> {
        self.sessionless(asked.session_id.as_ref())?;
        asked.checked()?;
        let account = match asked.session_id {
            // The one its session was opened with.
            Some(_) => asked.account.as_ref().and_then(Option::as_ref),
            None => named(asked.account.as_ref())?,
        };
        let profile = match account {
            Some(_) => Some(self.about(peer).await?),
            None => None,
        };
        let home = match &asked.home {
            Some(id) => Some(self.home(id)?.uses()?),
            None => None,
        };
        let attended = match &asked.session_id {
            Some(_) => Some(self.about(peer).await?),
            None => None,
        };
        let me = self.me.upgrade().ok_or_else(Fault::cancelled)?;
        let (mut to, begun) = oneshot::channel();
        self.tasks.runs(async move {
            // Nothing is started yet: one that is given up by now never is.
            let composed = tokio::select! {
                composed = me.composed(asked, profile, attended, home) => composed,
                () = to.closed() => return,
            };
            let begun = match composed {
                Ok(composed) if to.is_closed() || lock(&me.state).ended => {
                    composed.attending.unstarted(&me.tasks);
                    Err(Fault::cancelled())
                }
                // To its end, whether or not whoever asked still waits: until then its home is
                // in use.
                Ok(composed) => me.begun(composed).await,
                Err(why) => Err(why),
            };
            let _ = to.send(begun);
        });
        let failed = |_| Err(ErrorKind::InternalError.fault("Starting the program failed."));
        begun.await.unwrap_or_else(failed)
    }

    /// What a program is started with, and the controller opened for it.
    async fn composed(
        &self,
        asked: Asked,
        profile: Option<Arc<Profile>>,
        attended: Option<Arc<Profile>>,
        home: Option<Use>,
    ) -> Result<Composed, Fault> {
        let session = asked.session_id.clone();
        let has = (asked.callbacks != Some(false), asked.is_cli);
        let id = name();
        let mark = format!("{}{id}:/dev/null", self.mark);
        let marked = mark.clone();
        let (mut taking, home) = blocks(move || {
            let taking = asked.composed(profile.as_deref(), home.as_ref().map(Use::home), &marked);
            Ok((taking?, home))
        })
        .await?;
        self.session().await?;
        let attending = match (session, attended) {
            (Some(session), Some(profile)) => {
                self.attends(&session, has, &profile, &mut taking).await?
            }
            _ => Attending::default(),
        };
        Ok(Composed {
            id,
            mark,
            taking,
            home,
            attending,
        })
    }

    /// The turn of a program, with the home that is in use by it from then on.
    async fn turn(
        &self,
        taking: Taking,
        mut home: Option<Use>,
    ) -> Result<(Turn, Option<Use>), Fault> {
        let session = self.session().await?;
        if let Some(home) = &mut home {
            home.is_made(true);
        }
        let turn = Turn::start(session, taking).await;
        let turn = turn.map_err(|why| match home {
            Some(_) if Kept::is_used(&why) && errno(&why).is_none() => {
                ErrorKind::Conflict.fault(why.message)
            }
            _ => unstarted(why),
        })?;
        if self.here && turn.pid.is_none() {
            // What it is started in could not be made, which is said in its place.
            let why = last_said(&turn.running).await;
            blocks(move || {
                if let Some(home) = &mut home {
                    home.is_made(home.home().is_there());
                }
                Ok(())
            })
            .await?;
            return Err(ErrorKind::HarnessUnrecoverable.fault(why));
        }
        Ok((turn, home))
    }

    async fn begun(&self, composed: Composed) -> Result<Begun, Fault> {
        let Composed {
            id,
            mark,
            taking,
            home,
            attending,
        } = composed;
        let (turn, home) = match self.turn(taking, home).await {
            Ok(began) => began,
            Err(why) => {
                attending.unstarted(&self.tasks);
                return Err(why);
            }
        };
        let (running, pid) = (turn.running, turn.pid);
        let tasks = self.tasks.clone();
        // Bubblewrap is what is seen of one it holds, and all of that runs under it to the end: it
        // has processes of its own numbers.
        let is_told = attending.answers() && turn.backend != "bwrap";
        let marks = is_told.then(|| self.marks.clone());
        let tree = pid.map(|pid| Tree::new(pid, &mark));
        let program = Arc::new(Program::new(id, running, tree, tasks, attending));
        if let Some(home) = home {
            home.goes_to(&program);
        }
        if let Some(marks) = marks {
            program.learns(marks).await;
        }
        Ok(Begun {
            program: Some(program),
            pid,
        })
    }

    fn home(&self, id: &str) -> Result<Arc<Home>, Fault> {
        let found = lock(&self.state).homes.get(id).cloned();
        found.ok_or_else(|| ErrorKind::NotFound.fault(format!("There is no home {id}.")))
    }

    async fn starts_one(
        &self,
        asked: Result<ProcessStartParams, Fault>,
        call: &Call,
    ) -> Result<(ProcessStartResult, Arc<Program>), Fault> {
        let asked = asked?;
        let input = asked.input != Some(false);
        let begun = self.begins(asked.into(), &call.peer).await?;
        let pid = begun.pid;
        let program = {
            let mut state = lock(&self.state);
            if state.ended {
                return Err(Fault::cancelled());
            }
            let program = begun.taken();
            state.programs.insert(program.id.clone(), program.clone());
            program
        };
        if !input {
            program.types(Vec::new(), true, None);
        }
        let said = ProcessStartResult {
            process: program.id.clone(),
            pid: pid.map(Into::into),
            holder: None,
        };
        Ok((said, program))
    }

    async fn runs_one(
        &self,
        asked: Result<ProcessRunParams, Fault>,
        call: &Call,
    ) -> Result<Value, Fault> {
        let mut asked = asked?;
        let input = STANDARD.decode(asked.stdin.take().unwrap_or_default());
        let input = input.map_err(|why| ErrorKind::InvalidParams.fault(why.to_string()))?;
        let within = asked.timeout_ms.map(Duration::from_millis);
        self.room(call).await?;
        let begins = self.begins(asked.into(), &call.peer);
        let program = tokio::select! {
            begun = begins => begun?.taken(),
            () = call.cancelled.cancelled() => return Err(Fault::cancelled()),
        };
        program.types(input, true, None);
        let ran = program.runs(within, call.cancelled.cancelled()).await?;
        Ok(json!(ran))
    }

    async fn opens(&self, asked: HomeOpenParams, peer: &Peer) -> Result<HomeOpenResult, Fault> {
        self.sessionless(asked.session_id.as_ref())?;
        named(asked.account.as_ref())?;
        let profile = self.about(peer).await?;
        homes::checked(&asked, &profile)?;
        let of = profile.clone();
        let (files, asked) = blocks(move || Ok((homes::read(&asked, &of)?, asked))).await?;
        let kept = Kept::open(self.session().await?).await.map_err(broken)?;
        let home = Arc::new(Home::new(name(), kept, asked, profile));
        let mut state = lock(&self.state);
        if state.ended {
            return Err(Fault::cancelled());
        }
        state.homes.insert(home.id.clone(), home.clone());
        drop(state);
        Ok(HomeOpenResult {
            home: home.id.clone(),
            at: Some(home.at.clone()),
            files,
        })
    }

    async fn writes(&self, asked: HomeWriteParams) -> Result<Value, Fault> {
        let home = self.home(&asked.home)?;
        blocks(move || home.writes(asked)).await?;
        Ok(json!({}))
    }

    /// Closes a home, which one that is not there is already.
    async fn closes(&self, asked: HomeCloseParams) -> Result<Value, Fault> {
        let Ok(home) = self.home(&asked.home) else {
            return Ok(json!({}));
        };
        home.closes()?;
        let me = self.me.upgrade().ok_or_else(Fault::cancelled)?;
        // To its end, whether or not whoever asked still waits.
        let closes = tokio::spawn(async move { me.closed(&home).await });
        let closed = closes.await;
        closed.unwrap_or_else(|why| Err(broken(Failure::unanswered(&why))))?;
        Ok(json!({}))
    }

    async fn closed(&self, home: &Home) -> Result<(), Fault> {
        let mut kept = home.kept.lock().await;
        let since = tokio::time::Instant::now();
        loop {
            match kept.close().await {
                // Its program has ended, as this end was told ahead of the controller's own word.
                Err(why) if Kept::is_used(&why) && since.elapsed() < CLOSING => {
                    tokio::time::sleep(AGAIN).await;
                }
                Err(why) => {
                    home.stays();
                    return Err(ErrorKind::HarnessUnrecoverable.fault(why.message));
                }
                Ok(()) => {
                    lock(&self.state).homes.remove(&home.id);
                    return Ok(());
                }
            }
        }
    }

    /// Ends all there is, now that the driver is gone: each program is asked to first, and what
    /// goes back to the user's home does.
    pub fn ends(&self) {
        let (Some(me), Ok(runtime)) = (self.me.upgrade(), tokio::runtime::Handle::try_current())
        else {
            self.over.send_replace(true);
            return;
        };
        let programs: Vec<_> = {
            let mut state = lock(&self.state);
            if std::mem::replace(&mut state.ended, true) {
                return;
            }
            state.programs.drain().map(|one| one.1).collect()
        };
        runtime.spawn(async move {
            let stops = programs.iter().map(|one| one.stops(LEAVING));
            for how in futures_util::future::join_all(stops).await {
                if let Err(why) = how {
                    logs(format_args!("a program of a driver that is gone: {why}"));
                }
            }
            // Those being started, and those run to their end, which are given up by now.
            let ended = tokio::time::timeout(STARTING, me.tasks.end()).await;
            if ended.is_err() {
                logs(format_args!(
                    "a program of a driver that is gone still starts"
                ));
            }
            let homes: Vec<_> = lock(&me.state).homes.drain().map(|one| one.1).collect();
            for home in homes {
                let closed = tokio::time::timeout(LONGEST, me.closed(&home)).await;
                match closed {
                    Ok(Ok(())) => {}
                    Ok(Err(why)) => logs(format_args!("a home of a driver that is gone: {why}")),
                    Err(_) => logs(format_args!("a home of a driver that is gone still closes")),
                }
            }
            if let Some(session) = me.session.get() {
                me.sweeps().await;
                session.close();
            }
            me.over.send_replace(true);
        });
    }

    /// Kills what its programs left behind that had ended before.
    async fn sweeps(&self) {
        let (mark, given) = (self.mark.clone(), lock(&self.marks).clone());
        let sweeps = tokio::task::spawn_blocking(move || {
            // One that starts another as it is found is found again, with that.
            for _ in 0..100 {
                if tree::swept(&mark, &given) == 0 {
                    return;
                }
                std::thread::sleep(AGAIN);
            }
        });
        let _ = sweeps.await;
    }
}
