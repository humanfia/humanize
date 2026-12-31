//! A flow worker: started here or on another machine, its output passed on, and ended.

use std::io;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::pin::{Pin, pin};
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::task::{Context, Poll, ready};
use std::time::Duration;

use crate::wire::line::{Read, longest, next};
use tokio::io::{AsyncRead, BufReader, ReadBuf};
use tokio::process::{Child, Command};
use tokio::sync::{mpsc, oneshot, watch};

use super::descent;
use super::provisioning;
use super::socket::Socket;
use super::talk::{Dispatch, Fate, Talk};
use super::there::There;
use super::workers::{Workers, over};
use crate::catalog::names::plain;
use crate::going::Held;
use crate::lifecycle::logs;
use crate::places::Places;
pub use crate::plugins::WORKS as PYTHON;
use crate::plugins::{Python, is_our_worker, named, python as interpreter, started};
use crate::seam::Failure;
use crate::seam::flow::Found;
use crate::seam::reach::Clock;
use crate::trace::own::{self, Own};

/// How long a worker told to stop is given to go.
const ENDING: Duration = Duration::from_secs(20);
/// How long one that was started is given to take its first call.
pub const STARTING: Duration = Duration::from_secs(120);
/// How long one that was killed, or is to be stopped on another machine, is waited for.
const LOSING: Duration = Duration::from_secs(30);
/// How long what one that ended still had to print is waited for.
pub const DRAINING: Duration = Duration::from_secs(1);
/// The longest printed line that is told: no line of a session carries more.
const PRINTED: usize = longest::SESSION;

/// The variable that says how a worker calls back.
const CALLBACK: &str = "HMZ_FLOW_CALLBACK";

/// Where what a worker prints goes, a line at a time.
pub type Prints = Arc<dyn Fn(&str) + Send + Sync>;

/// A start that came to nothing.
pub fn unstarted(why: impl std::fmt::Display) -> Failure {
    Failure {
        code: Some(502),
        ..Failure::new("FlowRuntimeError", why.to_string())
    }
}

/// A worker that was started, until [`Worker::ends`].
pub struct Worker {
    talk: Arc<Talk>,
    ended: watch::Receiver<bool>,
    process: Process,
    clock: Arc<dyn Clock>,
    /// Shut before the worker is waited for where it is to have no further answer.
    socket: Option<Socket>,
    /// What it was started with, of one on this machine.
    launch: Option<Launch>,
    /// Has this process stay for it.
    held: Held,
    /// What asks whether all it printed was passed on, of one on this machine.
    catches: Option<mpsc::UnboundedSender<oneshot::Sender<()>>>,
}

enum Process {
    /// Its number, and what only its own environment says.
    Here(i32, String),
    There(There),
}

/// What is run for a flow, and in which directory.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Launch {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub cwd: Option<PathBuf>,
    /// The interpreter, where it is the worker Humanize brings and its packages are those of every
    /// such flow.
    pub ours: Option<Python>,
}

/// What a flow is run by on this machine, an environment for what it depends on kept under `places`.
pub async fn launch(
    flow: &Found,
    workspace: Option<&Path>,
    places: &Places,
) -> Result<Launch, Failure> {
    if flow.format == "0" {
        // One the user names is as they have it, and nothing is installed for it.
        if !flow.dependencies.is_empty() && named().is_none() {
            return Ok(Launch {
                program: provisioning::here(&places.cache, &flow.dependencies).await?,
                args: PYTHON.map(str::to_owned).into(),
                cwd: workspace.map(Path::to_owned),
                ours: None,
            });
        }
        // The first time it is looked for, one or more are started to ask.
        let python = tokio::task::spawn_blocking(interpreter).await;
        let python = python.map_err(unstarted)?.map_err(unstarted)?;
        return Ok(Launch {
            program: python.program.clone(),
            args: PYTHON.map(str::to_owned).into(),
            cwd: workspace.map(Path::to_owned),
            ours: Some(python),
        });
    }
    let (home, command) = (flow.at.clone(), command(flow)?.to_vec());
    // An interpreter may be looked for here too.
    let started = tokio::task::spawn_blocking(move || {
        let is_ours = is_our_worker(&home, &command);
        let (program, args) = started(&home, &command)?;
        let ours = is_ours.then(interpreter).transpose()?;
        Ok::<_, String>((program, args, ours))
    });
    let (program, args, ours) = started.await.map_err(unstarted)?.map_err(unstarted)?;
    Ok(Launch {
        program,
        args,
        cwd: Some(flow.at.clone()),
        ours,
    })
}

