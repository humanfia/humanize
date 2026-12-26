//! Turns, programs and fences on this machine: `turns.*`, `procs.run`, `fence.able`.
//!
//! Every turn is a turn of a cog: the shared cog of its harness machine (this one, unless the
//! JSON object `cog` names another in `harness`), reached through the controller's pool
//! ([`super::nodes::Pool`], `coganchor attach cog`), whose one control channel to that cog
//! carries every turn of it. A turn without `cog` is a plain one: its program runs on this
//! machine as it is, held to the call's `fence` and answered the paths its `cred` names
//! ([`crate::cog::plain`]). A turn with one runs beside the cog, in a scope of its own on an
//! anchor on its target, over the edge between the two channels every turn of them shares
//! ([`super::edges::Shared`]), its options the keys of `cog` and the call's `fence` and `cred`
//! ([`crate::cog::options`]). Either way the cog is asked for the turn with `turn.start`, its
//! output comes back as `turns.output` notifications, in base64, what fenced its program or
//! its commands on its target as `turns.fenced`, ahead of what that program writes after, and
//! its end as `turns.exited`; stopping it is the cog's `turn.stop`, which ends the turn and
//! nothing else the cog runs. A channel or an edge lost under a turn ends it at once, with 255.
//!
//! A turn started with `callbacks`, a handle of some session's (`callbacks.open`), is given the
//! cog's turn option `callbacks` (with its `clis` and `preload`), and every `turn.callback` its
//! cog makes is called of that session as `callbacks.call` ([`Called`]).
//!
//! `procs.run` runs its program under a plain cog of its own, `coganchor cog --plain`, or as
//! itself where nothing holds it. The cog runs outside every fence, so it is started from `/`
//! with no environment, and handed the program's environment and directory on a pipe of its
//! own ([`seated`]).

use std::ffi::OsString;
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::process::ExitStatusExt;
use std::path::PathBuf;
use std::process::{ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::process::{Child, Command};
use tokio::sync::{Notify, mpsc, watch};
use tokio_util::sync::CancellationToken;

use super::edges::Lent;
use super::link::Node;
use super::nodes::{self, Kind, Scoped};
use super::server::{Fault, Params, Session, b64, blocking, locked};
use crate::cog::config::AnchorConfig;
use crate::proto::RemoteError;
use crate::transport::Target;

/// How long a stopped turn is given to end before it is killed, and how long the output of
/// a program killed for its time is waited on.
const STOPPING: Duration = Duration::from_secs(5);

/// The most bytes `procs.run` answers on either output.
const OUTPUT_MOST: usize = 8 * 1024 * 1024;

/// The keys of a turn's `cog` the controller says itself, never a turn.
const THE_CONTROLLERS: [&str; 8] = [
    "callbacks",
    "check",
    "cli",
    "control",
    "log-level",
    "plain",
    "preload",
    "sandbox",
];

/// Where a turn's callbacks are called: the handle, and the turn options it gives the turn.
struct Called {
    handle: String,
    clis: Vec<String>,
    preload: Option<String>,
}

impl Called {
    /// A call's `callbacks`, `clis` and `preload`, where it names an open handle.
    fn of(session: &Session, p: &Params) -> Result<Option<Called>, Fault> {
        let clis = match p.get("clis") {
            None | Some(Value::Null) => Vec::new(),
            Some(_) => p.texts("clis")?,
        };
        let preload = p.opt_text("preload")?;
        let Some(handle) = p.opt_text("callbacks")? else {
            if !clis.is_empty() || preload.is_some() {
                return Err(Fault::params(
                    "turns.start takes clis and preload only with callbacks.",
                ));
            }
            return Ok(None);
        };
        if let Some(name) = clis.iter().find(|name| !crate::cog::callbacks::plain(name)) {
            return Err(Fault::params(format!(
                "turns.start takes clis as file names: not {name:?}."
            )));
        }
        if session.controller.callbacks(&handle).is_none() {
            return Err(Fault::missing(format!("There is no callbacks {handle}.")));
        }
        Ok(Some(Called {
            handle,
            clis,
            preload,
        }))
    }

    /// The turn options it gives the turn, added to `options`.
    fn give(&self, options: &mut Map<String, Value>) {
        options.insert("callbacks".into(), Value::Bool(true));
        if !self.clis.is_empty() {
            options.insert("cli".into(), json!(self.clis));
        }
        if let Some(preload) = &self.preload {
            options.insert("preload".into(), Value::from(preload.clone()));
        }
    }

    /// What answers the cog's `turn.callback` of a turn: `callbacks.call` of the handle's
    /// session.
    fn callee(self, controller: Arc<super::server::Controller>) -> super::link::Callee {
        let handle = self.handle;
        Arc::new(move |asked: Value, _| {
            let (controller, handle) = (Arc::clone(&controller), handle.clone());
            Box::pin(async move {
                let session = controller
                    .callbacks(&handle)
                    .ok_or_else(|| Fault::missing(format!("There is no callbacks {handle}.")))?;
                let mut params = match asked {
                    Value::Object(params) => params,
                    _ => Map::new(),
                };
                params.insert("callbacks".into(), Value::from(handle));
                let params = Value::Object(params);
                let never = CancellationToken::new();
                session.call("callbacks.call", params, never).await
            })
        })
    }
}

/// A turn, running or ended; it is the session's until the session ends.
pub struct Turn {
    /// Its name, which the cog knows it by too, and the scope it is served in on its target.
    name: String,
    /// The cog that runs it.
    cog: Arc<Node>,
    /// What starts its cog again for `sessions.migrate`: a turn with a target's.
    again: Option<Again>,
    /// What the session sends the turn, in order: a method of the cog's and its params.
    orders: mpsc::UnboundedSender<(String, Map<String, Value>)>,
    /// Set once the turn has ended.
    ended: Arc<AtomicBool>,
    /// Told once the turn is given up on: its end is said without waiting for the cog's.
    abandoned: Arc<Notify>,
    /// What it holds while it runs, let go once it has ended.
    holding: Mutex<Option<Holding>>,
    /// Set to true once it has ended.
    over: watch::Sender<bool>,
}

/// The params of a call of the cog's about the turn `turn`: `{turn, sig?}`.
fn named(turn: &str, sig: Option<i32>) -> Map<String, Value> {
    let mut params = Map::new();
    params.insert("turn".into(), Value::from(turn.to_owned()));
    if let Some(sig) = sig {
        params.insert("sig".into(), Value::from(sig));
    }
    params
}

/// What a turn holds while it runs: its cog's channel and, with a target, its scope on the
/// target's anchor and the edge it rides.
struct Holding {
    _cog: nodes::Held,
    _targeted: Option<(Lent, Scoped)>,
}

impl Turn {
    /// Ends the turn: a plain one is sent `SIGTERM`, then stopped after a while, or stopped at
    /// once where `now`; one with a target is stopped at once. One the cog does not end in a
    /// while is given up on.
    pub fn stop(&self, now: bool) {
        if self.ended.load(Ordering::SeqCst) {
            return;
        }
        // Straight to the cog, not after what the session sent before: a turn stuck taking
        // that is stopped all the same.
        let cog = Arc::clone(&self.cog);
        let tell = move |method: &'static str, params: Map<String, Value>| {
            let cog = Arc::clone(&cog);
            tokio::spawn(async move {
                if let Err(fault) = cog.call(method, Value::Object(params)).await {
                    tracing::debug!("cannot tell the cog {method}: {}", fault.message);
                }
            });
        };
        let gently = !now && self.again.is_none();
        if gently {
            tell("turn.signal", named(&self.name, Some(libc::SIGTERM)));
        } else {
            tell("turn.stop", named(&self.name, None));
        }
        let (ended, abandoned) = (Arc::clone(&self.ended), Arc::clone(&self.abandoned));
        let name = self.name.clone();
        tokio::spawn(async move {
            tokio::time::sleep(STOPPING).await;
            if gently && !ended.load(Ordering::SeqCst) {
                tell("turn.stop", named(&name, None));
                tokio::time::sleep(STOPPING).await;
            }
            if !ended.load(Ordering::SeqCst) {
                abandoned.notify_one();
            }
        });
    }

    /// Lets go of what it holds.
    fn release(&self) {
        self.cog.unanswering(&self.name);
        self.cog.forget(&format!("turn:{}", self.name));
        let held = locked(&self.holding).take();
        drop(held);
        let _ = self.over.send(true);
    }
}

