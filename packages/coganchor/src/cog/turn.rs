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

use std::collections::{HashMap, VecDeque};
use std::ffi::OsString;
use std::fs::File;
use std::io::{Read as _, Write as _};
use std::os::fd::{AsRawFd, OwnedFd};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Map, Value, json};
use tokio::io::Interest;
use tokio::io::unix::AsyncFd;
use tokio::runtime::Handle;
use tokio::sync::{mpsc, oneshot};
use tokio_util::sync::CancellationToken;

use crate::anchor::ExportTable;
use crate::cli::CogArgs;
use crate::client::{Edge, RemoteClient};
use crate::cog::config::{AnchorConfig, Refusal as Unsettled};
use crate::cog::drive::Signals;
use crate::fence::seat::{self, Ended, Seat, Started};
use crate::node::control::{Context, Handed, Notify, Ops, Refusal, apart, refuse};
use crate::node::edges::{BoxFuture, Delivered, Scopes, Side, is_edge_name};
use crate::node::queue::Queue;
use crate::processes::Tree;

type Answer = Result<Value, Refusal>;

/// How much of the program's output one notification carries at most.
const CHUNK: usize = 64 * 1024;

/// How often `turn.start` looks whether its program has been forked yet.
const FORKING: Duration = Duration::from_millis(5);

/// How long a turn's output is waited for once its program has ended, or the turn was let go
/// after that: what a program it left behind writes on its streams after that is not the turn's.
const DRAINING: Duration = Duration::from_secs(5);

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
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

/// Whether what a turn's program writes is read and told, and how far the reading of it is.
struct Output {
    state: Mutex<Reading>,
    changed: Condvar,
    /// How many wait for `state` who are to have it before the next piece is read: whoever reads
    /// has it nearly always while a program writes without end.
    asking: AtomicUsize,
    /// Its program has ended: what is left of its output is all there will be.
    ending: AtomicBool,
}

/// What [`Output`] knows, told and read under one lock: whoever holds it hears of nothing the
/// turn says meanwhile.
struct Reading {
    /// The turn is held: nothing more is read, and its end is not told.
    held: bool,
    /// The turn is ended, and so held by nobody any more.
    given_up: bool,
    /// Since when it is held.
    since: Option<Instant>,
    /// How many of its streams are not read to their end.
    open: usize,
    /// When its program ended, and until when they are read from then on: for so long, that the turn
    /// was held meanwhile not counted.
    ended: Option<Instant>,
    until: Option<Instant>,
    /// Its end has been told, after which nothing more of it is.
    over: bool,
}

impl Output {
    fn of(streams: usize) -> Arc<Output> {
        Arc::new(Output {
            state: Mutex::new(Reading {
                held: false,
                given_up: false,
                since: None,
                open: streams,
                ended: None,
                until: None,
                over: false,
            }),
            changed: Condvar::new(),
            asking: AtomicUsize::new(0),
            ending: AtomicBool::new(false),
        })
    }

    /// Changes what is known, before another piece is read.
    fn change<T>(&self, change: impl FnOnce(&mut Reading) -> T) -> T {
        self.asking.fetch_add(1, Ordering::SeqCst);
        let mut state = locked(&self.state);
        self.asking.fetch_sub(1, Ordering::SeqCst);
        let done = change(&mut state);
        drop(state);
        self.changed.notify_all();
        done
    }

    /// Holds the turn, or lets it go: once this returns from the first, nothing is told of its
    /// output until the second.
    fn hold(&self, held: bool) {
        self.change(|state| {
            let now = Instant::now();
            state.held = held;
            if held {
                state.since.get_or_insert(now);
                return;
            }
            // Moved on before anybody else hears of it: whoever reads asks whether that is over.
            let since = state.since.take();
            if let (Some(since), Some(ended), Some(until)) = (since, state.ended, &mut state.until)
            {
                *until += now.saturating_duration_since(since.max(ended));
            }
        });
    }

