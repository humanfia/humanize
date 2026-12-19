//! A control channel of the shared cog and the turns it runs: `turn.start` runs a program once,
//! in a seat of its own -- its streams pipes (or a terminal) whose bytes go back as
//! `turn.output`, its end as `turn.exited`, both naming the turn -- on a thread of its own, so
//! that the turns of one channel, and of every channel, run side by side.
//!
//! A plain turn runs its program here as it is ([`crate::cog::plain`]). Any other runs it
//! against the target edge the controller brought up ([`crate::cog::run::turn`]): the edge's
//! HTTP/2 connection is opened as the edge arrives ([`CogOps::deliver`]), so the edge is up
//! only once it is, and the turn's client then rides it ([`RemoteClient::over`]) on the node's
//! runtime, every request naming the turn's scope as its authority. One edge to a target
//! carries every turn of the channel that runs against it, each over streams of its own and
//! served from its own scope's exports. Each channel has edges of its own, by name.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs::File;
use std::io::{Read as _, Write as _};
use std::os::fd::{AsRawFd, OwnedFd};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, mpsc};
use std::time::Duration;

use base64::Engine as _;
use serde_json::{Map, Value, json};
use tokio::runtime::Handle;

use crate::anchor::ExportTable;
use crate::cli::CogArgs;
use crate::client::{Edge, RemoteClient};
use crate::cog::config::{AnchorConfig, Refusal as Unsettled};
use crate::cog::drive::Signals;
use crate::fence::seat::{Ended, Seat, Started};
use crate::node::control::{Context, Notify, Ops, Refusal, refuse};
use crate::node::edges::{BoxFuture, Delivered, Scopes, Side, is_edge_name};

type Answer = Result<Value, Refusal>;

/// How much of the program's output one notification carries at most.
const CHUNK: usize = 64 * 1024;

/// How often `turn.start` looks whether its program has been forked yet.
const FORKING: Duration = Duration::from_millis(5);

/// How long a turn's output is waited for once its program has ended: what a program it left
/// behind writes on its streams after that is not the turn's.
const DRAINING: Duration = Duration::from_secs(5);

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// The directories a turn's program keeps its state in under `--native`, as the exports S3
/// serves them from on an edge whose server side the cog is: each `--project` directory in
/// the order given, then `--tell`, each its own bucket `e<index>`. `None` where there are none.
pub fn state_dirs(args: &CogArgs) -> Result<Option<Arc<ExportTable>>, String> {
    let dirs = dirs_of(args);
    if dirs.is_empty() {
        return Ok(None);
    }
    let specs: Vec<String> = dirs.iter().map(|dir| format!("{dir}:{dir}")).collect();
    ExportTable::parse(&specs).map(|table| Some(Arc::new(table)))
}

/// The directories a turn's program keeps its state in under `--native`, in order: each
/// `--project` directory as given, then `--tell`.
fn dirs_of(args: &CogArgs) -> Vec<&str> {
    if !args.native {
        return Vec::new();
    }
    let mut dirs: Vec<&str> = args
        .projects
        .iter()
        .filter_map(|project| project.split_once('=').map(|(_, dir)| dir))
        .collect();
    if !args.tell.is_empty() {
        dirs.push(&args.tell);
    }
    dirs
}

/// Serves an edge as its server side: each request by the cog's `Node`, and S3 on the state
/// directories of a turn's, those of the scope of `state` its authority names.
pub fn serve_state(edge: Delivered, state: Scopes) -> BoxFuture<()> {
    Box::pin(async move {
        let able = crate::fence::Able {
            fs: false,
            net: false,
        };
        let _ = edge.ready.send(());
        let served = crate::node::http::serve_scoped(
            edge.carrier,
            state,
            move |state: Option<Arc<ExportTable>>| {
                let grpc = crate::anchor::grpc::cog_services(state.clone(), able).prepare();
                let s3 = state.map(|state| crate::anchor::s3::service(ExportTable::clone(&state)));
                (grpc, s3)
            },
        )
        .await;
        if let Err(error) = served {
            tracing::info!("edge {} ended: {error}", edge.edge);
        }
    })
}