/// What starts a turn's cog again, for `sessions.migrate`: its harness machine, its options
/// and its program.
struct Again {
    harness: Target,
    options: Map<String, Value>,
    argv: Vec<String>,
}

/// `fence.able {policy?, sandbox?, supervised?}`: what this machine can fence.
pub async fn able(p: &Params) -> Result<Value, Fault> {
    p.only(&["policy", "sandbox", "supervised"])?;
    let policy = match p.get("policy") {
        None => None,
        Some(object @ Value::Object(_)) => Some(object.to_string()),
        Some(_) => return Err(Fault::params("fence.able takes policy as an object.")),
    };
    let sandbox = p.opt_text("sandbox")?;
    let supervised = p.opt_bool("supervised")?.unwrap_or(false);
    blocking(move || {
        Ok(crate::fence::said(
            policy.as_deref(),
            crate::fence::Sandbox::of(sandbox.as_deref()),
            supervised,
        ))
    })
    .await
}

/// `turns.start {cog?, argv, cwd?, env?, cred?, fence?, tty?, winsize?}` -> `{turn, sub, pid?}`.
pub async fn start(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[
        "cog",
        "argv",
        "cwd",
        "env",
        "cred",
        "fence",
        "tty",
        "winsize",
        "callbacks",
        "clis",
        "preload",
    ])?;
    let called = Called::of(session, p)?;
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params("turns.start needs a program in argv."));
    }
    let tty = p.opt_bool("tty")?.unwrap_or(false);
    let window = winsize(p)?;
    let mut asked = Map::new();
    if tty {
        asked.insert("tty".into(), Value::Bool(true));
        asked.insert("winsize".into(), json!([window.ws_row, window.ws_col]));
    }
    asked.insert("argv".into(), json!(argv));
    // A cog of no options is a plain turn: the program runs here, under `cred` and `fence`.
    let Some(cog) = p.opt_object("cog")?.filter(|cog| !cog.is_empty()) else {
        let held = held(p)?;
        let mut options = Map::new();
        options.insert("plain".into(), Value::Bool(true));
        if let Some(policy) = held.policy {
            options.insert("fence".into(), policy);
        }
        if let Some(sandbox) = held.sandbox {
            options.insert("sandbox".into(), Value::from(sandbox));
        }
        merge(&mut options, "map", held.maps);
        merge(&mut options, "redirect", held.keeps);
        if let Some(called) = &called {
            called.give(&mut options);
        }
        asked.insert("options".into(), Value::Object(options));
        here(p, &mut asked)?;
        let local = Target::parse("local").map_err(Fault::internal)?;
        let cog = attached(session, &local).await?;
        let turn = session.controller.next("turn");
        return begun(session, turn, cog, None, None, asked, called).await;
    };
    start_cog(session, p, cog, argv, asked, called).await
}

