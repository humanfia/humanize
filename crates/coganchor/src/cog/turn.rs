//! A cog's turn as its control channel runs it (coganchor.md §5.5): `turn.start` runs the
//! program once, against the target edge the node brought up, its streams pipes (or a
//! terminal) of its own whose bytes go back as `turn.output`, and its end as `turn.exited`.
//!
//! The target edge's HTTP/2 connection is opened as the edge arrives ([`deliver`]), so the
//! edge is up only once it is; the turn's client then rides it ([`RemoteClient::over`]) on the
//! node's runtime.

use std::collections::HashMap;
use std::fs::File;
use std::io::{Read as _, Write as _};
use std::os::fd::{AsRawFd, OwnedFd};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, mpsc};

use base64::Engine as _;
use serde_json::{Map, Value, json};
use tokio::runtime::Handle;

use crate::anchor::ExportTable;
use crate::cli::CogArgs;
use crate::client::{Edge, RemoteClient};
use crate::cog::config::{AnchorConfig, Refusal as Unsettled};
use crate::node::control::{Context, Notify, Ops, Refusal, refuse};
use crate::node::edges::{BoxFuture, Delivered, Side};

type Answer = Result<Value, Refusal>;

/// How much of the program's output one notification carries at most.
const CHUNK: usize = 64 * 1024;

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// The edges this cog is the client side of and has opened HTTP/2 on, by name.
fn edges() -> MutexGuard<'static, HashMap<String, Edge>> {
    static EDGES: OnceLock<Mutex<HashMap<String, Edge>>> = OnceLock::new();
    locked(EDGES.get_or_init(Mutex::default))
}

/// The directories a cog's program keeps its state in under `--native`, as the exports S3
/// serves them from on an edge whose server side the cog is (coganchor.md §5.5.6): each
/// `--project` directory in the order given, then `--tell`, each its own bucket `e<index>`.
/// `None` where there are none.
pub fn state_dirs(args: &CogArgs) -> Result<Option<Arc<ExportTable>>, String> {
    let dirs = dirs_of(args);
    if dirs.is_empty() {
        return Ok(None);
    }
    let specs: Vec<String> = dirs.iter().map(|dir| format!("{dir}:{dir}")).collect();
    ExportTable::parse(&specs).map(|table| Some(Arc::new(table)))
}

/// Serves an edge this cog established: as its client side, HTTP/2 is opened on it at once
/// and the edge kept for the turn, `ready` sent once it is up; as its server side, the cog's
/// `Node` is served, and S3 on `state`, its state directories (coganchor.md §4.1.3).
pub fn deliver(edge: Delivered, state: Option<Arc<ExportTable>>) -> BoxFuture<()> {
    Box::pin(async move {
        if edge.side == Side::Server {
            let able = crate::fence::Able {
                fs: false,
                net: false,
            };
            let grpc = crate::anchor::grpc::cog_services(state.clone(), able).prepare();
            let _ = edge.ready.send(());
            let served = match state {
                Some(state) => {
                    let s3 = crate::anchor::s3::service(ExportTable::clone(&state));
                    crate::node::http::serve_h2(edge.carrier, grpc, s3).await
                }
                None => crate::node::http::serve_h2(edge.carrier, grpc.clone(), grpc).await,
            };
            if let Err(error) = served {
                tracing::info!("edge {} ended: {error}", edge.edge);
            }
            return;
        }
        match Edge::watched(edge.carrier).await {
            Ok((opened, driving)) => {
                edges().insert(edge.edge.clone(), opened);
                let _ = edge.ready.send(());
                let _ = driving.await;
                // An edge brought up again meanwhile has replaced this one: it stays.
                let mut held = edges();
                if held.get(&edge.edge).is_some_and(Edge::is_closed) {
                    held.remove(&edge.edge);
                }
            }
            Err(error) => tracing::warn!("edge {}: HTTP/2 did not start: {error}", edge.edge),
        }
    })
}