/// A turn while it runs.
struct Running {
    /// Where `turn.stdin` goes, in order, on a thread of its own: `None` closes it.
    stdin: mpsc::Sender<Option<Vec<u8>>>,
    /// The terminal it runs on, if any: what its window is set on.
    master: Option<OwnedFd>,
    /// Its program, once forked here, and what was asked of it before.
    started: Arc<Started>,
    /// What it is sent where its program is not one of this machine's: a native turn's.
    signals: Signals,
    /// Whether its program runs on this machine, and so is forked here.
    here: bool,
    /// Set once it has ended.
    over: Arc<AtomicBool>,
}

impl Running {
    /// Sends `sig` to the program: its process group where it leads one, else the program
    /// itself, once it is forked; or, where it is not this machine's, to the turn.
    fn signal(&self, sig: i32) {
        if self.over.load(Ordering::SeqCst) {
            return;
        }
        if self.here {
            self.started.signal(sig);
        } else {
            self.signals.heard(sig);
        }
    }

    /// Ends the turn: its program killed, now or as soon as it is forked; or, where it is not
    /// this machine's, given up -- twice over, once for its CLI and once for the turn.
    fn end(&self) {
        if self.here {
            self.started.end();
        } else {
            self.signals.heard(libc::SIGINT);
            self.signals.heard(libc::SIGINT);
        }
    }
}

/// One control channel of the cog: its turns, by the names the controller gives them, and its
/// edges.
#[derive(Default)]
pub struct CogOps {
    /// The edges this channel is the client side of and has opened HTTP/2 on, by name.
    edges: Mutex<HashMap<String, Edge>>,
    /// What its edges serve as their server side: the state directories each `state.offer`
    /// named, by its scope.
    state: Scopes,
    turns: Mutex<HashMap<String, Arc<Running>>>,
    /// Set once the channel has ended: no turn starts any more.
    ended: AtomicBool,
}

impl CogOps {
    pub fn new() -> Arc<CogOps> {
        Arc::new(CogOps::default())
    }

    /// Serves an edge this channel established: as its client side, HTTP/2 is opened on it at
    /// once and the edge kept for the channel's turns, `ready` sent once it is up; as its
    /// server side, the cog's `Node`, and S3 on the state directories `state.offer` named for
    /// the scope each request names.
    pub fn deliver(self: &Arc<Self>, edge: Delivered) -> BoxFuture<()> {
        if edge.side == Side::Server {
            return serve_state(edge, self.state.clone());
        }
        let channel = Arc::clone(self);
        Box::pin(async move {
            match Edge::watched(edge.carrier).await {
                Ok((opened, driving)) => {
                    locked(&channel.edges).insert(edge.edge.clone(), opened);
                    let _ = edge.ready.send(());
                    let _ = driving.await;
                    // An edge brought up again meanwhile has replaced this one: it stays.
                    let mut held = locked(&channel.edges);
                    if held.get(&edge.edge).is_some_and(Edge::is_closed) {
                        held.remove(&edge.edge);
                    }
                }
                Err(error) => tracing::warn!("edge {}: HTTP/2 did not start: {error}", edge.edge),
            }
        })
    }

    /// `state.offer {scope, options}` -> `{}`: what this channel's edges serve as their server
    /// side to requests naming `scope`, the state directories of a turn of `options`.
    fn offer(&self, params: &Map<String, Value>) -> Answer {
        let (scope, rest) = scoped("state.offer", params)?;
        let args = options_only("state.offer", &rest)?;
        let state = state_dirs(&args).map_err(|said| refuse(400, said))?;
        if !self.state.open(&scope, state) {
            return Err(refuse(409, format!("There is a scope {scope} already.")));
        }
        Ok(json!({}))
    }

    /// `state.withdraw {scope}` -> `{}`: `scope` served no more.
    fn withdraw(&self, params: &Map<String, Value>) -> Answer {
        let (scope, rest) = scoped("state.withdraw", params)?;
        if let Some(other) = rest.keys().next() {
            return Err(refuse(-32602, format!("state.withdraw takes no {other}.")));
        }
        self.state.close(&scope);
        Ok(json!({}))
    }

