//! What the driver of a harness has this process start for it, where it says that its owner
//! starts its CLIs: `process.*`, `home.*` and `work.read` of the contract.
//!
//! Every program is a turn of one session with the coganchor controller, which the driver's
//! process has to itself: opened as the first is started, and closed, with whatever is left of
//! them, once that process is gone. Nothing is started here in any other way.
//!
//! - `starting` composes what a program is started with, from what is asked and its account, and
//!   `held` what one of a session is, which is held to the permission of that;
//! - `holder` says what holds such a one, and what its fence takes away;
//! - `reading` reads files as a session's CLI may;
//! - `homes` holds what a home is made of, and says it to the controller;
//! - `program` is one that runs: what it writes, is typed and sent, and its end;
//! - `tree` knows its processes, for them to be looked at and ended;
//! - `attending` has one of a session answered what it calls back (`answering`), its tools over
//!   MCP (`mcp`), and what its CLI keeps on another machine copied here (`tailing`).

mod answering;
mod attending;
mod held;
mod holder;
mod homes;
mod mcp;
mod program;
mod reading;
mod starting;
mod tailing;
mod tree;

use std::collections::HashMap;
use std::pin::Pin;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use futures_util::FutureExt;
use serde_json::{Value, json};
use tokio::sync::{OnceCell, oneshot, watch};
use tokio_util::sync::CancellationToken;

use super::composing::install::Own;
use super::composing::session::Composer;
use super::process::{READING, Routes, dumps, read};
use crate::coganchor::failure::{errno, is_gone};
use crate::coganchor::homes::Home as Kept;
use crate::coganchor::running::Running;
use crate::coganchor::turns::{Taking, Turn};
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};
use crate::session::lock;
use crate::trace::own::hosts;
use crate::wire::blob::{Blobs, names};
use crate::wire::fault::code;
use crate::wire::harness::{
    Account, DriverInfo, ErrorKind, Holder, HomeCloseParams, HomeOpenParams, HomeOpenResult,
    HomeWriteParams, PIECE, ProcessLookParams, ProcessRunParams, ProcessSignalParams,
    ProcessStartParams, ProcessStartResult, ProcessStopParams, ProcessWriteParams, Reach, Starts,
    method,
};
use crate::wire::line::longest;
use crate::wire::shape::Contract;
use crate::wire::{Call, Fault, Peer};
use attending::Attending;
use held::Holding;
pub use holder::HeldBy;
pub(super) use homes::expanded;
use homes::{Home, Use};
use program::Program;
use starting::Asked;
pub(crate) use starting::OURS;
#[cfg(test)]
pub(super) use tailing::{FREE, SAYS};
use tree::Tree;

/// A program, and what its first line names.
type Beside = (String, Vec<String>);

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
/// How long all of that is waited for by whoever closes a session of it: the time they have to end
/// by themselves, to be killed, and to be let go of.
const ENDING: Duration = Duration::from_secs(60);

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
    /// One more, for as long as this is held.
    fn one(&self) -> Task {
        self.0.send_modify(|count| *count += 1);
        Task(self.clone())
    }

    fn runs(&self, does: impl Future<Output = ()> + Send + 'static) {
        let task = self.one();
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
    /// The session it is of.
    of: Option<Of>,
    taking: Taking,
    /// What holds it, where it is of a session.
    holding: Option<Holding>,
    /// Whether it may be the CLI of that.
    is_cli: bool,
    /// Whether it calls back.
    calls: bool,
    home: Option<Use>,
    attending: Attending,
}

/// A program just started, which is ended where nobody takes it.
struct Begun {
    program: Option<Arc<Program>>,
    pid: Option<i32>,
    holder: Option<Holder>,
    /// Held until it is taken or has ended, where it is of a session.
    starting: Option<Task>,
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
            program.leaves(self.starting.take());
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
    about: OnceCell<Arc<DriverInfo>>,
    /// The programs its CLI runs beside one, by that and what its first line names.
    beside: Mutex<HashMap<Beside, Vec<String>>>,
    state: Mutex<State>,
    tasks: Tasks,
    /// What the mark of each of its programs without callbacks begins with.
    mark: String,
    /// The marks of those with callbacks, which the controller gives them.
    marks: tree::Marks,
    /// Whether nothing is left of it.
    over: watch::Sender<bool>,
}

/// The session a program or a home is of, as that was placed when it was asked for: what composes
/// its programs stays for as long as any of these does.
#[derive(Clone)]
pub(super) struct Of {
    pub session: String,
    pub composer: Arc<Composer>,
    /// What its driver says its CLI is made of and keeps.
    pub own: Arc<Own>,
    session_is: Lasting,
}