/// The command of a flow that brings its own worker.
pub fn command(flow: &Found) -> Result<&[String], Failure> {
    let command = flow.exec.as_deref().filter(|one| !one.is_empty());
    command.ok_or_else(|| {
        let why = format!(
            "{}: its hmz.toml names no [exec].command",
            plain(&flow.named)
        );
        Failure::refused(400, why)
    })
}

impl Worker {
    /// Starts the worker of a flow on this machine, in `workspace` where it is Humanize's own.
    pub async fn here(
        flow: &Found,
        workspace: Option<&Path>,
        with: (&Places, Arc<dyn Clock>),
        serves: (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
        workers: &Workers,
    ) -> Result<Self, Failure> {
        let held = workers.hold()?;
        let launch = tokio::select! {
            biased;
            () = workers.over() => return Err(over()),
            launch = launch(flow, workspace, with.0) => launch?,
        };
        let held = (workers.whose.as_str(), held);
        Self::starts((&flow.named, &launch), with, serves, prints, held)
    }

    /// Starts one for the flow it is `named` by, its socket `whose` and counted by `held`.
    pub(super) fn starts(
        (named, launch): (&str, &Launch),
        (places, clock): (&Places, Arc<dyn Clock>),
        (talk, dispatch): (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
        (whose, held): (&str, Held),
    ) -> Result<Self, Failure> {
        let socket = Socket::open(&places.machine, whose, talk.clone(), dispatch);
        let socket = socket.map_err(|why| {
            unstarted(format!(
                "The socket of the flow's worker cannot be made: {why}"
            ))
        })?;
        let mut command = Command::new(&launch.program);
        command
            .args(&launch.args)
            .env(
                CALLBACK,
                format!("{}:{}", socket.token, socket.at.display()),
            )
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            // Straight into the log of this process, which keeps it beside the record of the run.
            .stderr(Stdio::inherit());
        if let Some(cwd) = &launch.cwd {
            command.current_dir(cwd);
        }
        // In the process group of this process, which a runner that dies takes with it. Nothing
        // ends that of a daemon, which waits for the workers it asked instead.
        let (mut child, own) = own::starts(&mut command).map_err(|why| {
            let (named, program) = (plain(named), launch.program.display());
            unstarted(format!(
                "The worker of {named} cannot be started: {program}: {why}"
            ))
        })?;
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = pid.ok_or_else(|| unstarted("The worker of the flow ended as it started."))?;
        let (catches, asked) = mpsc::unbounded_channel();
        // One that went by itself was cut off in it: it may be what says why.
        let fate = talk.fate();
        let is_told = move || !matches!(*fate.borrow(), Fate::Stopped);
        let printing = tokio::spawn(passes(child.stdout.take(), is_told, prints, asked));
        let (tells, ended) = watch::channel(false);
        tokio::spawn(attended((child, own), printing, talk.clone(), tells));
        Ok(Self {
            talk,
            ended,
            process: Process::Here(pid, socket.token.clone()),
            clock,
            socket: Some(socket),
            catches: Some(catches),
            launch: Some(launch.clone()),
            held,
        })
    }

    /// The worker of a flow that was started on another machine.
    pub fn there(
        there: There,
        ended: watch::Receiver<bool>,
        talk: Arc<Talk>,
        clock: Arc<dyn Clock>,
        held: Held,
    ) -> Self {
        Self {
            talk,
            ended,
            process: Process::There(there),
            clock,
            socket: None,
            catches: None,
            launch: None,
            held,
        }
    }

    /// What another is started with that is to be as this one, where that is the worker Humanize
    /// brings, on this machine: any other may do whatever its flow has it do as it starts.
    pub fn again(&self) -> Option<Launch> {
        self.launch.clone().filter(|one| one.ours.is_some())
    }

    /// Has it counted by this in place of what it was by.
    pub fn counts_as(&mut self, held: Held) {
        self.held = held;
    }

    /// Waits for it to take its first call: refused where it never does.
    pub async fn takes(&self) -> Result<(), Failure> {
        let mut fate = self.talk.fate();
        let fate = tokio::select! {
            fate = fate.wait_for(|one| *one != Fate::Awaited) => fate.map(|one| one.clone()),
            () = self.clock.sleep(STARTING) => {
                return Err(unstarted("The worker of the flow asked for no call as it started."));
            }
        };
        match fate {
            Ok(Fate::Gone(why)) => Err(Failure {
                code: Some(502),
                ..why
            }),
            _ => Ok(()),
        }
    }

    /// Waits until what it printed so far has been passed on, and answers whether it was: nothing
    /// tells of a worker on another machine.
    pub async fn catches_up(&self) -> bool {
        let Some(catches) = &self.catches else {
            return false;
        };
        let (tells, told) = oneshot::channel();
        if catches.send(tells).is_ok() {
            let _ = told.await;
        }
        true
    }

    /// Has it stop, and waits until it is gone: killed where it is still there 20 s after, or at
    /// once where its flow `had_its_time` to unwind.
    pub async fn ends(mut self, had_its_time: bool) {
        self.talk.stops();
        if matches!(*self.talk.fate().borrow(), Fate::Gone(_)) {
            // What it still asks is not answered, which it goes by.
            self.socket = None;
        }
        let mut ended = self.ended.clone();
        let gone = tokio::select! {
            biased;
            _ = ended.wait_for(|one| *one) => true,
            () = std::future::ready(()), if had_its_time => false,
            () = self.clock.sleep(ENDING) => false,
        };
        if !gone {
            match &self.process {
                Process::Here(pid, token) => {
                    let (pid, token) = (*pid, token.clone());
                    let killed =
                        tokio::task::spawn_blocking(move || descent::kills(pid, Some(&token)));
                    let _ = killed.await;
                }
                Process::There(there) => {
                    // Its machine may answer nothing any more, and is lost then.
                    let stops = async {
                        there.stops().await;
                        let _ = ended.wait_for(|one| *one).await;
                    };
                    tokio::select! {
                        () = stops => {}
                        () = self.clock.sleep(LOSING) => {}
                    }
                }
            }
        }
        match &self.process {
            // Killed, it goes at once but where the machine cannot let go of it.
            Process::Here(..) => {
                tokio::select! {
                    _ = ended.wait_for(|one| *one) => {}
                    () = self.clock.sleep(LOSING) => {
                        logs("the worker of a flow could not be killed");
                    }
                }
            }
            Process::There(there) => {
                tokio::select! {
                    () = there.lets_go() => {}
                    () = self.clock.sleep(LOSING) => {}
                }
                there.closes();
            }
        }
    }
}

/// What a worker prints, with a last line that had no end given one where it `is_told`.
struct Ending<R, F> {
    from: R,
    is_told: F,
    is_open: bool,
}

impl<R: AsyncRead + Unpin, F: Fn() -> bool + Unpin> AsyncRead for Ending<R, F> {
    fn poll_read(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        into: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        let held = into.filled().len();
        ready!(Pin::new(&mut self.from).poll_read(cx, into))?;
        if let Some(last) = into.filled()[held..].last() {
            self.is_open = *last != b'\n';
        } else if into.remaining() > 0 && std::mem::take(&mut self.is_open) && (self.is_told)() {
            into.put_slice(b"\n");
        }
        Poll::Ready(Ok(()))
    }
}

/// Passes on what a worker prints, which is its standard output, a line at a time, and what it
/// printed last with no end to it where that `is_told`. Whoever `asked` is told once there is no more
/// of it to be read just then.
pub async fn passes(
    from: Option<impl AsyncRead + Unpin>,
    is_told: impl Fn() -> bool + Unpin,
    prints: Prints,
    mut asked: mpsc::UnboundedReceiver<oneshot::Sender<()>>,
) {
    let Some(from) = from else { return };
    let mut from = BufReader::new(Ending {
        from,
        is_told,
        is_open: false,
    });
    loop {
        let mut line = pin!(next(&mut from, PRINTED, true));
        let line = loop {
            tokio::select! {
                biased;
                line = &mut line => break line,
                Some(tells) = asked.recv() => { let _ = tells.send(()); }
            }
        };
        match line {
            Ok(Read::Line(line)) => prints(&String::from_utf8_lossy(&line)),
            // Once it ends: the rest of a line this long is none anybody reads.
            Ok(Read::TooLong) => prints("(a line too long to be shown)"),
            Ok(Read::End) | Err(_) => return,
        }
    }
}

/// Waits for a worker to end, and has the conversation with it end then.
async fn attended(
    (mut child, own): (Child, Option<Own>),
    printing: tokio::task::JoinHandle<()>,
    talk: Arc<Talk>,
    tells: watch::Sender<bool>,
) {
    let how = child.wait().await;
    drop(own);
    // What it printed last is still in its pipe, which a program it left behind may hold open.
    let _ = tokio::time::timeout(DRAINING, printing).await;
    talk.gone(Failure::new("FlowRuntimeError", went(&how)));
    let _ = tells.send(true);
}

fn went(how: &io::Result<ExitStatus>) -> String {
    let how = match how {
        Ok(status) => match (status.code(), status.signal()) {
            (Some(code), _) => format!("with status {code}"),
            (_, Some(signal)) => format!("by signal {signal}"),
            _ => status.to_string(),
        },
        Err(why) => format!("and cannot be waited for ({why})"),
    };
    ended(&how)
}

/// What is said of a worker that ended before it was told to.
pub fn ended(how: &str) -> String {
    format!("The worker of the flow ended {how} before the flow was over.")
}