/// The call's `cwd` and `env`, or this controller's own, as a turn on this machine is given
/// them.
fn here(p: &Params, asked: &mut Map<String, Value>) -> Result<(), Fault> {
    let cwd = match p.opt_text("cwd")? {
        Some(cwd) => std::path::absolute(&cwd)
            .map(|cwd| cwd.to_string_lossy().into_owned())
            .map_err(Fault::internal)?,
        None => std::env::current_dir()
            .map(|cwd| cwd.to_string_lossy().into_owned())
            .map_err(Fault::internal)?,
    };
    let env: Map<String, Value> = match p.opt_env("env")? {
        Some(env) => env
            .into_iter()
            .map(|(name, value)| (name, Value::from(value)))
            .collect(),
        // Byte for byte, as a path is carried: what is not UTF-8 stood in for.
        None => std::env::vars_os()
            .map(|(name, value)| {
                (
                    crate::proto::json::from_os(&name),
                    Value::from(crate::proto::json::from_os(&value)),
                )
            })
            .collect(),
    };
    asked.insert("cwd".into(), Value::from(cwd));
    asked.insert("env".into(), Value::Object(env));
    Ok(())
}

/// The channel to the shared cog of `harness`, lent for a turn.
async fn attached(session: &Arc<Session>, harness: &Target) -> Result<nodes::Held, Fault> {
    let controller = &session.controller;
    controller
        .pool
        .attach(Kind::Cog, harness, controller.ice_servers())
        .await
        .map_err(|fault| {
            Fault::unreachable(format!("The cog cannot be started: {}", fault.message))
        })
}

/// Asks the cog on `cog` for the turn `turn` that `asked` says, and holds it as the session's;
/// `targeted` is what a turn with a target holds beside it, let go with it if the cog refuses;
/// `called`, where its callbacks are called.
async fn begun(
    session: &Arc<Session>,
    turn: String,
    cog: nodes::Held,
    targeted: Option<(Lent, Scoped)>,
    again: Option<Again>,
    mut asked: Map<String, Value>,
    called: Option<Called>,
) -> Result<Value, Fault> {
    let controller = &session.controller;
    let sub = controller.next("sub");
    asked.insert("turn".into(), Value::from(turn.clone()));
    if let Some(called) = called {
        // Before the turn is asked for: a program may call back as soon as it is forked.
        cog.answering(&turn, called.callee(Arc::clone(controller)));
    }
    let lost = targeted.as_ref().map(|(lent, _)| lent.lost());
    let heard = cog.listen(&format!("turn:{turn}"));
    let answer = match cog.call("turn.start", Value::Object(asked)).await {
        Ok(answer) => answer,
        Err(fault) => {
            cog.unanswering(&turn);
            cog.forget(&format!("turn:{turn}"));
            return Err(fault);
        }
    };
    let node = Arc::clone(cog.node());
    // A pid names a process of this machine only where this machine's cog forked it: the cog
    // of another machine says one of that machine's, which is said to nobody here.
    let here = again.as_ref().is_none_or(|a| a.harness.scheme == "local");
    let (orders, queued) = mpsc::unbounded_channel();
    tokio::spawn(hand_on(Arc::clone(&node), queued));
    let ended = Arc::new(AtomicBool::new(false));
    let held = Arc::new(Turn {
        name: turn.clone(),
        cog: node,
        again,
        orders,
        ended: Arc::clone(&ended),
        abandoned: Arc::new(Notify::new()),
        holding: Mutex::new(Some(Holding {
            _cog: cog,
            _targeted: targeted,
        })),
        over: watch::channel(false).0,
    });
    locked(&session.turns).insert(turn.clone(), Arc::clone(&held));
    if session.is_closed() {
        // The session ended while the turn was being started: so does the turn.
        held.stop(true);
    }
    if let Some(lost) = lost {
        tokio::spawn(lost_with(Arc::downgrade(&held), lost));
    }
    tokio::spawn(relayed(
        Arc::clone(session),
        held,
        heard,
        sub.clone(),
        ended,
    ));
    let mut said = json!({"turn": turn, "sub": sub});
    if here && let Some(pid) = answer.get("pid").filter(|pid| pid.is_i64()) {
        said["pid"] = pid.clone();
    }
    // What put its fence up names no process: said of whichever machine its cog runs on.
    if let Some(backend) = answer.get("backend").filter(|said| said.is_string()) {
        said["backend"] = backend.clone();
    }
    Ok(said)
}