    /// `state.pull {edge, scope, options}` -> `{files}`: every file the cog at the server side
    /// of `edge` keeps its state in for `scope`, copied into the state directory of the same
    /// index of a turn of `options` here.
    fn pull(&self, params: &Map<String, Value>) -> BoxFuture<Answer> {
        let named = match params.get("edge") {
            Some(Value::String(edge)) => edge.clone(),
            Some(_) => {
                return Box::pin(async { Err(refuse(-32602, "state.pull takes edge as a text.")) });
            }
            None => return Box::pin(async { Err(refuse(-32602, "state.pull needs edge.")) }),
        };
        let mut rest = params.clone();
        rest.remove("edge");
        let (scope, rest) = match scoped("state.pull", &rest) {
            Ok(scoped) => scoped,
            Err(refusal) => return Box::pin(async { Err(refusal) }),
        };
        let args = match options_only("state.pull", &rest) {
            Ok(args) => args,
            Err(refusal) => return Box::pin(async { Err(refusal) }),
        };
        let edge = locked(&self.edges)
            .get(&named)
            .map(|edge| edge.scoped(&scope));
        let dirs: Vec<PathBuf> = dirs_of(&args).into_iter().map(PathBuf::from).collect();
        Box::pin(async move {
            let edge = edge.ok_or_else(|| refuse(503, format!("The edge {named} is not up.")))?;
            crate::client::pull_state(&edge, &dirs)
                .await
                .map(|files| json!({"files": files}))
                .map_err(|error| crate::node::ops::failed(&error))
        })
    }

    /// `turn.start {turn, options, argv, target_edge?, scope?, cwd?, env?, tty?, winsize?}` ->
    /// `{pid?, backend?}`, answered once the program has been forked here (`pid`) and whether
    /// its fence went up here is known (`backend`, what put it up), or it has ended first, or
    /// -- run on the target -- at once.
    fn start(
        self: &Arc<Self>,
        params: &Map<String, Value>,
        notify: Notify,
        context: &Context,
    ) -> BoxFuture<Answer> {
        let begun = self.begin(params, notify, context);
        Box::pin(async move {
            let (running, refused) = begun?;
            loop {
                if !running.here {
                    return Ok(json!({}));
                }
                let pid = running.started.told();
                if pid > 0 && running.started.settled() {
                    let mut answer = json!({"pid": pid});
                    if let Some(backend) = running.started.backend() {
                        answer["backend"] = backend.name().into();
                    }
                    return Ok(answer);
                }
                if running.over.load(Ordering::SeqCst) {
                    return match locked(&refused).take() {
                        Some(error) => Err(crate::node::ops::failed(&error)),
                        None => Ok(json!({})),
                    };
                }
                tokio::time::sleep(FORKING).await;
            }
        })
    }