    /// Lets the turn go for good, as it is ended.
    fn give_up(&self) {
        self.change(|state| state.given_up = true);
    }

    /// One of its streams was read to its end.
    fn read_out(&self) {
        self.change(|state| state.open -= 1);
    }

    /// Whether nothing more of the turn's output is told, and it is not held.
    fn is_over(&self) -> bool {
        let state = locked(&self.state);
        state.is_over() && !state.is_held()
    }

    /// Waits while the turn is held, or somebody is to know or change something first.
    fn flowing(&self) -> MutexGuard<'_, Reading> {
        self.changed
            .wait_while(locked(&self.state), |state| {
                state.is_held() || self.asking.load(Ordering::SeqCst) > 0
            })
            .unwrap_or_else(PoisonError::into_inner)
    }

    /// Waits until the turn, whose program has ended, is not held, and its streams are read to
    /// their end or were for long enough; and then has `ending` tell its end, before it can be
    /// held again.
    fn end(&self, ending: impl FnOnce()) {
        self.ending.store(true, Ordering::SeqCst);
        let mut state = locked(&self.state);
        let ended = Instant::now();
        state.ended = Some(ended);
        state.until = Some(ended + DRAINING);
        loop {
            if state.is_held() {
                state = self
                    .changed
                    .wait(state)
                    .unwrap_or_else(PoisonError::into_inner);
                continue;
            }
            let left = state.until.map_or(Duration::ZERO, |until| {
                until.saturating_duration_since(Instant::now())
            });
            if state.open == 0 || left.is_zero() {
                break;
            }
            state = self
                .changed
                .wait_timeout(state, left)
                .unwrap_or_else(PoisonError::into_inner)
                .0;
        }
        state.over = true;
        ending();
    }
}

impl Reading {
    fn is_held(&self) -> bool {
        self.held && !self.given_up
    }

    /// Whether nothing more of the turn's output is told.
    fn is_over(&self) -> bool {
        self.over || self.until.is_some_and(|until| Instant::now() >= until)
    }
}

/// A piece of what a turn's program is given to read.
struct Typed {
    data: Vec<u8>,
    /// Whether nothing comes after it.
    eof: bool,
    /// Dropped once the program's pipe took it, or nothing will: its call is answered then.
    _taken: oneshot::Sender<()>,
}

/// Writes what is `typed` to `to`, in order, as there is room for it: until its end, or nobody
/// reads it any more, or its program has ended. What it had not written by then is dropped, as is
/// all that is typed after. Where the program is on another machine, `there` says what its pipe
/// took, and each piece is waited for to be: `to` then only leads to what carries it there.
async fn typing(
    to: OwnedFd,
    mut typed: mpsc::UnboundedReceiver<Typed>,
    ended: CancellationToken,
    there: Option<Arc<Started>>,
) -> std::io::Result<()> {
    // SAFETY: the file owns its descriptor, and is neither taken out nor replaced while watched.
    let to = unsafe { AsyncFd::register_with_interest(File::from(to), Interest::WRITABLE) }
        .map_err(std::io::Error::from)?;
    let writes = async {
        let mut count = 0;
        while let Some(piece) = typed.recv().await {
            let mut left = piece.data.as_slice();
            while !left.is_empty() {
                let mut ready = to.writable().await?;
                match ready.try_io(|to| to.get_ref().write(left)) {
                    Ok(Ok(count)) => left = &left[count..],
                    Ok(Err(why)) if why.kind() == std::io::ErrorKind::Interrupted => {}
                    Ok(Err(why)) => return Err(why),
                    Err(_full) => {}
                }
            }
            if let Some(there) = there.as_ref().filter(|_| !piece.data.is_empty()) {
                count += piece.data.len() as u64;
                there.took(count).await;
            }
            if piece.eof {
                break;
            }
        }
        Ok(())
    };
    tokio::select! {
        biased;
        () = ended.cancelled() => Ok(()),
        written = writes => written,
    }
}