/// Ends the turn at once, as its cog's ending would, once the edge it rides is lost.
async fn lost_with(turn: std::sync::Weak<Turn>, mut lost: watch::Receiver<bool>) {
    let Some(mut over) = turn.upgrade().map(|turn| turn.over.subscribe()) else {
        return;
    };
    loop {
        if *lost.borrow_and_update() {
            break;
        }
        tokio::select! {
            changed = lost.changed() => if changed.is_err() { return },
            _ = over.changed() => return,
        }
    }
    if let Some(turn) = turn.upgrade() {
        tracing::warn!("turn {}: its target edge is lost", turn.name);
        turn.stop(true);
        turn.abandoned.notify_one();
    }
}

/// `winsize`, `[rows, cols]`, 24 by 80 where absent.
fn winsize(p: &Params) -> Result<libc::winsize, Fault> {
    let mut window = libc::winsize {
        ws_row: 24,
        ws_col: 80,
        ws_xpixel: 0,
        ws_ypixel: 0,
    };
    if let Some(said) = p.get("winsize") {
        let two: Option<Vec<u16>> = said.as_array().and_then(|items| {
            items
                .iter()
                .map(|one| one.as_u64().and_then(|n| u16::try_from(n).ok()))
                .collect()
        });
        match two.as_deref() {
            Some(&[rows, cols]) => (window.ws_row, window.ws_col) = (rows, cols),
            _ => {
                return Err(Fault::params(format!(
                    "{} takes winsize as [rows, cols].",
                    p.method
                )));
            }
        }
    }
    Ok(window)
}

/// `turns.stdin`, `turns.signal` and `turns.resize`, carried out in the order sent, and
/// answered `{}` whether or not the turn still runs.
pub fn control(session: &Session, p: &Params) -> Result<Value, Fault> {
    let name = p.text("turn")?;
    let turn = locked(&session.turns)
        .get(&name)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no turn {name}.")))?;
    let mut params = p.without(&["turn"]);
    match p.method.as_str() {
        "turns.stdin" => {
            p.only(&["turn", "data", "eof"])?;
            p.opt_bytes("data")?;
            p.opt_bool("eof")?;
        }
        "turns.signal" => {
            p.only(&["turn", "sig"])?;
            let sig = p.signal("sig")?;
            Signal::try_from(sig)
                .map_err(|_| Fault::params("turns.signal takes sig as a signal."))?;
            params.insert("sig".into(), Value::from(sig));
        }
        _ => {
            p.only(&["turn", "rows", "cols"])?;
            for dim in ["rows", "cols"] {
                u16::try_from(p.int(dim)?)
                    .map_err(|_| Fault::params(format!("turns.resize takes {dim} as a size.")))?;
            }
        }
    }
    if !turn.ended.load(Ordering::SeqCst) {
        params.insert("turn".into(), Value::from(turn.name.clone()));
        let method = p.method.replacen("turns.", "turn.", 1);
        let _ = turn.orders.send((method, params));
    }
    Ok(Value::Object(Map::new()))
}

/// `procs.run {argv, cred?, fence?, cwd?, env?, input?, timeout?}`.
pub async fn run(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["argv", "cred", "fence", "cwd", "env", "input", "timeout"])?;
    let input = p.opt_bytes("input")?;
    let timeout = p.opt_seconds("timeout")?;
    let (cog, argv) = planned(p)?;
    let mut child = spawned(cog, argv, p, input.is_some()).await?;
    let raw = child.id().map_or(0, |pid| pid as i32);
    let group = Pid::from_raw(raw);
    locked(&session.procs).insert(raw);
    if session.is_closed() {
        let _ = killpg(group, Signal::SIGKILL);
    }
    if let (Some(mut stdin), Some(input)) = (child.stdin.take(), input) {
        tokio::spawn(async move {
            let _ = stdin.write_all(&input).await;
        });
    }
    let (stdout, stderr) = (child.stdout.take(), child.stderr.take());
    let work = async {
        let (out, err) = tokio::join!(collect(stdout, group), collect(stderr, group));
        (out, err, child.wait().await)
    };
    tokio::pin!(work);
    let done = match timeout {
        Some(limit) => match tokio::time::timeout(limit, &mut work).await {
            Ok(done) => Some(done),
            Err(_) => {
                let _ = killpg(group, Signal::SIGKILL);
                // Something it left behind, in a group of its own, may hold its output open:
                // that is not waited on for long.
                tokio::time::timeout(STOPPING, &mut work).await.ok()
            }
        },
        None => Some(work.await),
    };
    locked(&session.procs).remove(&raw);
    let Some((out, err, status)) = done else {
        return Ok(json!({"signal": Signal::SIGKILL as i32, "stdout": "", "stderr": ""}));
    };
    let (Some(out), Some(err)) = (out, err) else {
        return Err(Fault::new(
            413,
            "That is more than an answer here may carry.",
        ));
    };
    let mut said = ended(status);
    said.insert("stdout".into(), Value::from(b64(&out)));
    said.insert("stderr".into(), Value::from(b64(&err)));
    Ok(Value::Object(said))
}