    #[allow(clippy::type_complexity)]
    fn begin(
        self: &Arc<Self>,
        params: &Map<String, Value>,
        notify: Notify,
        context: &Context,
    ) -> Result<(Arc<Running>, Arc<Mutex<Option<crate::proto::RemoteError>>>), Refusal> {
        const METHOD: &str = "turn.start";
        let known = [
            "turn",
            "options",
            "argv",
            "target_edge",
            "scope",
            "cwd",
            "env",
            "tty",
            "winsize",
        ];
        if let Some(other) = params.keys().find(|key| !known.contains(&key.as_str())) {
            return Err(refuse(-32602, format!("{METHOD} takes no {other}.")));
        }
        let name = match params.get("turn") {
            Some(Value::String(name)) if !name.is_empty() => name.clone(),
            _ => return Err(refuse(-32602, "turn.start takes turn as a name.")),
        };
        let argv: Vec<OsString> = match params.get("argv") {
            Some(Value::Array(words)) if !words.is_empty() => words
                .iter()
                .map(|word| word.as_str().map(OsString::from))
                .collect::<Option<_>>()
                .ok_or_else(|| refuse(-32602, "turn.start takes argv as texts."))?,
            _ => return Err(refuse(-32602, "turn.start needs a program in argv.")),
        };
        let options = match params.get("options") {
            Some(Value::Object(options)) => options.clone(),
            None | Some(Value::Null) => Map::new(),
            Some(_) => return Err(refuse(-32602, "turn.start takes options as an object.")),
        };
        let cwd = match params.get("cwd") {
            None | Some(Value::Null) => None,
            Some(Value::String(cwd)) if cwd.starts_with('/') => Some(cwd.clone()),
            Some(_) => return Err(refuse(-32602, "turn.start takes cwd as an absolute path.")),
        };
        let mut env = match params.get("env") {
            None | Some(Value::Null) => None,
            Some(Value::Object(env)) => Some(
                env.iter()
                    .map(|(name, value)| {
                        value.as_str().map(|value| {
                            (
                                crate::proto::json::to_os(name),
                                crate::proto::json::to_os(value),
                            )
                        })
                    })
                    .collect::<Option<Vec<_>>>()
                    .ok_or_else(|| refuse(-32602, "turn.start takes env as an object of texts."))?,
            ),
            Some(_) => {
                return Err(refuse(
                    -32602,
                    "turn.start takes env as an object of texts.",
                ));
            }
        };
        let tty = match params.get("tty") {
            None | Some(Value::Null) => false,
            Some(Value::Bool(tty)) => *tty,
            Some(_) => return Err(refuse(-32602, "turn.start takes tty as a boolean.")),
        };
        let window = winsize(params)?;
        // What the options are read against: the turn's environment and directory.
        let _held = crate::fence::seat::hold(env.clone(), cwd.as_ref().map(PathBuf::from));
        let mut args = crate::cog::options::of(METHOD, &options, &argv)
            .map_err(|said| refuse(-32602, said))?;
        if let Some(cwd) = &cwd
            && !args.plain
        {
            crate::cog::options::rooted(&mut args, cwd);
        }
        // Its callbacks: a token, its variable and a directory of its own, which every program
        // under it may run and read, holding the socket they are served on.
        // A native turn's directory is the target's, made by its relay there.
        let given = if args.callbacks {
            if let Some(name) = args
                .clis
                .iter()
                .find(|name| !crate::cog::callbacks::plain(name))
            {
                return Err(refuse(
                    400,
                    format!("{name:?} is no name of a command line."),
                ));
            }
            let call = context
                .call
                .clone()
                .ok_or_else(|| refuse(503, "The control channel has ended."))?;
            let asked = crate::cog::callbacks::Asked {
                clis: &args.clis,
                preload: args.preload.as_deref(),
            };
            let given = if args.native {
                crate::cog::callbacks::give(&name, call, &asked, None)
            } else {
                let mut given_env = env.take().unwrap_or_else(|| std::env::vars_os().collect());
                let given = crate::cog::callbacks::give(&name, call, &asked, Some(&mut given_env));
                env = Some(given_env);
                given
            };
            Some(given.map_err(|said| refuse(503, said))?)
        } else {
            None
        };
        // What a fence the turn is held to lets through for its callbacks: the directory, its
        // socket among what it holds, and this program the directory's `coganchor` is. Nothing
        // of the cog's own: its socket takes no callbacks.
        let reached: Vec<String> = given
            .iter()
            .filter_map(|given| given.dir())
            .flat_map(|dir| {
                let me = crate::transport::ship::my_path()
                    .map(|me| me.to_string_lossy().into_owned())
                    .ok();
                std::iter::once(dir.to_string_lossy().into_owned()).chain(me)
            })
            .collect();
        if !args.plain {
            args.local_paths.extend(reached.iter().cloned());
            args.local_execs.extend(reached.iter().cloned());
        }
        let reaching = |fence: crate::fence::Fence| fence.granting(&reached, &[], &[], &[]);
        // What the turn runs, settled before anything is started for it.
        let how = if args.plain {
            let mut plain =
                crate::cog::plain::Plain::of(&args).map_err(|(_, said)| refuse(400, said))?;
            if given.is_some() {
                plain.fence = plain.fence.map(reaching);
            }
            How::Plain(Box::new(plain))
        } else {
            let mut config = AnchorConfig::settle(&args).map_err(|why| match why {
                Unsettled::Usage(said) | Unsettled::Failed(said) => refuse(400, said),
            })?;
            if let Some(given) = &given {
                config.fence = config.fence.map(reaching);
                if config.native {
                    config.relayed = Some(crate::cog::config::Relayed {
                        callbacks: given.callbacks().clone(),
                        clis: args.clis.clone(),
                        preload: args.preload.clone(),
                    });
                }
            }
            let named = match params.get("target_edge") {
                Some(Value::String(edge)) => edge.clone(),
                None | Some(Value::Null) => {
                    return Err(refuse(-32602, "turn.start needs target_edge for a target."));
                }
                Some(_) => return Err(refuse(-32602, "turn.start takes target_edge as an edge.")),
            };
            let scope = match params.get("scope") {
                Some(Value::String(scope)) if is_edge_name(scope) => scope.clone(),
                None | Some(Value::Null) => {
                    return Err(refuse(-32602, "turn.start needs scope for a target."));
                }
                Some(_) => return Err(refuse(-32602, "turn.start takes scope as a scope name.")),
            };
            let edge = locked(&self.edges)
                .get(&named)
                .map(|edge| edge.scoped(&scope))
                .ok_or_else(|| refuse(503, "The target edge is not up."))?;
            // The target edge brought up again once it closes is the one called over from
            // then on, in the same scope.
            let follow: crate::client::Follow = {
                let channel = Arc::downgrade(self);
                Box::new(move || {
                    channel.upgrade().and_then(|channel| {
                        locked(&channel.edges)
                            .get(&named)
                            .map(|edge| edge.scoped(&scope))
                    })
                })
            };
            let client = Arc::new(RemoteClient::following(Handle::current(), edge, follow));
            How::Targeted(Box::new(config), client)
        };
        let here = !matches!(&how, How::Targeted(config, _) if config.native);
        // A native turn held to a fence is told what fenced its CLI on the target before
        // anything of its output: what its own terminal here says meanwhile -- the echo of what
        // it was sent -- waits until then.
        let holding =
            matches!(&how, How::Targeted(config, _) if config.native && config.fence.is_some());
        let made =
            |why: std::io::Error| refuse(-32603, format!("Something went wrong here: {why}"));
        // The program's ends, and this side's: written to, read from, and the terminal's
        // master where there is one. Made apart from any fork, so that no program another turn
        // starts meanwhile holds one.
        let making = crate::fence::seat::making();
        let (theirs, writing, reading, master): ([OwnedFd; 3], OwnedFd, Vec<(u8, OwnedFd)>, _) =
            if tty {
                let pty = nix::pty::openpty(Some(&window), None).map_err(|e| made(e.into()))?;
                for fd in [&pty.master, &pty.slave] {
                    let _ = nix::fcntl::fcntl(
                        fd,
                        nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC),
                    );
                }
                let slave = || pty.slave.try_clone().map_err(made);
                let theirs = [slave()?, slave()?, slave()?];
                let writing = pty.master.try_clone().map_err(made)?;
                let reading = vec![(1, pty.master.try_clone().map_err(made)?)];
                (theirs, writing, reading, Some(pty.master))
            } else {
                let piped = || crate::detach::pipe(false).map_err(made);
                let (stdin_r, stdin_w) = piped()?;
                let (stdout_r, stdout_w) = piped()?;
                let (stderr_r, stderr_w) = piped()?;
                (
                    [stdin_r, stdout_w, stderr_w],
                    stdin_w,
                    vec![(1, stdout_r), (2, stderr_r)],
                    None,
                )
            };
        drop(making);
        let running = Arc::new(Running {
            stdin: {
                let (stdin, inputs) = mpsc::channel::<Option<Vec<u8>>>();
                std::thread::spawn(move || {
                    let mut to = File::from(writing);
                    for input in inputs {
                        match input {
                            Some(data) => {
                                if to.write_all(&data).is_err() {
                                    break;
                                }
                            }
                            None => break,
                        }
                    }
                });
                stdin
            },
            master,
            started: Started::new(),
            signals: Signals::handed(),
            here,
            over: Arc::new(AtomicBool::new(false)),
        });
        if holding {
            running.started.hold();
        }
        {
            let mut turns = locked(&self.turns);
            if self.ended.load(Ordering::SeqCst) {
                return Err(refuse(503, "The control channel has ended."));
            }
            if turns.contains_key(&name) {
                return Err(refuse(409, format!("There is a turn {name} already.")));
            }
            turns.insert(name.clone(), Arc::clone(&running));
        }
        let refused = Arc::new(Mutex::new(None));
        // Set once the turn has said its end, after which nothing more of its output is said.
        let gate = Arc::new(Mutex::new(false));
        // What fenced its program, or the commands it ran, on another machine: said as the
        // target says it, before anything the program writes after, while its end is not yet
        // said.
        {
            let (notify, turn, gate) = (notify.clone(), name.clone(), Arc::clone(&gate));
            running.started.listen(move |backend, command| {
                let over = locked(&gate);
                if !*over {
                    notify(
                        "turn.fenced",
                        json!({"turn": turn, "backend": backend, "command": command}),
                    );
                }
            });
        }
        let (pumped, pumping) = mpsc::channel::<()>();
        let pumps = reading.len();
        for (stream, from) in reading {
            let said = Said {
                notify: notify.clone(),
                turn: name.clone(),
                gate: Arc::clone(&gate),
                started: Arc::clone(&running.started),
            };
            pump(said, stream, from, pumped.clone());
        }
        drop(pumped);
        let mut seat = Seat::turn(
            [
                theirs[0].as_raw_fd(),
                theirs[1].as_raw_fd(),
                theirs[2].as_raw_fd(),
            ],
            tty,
            env,
            cwd.map(PathBuf::from),
            Arc::clone(&running.started),
        );
        // The socket allocated for its callbacks, which its fence lets it connect to.
        seat.callback = given.as_ref().and_then(|given| given.allocated()).cloned();
        let held = Arc::clone(&running);
        let (channel, told) = (Arc::clone(self), Arc::clone(&refused));
        let spawned = std::thread::Builder::new()
            .name("turn".into())
            .spawn(move || {
                let _held = crate::fence::seat::hold(seat.env.clone(), seat.cwd.clone());
                let ended = if held.started.is_ended() {
                    // Ended before it could start: never started.
                    Ended::Signal(libc::SIGKILL)
                } else {
                    how.run(&seat, &held.signals, &told)
                };
                // Nothing more will say what fenced it: what is held back goes on.
                held.started.release();
                // Its callbacks end with it: its token, its directory and every connection.
                drop(given);
                seat.reaped();
                // Its ends closed here, its output reaches its end once the program's own
                // copies are gone too -- however long one it left behind holds on to it.
                drop(seat);
                drop(theirs);
                let until = std::time::Instant::now() + DRAINING;
                for _ in 0..pumps {
                    let left = until.saturating_duration_since(std::time::Instant::now());
                    if pumping.recv_timeout(left).is_err() {
                        break;
                    }
                }
                *locked(&gate) = true;
                locked(&channel.turns).remove(&name);
                held.over.store(true, Ordering::SeqCst);
                if locked(&told).is_some() {
                    // Never started: `turn.start` says why, and there is no turn to end.
                    return;
                }
                let mut said = json!({"turn": name});
                match ended {
                    Ended::Code(code) => said["exit_code"] = Value::from(code),
                    Ended::Signal(signal) => said["signal"] = Value::from(signal),
                }
                notify("turn.exited", said);
            });
        if let Err(why) = spawned {
            running.over.store(true, Ordering::SeqCst);
            return Err(made(why));
        }
        Ok((running, refused))
    }

    /// The running turn `params` names, `None` where it has ended; refused where none is named.
    fn named(
        &self,
        method: &str,
        params: &Map<String, Value>,
    ) -> Result<Option<Arc<Running>>, Refusal> {
        match params.get("turn") {
            Some(Value::String(name)) => Ok(locked(&self.turns).get(name).cloned()),
            _ => Err(refuse(-32602, format!("{method} takes turn as a name."))),
        }
    }

    /// `turn.stdin`, `turn.signal` and `turn.resize`, carried out as they are read, answered
    /// `{}` whether or not the turn still runs.
    fn handed_on(&self, method: &str, params: &Map<String, Value>) -> Option<Answer> {
        let answer = (|| {
            match method {
                "turn.stdin" => {
                    let running = self.named(method, params)?;
                    let data = match params.get("data") {
                        None | Some(Value::Null) => Vec::new(),
                        Some(Value::String(text)) => base64::engine::general_purpose::STANDARD
                            .decode(text)
                            .map_err(|_| refuse(-32602, "turn.stdin takes data as base64."))?,
                        Some(_) => return Err(refuse(-32602, "turn.stdin takes data as base64.")),
                    };
                    if let Some(running) = running {
                        if !data.is_empty() {
                            let _ = running.stdin.send(Some(data));
                        }
                        if params.get("eof").and_then(Value::as_bool) == Some(true) {
                            let _ = running.stdin.send(None);
                        }
                    }
                }
                "turn.signal" => {
                    let running = self.named(method, params)?;
                    let sig = params
                        .get("sig")
                        .and_then(Value::as_i64)
                        .and_then(|sig| i32::try_from(sig).ok())
                        .filter(|sig| *sig > 0)
                        .ok_or_else(|| refuse(-32602, "turn.signal takes sig as a signal."))?;
                    if let Some(running) = running {
                        running.signal(sig);
                    }
                }
                "turn.stop" => {
                    if let Some(other) = params.keys().find(|key| *key != "turn") {
                        return Err(refuse(-32602, format!("turn.stop takes no {other}.")));
                    }
                    if let Some(running) = self.named(method, params)? {
                        running.end();
                    }
                }
                "turn.resize" => {
                    let running = self.named(method, params)?;
                    let size = |key: &str| {
                        params
                            .get(key)
                            .and_then(Value::as_u64)
                            .and_then(|n| u16::try_from(n).ok())
                            .ok_or_else(|| {
                                refuse(-32602, format!("turn.resize takes {key} as a size."))
                            })
                    };
                    let window = libc::winsize {
                        ws_row: size("rows")?,
                        ws_col: size("cols")?,
                        ws_xpixel: 0,
                        ws_ypixel: 0,
                    };
                    if let Some(master) = running.as_ref().and_then(|r| r.master.as_ref()) {
                        // SAFETY: TIOCSWINSZ reads one winsize from a valid pointer.
                        unsafe { libc::ioctl(master.as_raw_fd(), libc::TIOCSWINSZ, &window) };
                    }
                }
                _ => return Ok(None),
            }
            Ok(Some(json!({})))
        })();
        answer.transpose()
    }
}