/// A turn while it runs.
struct Running {
    /// Where `turn.stdin` goes, in order ([`typing`]).
    stdin: mpsc::UnboundedSender<Typed>,
    /// The terminal it runs on, if any: what its window is set on.
    master: Option<OwnedFd>,
    /// Its program, once forked here, and what was asked of it before.
    started: Arc<Started>,
    /// What it is sent where its program is not one of this machine's: a native turn's.
    signals: Signals,
    /// Whether its program runs on this machine, and so is forked here.
    here: bool,
    /// The variable its program finds its callbacks by, where it has any.
    marked: Option<(String, OsString)>,
    /// What reads its output.
    output: Arc<Output>,
    /// Set once it has ended.
    over: Arc<AtomicBool>,
    /// What it was told and is not carried out yet.
    orders: Mutex<Orders>,
    /// Whether it is being ended, held as its processes here are sent a signal: none is sent once
    /// they are, as one that has them go on would undo the stop by which all of them are found.
    ending: Mutex<bool>,
}

/// What a turn is told, one thing after another in the order it is told them.
#[derive(Default)]
struct Orders {
    /// A thread carries out one of them, and then those that wait.
    busy: bool,
    waiting: VecDeque<Order>,
}

/// One of them.
type Order = Box<dyn FnOnce(&Running) + Send>;

impl Running {
    /// Carries out `order` after all the turn was told before: at once, where nothing of that is
    /// still to be carried out, and it is not one that is `long`, which is carried out on a thread
    /// of its own; else what is told once it is.
    fn told(
        self: &Arc<Self>,
        long: bool,
        order: impl FnOnce(&Running) + Send + 'static,
    ) -> Option<oneshot::Receiver<()>> {
        let (done, told) = oneshot::channel();
        {
            let mut orders = locked(&self.orders);
            if !orders.busy && !long {
                drop(orders);
                order(self);
                return None;
            }
            orders.waiting.push_back(Box::new(move |running| {
                order(running);
                drop(done);
            }));
            if std::mem::replace(&mut orders.busy, true) {
                return Some(told);
            }
        }
        let running = Arc::clone(self);
        let began = std::thread::Builder::new()
            .name("turn-orders".into())
            .spawn(move || running.carries_out());
        if began.is_err() {
            self.carries_out();
        }
        Some(told)
    }

    /// Carries out what waits, until nothing does.
    fn carries_out(&self) {
        loop {
            let order = {
                let mut orders = locked(&self.orders);
                orders.busy = !orders.waiting.is_empty();
                orders.waiting.pop_front()
            };
            match order {
                Some(order) => order(self),
                None => return,
            }
        }
    }

    /// Sends `sig` to the program: its process group where it leads one, else the program
    /// itself, once it is forked; or, where it is not this machine's, to the turn.
    fn signal(&self, sig: i32) {
        if self.over.load(Ordering::SeqCst) {
            return;
        }
        if self.here {
            self.unless_ending(|| self.started.signal(sig));
        } else {
            self.signals.heard(sig);
        }
    }

    /// Has `sends` send its processes here a signal, unless the turn is being ended, which waits
    /// for that.
    fn unless_ending(&self, sends: impl FnOnce()) {
        let ending = locked(&self.ending);
        if !*ending {
            sends();
        }
    }

    /// Every process of the turn, `None` where its program is not forked yet, or not this
    /// machine's.
    fn tree(&self) -> Option<Tree> {
        let group = self.started.told();
        if !self.here || group <= 0 {
            return None;
        }
        let marked = self.marked.clone();
        Some(match self.started.pid() {
            // Waited for. Its group is still its own while anybody is left in it, and may be
            // another's once a process has that number again.
            0 => Tree {
                group: if crate::processes::runs(group) {
                    0
                } else {
                    group
                },
                marked,
                ..Tree::default()
            },
            pid => Tree {
                roots: vec![pid, group],
                group,
                marked,
                session: None,
            },
        })
    }