/// Reads an output to its end, or kills `group` and gives up past [`OUTPUT_MOST`] bytes.
async fn collect(from: Option<impl AsyncRead + Unpin>, group: Pid) -> Option<Vec<u8>> {
    let mut held = Vec::new();
    let Some(from) = from else {
        return Some(held);
    };
    let mut limited = from.take(OUTPUT_MOST as u64 + 1);
    let _ = limited.read_to_end(&mut held).await;
    if held.len() > OUTPUT_MOST {
        let _ = killpg(group, Signal::SIGKILL);
        return None;
    }
    Some(held)
}

/// `{exit_code}` or `{signal}`, as a process ended.
fn ended(status: std::io::Result<ExitStatus>) -> Map<String, Value> {
    let mut said = Map::new();
    match status {
        Ok(status) => match (status.code(), status.signal()) {
            (Some(code), _) => said.insert("exit_code".into(), Value::from(code)),
            (None, Some(signal)) => said.insert("signal".into(), Value::from(signal)),
            _ => said.insert("exit_code".into(), Value::from(crate::exit::FAILED)),
        },
        Err(e) => {
            tracing::warn!("cannot wait for a program: {e}");
            said.insert("exit_code".into(), Value::from(crate::exit::FAILED))
        }
    };
    said
}

/// This program, as it runs here.
fn me() -> Result<OsString, Fault> {
    crate::transport::ship::my_path()
        .map(OsString::from)
        .map_err(|e| Fault::internal(format!("cannot find this program: {e}")))
}

/// This program, and how it runs `ssh`: the start of a plain cog's command line here.
fn cog_here() -> Result<Vec<OsString>, Fault> {
    let mut line = vec![me()?];
    if !crate::transport::road::shared() {
        line.push("--no-ssh-reuse".into());
    }
    Ok(line)
}

/// What a call's `fence` and `cred` hold a program to.
#[derive(Default)]
struct Held {
    /// `fence.policy`.
    policy: Option<Value>,
    /// `fence.sandbox`.
    sandbox: Option<String>,
    /// `cred.map`, each `FROM=TO`.
    maps: Vec<String>,
    /// `cred.keep`, each `FROM=TO`.
    keeps: Vec<String>,
}

impl Held {
    fn is_empty(&self) -> bool {
        self.policy.is_none() && self.maps.is_empty() && self.keeps.is_empty()
    }
}

/// A call's `fence`, `{policy, sandbox?}`, and `cred`, `{map, keep}`.
fn held(p: &Params) -> Result<Held, Fault> {
    let mut held = Held::default();
    if let Some(fence) = p.opt_object("fence")? {
        let wrong = || Fault::params(format!("{} takes fence as {{policy, sandbox}}.", p.method));
        if fence.keys().any(|key| key != "policy" && key != "sandbox") {
            return Err(wrong());
        }
        match fence.get("policy") {
            Some(policy @ Value::Object(_)) => held.policy = Some(policy.clone()),
            _ => return Err(wrong()),
        }
        match fence.get("sandbox") {
            None | Some(Value::Null) => {}
            Some(Value::String(sandbox)) => held.sandbox = Some(sandbox.clone()),
            Some(_) => return Err(wrong()),
        }
    }
    if let Some(cred) = p.opt_object("cred")? {
        (held.maps, held.keeps) = swaps(&p.method, &cred)?;
    }
    Ok(held)
}

/// Adds `items` to the option `key` of `options`, after what it says already.
fn merge(options: &mut Map<String, Value>, key: &str, items: Vec<String>) {
    if items.is_empty() {
        return;
    }
    let mut all: Vec<Value> = match options.remove(key) {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(said)) => said,
        Some(one) => vec![one],
    };
    all.extend(items.into_iter().map(Value::from));
    options.insert(key.into(), Value::Array(all));
}

/// What a call's `argv`, `cred` and `fence` say to run here: the plain cog of its own that
/// holds the program, as its command line up to the program -- nothing where nothing holds it
/// -- and the program.
fn planned(p: &Params) -> Result<(Vec<OsString>, Vec<OsString>), Fault> {
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params(format!(
            "{} needs a program in argv.",
            p.method
        )));
    }
    let held = held(p)?;
    // A plain cog that holds its program to nothing is the program itself, which spawning it
    // directly says without a process in between: one that is not there is refused now.
    let mut cog = Vec::new();
    if !held.is_empty() {
        cog = cog_here()?;
        cog.extend(["cog", "--plain"].map(OsString::from));
        if let Some(policy) = &held.policy {
            cog.push(format!("--fence={policy}").into());
        }
        if let Some(sandbox) = &held.sandbox {
            cog.push(format!("--sandbox={sandbox}").into());
        }
        cog.extend(held.maps.iter().map(|map| format!("--map={map}").into()));
        cog.extend(
            held.keeps
                .iter()
                .map(|keep| format!("--redirect={keep}").into()),
        );
    }
    Ok((cog, argv.into_iter().map(OsString::from).collect()))
}