/// What a turn runs, settled as it is started.
enum How {
    /// Its program here as it is.
    Plain(Box<crate::cog::plain::Plain>),
    /// Its agent against its target.
    Targeted(Box<AnchorConfig>, Arc<RemoteClient>),
}

impl How {
    /// Runs the turn to its end in `seat`. A plain program held to nothing that cannot be
    /// started is said in `refused`, which `turn.start` answers with.
    fn run(
        self,
        seat: &Seat,
        signals: &Signals,
        refused: &Mutex<Option<crate::proto::RemoteError>>,
    ) -> Ended {
        match self {
            How::Plain(plain) => {
                if plain.fence.is_none() && !plain.answers() {
                    let ended = match crate::cog::plain::spawned(&plain.command, seat) {
                        Ok(ended) => ended,
                        Err(error) => {
                            let named = plain.command[0].to_string_lossy();
                            let mut said = crate::proto::RemoteError::from_io(&error, Some(&named));
                            if said.strerror.is_empty() {
                                said.strerror = error.to_string();
                            }
                            *locked(refused) = Some(said);
                            return Ended::Code(crate::exit::NOT_INSTALLED);
                        }
                    };
                    left_behind(seat);
                    return ended;
                }
                let ended = crate::cog::plain::run_seated(&plain, seat);
                left_behind(seat);
                ended
            }
            How::Targeted(config, client) => {
                let ran = crate::cog::run::turn(&config, Arc::clone(&client), seat, signals);
                client.close();
                match ran {
                    Ok(status) => Ended::Code(status),
                    Err(why) => {
                        let said = format!("hmz: {why:#}\n");
                        if let Some(fds) = seat.stdio {
                            // SAFETY: writing a buffer to a descriptor the seat holds open.
                            unsafe { libc::write(fds[2], said.as_ptr().cast(), said.len()) };
                        }
                        Ended::Code(crate::exit::FAILED)
                    }
                }
            }
        }
    }
}