    /// Sends `sig` to every process of the turn, or, where they are not told here, as
    /// [`Running::signal`] does.
    fn signal_tree(&self, sig: i32) {
        match self.tree() {
            Some(_) if self.over.load(Ordering::SeqCst) => {}
            Some(tree) => {
                // Looked for before: that may take long, and the turn's end waits for none of it.
                let listed = tree.listed();
                self.unless_ending(|| listed.signal(sig));
            }
            None => self.signal(sig),
        }
    }

    /// Ends the turn: every process of it killed, now or as soon as its program is forked; or,
    /// where it is not this machine's, given up -- twice over, once for its CLI and once for the
    /// turn. A signal that is sent just now is sent to all of them first, and none is after.
    fn end(&self) {
        *locked(&self.ending) = true;
        self.output.give_up();
        if self.here {
            if let Some(tree) = self.tree()
                && !self.over.load(Ordering::SeqCst)
            {
                tree.kill();
            }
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
    /// The virtual homes that its turns share, one after another.
    homes: crate::cog::homes::Lodgings,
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

    /// `home.close {at}` -> `{}`: the virtual home that turns of this channel had at `at`
    /// written back and taken away.
    fn close_home(self: &Arc<Self>, params: &Map<String, Value>) -> BoxFuture<Answer> {
        if let Some(other) = params.keys().find(|key| *key != "at") {
            let refused = refuse(-32602, format!("home.close takes no {other}."));
            return Box::pin(async { Err(refused) });
        }
        let Some(Value::String(at)) = params.get("at") else {
            return Box::pin(async { Err(refuse(-32602, "home.close takes at as a path.")) });
        };
        let (channel, at) = (Arc::clone(self), at.clone());
        Box::pin(async move {
            let closed = tokio::task::spawn_blocking(move || channel.homes.close(&at)).await;
            match closed
                .map_err(std::io::Error::other)
                .and_then(|closed| closed)
            {
                Ok(()) => Ok(json!({})),
                Err(why) => Err(refuse(-32603, format!("Something went wrong here: {why}"))),
            }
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
        let at = cwd.as_ref().map(PathBuf::from);
        let _held = seat::hold_beside(env.clone(), at, seat::Beside::Own);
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
        let output = Output::of(reading.len());
        let marked = given.as_ref().and(env.as_ref()).and_then(|env| {
            env.iter()
                .find(|(name, _)| name == crate::cog::callbacks::VARIABLE)
                .map(|(_, value)| (crate::cog::callbacks::VARIABLE.to_owned(), value.clone()))
        });
        // Written to only as there is room, for nothing to wait with it. The terminal's other
        // copies are the same: what reads it waits for that by itself ([`pump`]).
        nix::fcntl::fcntl(
            &writing,
            nix::fcntl::FcntlArg::F_SETFL(nix::fcntl::OFlag::O_NONBLOCK),
        )
        .map_err(|e| made(e.into()))?;
        let started = Started::new();
        let (stdin, typed) = mpsc::unbounded_channel();
        // A terminal stays this machine's, and changes what is typed: what it took is told here.
        let there = (!here && !tty).then(|| Arc::clone(&started));
        let typing = typing(writing, typed, started.ending(), there);
        tokio::spawn(async move {
            if let Err(why) = typing.await {
                tracing::debug!("a program reads no more of its input: {why}");
            }
        });
        let running = Arc::new(Running {
            stdin,
            master,
            started,
            signals: Signals::handed(),
            here,
            marked,
            output: Arc::clone(&output),
            over: Arc::new(AtomicBool::new(false)),
            orders: Mutex::default(),
            ending: Mutex::default(),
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
        // What fenced its program, or the commands it ran, on another machine: said as the
        // target says it, before anything the program writes after, while its end is not yet
        // said.
        {
            let (notify, turn, output) = (notify.clone(), name.clone(), Arc::clone(&output));
            running.started.listen(move |backend, command| {
                output.change(|state| {
                    if !state.over {
                        notify(
                            "turn.fenced",
                            json!({"turn": turn, "backend": backend, "command": command}),
                        );
                    }
                });
            });
        }
        for (stream, from) in reading {
            let said = Said {
                notify: notify.clone(),
                turn: name.clone(),
                output: Arc::clone(&output),
                started: Arc::clone(&running.started),
                queue: Arc::clone(&context.queue),
            };
            pump(said, stream, from);
        }
        let stdio = theirs.each_ref().map(AsRawFd::as_raw_fd);
        let [input, written @ ..] = theirs;
        running.started.reads(input);
        let mut seat = Seat::turn(
            stdio,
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
                let own = seat::Beside::Own;
                let _held = seat::hold_beside(seat.env.clone(), seat.cwd.clone(), own);
                let ended = if held.started.is_ended() {
                    // Ended before it could start: never started.
                    Ended::Signal(libc::SIGKILL)
                } else {
                    how.run(&seat, &held.signals, &channel.homes, &told)
                };
                // Nothing more will say what fenced it: what is held back goes on.
                held.started.release();
                // Its callbacks end with it: its token, its directory and every connection.
                drop(given);
                seat.reaped();
                // Its ends closed here, its output reaches its end once the program's own
                // copies are gone too -- however long one it left behind holds on to it.
                drop(seat);
                drop(written);
                output.end(|| {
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

    /// `turn.stdin`, `turn.signal`, `turn.hold`, `turn.stop` and `turn.resize`, carried out in the
    /// order they are read, answered `{}` whether or not the turn still runs: the first once its
    /// program's pipe took what it says, or its program has ended, and every other once it is
    /// carried out. That is as it is read, but where every process of the turn is looked for, and
    /// for what comes meanwhile for that turn ([`Running::told`]).
    fn handed_on(&self, method: &str, params: &Map<String, Value>) -> Option<Handed> {
        let answer = (|| {
            let told = match method {
                "turn.stdin" => {
                    let running = self.named(method, params)?;
                    let data = match params.get("data") {
                        None | Some(Value::Null) => Vec::new(),
                        Some(Value::String(text)) => base64::engine::general_purpose::STANDARD
                            .decode(text)
                            .map_err(|_| refuse(-32602, "turn.stdin takes data as base64."))?,
                        Some(_) => return Err(refuse(-32602, "turn.stdin takes data as base64.")),
                    };
                    let eof = params.get("eof").and_then(Value::as_bool) == Some(true);
                    let Some(running) = running else {
                        return Ok(Some(Handed::Now(Ok(json!({})))));
                    };
                    let (taken, answered) = oneshot::channel();
                    running.told(false, move |running| {
                        // One that is written to no more drops it, which answers it.
                        let _ = running.stdin.send(Typed {
                            data,
                            eof,
                            _taken: taken,
                        });
                    });
                    return Ok(Some(Handed::Later(once(answered))));
                }
                "turn.signal" => {
                    let running = self.named(method, params)?;
                    let sig = params
                        .get("sig")
                        .and_then(Value::as_i64)
                        .and_then(|sig| i32::try_from(sig).ok())
                        .filter(|sig| *sig > 0)
                        .ok_or_else(|| refuse(-32602, "turn.signal takes sig as a signal."))?;
                    let tree = match params.get("tree") {
                        None => false,
                        Some(Value::Bool(tree)) => *tree,
                        Some(_) => {
                            return Err(refuse(-32602, "turn.signal takes tree as a boolean."));
                        }
                    };
                    running.and_then(|running| match tree {
                        true => running.told(true, move |running| running.signal_tree(sig)),
                        false => running.told(false, move |running| running.signal(sig)),
                    })
                }
                "turn.hold" => {
                    if let Some(other) = params.keys().find(|key| *key != "turn" && *key != "held")
                    {
                        return Err(refuse(-32602, format!("turn.hold takes no {other}.")));
                    }
                    let running = self.named(method, params)?;
                    let Some(&Value::Bool(held)) = params.get("held") else {
                        return Err(refuse(-32602, "turn.hold takes held as a boolean."));
                    };
                    running.and_then(|running| {
                        running.told(false, move |running| running.output.hold(held))
                    })
                }
                "turn.stop" => {
                    if let Some(other) = params.keys().find(|key| *key != "turn") {
                        return Err(refuse(-32602, format!("turn.stop takes no {other}.")));
                    }
                    self.named(method, params)?
                        .and_then(|running| running.told(true, Running::end))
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
                    running.and_then(|running| {
                        running.told(false, move |running| {
                            if let Some(master) = &running.master {
                                // SAFETY: TIOCSWINSZ reads one winsize from a valid pointer.
                                unsafe {
                                    libc::ioctl(master.as_raw_fd(), libc::TIOCSWINSZ, &window)
                                };
                            }
                        })
                    })
                }
                _ => return Ok(None),
            };
            Ok(Some(match told {
                Some(told) => Handed::Soon(once(told)),
                None => Handed::Now(Ok(json!({}))),
            }))
        })();
        answer
            .transpose()
            .map(|handed| handed.unwrap_or_else(|refused| Handed::Now(Err(refused))))
    }
}

/// `{}`, once `told` is, or nothing will be.
fn once(told: oneshot::Receiver<()>) -> BoxFuture<Answer> {
    Box::pin(async move {
        let _ = told.await;
        Ok(json!({}))
    })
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
        homes: &crate::cog::homes::Lodgings,
        refused: &Mutex<Option<crate::proto::RemoteError>>,
    ) -> Ended {
        match self {
            How::Plain(plain) => crate::cog::plain::housed(*plain, seat, homes, |plain, seat| {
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
                let ended = crate::cog::plain::run_seated(plain, seat);
                left_behind(seat);
                ended
            }),
            How::Targeted(config, client) => {
                let ran = crate::cog::run::turn(&config, Arc::clone(&client), seat, signals, homes);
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
    crate::killing::kill_group(pid);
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
    /// Whether it is read, and whether the turn's end has been said.
    output: Arc<Output>,
    /// What holds its output back until what fenced it is told ([`Started::hold`]).
    started: Arc<Started>,
    /// The lines its channel has still to write.
    queue: Arc<Queue>,
}

/// Waits until there is something to read on `from`, or it has ended, without reading it: no
/// longer than `long` milliseconds, or for as long as it takes with -1. Says whether there is.
fn readable(from: &File, long: libc::c_int) -> bool {
    let mut waited = libc::pollfd {
        fd: from.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    loop {
        // SAFETY: one pollfd, of a descriptor `from` holds open.
        match unsafe { libc::poll(&raw mut waited, 1, long) } {
            0 => return false,
            -1 if nix::errno::Errno::last() == nix::errno::Errno::EINTR => {}
            // Where it cannot be waited for, the read after this waits, or fails.
            _ => return true,
        }
    }
}

/// How many bytes wait to be read on `from`, none where that cannot be said.
fn waiting(from: &File) -> usize {
    let mut waiting: libc::c_int = 0;
    // SAFETY: FIONREAD writes one int, on a descriptor `from` holds open.
    if unsafe { libc::ioctl(from.as_raw_fd(), libc::FIONREAD, &raw mut waiting) } != 0 {
        return 0;
    }
    usize::try_from(waiting).unwrap_or(0)
}

/// Reads one of the program's streams to its end, a `turn.output` per piece while the turn's
/// end is not yet said, and nothing while the turn is held.
fn pump(said: Said, stream: u8, from: OwnedFd) {
    std::thread::spawn(move || {
        let mut from = File::from(from);
        let mut buffer = vec![0u8; CHUNK];
        let mut over = false;
        // How much of what the program had written by its end is still to be read.
        let mut owed = None;
        loop {
            readable(&from, -1);
            said.started.released();
            // No faster than the channel carries it, but for the little that is left as it ends:
            // what was there by then, and a piece more for what a terminal had not yet said was.
            // What the program left behind writes after that waits as it did, for no longer than
            // it is told.
            let ending = || said.output.ending.load(Ordering::SeqCst);
            said.queue.room_unless(ending);
            if !over
                && ending()
                && *owed.get_or_insert_with(|| waiting(&from) + CHUNK) == 0
                && waiting(&from) > 0
                && !said.queue.room_soon()
                && !said.output.is_over()
            {
                continue;
            }
            let state = (!over).then(|| said.output.flowing());
            over = over || state.as_ref().is_some_and(|state| state.is_over());
            // Another reader of a terminal, or of a pipe of the program's, may have had it.
            if state.is_some() && !readable(&from, 0) {
                continue;
            }
            // A terminal whose last writer is gone reads as an error on Linux: its end.
            let read = from.read(&mut buffer);
            if let (Some(owed), Ok(read)) = (&mut owed, &read) {
                *owed = owed.saturating_sub(*read);
            }
            match read {
                Err(why)
                    if matches!(
                        why.kind(),
                        std::io::ErrorKind::Interrupted | std::io::ErrorKind::WouldBlock
                    ) => {}
                Ok(0) | Err(_) => break,
                // Read all the same: whoever writes it is not to wait for that.
                Ok(_) if over => {}
                Ok(n) => (said.notify)(
                    "turn.output",
                    json!({
                        "turn": said.turn,
                        "stream": stream,
                        "data": base64::engine::general_purpose::STANDARD.encode(&buffer[..n]),
                    }),
                ),
            }
        }
        said.output.read_out();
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
            "state.offer" => {
                let channel = Arc::clone(self);
                return apart(move || channel.offer(&params));
            }
            "state.withdraw" => self.withdraw(&params),
            "home.close" => return self.close_home(&params),
            _ => match self.handed_on(method, &params) {
                Some(Handed::Now(answer)) => answer,
                Some(Handed::Later(answer) | Handed::Soon(answer)) => return answer,
                None => Err(refuse(-32601, format!("There is no method {method}."))),
            },
        };
        Box::pin(async move { answer })
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Handed> {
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
        // Each home that no turn runs in now, or once the one that does is over.
        self.homes.end();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What a program wrote last is still told though the turn was held for longer than that is
    /// read, whoever is first to see that it was let go.
    #[test]
    fn the_time_a_turn_is_held_is_none_its_output_is_read_in() {
        let output = Output::of(1);
        let ending = Arc::clone(&output);
        let ended = std::thread::spawn(move || ending.end(|| ()));
        while locked(&output.state).until.is_none() {
            std::thread::sleep(Duration::from_millis(1));
        }
        output.hold(true);
        // Held twice is held once, from the first on.
        std::thread::sleep(DRAINING / 2);
        output.hold(true);
        std::thread::sleep(DRAINING / 2 + Duration::from_millis(200));
        output.hold(false);
        assert!(!locked(&output.state).is_over());
        output.read_out();
        ended.join().unwrap();
        assert!(locked(&output.state).is_over());
    }

    /// Let go again and again, a turn whose program ended is still read no longer than that.
    #[test]
    fn a_turn_let_go_is_not_read_for_all_that_time_again() {
        let output = Output::of(1);
        let ending = Arc::clone(&output);
        let began = Instant::now();
        let ended = std::thread::spawn(move || ending.end(|| ()));
        while !ended.is_finished() && began.elapsed() < DRAINING * 3 {
            for held in [true, false] {
                output.hold(held);
                std::thread::sleep(Duration::from_millis(50));
            }
        }
        assert!(ended.is_finished());
        assert!(began.elapsed() >= DRAINING);
    }
}