/// A turn beside a cog: an anchor on the cog's target serving its workspace, a channel to the
/// cog of its harness machine, the edge between them up, and then the cog's `turn.start`.
async fn start_cog(
    session: &Arc<Session>,
    p: &Params,
    cog: Map<String, Value>,
    argv: Vec<String>,
    mut asked: Map<String, Value>,
    called: Option<Called>,
) -> Result<Value, Fault> {
    let mut options = cog.clone();
    let mut written = crate::cog::options::written(&p.method, "cog", &cog, &THE_CONTROLLERS)
        .map_err(Fault::params)?;
    options.remove("token");
    options.remove("harness");
    let spelled = cog
        .get("target")
        .and_then(Value::as_str)
        .unwrap_or("local")
        .to_owned();
    let target = Target::parse(&spelled).map_err(Fault::refused)?;
    let harness = match written.harness.as_deref() {
        None | Some("local") => "local".to_owned(),
        Some("same") => spelled.clone(),
        Some(other) => other.to_owned(),
    };
    let harnessed = Target::parse(&harness).map_err(Fault::refused)?;
    let local = harnessed.scheme == "local";
    // The call's fence and cred are the cog's own: what it holds its agent to, and the paths
    // it answers. A cog's fence is said once.
    let held = held(p)?;
    if let Some(policy) = held.policy {
        if cog.contains_key("fence") {
            return Err(Fault::params(
                "turns.start takes a cog's fence once: in cog or beside it.",
            ));
        }
        if held.sandbox.as_deref() == Some("bwrap") {
            return Err(Fault::refused(
                "A cog walls its agent with Landlock, never with bwrap.",
            ));
        }
        options.insert("fence".into(), policy);
    }
    if !(held.maps.is_empty() && held.keeps.is_empty()) && !local {
        return Err(Fault::refused(
            "A turn whose harness is another machine takes no cred: its credentials are \
             answered on this machine.",
        ));
    }
    merge(&mut options, "map", held.maps);
    merge(&mut options, "redirect", held.keeps);
    if !cog.contains_key("workspace") {
        // As the cog would take it: where it starts.
        let here = match p.opt_text("cwd")? {
            Some(cwd) => cwd,
            None => std::env::current_dir()
                .map(|cwd| cwd.to_string_lossy().into_owned())
                .map_err(Fault::internal)?,
        };
        options.insert("workspace".into(), Value::from(here));
    }
    // The settings the cog will read, read here first: what it is refused with is refused
    // now, and its workspace is what the anchor serves.
    let words = crate::cog::options::written(&p.method, "cog", &options, &THE_CONTROLLERS)
        .map_err(Fault::params)?
        .words;
    let argv_os: Vec<OsString> = argv.iter().map(OsString::from).collect();
    let settled = crate::cog::options::parsed(&words, &argv_os)
        .map_err(Fault::refused)
        .and_then(|args| AnchorConfig::from_args(&args).map_err(Fault::refused))?;
    let export = settled.export();
    let (virtual_path, real) = export
        .split_once(':')
        .map_or((export.as_str(), export.as_str()), |(v, r)| (v, r));
    let mut exports = vec![json!({"virtual": virtual_path, "real": real})];
    if local {
        here(p, &mut asked)?;
    }
    let controller = &session.controller;
    let ice = controller.ice_servers().to_vec();
    let turn = controller.next("turn");
    if target.scheme == "tcp" {
        // An anchor listening at a tcp:// target serves its own.
        exports.clear();
    }
    let anchor =
        super::nodes::anchor(&controller.pool, &target, written.token.take(), &ice).await?;
    let scoped = Scoped::open(anchor, turn.clone(), exports).await?;
    let cog_node = attached(session, &harnessed).await?;
    let lent = controller
        .edges
        .lend(
            &cog_node,
            scoped.anchor(),
            || controller.next("edge"),
            &spelled,
            &ice,
        )
        .await?;
    let mut given = options.clone();
    if let Some(called) = &called {
        called.give(&mut given);
    }
    asked.insert("options".into(), Value::Object(given));
    asked.insert("target_edge".into(), Value::from(lent.name().to_owned()));
    asked.insert("scope".into(), Value::from(turn.clone()));
    let again = Again {
        harness: harnessed,
        options,
        argv,
    };
    begun(
        session,
        turn,
        cog_node,
        Some((lent, scoped)),
        Some(again),
        asked,
        called,
    )
    .await
}

/// Hands on what the session sends a turn, one call after another.
async fn hand_on(
    cog: Arc<Node>,
    mut queued: mpsc::UnboundedReceiver<(String, Map<String, Value>)>,
) {
    while let Some((method, params)) = queued.recv().await {
        if let Err(fault) = cog.call(&method, Value::Object(params)).await {
            tracing::debug!("cannot hand {method} on to the cog: {}", fault.message);
        }
    }
}