/// How long a session lasts.
#[derive(Clone, Default)]
struct Lasting {
    /// Set once it is closed.
    over: CancellationToken,
    /// What is being started of it.
    starting: Tasks,
}

impl Lasting {
    /// Whether anything of the session is there, or on its way.
    fn is_held(&self) -> bool {
        Arc::strong_count(&self.starting.0) > 1
    }
}

impl Of {
    /// Set once the session is closed.
    fn over(&self) -> &CancellationToken {
        &self.session_is.over
    }
}

#[derive(Default)]
struct State {
    ended: bool,
    homes: HashMap<String, Arc<Home>>,
    programs: HashMap<String, Arc<Program>>,
    copies: HashMap<String, Arc<tailing::Copies>>,
    sessions: HashMap<String, Lasting>,
}

impl State {
    /// What a session has, which is closed by now: its programs, which are none of these any more,
    /// its homes, and what is being started of it.
    fn leaves(&mut self, session: &str) -> (Vec<Arc<Program>>, Vec<Arc<Home>>, Tasks) {
        let lasting = self.sessions.entry(session.to_owned()).or_default();
        lasting.over.cancel();
        let starting = lasting.starting.clone();
        let is_its = |of: &Option<Of>| of.as_ref().is_some_and(|one| one.session == session);
        let programs = self.programs.extract_if(|_, one| is_its(&one.of));
        let programs = programs.map(|one| one.1).collect();
        let homes = self.homes.values().filter(|one| is_its(&one.of));
        (programs, homes.cloned().collect(), starting)
    }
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
    /// The session of this id as it is placed now.
    async fn of(&self, session: &str, peer: &Peer) -> Result<Of, Fault> {
        let none = || ErrorKind::NotFound.fault(format!("There is no session {session}."));
        let route = self.routes.finds(session).ok_or_else(none)?;
        let composer = route.composes().ok_or_else(|| {
            unsupported("The session was opened with a CLI that its driver starts by itself.")
        })?;
        let session_is = {
            let mut state = lock(&self.state);
            let sessions = &mut state.sessions;
            // One that nobody holds any more is still closed, by what is told to all that is of it.
            sessions.retain(|one, is| is.is_held() || self.routes.finds(one).is_some());
            // Closed meanwhile, it is none, and is not begun anew.
            self.routes.finds(session).ok_or_else(none)?;
            sessions.entry(session.to_owned()).or_default().clone()
        };
        if session_is.over.is_cancelled() {
            return Err(none());
        }
        Ok(Of {
            session: session.to_owned(),
            own: self.own(peer, &composer).await?,
            composer,
            session_is,
        })
    }

    /// Where the homes are that a session has open.
    fn homes_of(&self, session: &str) -> Vec<std::path::PathBuf> {
        let state = lock(&self.state);
        let homes = state.homes.values().filter(|one| one.is_of(session));
        homes
            .filter_map(|one| one.at.clone())
            .map(Into::into)
            .collect()
    }

    pub fn new(
        controller: Option<Arc<dyn Controller>>,
        blobs: Arc<Blobs>,
        routes: Arc<Routes>,
    ) -> Arc<Self> {
        Self::made(controller, true, blobs, routes)
    }

    #[cfg(test)]
    pub fn elsewhere(
        controller: Arc<dyn Controller>,
        blobs: Arc<Blobs>,
        routes: Arc<Routes>,
    ) -> Arc<Self> {
        Self::made(Some(controller), false, blobs, routes)
    }

    fn made(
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
            beside: Mutex::default(),
            state: Mutex::default(),
            tasks: Tasks::default(),
            mark: name(),
            marks: tree::Marks::default(),
            over: watch::Sender::new(false),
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
                            let asked = read(params)?;
                            me.blobs.room(READING).await?;
                            let held = me.works(asked, &call.peer).await?;
                            Ok(me.fits(method::WORK_READ, held))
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
    async fn about(&self, peer: &Peer) -> Result<Arc<DriverInfo>, Fault> {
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
            let info = serde_json::from_value(said).map_err(|why| failed(why.to_string()))?;
            Ok(Arc::new(info))
        };
        self.about.get_or_try_init(asks).await.cloned()
    }

