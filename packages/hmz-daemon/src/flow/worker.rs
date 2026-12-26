//! A flow worker: started here or on another machine, its output passed on, and ended.

use std::io;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::time::Duration;

use hmz_wire::line::{Read, next};
use tokio::io::{AsyncRead, BufReader};
use tokio::process::{Child, Command};
use tokio::sync::watch;

use super::remote::There;
use super::socket::Socket;
use super::talk::{Dispatch, Fate, Talk};
use crate::places::Places;
use crate::plugins::python as interpreter;
use crate::seam::Failure;
use crate::seam::flow::Found;
use crate::seam::reach::Clock;

/// How long a worker told to stop is given to go.
const ENDING: Duration = Duration::from_secs(20);
/// How long one that was started is given to take its first call.
const STARTING: Duration = Duration::from_secs(120);
/// How long one on another machine is waited for once it is to be stopped there.
const LOSING: Duration = Duration::from_secs(30);
/// How long what one that ended still had to print is waited for.
const DRAINING: Duration = Duration::from_secs(1);
/// The most of one printed line that is passed on at once.
const PRINTED: usize = 1 << 16;

/// The variable that says how a worker calls back.
const CALLBACK: &str = "HMZ_FLOW_CALLBACK";
/// What runs a flow written in Python.
pub const PYTHON: [&str; 2] = ["-Pm", "hmz.flows.worker"];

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
}

enum Process {
    Here(i32),
    There(There),
}

/// What is run for a flow, and in which directory.
struct Launch {
    program: PathBuf,
    args: Vec<String>,
    cwd: Option<PathBuf>,
}

/// The program a package names: one of its own, one beside this program, or one on `PATH`.
fn program(home: &Path, named: &str) -> PathBuf {
    let own = home.join(named);
    let beside = std::env::current_exe().ok();
    let beside = beside.and_then(|one| Some(one.parent()?.join(named)));
    let mut found = [Some(own), beside].into_iter().flatten();
    found
        .find(|one| one.is_file())
        .unwrap_or_else(|| PathBuf::from(named))
}

async fn launch(flow: &Found, workspace: Option<&Path>) -> Result<Launch, Failure> {
    if flow.format == "0" {
        // The first time it is looked for, one or more are started to ask.
        let python = tokio::task::spawn_blocking(interpreter).await;
        let python = python.map_err(unstarted)?.map_err(unstarted)?;
        return Ok(Launch {
            program: python.program,
            args: PYTHON.map(str::to_owned).into(),
            cwd: workspace.map(Path::to_owned),
        });
    }
    let command = command(flow)?;
    Ok(Launch {
        program: program(&flow.at, &command[0]),
        args: command[1..].to_vec(),
        cwd: Some(flow.at.clone()),
    })
}

/// The command of a flow that brings its own worker.
pub fn command(flow: &Found) -> Result<&[String], Failure> {
    let command = flow.exec.as_deref().filter(|one| !one.is_empty());
    command.ok_or_else(|| {
        let why = format!("{}: its hmz.toml names no [exec].command", flow.named);
        Failure::refused(400, why)
    })
}

impl Worker {
    /// Starts the worker of a flow on this machine, in `workspace` where it is Humanize's own.
    pub async fn here(
        flow: &Found,
        workspace: Option<&Path>,
        (places, clock): (&Places, Arc<dyn Clock>),
        (talk, dispatch): (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
    ) -> Result<Self, Failure> {
        let launch = launch(flow, workspace).await?;
        let socket = Socket::open(&places.machine, talk.clone(), dispatch);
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
            .stderr(Stdio::piped());
        if let Some(cwd) = &launch.cwd {
            command.current_dir(cwd);
        }
        // SAFETY: one async-signal-safe call between the fork and the exec. A session of its
        // own, so that no signal to this process's group reaches it, and all it starts can be
        // ended with it.
        unsafe {
            command.pre_exec(|| match libc::setsid() {
                -1 => Err(io::Error::last_os_error()),
                _ => Ok(()),
            });
        }
        let mut child = command.spawn().map_err(|why| {
            let program = launch.program.display();
            unstarted(format!(
                "The worker of {} cannot be started: {program}: {why}",
                flow.named
            ))
        })?;
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = pid.ok_or_else(|| unstarted("The worker of the flow ended as it started."))?;
        let printing = [
            tokio::spawn(passes(child.stdout.take(), prints.clone())),
            tokio::spawn(passes(child.stderr.take(), prints)),
        ];
        let (tells, ended) = watch::channel(false);
        tokio::spawn(attended(child, printing, talk.clone(), tells));
        Ok(Self {
            talk,
            ended,
            process: Process::Here(pid),
            clock,
            socket: Some(socket),
        })
    }

    /// The worker of a flow that was started on another machine.
    pub fn there(
        there: There,
        ended: watch::Receiver<bool>,
        talk: Arc<Talk>,
        clock: Arc<dyn Clock>,
    ) -> Self {
        Self {
            talk,
            ended,
            process: Process::There(there),
            clock,
            socket: None,
        }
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

    /// Has it stop, and waits until it is gone: killed where it is still there 20 s after.
    pub async fn ends(mut self) {
        self.talk.stops();
        if matches!(*self.talk.fate().borrow(), Fate::Gone(_)) {
            // What it still asks is not answered, which it goes by.
            self.socket = None;
        }
        let mut ended = self.ended.clone();
        let gone = tokio::select! {
            _ = ended.wait_for(|one| *one) => true,
            () = self.clock.sleep(ENDING) => false,
        };
        if !gone {
            match &self.process {
                Process::Here(pid) => {
                    // SAFETY: a plain system call on a group whose leader is not waited for yet.
                    unsafe { libc::killpg(*pid, libc::SIGKILL) };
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
            Process::Here(_) => {
                let _ = ended.wait_for(|one| *one).await;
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

/// Passes on what a worker prints, a line at a time.
async fn passes(from: Option<impl AsyncRead + Unpin>, prints: Prints) {
    let Some(from) = from else { return };
    let mut from = BufReader::new(from);
    loop {
        match next(&mut from, PRINTED, false).await {
            Ok(Read::Line(line)) => prints(String::from_utf8_lossy(&line).trim_end()),
            // The rest of a line this long is none anybody reads.
            Ok(Read::TooLong) => prints("(a line too long to be shown)"),
            Ok(Read::End) | Err(_) => return,
        }
    }
}

/// Waits for a worker to end, and has the conversation with it end then.
async fn attended(
    mut child: Child,
    printing: [tokio::task::JoinHandle<()>; 2],
    talk: Arc<Talk>,
    tells: watch::Sender<bool>,
) {
    let how = child.wait().await;
    // What it printed last is still in its pipes, which a program it left behind may hold open.
    let printed = async {
        for one in printing {
            let _ = one.await;
        }
    };
    let _ = tokio::time::timeout(DRAINING, printed).await;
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