/// Kills what a plain turn's program left running in its process group once it has ended.
fn left_behind(seat: &Seat) {
    let pid = seat.started.as_ref().map_or(0, |started| started.told());
    if pid > 0 {
        // SAFETY: kill with integer arguments; the group is the program's own.
        unsafe { libc::kill(-pid, libc::SIGKILL) };
    }
}

/// The `scope` of `params`, a name of one, and the rest of them.
fn scoped(
    method: &str,
    params: &Map<String, Value>,
) -> Result<(String, Map<String, Value>), Refusal> {
    let mut rest = params.clone();
    match rest.remove("scope") {
        Some(Value::String(scope)) if is_edge_name(&scope) => Ok((scope, rest)),
        Some(_) => Err(refuse(
            -32602,
            format!("{method} takes scope as a scope name."),
        )),
        None => Err(refuse(-32602, format!("{method} needs scope."))),
    }
}

/// The options of `params`, the only key there besides those already taken, as a turn would
/// read them.
fn options_only(method: &str, params: &Map<String, Value>) -> Result<CogArgs, Refusal> {
    if let Some(other) = params.keys().find(|key| key.as_str() != "options") {
        return Err(refuse(-32602, format!("{method} takes no {other}.")));
    }
    let options = match params.get("options") {
        Some(Value::Object(options)) => options.clone(),
        None | Some(Value::Null) => Map::new(),
        Some(_) => {
            return Err(refuse(
                -32602,
                format!("{method} takes options as an object."),
            ));
        }
    };
    crate::cog::options::of(method, &options, &["true".into()]).map_err(|said| refuse(-32602, said))
}