    /// Starts a program.
    async fn begins(&self, asked: Asked, peer: &Peer) -> Result<Begun, Fault> {
        asked.checked()?;
        let of = match &asked.session_id {
            Some(session) => Some(self.of(session, peer).await?),
            None => None,
        };
        let home = match &asked.home {
            Some(id) => Some(self.home(id, of.as_ref())?.uses(of.as_ref())?),
            None => None,
        };
        let me = self.me.upgrade().ok_or_else(Fault::cancelled)?;
        let (mut to, begun) = oneshot::channel();
        let peer = peer.clone();
        let over = of.as_ref().map(|one| one.over().clone());
        let starting = of.as_ref().map(|one| one.session_is.starting.one());
        self.tasks.runs(async move {
            let begun = {
                let mut given_up = std::pin::pin!(async {
                    let ends = async {
                        match &over {
                            Some(over) => over.cancelled().await,
                            None => std::future::pending().await,
                        }
                    };
                    tokio::select! {
                        () = to.closed() => {}
                        () = ends => {}
                    }
                });
                // Nothing is started yet: one that is given up by now never is.
                let composed = tokio::select! {
                    composed = me.composed(asked, of, home, &peer) => composed,
                    () = &mut given_up => Err(Fault::cancelled()),
                };
                match composed {
                    Ok(composed)
                        if given_up.as_mut().now_or_never().is_some() || lock(&me.state).ended =>
                    {
                        composed.attending.unstarted(&me.tasks);
                        Err(Fault::cancelled())
                    }
                    // To its end, whether or not whoever asked still waits: until then its home
                    // is in use.
                    Ok(composed) => me.begun(composed, starting, given_up).await,
                    Err(why) => Err(why),
                }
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
        of: Option<Of>,
        home: Option<Use>,
        peer: &Peer,
    ) -> Result<Composed, Fault> {
        let has = (asked.callbacks != Some(false), asked.is_cli);
        let id = name();
        let mark = format!("{}{id}:/dev/null", self.mark);
        let marked = mark.clone();
        let (taking, holding, home, attending) = match &of {
            Some(of) => {
                let (held, home) = self.holds(asked, of, home, marked).await?;
                let mut taking = held.taking;
                let profile = &of.composer.profile;
                let attends = self.attends(&of.session, has, profile, &mut taking);
                let attending = attends.await?;
                (taking, Some(held.holding), home, attending)
            }
            None => {
                let (taking, home) = self.composes(asked, home, marked, peer).await?;
                (taking, None, home, Attending::default())
            }
        };
        self.session().await?;
        Ok(Composed {
            id,
            mark,
            of,
            taking,
            holding,
            is_cli: has.1,
            calls: has.0,
            home,
            attending,
        })
    }

    /// The turn of a program, held by this where it is, with the home that is in use by it from
    /// then on.
    async fn turn(
        &self,
        taking: Taking,
        holding: Option<&Holding>,
        mut home: Option<Use>,
        is_here: bool,
    ) -> Result<(Turn, Option<Use>), Fault> {
        let session = self.session().await?;
        if let Some(home) = &mut home {
            home.is_made(true);
        }
        let turn = Turn::start(session, taking).await;
        let turn = turn.map_err(|why| match (&home, holding) {
            (Some(_), _) if Kept::is_used(&why) && errno(&why).is_none() => {
                ErrorKind::Conflict.fault(why.message)
            }
            // Where what it was to be held by could not be put up after all.
            (_, Some(_)) if errno(&why) == Some(libc::EPERM) => {
                ErrorKind::HarnessSandboxed.fault(why.message)
            }
            _ => unstarted(why),
        })?;
        if is_here && turn.pid.is_none() {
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

    /// Starts what was composed, and ends it at once where it is given up by the time it runs.
    async fn begun(
        &self,
        composed: Composed,
        starting: Option<Task>,
        mut given_up: Pin<&mut impl Future<Output = ()>>,
    ) -> Result<Begun, Fault> {
        let Composed {
            id,
            mark,
            of,
            taking,
            holding,
            is_cli,
            calls,
            home,
            attending,
        } = composed;
        let is_here = self.here && of.as_ref().is_none_or(|one| one.composer.place.is_here());
        let began = async {
            if let Some(of) = &of {
                // Judged as it was composed, a skill may have been replaced since.
                let composer = of.composer.clone();
                blocks(move || composer.loads()).await?;
            }
            self.turn(taking, holding.as_ref(), home, is_here).await
        };
        let (turn, home) = match began.await {
            Ok(began) => began,
            Err(why) => {
                attending.unstarted(&self.tasks);
                return Err(why);
            }
        };
        let holder = match (&holding, &of) {
            (Some(holding), Some(of)) => tokio::select! {
                holder = holding.holder(&turn, of.composer.place) => holder,
                () = &mut given_up => Err(Fault::cancelled()),
            },
            _ => Ok(None),
        };
        if holder.is_err() {
            // It runs, held by nothing or for nobody.
            let _ = turn.running.sends(libc::SIGKILL, true).await;
        }
        let (running, pid) = (turn.running, turn.pid);
        let route = of.as_ref().filter(|_| is_cli);
        let route = route.and_then(|one| self.routes.finds(&one.session));
        if let (Some(route), Ok(Some(holder))) = (route, &holder) {
            route.holds(HeldBy::new(holder.clone(), running.fences(), calls));
        }
        let tasks = self.tasks.clone();
        // Bubblewrap is what is seen of one it holds, and all of that runs under it to the end: it
        // has processes of its own numbers.
        let is_told = attending.answers() && turn.backend != "bwrap";
        let marks = is_told.then(|| self.marks.clone());
        let tree = pid.map(|pid| Tree::new(pid, &mark));
        // Whoever started it is of no run: it is of this one's by its session.
        let hosted = pid.filter(|_| is_here && of.is_some()).and_then(hosts);
        let program = Program::new((id, of), running, (tree, hosted), tasks, attending);
        let program = Arc::new(program);
        if let Some(home) = home {
            home.goes_to(&program);
        }
        let mut begun = Begun {
            program: Some(program.clone()),
            pid,
            holder: None,
            starting,
        };
        begun.holder = holder?;
        if let Some(marks) = marks {
            tokio::select! {
                () = program.learns(marks) => {}
                () = given_up => {}
            }
        }
        Ok(begun)
    }

    /// Composes a program of no session.
    async fn composes(
        &self,
        asked: Asked,
        home: Option<Use>,
        mark: String,
        peer: &Peer,
    ) -> Result<(Taking, Option<Use>), Fault> {
        let info = match named(asked.account.as_ref())? {
            Some(_) => Some(self.about(peer).await?),
            None => None,
        };
        blocks(move || {
            let profile = info.as_ref().map(|one| &one.profile);
            let taking = asked.composed(profile, home.as_ref().map(Use::home), &mark);
            Ok((taking?, home))
        })
        .await
    }

    /// A home by its id, which what is of another session, or of none, is not told of.
    fn home(&self, id: &str, of: Option<&Of>) -> Result<Arc<Home>, Fault> {
        let found = lock(&self.state).homes.get(id).cloned();
        let session = of.map(|one| &one.session);
        let found = found.filter(|one| one.of.as_ref().map(|one| &one.session) == session);
        found.ok_or_else(|| ErrorKind::NotFound.fault(format!("There is no home {id}.")))
    }

    fn home_named(&self, id: &str) -> Result<Arc<Home>, Fault> {
        let found = lock(&self.state).homes.get(id).cloned();
        found.ok_or_else(|| ErrorKind::NotFound.fault(format!("There is no home {id}.")))
    }

    /// Takes in a program that was started, for as long as its session is open: one that was
    /// closed as it started has it ended, as nobody takes it.
    fn takes_in(&self, begun: Begun) -> Result<Arc<Program>, Fault> {
        let mut state = lock(&self.state);
        let of = begun.program.as_ref().and_then(|one| one.of.as_ref());
        if state.ended || of.is_some_and(|one| one.over().is_cancelled()) {
            drop(state);
            return Err(Fault::cancelled());
        }
        let program = begun.taken();
        state.programs.insert(program.id.clone(), program.clone());
        Ok(program)
    }

    async fn starts_one(
        &self,
        asked: Result<ProcessStartParams, Fault>,
        call: &Call,
    ) -> Result<(ProcessStartResult, Arc<Program>), Fault> {
        let asked = asked?;
        let input = asked.input != Some(false);
        let begun = self.begins(asked.into(), &call.peer).await?;
        let (pid, holder) = (begun.pid, begun.holder.clone());
        let program = self.takes_in(begun)?;
        if !input {
            program.types(Vec::new(), true, None);
        }
        let said = ProcessStartResult {
            process: program.id.clone(),
            pid: pid.map(Into::into),
            holder,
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
        let begun = tokio::select! {
            begun = begins => begun?,
            () = call.cancelled.cancelled() => return Err(Fault::cancelled()),
        };
        // Known for its session to end it, and to nobody by its id.
        let program = self.takes_in(begun)?;
        let over = async {
            match &program.of {
                Some(of) => of.over().cancelled().await,
                None => std::future::pending().await,
            }
        };
        let given_up = async {
            tokio::select! {
                () = call.cancelled.cancelled() => {}
                () = over => {}
            }
        };
        program.types(input, true, None);
        let ran = program.clone().runs(within, given_up).await;
        lock(&self.state).programs.remove(&program.id);
        Ok(json!(ran?))
    }

    async fn opens(&self, asked: HomeOpenParams, peer: &Peer) -> Result<HomeOpenResult, Fault> {
        let of = match &asked.session_id {
            Some(session) => Some(self.of(session, peer).await?),
            None => {
                named(asked.account.as_ref())?;
                None
            }
        };
        let info = self.about(peer).await?;
        let profile = Arc::new(info.profile.clone());
        homes::checked(&asked, &profile)?;
        let is_here = of.as_ref().is_none_or(|one| one.composer.place.is_here());
        let (files, asked) = match &of {
            Some(of) if !is_here => {
                homes::checked_for(&asked, &profile, of)?;
                (self.reads_home(&asked, &profile, of).await?, asked)
            }
            _ => {
                let (of, profile) = (of.clone(), profile.clone());
                let reads = move || {
                    let files = match &of {
                        Some(of) => {
                            homes::checked_for(&asked, &profile, of)?;
                            homes::read_for(&asked, &profile, of)?
                        }
                        None => {
                            homes::straight(&asked)?;
                            homes::read(&asked, &profile)?
                        }
                    };
                    Ok((files, asked))
                };
                blocks(reads).await?
            }
        };
        let kept = match is_here {
            true => Some(Kept::open(self.session().await?).await.map_err(broken)?),
            false => None,
        };
        let home = Arc::new(Home::new(name(), kept, asked, (profile, of)));
        {
            let mut state = lock(&self.state);
            let is_over = home
                .of
                .as_ref()
                .is_some_and(|one| one.over().is_cancelled());
            if state.ended || is_over {
                return Err(Fault::cancelled());
            }
            state.homes.insert(home.id.clone(), home.clone());
        }
        Ok(HomeOpenResult {
            home: home.id.clone(),
            at: home.at.clone(),
            files,
        })
    }

    async fn writes(&self, asked: HomeWriteParams) -> Result<Value, Fault> {
        let home = self.home_named(&asked.home)?;
        blocks(move || home.writes(asked)).await?;
        Ok(json!({}))
    }

    /// Closes a home, which one that is not there is already.
    async fn closes(&self, asked: HomeCloseParams) -> Result<Value, Fault> {
        let Ok(home) = self.home_named(&asked.home) else {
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
            let closed = match kept.as_mut() {
                Some(kept) => kept.close().await,
                // Whoever built one on another machine took it away as its program ended.
                None => Ok(()),
            };
            match closed {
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

    /// How many programs and homes there are.
    #[cfg(test)]
    pub fn many(&self) -> (usize, usize) {
        let state = lock(&self.state);
        (state.programs.len(), state.homes.len())
    }

    /// Ends all that a session has, now that it is closed.
    pub async fn leaves(&self, session: &str) {
        let has = {
            let mut state = lock(&self.state);
            (!state.ended).then(|| state.leaves(session))
        };
        let Some((programs, homes, starting)) = has else {
            return self.ended().await;
        };
        let stops = programs.iter().map(|one| one.stops(LEAVING));
        let stops = futures_util::future::join_all(stops);
        // What is being started ends by itself, and may have a home of these.
        let (stopped, _) = tokio::join!(stops, tokio::time::timeout(CLOSING, starting.end()));
        for how in stopped {
            if let Err(why) = how {
                logs(format_args!("a program of a session that is closed: {why}"));
            }
        }
        // What was copied of it as it ended is told of the session, which is still known.
        for one in &programs {
            one.is_attended().await;
        }
        for home in homes {
            let closed = tokio::time::timeout(LONGEST, self.closed(&home)).await;
            match closed {
                Ok(Ok(())) => {}
                Ok(Err(why)) => logs(format_args!("a home of a session that is closed: {why}")),
                Err(_) => logs(format_args!(
                    "a home of a session that is closed still closes"
                )),
            }
        }
    }

    /// Waits until all is ended that [`Programs::ends`] ends.
    async fn ended(&self) {
        let mut over = self.over();
        let over = tokio::time::timeout(ENDING, over.wait_for(|over| *over)).await;
        if over.is_err() {
            logs(format_args!(
                "the programs of a driver that is gone still end"
            ));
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