/// Sends the session what the cog says of its turn, as `turns.output`, `turns.fenced` and,
/// last, `turns.exited`; then lets go of what the turn holds.
async fn relayed(
    session: Arc<Session>,
    turn: Arc<Turn>,
    mut heard: super::link::Heard,
    sub: String,
    ended: Arc<AtomicBool>,
) {
    let mut exited = None;
    loop {
        let heard = tokio::select! {
            heard = heard.recv() => heard,
            () = turn.abandoned.notified() => None,
        };
        let Some((method, params)) = heard else { break };
        let mut said = match params {
            Value::Object(said) => said,
            _ => Map::new(),
        };
        said.remove("turn");
        said.insert("sub".into(), Value::from(sub.clone()));
        match method.as_str() {
            "turn.output" => session.notify("turns.output", Value::Object(said)),
            "turn.fenced" => session.notify("turns.fenced", Value::Object(said)),
            "turn.exited" => {
                exited = Some(said);
                break;
            }
            _ => break,
        }
    }
    let said = exited.unwrap_or_else(|| {
        let mut said = Map::new();
        said.insert("sub".into(), Value::from(sub));
        said.insert("exit_code".into(), Value::from(255));
        said
    });
    ended.store(true, Ordering::SeqCst);
    session.notify("turns.exited", Value::Object(said));
    turn.release();
}

/// `sessions.migrate {turn, to_harness}` -> `{files}`: the state the turn's cog kept on its
/// harness machine, copied to `to_harness` by the cog there, over the edge between the two
/// cogs' channels, in a scope of the call's own; both told the turn's own options. Where the
/// two are one cog, the copy is made over a channel to it of the call's own.
pub async fn migrate(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["turn", "to_harness"])?;
    let name = p.text("turn")?;
    let spelled = p.text("to_harness")?;
    let to = Target::parse(&spelled).map_err(Fault::refused)?;
    let turn = locked(&session.turns)
        .get(&name)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no turn {name}.")))?;
    if !turn.ended.load(Ordering::SeqCst) {
        return Err(Fault::new(409, format!("The turn {name} still runs.")));
    }
    let Some(again) = &turn.again else {
        // A program of this machine alone keeps no state of a cog's.
        return Ok(json!({"files": 0}));
    };
    let options = Value::Object(again.options.clone());
    // Settled as the turn's were, so that the state it names is the turn's.
    let argv: Vec<OsString> = again.argv.iter().map(OsString::from).collect();
    crate::cog::options::of("turn.start", &again.options, &argv).map_err(Fault::refused)?;
    let controller = &session.controller;
    let ice = controller.ice_servers().to_vec();
    let from = attached(session, &again.harness).await?;
    let scope = controller.next("state");
    from.call(
        "state.offer",
        json!({"scope": scope, "options": options.clone()}),
    )
    .await?;
    let copied = async {
        let mut into = attached(session, &to).await?;
        if Arc::ptr_eq(into.node(), from.node()) {
            into = controller
                .pool
                .apart(Kind::Cog, &to, &ice)
                .await
                .map_err(|fault| {
                    Fault::unreachable(format!("The cog cannot be started: {}", fault.message))
                })?;
        }
        let lent = controller
            .edges
            .lend(&into, &from, || controller.next("edge"), &spelled, &ice)
            .await?;
        into.call(
            "state.pull",
            json!({"edge": lent.name(), "scope": scope, "options": options}),
        )
        .await
    }
    .await;
    let _ = from.call("state.withdraw", json!({"scope": scope})).await;
    let files = copied?
        .get("files")
        .and_then(Value::as_u64)
        .ok_or_else(|| Fault::new(502, "The cog said no files."))?;
    Ok(json!({"files": files}))
}

/// `cred`'s `map` and `keep`, each pair either `[FROM, TO]` or `"FROM=TO"`, as `FROM=TO`.
fn swaps(method: &str, cred: &Map<String, Value>) -> Result<(Vec<String>, Vec<String>), Fault> {
    let wrong = || {
        Fault::params(format!(
            "{method} takes cred as {{map, keep}} of path pairs."
        ))
    };
    let (mut maps, mut keeps) = (Vec::new(), Vec::new());
    for (key, value) in cred {
        if key != "map" && key != "keep" {
            return Err(wrong());
        }
        for pair in value.as_array().ok_or_else(wrong)? {
            let spelled = match pair {
                Value::String(pair) if pair.contains('=') => pair.clone(),
                Value::Array(two) if two.len() == 2 => match (two[0].as_str(), two[1].as_str()) {
                    (Some(from), Some(to)) => format!("{from}={to}"),
                    _ => return Err(wrong()),
                },
                _ => return Err(wrong()),
            };
            if key == "map" {
                maps.push(spelled);
            } else {
                keeps.push(spelled);
            }
        }
    }
    Ok((maps, keeps))
}

/// A command for a line, in the call's `cwd` and with its `env` as the whole environment
/// where given.
fn command(line: &[OsString], p: &Params) -> Result<Command, Fault> {
    let (program, args) = line
        .split_first()
        .ok_or_else(|| Fault::params(format!("{} needs argv.", p.method)))?;
    let mut command = Command::new(program);
    command.args(args).kill_on_drop(false);
    if let Some(cwd) = p.opt_text("cwd")? {
        command.current_dir(cwd);
    }
    if let Some(env) = p.opt_env("env")? {
        command.env_clear().envs(env);
    }
    Ok(command)
}