/// What a turn is handed while it runs.
struct Running {
    /// Where `turn.stdin` goes, in order, on a thread of its own: `None` closes it.
    stdin: mpsc::Sender<Option<Vec<u8>>>,
    /// The terminal it runs on, if any: what its window is set on.
    master: Option<OwnedFd>,
    /// Its pid, once forked.
    agent: Arc<AtomicI32>,
}

/// The directories a cog's program keeps its state in under `--native`, in order: each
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

/// A cog's turn, run once.
pub struct CogOps {
    args: CogArgs,
    started: AtomicBool,
    running: Mutex<Option<Running>>,
}

impl CogOps {
    pub fn new(args: CogArgs) -> Arc<CogOps> {
        Arc::new(CogOps {
            args,
            started: AtomicBool::new(false),
            running: Mutex::new(None),
        })
    }

    /// `state.pull {edge}` -> `{files}` (coganchor.md §5.5.7): every file the cog at the server
    /// side of `edge` keeps its state in, copied into this cog's own directory of the same
    /// index.
    fn pull(&self, params: &Map<String, Value>) -> BoxFuture<Answer> {
        let named = match params.get("edge") {
            Some(Value::String(edge)) if params.len() == 1 => edge.clone(),
            Some(_) if params.len() == 1 => {
                return Box::pin(async { Err(refuse(-32602, "state.pull takes edge as a text.")) });
            }
            Some(_) => {
                return Box::pin(async { Err(refuse(-32602, "state.pull takes only edge.")) });
            }
            None => return Box::pin(async { Err(refuse(-32602, "state.pull needs edge.")) }),
        };
        let edge = edges().get(&named).cloned();
        let dirs: Vec<std::path::PathBuf> = dirs_of(&self.args)
            .into_iter()
            .map(std::path::PathBuf::from)
            .collect();
        Box::pin(async move {
            let edge = edge.ok_or_else(|| refuse(503, format!("The edge {named} is not up.")))?;
            crate::client::pull_state(&edge, &dirs)
                .await
                .map(|files| json!({"files": files}))
                .map_err(|error| crate::node::ops::failed(&error))
        })
    }

    fn start(&self, params: &Map<String, Value>, notify: Notify, context: Context) -> Answer {
        if self.started.swap(true, Ordering::SeqCst) {
            return Err(refuse(409, "This cog has already started its turn."));
        }
        let begun = self.begin(params, notify, context);
        if begun.is_err() {
            self.started.store(false, Ordering::SeqCst);
        }
        begun
    }

    fn begin(&self, params: &Map<String, Value>, notify: Notify, context: Context) -> Answer {
        let edge = context
            .target_edge
            .as_ref()
            .and_then(|name| edges().get(name).cloned())
            .ok_or_else(|| refuse(503, "The target edge is not up."))?;
        let config = AnchorConfig::settle(&self.args).map_err(|why| match why {
            Unsettled::Usage(said) | Unsettled::Failed(said) => refuse(400, said),
        })?;
        let tty = params.get("tty").and_then(Value::as_bool).unwrap_or(false);
        let window = winsize(params)?;
        let made =
            |why: std::io::Error| refuse(-32603, format!("Something went wrong here: {why}"));
        let agent = Arc::new(AtomicI32::new(0));
        // The program's ends, and this side's: written to, read from, and the terminal's
        // master where there is one.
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
                let piped = || crate::host::pipe(false).map_err(made);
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
        let pumps: Vec<_> = reading
            .into_iter()
            .map(|(stream, from)| pump(notify.clone(), stream, from))
            .collect();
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
        // The target edge brought up again once it closes is the one called over from then on.
        let follow: crate::client::Follow = {
            let name = context.target_edge.clone().unwrap_or_default();
            Box::new(move || edges().get(&name).cloned())
        };
        let client = Arc::new(RemoteClient::following(Handle::current(), edge, follow));
        let told = Arc::clone(&agent);
        std::thread::Builder::new()
            .name("turn".into())
            .spawn(move || {
                let stdio = crate::cog::run::Stdio {
                    fds: [
                        theirs[0].as_raw_fd(),
                        theirs[1].as_raw_fd(),
                        theirs[2].as_raw_fd(),
                    ],
                    terminal: tty,
                    started: told,
                };
                let ran = crate::cog::run::turn(&config, Arc::clone(&client), &stdio);
                client.close();
                let status = match ran {
                    Ok(status) => status,
                    Err(why) => {
                        let said = format!("hmz: {why:#}\n");
                        if let Ok(mut err) = theirs[2].try_clone().map(File::from) {
                            let _ = err.write_all(said.as_bytes());
                        }
                        crate::exit::FAILED
                    }
                };
                // Its ends closed here, its output reaches its end once the program's own
                // copies are gone too.
                drop(theirs);
                for one in pumps {
                    let _ = one.join();
                }
                notify("turn.exited", json!({"exit_code": status}));
            })
            .map_err(made)?;
        *locked(&self.running) = Some(Running {
            stdin,
            master,
            agent,
        });
        Ok(json!({}))
    }