/// `winsize`, `[rows, cols]`, 24 by 80 where absent.
fn winsize(params: &Map<String, Value>) -> Result<nix::pty::Winsize, Refusal> {
    let mut window = nix::pty::Winsize {
        ws_row: 24,
        ws_col: 80,
        ws_xpixel: 0,
        ws_ypixel: 0,
    };
    if let Some(said) = params.get("winsize").filter(|said| !said.is_null()) {
        let two: Option<Vec<u16>> = said.as_array().and_then(|items| {
            items
                .iter()
                .map(|one| one.as_u64().and_then(|n| u16::try_from(n).ok()))
                .collect()
        });
        match two.as_deref() {
            Some(&[rows, cols]) => (window.ws_row, window.ws_col) = (rows, cols),
            _ => return Err(refuse(-32602, "turn.start takes winsize as [rows, cols].")),
        }
    }
    Ok(window)
}

/// Where a turn's output is said, until its end has been.
struct Said {
    notify: Notify,
    turn: String,
    /// True once the turn's end has been said.
    gate: Arc<Mutex<bool>>,
    /// What holds its output back until what fenced it is told ([`Started::hold`]).
    started: Arc<Started>,
}

/// Reads one of the program's streams to its end, a `turn.output` per piece while the turn's
/// end is not yet said; says so on `done` once read to its end.
fn pump(said: Said, stream: u8, from: OwnedFd, done: mpsc::Sender<()>) {
    std::thread::spawn(move || {
        let mut from = File::from(from);
        let mut buffer = vec![0u8; CHUNK];
        loop {
            // A terminal whose last writer is gone reads as an error on Linux: its end.
            match from.read(&mut buffer) {
                Ok(0) | Err(_) => break,
                Ok(n) => {
                    said.started.released();
                    let over = locked(&said.gate);
                    if *over {
                        continue;
                    }
                    (said.notify)(
                        "turn.output",
                        json!({
                            "turn": said.turn,
                            "stream": stream,
                            "data": base64::engine::general_purpose::STANDARD.encode(&buffer[..n]),
                        }),
                    );
                    drop(over);
                }
            }
        }
        let _ = done.send(());
    });
}

impl Ops for Arc<CogOps> {
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> BoxFuture<Answer> {
        let answer = match method {
            "turn.start" => return self.start(&params, notify, &context),
            "state.pull" => return self.pull(&params),
            "state.offer" => self.offer(&params),
            "state.withdraw" => self.withdraw(&params),
            _ => self
                .handed_on(method, &params)
                .unwrap_or_else(|| Err(refuse(-32601, format!("There is no method {method}.")))),
        };
        Box::pin(async move { answer })
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Answer> {
        self.handed_on(method, params)
    }

    fn end(&self) {
        let running: Vec<Arc<Running>> = {
            let turns = locked(&self.turns);
            self.ended.store(true, Ordering::SeqCst);
            turns.values().cloned().collect()
        };
        for turn in running {
            turn.end();
        }
    }
}