/// Why a program could not be started: 409 with its errno.
fn not_started(line: &[OsString], error: &std::io::Error) -> Fault {
    let named = line[0].to_string_lossy();
    let mut said = RemoteError::from_io(error, Some(&named));
    if said.strerror.is_empty() {
        said.strerror = error.to_string();
    }
    Fault::remote(&said)
}

/// A plain cog's command for `argv`, `cog` its command line up to the program: the cog
/// started from `/` ([`crate::fence::seat::rooted`]) with no environment, and handed the
/// program's whole environment -- the call's `env`, or the controller's -- and its directory
/// `cwd` on a pipe of its own (`--seat`), that end the cog's alone; the cog takes what it reads
/// of its own environment from that (`crate::cog::plain`). The cog runs outside every fence, and
/// nothing meant for the program, a loader's variable among it, reaches it. It is started in
/// `cwd` first, so that a directory the program cannot start in is refused as it always was, and
/// the directory it is refused or entered as is the one handed over. The command, its whole
/// line, and the pipe's end to close once it is started.
fn seated(
    mut line: Vec<OsString>,
    argv: Vec<OsString>,
    p: &Params,
    cwd: PathBuf,
) -> Result<(Command, Vec<OsString>, OwnedFd), Fault> {
    use crate::fence::seat;

    let env: Vec<(OsString, OsString)> = match p.opt_env("env")? {
        Some(env) => env
            .into_iter()
            .map(|(name, value)| (name.into(), value.into()))
            .collect(),
        None => std::env::vars_os().collect(),
    };
    let (theirs, ours) = seat::pipe().map_err(Fault::internal)?;
    let fd = theirs.as_raw_fd();
    line.push(format!("--seat={fd}").into());
    line.push("--".into());
    line.extend(argv);
    seat::hand(ours, &env, &cwd).map_err(|e| not_started(&line, &e))?;
    let mut command = Command::new(&line[0]);
    command
        .args(&line[1..])
        .kill_on_drop(false)
        .env_clear()
        .current_dir(&cwd);
    // SAFETY: chdir and fcntl are async-signal-safe, on a literal path and a descriptor this
    // process holds open until the cog is started.
    unsafe {
        command.pre_exec(seat::rooted);
        command.pre_exec(move || {
            // The cog alone inherits its end of the pipe.
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    Ok((command, line, theirs))
}

/// Starts the program, or the plain cog `cog` that holds it ([`seated`]), in a process group of
/// its own, its streams piped (stdin only where `input`).
async fn spawned(
    cog: Vec<OsString>,
    argv: Vec<OsString>,
    p: &Params,
    input: bool,
) -> Result<Child, Fault> {
    let (mut command, line, seat) = if cog.is_empty() {
        (command(&argv, p)?, argv, None)
    } else {
        let asked = p.opt_text("cwd")?;
        // The program's directory as the kernel names it here -- `cwd` taken against the
        // controller's own, or the controller's -- a link in it, or the name of one of this
        // process's own, resolved once, by this process. A lookup a filesystem may keep waiting:
        // made apart from the runtime.
        let cwd = blocking(move || {
            let at = match &asked {
                Some(cwd) => std::path::absolute(cwd).unwrap_or_else(|_| PathBuf::from(cwd)),
                None => std::env::current_dir().map_err(Fault::internal)?,
            };
            Ok(std::fs::canonicalize(&at).unwrap_or(at))
        })
        .await?;
        let (command, line, seat) = seated(cog, argv, p, cwd)?;
        (command, line, Some(seat))
    };
    command
        .stdin(if input { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0);
    let spawned = command.spawn().map_err(|e| not_started(&line, &e));
    // The cog's end of the pipe its seat is handed on is the cog's alone from here.
    drop(seat);
    spawned
}

#[cfg(test)]
mod tests {
    use super::*;

    fn object(value: Value) -> Map<String, Value> {
        value.as_object().unwrap().clone()
    }

    #[test]
    fn what_the_controller_says_itself_is_no_turns_option() {
        for key in THE_CONTROLLERS {
            let mut cog = Map::new();
            cog.insert(key.into(), Value::Bool(true));
            assert!(
                crate::cog::options::written("turns.start", "cog", &cog, &THE_CONTROLLERS).is_err(),
                "{key}"
            );
        }
    }

    #[test]
    fn cred_takes_pairs_either_way() {
        let said = swaps(
            "turns.start",
            &object(json!({"map": [["/a", "/b"]], "keep": ["/c=/d"]})),
        )
        .unwrap();
        assert_eq!(said, (vec!["/a=/b".to_owned()], vec!["/c=/d".to_owned()]));
        assert!(swaps("turns.start", &object(json!({"other": []}))).is_err());
    }

    #[test]
    fn a_turns_cred_is_added_to_what_its_cog_says() {
        let mut options = object(json!({"redirect": "/x=/y"}));
        merge(&mut options, "redirect", vec!["/c=/d".into()]);
        merge(&mut options, "map", vec!["/a=/b".into()]);
        merge(&mut options, "local-path", Vec::new());
        assert_eq!(
            Value::Object(options),
            json!({"redirect": ["/x=/y", "/c=/d"], "map": ["/a=/b"]})
        );
    }
}