    /// `turn.stdin`, `turn.signal` and `turn.resize`, carried out as they are read, answered
    /// `{}` whether or not the program still runs.
    fn handed_on(&self, method: &str, params: &Map<String, Value>) -> Option<Answer> {
        let answer = (|| {
            let running = locked(&self.running);
            match method {
                "turn.stdin" => {
                    let data = match params.get("data") {
                        None | Some(Value::Null) => Vec::new(),
                        Some(Value::String(text)) => base64::engine::general_purpose::STANDARD
                            .decode(text)
                            .map_err(|_| refuse(-32602, "turn.stdin takes data as base64."))?,
                        Some(_) => return Err(refuse(-32602, "turn.stdin takes data as base64.")),
                    };
                    if let Some(running) = running.as_ref() {
                        if !data.is_empty() {
                            let _ = running.stdin.send(Some(data));
                        }
                        if params.get("eof").and_then(Value::as_bool) == Some(true) {
                            let _ = running.stdin.send(None);
                        }
                    }
                }
                "turn.signal" => {
                    let sig = params
                        .get("sig")
                        .and_then(Value::as_i64)
                        .and_then(|sig| i32::try_from(sig).ok())
                        .ok_or_else(|| refuse(-32602, "turn.signal takes sig as a signal."))?;
                    let pid = running
                        .as_ref()
                        .map_or(0, |running| running.agent.load(Ordering::SeqCst));
                    // SAFETY: kill with integer arguments.
                    unsafe {
                        if pid > 0 {
                            libc::kill(pid, sig);
                        } else if sig == libc::SIGINT && running.is_some() {
                            // A turn run on the target is given up from here, as from a keyboard.
                            libc::kill(libc::getpid(), sig);
                        }
                    }
                }
                "turn.resize" => {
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

/// Reads one of the program's streams to its end, a `turn.output` per piece.
fn pump(notify: Notify, stream: u8, from: OwnedFd) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let mut from = File::from(from);
        let mut buffer = vec![0u8; CHUNK];
        loop {
            // A terminal whose last writer is gone reads as an error on Linux: its end.
            match from.read(&mut buffer) {
                Ok(0) | Err(_) => break,
                Ok(n) => notify(
                    "turn.output",
                    json!({
                        "stream": stream,
                        "data": base64::engine::general_purpose::STANDARD.encode(&buffer[..n]),
                    }),
                ),
            }
        }
    })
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
            "turn.start" => self.start(&params, notify, context),
            "state.pull" => return self.pull(&params),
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
        if let Some(running) = locked(&self.running).take() {
            let pid = running.agent.load(Ordering::SeqCst);
            if pid > 0 {
                // SAFETY: kill with integer arguments.
                unsafe { libc::kill(pid, libc::SIGKILL) };
            }
        }
    }
}
