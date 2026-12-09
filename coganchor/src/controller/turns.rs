//! Turns, programs and fences on this machine: `turns.*`, `procs.run`, `fence.able`.
//!
//! Every turn is a turn of a cog: the shared cog of its harness machine (this one, unless the
//! JSON object `cog` names another in `harness`), reached through the controller's pool
//! ([`super::nodes::Pool`], `coganchor attach cog`), one control channel of its own carrying
//! it. A turn without `cog` is a plain one: its program runs on this machine as it is, held to
//! the call's `fence` and answered the paths its `cred` names ([`crate::cog::plain`]). A turn
//! with one runs beside the cog, joined by an edge to an anchor on its target, its options the
//! keys of `cog` and the call's `fence` and `cred` ([`crate::cog::options`]). Either way the
//! cog is asked for the turn with `turn.start`, its output comes back as `turns.output`
//! notifications, in base64, and its end as `turns.exited`; stopping it ends its channel, which
//! ends the turn and nothing else the cog runs.
//!
//! A turn started with `callbacks`, a handle of some session's (`callbacks.open`), is given the
//! cog's turn option `callbacks` (with its `clis` and `preload`), and every `turn.callback` its
//! cog makes is called of that session as `callbacks.call` ([`Called`]).
//!
//! `procs.run` runs its program under a plain cog of its own, `coganchor cog --plain`, or as
//! itself where nothing holds it.

use std::ffi::OsString;
use std::os::unix::process::ExitStatusExt;
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;

use super::link::Node;
use super::nodes::{Kind, pool};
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
        if let Some(name) = clis
            .iter()
            .find(|name| !crate::cog::callbacks::plain(name))
        {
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

    /// What answers the cog's `turn.callback`: `callbacks.call` of the handle's session.
    fn callee(self, controller: Arc<super::server::Controller>) -> super::link::Callee {
        let handle = self.handle;
        Arc::new(move |asked: Value| {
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
                session.call("callbacks.call", Value::Object(params)).await
            })
        })
    }
}

/// A turn, running or ended; it is the session's until the session ends.
pub struct Turn {
    /// Its name, which the cog knows it by too.
    name: String,
    /// The control channel to the cog that runs it, which is the turn's alone.
    cog: Arc<Node>,
    /// The anchor on its target, the edge to it kept up while it runs, and what starts its
    /// cog again for `sessions.migrate`: a turn with a target's.
    targeted: Option<Targeted>,
    /// What the session sends the turn, in order: a method of the cog's and its params.
    orders: mpsc::UnboundedSender<(String, Map<String, Value>)>,
    /// Set once the turn has ended.
    ended: Arc<AtomicBool>,
}

/// What a turn with a target holds beside its cog.
struct Targeted {
    anchor: Arc<Node>,
    kept: super::edges::Kept,
    again: Again,
}

impl Turn {
    /// Ends the turn: a plain one `SIGTERM`, then its channel ended after a while, or at once
    /// where `now`; one with a target by ending its channel, its edge and its anchor's channel.
    pub fn stop(&self, now: bool) {
        if let Some(targeted) = &self.targeted {
            targeted.kept.end();
            self.cog.end();
            targeted.anchor.end();
            return;
        }
        if now || self.ended.load(Ordering::SeqCst) {
            self.cog.end();
            return;
        }
        let mut params = Map::new();
        params.insert("turn".into(), Value::from(self.name.clone()));
        params.insert("sig".into(), Value::from(libc::SIGTERM));
        let _ = self.orders.send(("turn.signal".into(), params));
        let (cog, ended) = (Arc::clone(&self.cog), Arc::clone(&self.ended));
        tokio::spawn(async move {
            tokio::time::sleep(STOPPING).await;
            if !ended.load(Ordering::SeqCst) {
                cog.end();
            }
        });
    }
}

/// What starts a turn's cog again, for `sessions.migrate`: its harness machine, its options
/// and its program.
struct Again {
    harness: Target,
    options: Map<String, Value>,
    argv: Vec<String>,
}

/// `fence.able {policy?, sandbox?}`: what this machine can fence.
pub async fn able(p: &Params) -> Result<Value, Fault> {
    p.only(&["policy", "sandbox"])?;
    let policy = match p.get("policy") {
        None => None,
        Some(object @ Value::Object(_)) => Some(object.to_string()),
        Some(_) => return Err(Fault::params("fence.able takes policy as an object.")),
    };
    let sandbox = p.opt_text("sandbox")?;
    blocking(move || {
        Ok(crate::fence::said(
            policy.as_deref(),
            crate::fence::Sandbox::of(sandbox.as_deref()),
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
        return begun(session, cog, None, asked, called).await;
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

/// A channel of this session's own to the shared cog of `harness`, configured.
async fn attached(session: &Arc<Session>, harness: &Target) -> Result<Arc<Node>, Fault> {
    let cog = pool().attach(Kind::Cog, harness).await.map_err(|fault| {
        Fault::unreachable(format!("The cog cannot be started: {}", fault.message))
    })?;
    let mut said = Map::new();
    said.insert(
        "ice_servers".into(),
        json!(session.controller.ice_servers().to_vec()),
    );
    if let Err(fault) = cog.configure(Some("cog"), said).await {
        cog.end();
        return Err(fault);
    }
    Ok(cog)
}

/// Asks the cog on `cog` for the turn `asked` says, and holds it as the session's; `targeted`
/// is what a turn with a target holds beside it, ended with it if the cog refuses; `called`,
/// where its callbacks are called.
async fn begun(
    session: &Arc<Session>,
    cog: Arc<Node>,
    targeted: Option<Targeted>,
    mut asked: Map<String, Value>,
    called: Option<Called>,
) -> Result<Value, Fault> {
    let controller = &session.controller;
    let (turn, sub) = (controller.next("turn"), controller.next("sub"));
    asked.insert("turn".into(), Value::from(turn.clone()));
    if let Some(called) = called {
        // Before the turn is asked for: a program may call back as soon as it is forked.
        cog.answering(called.callee(Arc::clone(controller)));
    }
    let heard = cog.listen(&format!("turn:{turn}"));
    let answer = match cog.call("turn.start", Value::Object(asked)).await {
        Ok(answer) => answer,
        Err(fault) => {
            cog.end();
            if let Some(targeted) = targeted {
                targeted.kept.end();
                targeted.anchor.end();
            }
            return Err(fault);
        }
    };
    let (orders, queued) = mpsc::unbounded_channel();
    tokio::spawn(hand_on(Arc::clone(&cog), queued));
    let ended = Arc::new(AtomicBool::new(false));
    let held = Arc::new(Turn {
        name: turn.clone(),
        cog,
        targeted,
        orders,
        ended: Arc::clone(&ended),
    });
    locked(&session.turns).insert(turn.clone(), Arc::clone(&held));
    if session.is_closed() {
        // The session ended while the turn was being started: so does the turn.
        held.stop(true);
    }
    tokio::spawn(relayed(
        Arc::clone(session),
        held,
        heard,
        sub.clone(),
        ended,
    ));
    let mut said = json!({"turn": turn, "sub": sub});
    if let Some(pid) = answer.get("pid").filter(|pid| pid.is_i64()) {
        said["pid"] = pid.clone();
    }
    Ok(said)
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
    let line = planned(p)?;
    let mut child = spawned(&line, p, input.is_some())?;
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
    std::env::current_exe()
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

/// The command line a call's `argv`, `cred` and `fence` say to run here: the program under a
/// plain cog of its own, or the program itself where nothing holds it.
fn planned(p: &Params) -> Result<Vec<OsString>, Fault> {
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
    let mut line = Vec::new();
    if !held.is_empty() {
        line = cog_here()?;
        line.extend(["cog", "--plain"].map(OsString::from));
        if let Some(policy) = &held.policy {
            line.push(format!("--fence={policy}").into());
        }
        if let Some(sandbox) = &held.sandbox {
            line.push(format!("--sandbox={sandbox}").into());
        }
        line.extend(held.maps.iter().map(|map| format!("--map={map}").into()));
        line.extend(
            held.keeps
                .iter()
                .map(|keep| format!("--redirect={keep}").into()),
        );
        line.push("--".into());
    }
    line.extend(argv.into_iter().map(OsString::from));
    Ok(line)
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
    let exports = vec![json!({"virtual": virtual_path, "real": real})];
    if local {
        here(p, &mut asked)?;
    }
    let ice = session.controller.ice_servers().to_vec();
    let anchor = super::nodes::start_anchor(&target, exports, written.token.take(), &ice).await?;
    let cog_node = match attached(session, &harnessed).await {
        Ok(node) => node,
        Err(fault) => {
            anchor.end();
            return Err(fault);
        }
    };
    let edge = session.controller.next("edge");
    let joined = match super::edges::join(&cog_node, &anchor, &edge, &spelled, &ice, 0).await {
        Ok(joined) => joined,
        Err(fault) => {
            cog_node.end();
            anchor.end();
            return Err(fault);
        }
    };
    // A target edge that cannot be brought up again ends the turn, as its cog ending would.
    let kept = {
        let cog = Arc::downgrade(&cog_node);
        super::edges::keep(
            Arc::clone(&cog_node),
            Arc::clone(&anchor),
            edge.clone(),
            spelled.clone(),
            ice.clone(),
            joined,
            move |fault| {
                tracing::warn!("{}", fault.message);
                if let Some(cog) = cog.upgrade() {
                    cog.end();
                }
            },
        )
    };
    let mut given = options.clone();
    if let Some(called) = &called {
        called.give(&mut given);
    }
    asked.insert("options".into(), Value::Object(given));
    asked.insert("target_edge".into(), Value::from(edge));
    let targeted = Targeted {
        anchor,
        kept,
        again: Again {
            harness: harnessed,
            options,
            argv,
        },
    };
    begun(session, cog_node, Some(targeted), asked, called).await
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

/// Sends the session what the cog says of its turn, as `turns.output` and, last,
/// `turns.exited`; then ends the turn's channel and what it holds beside it.
async fn relayed(
    session: Arc<Session>,
    turn: Arc<Turn>,
    mut heard: super::link::Heard,
    sub: String,
    ended: Arc<AtomicBool>,
) {
    let mut exited = None;
    while let Some((method, params)) = heard.recv().await {
        let mut said = match params {
            Value::Object(said) => said,
            _ => Map::new(),
        };
        said.remove("turn");
        said.insert("sub".into(), Value::from(sub.clone()));
        match method.as_str() {
            "turn.output" => session.notify("turns.output", Value::Object(said)),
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
    turn.stop(true);
}

/// `sessions.migrate {turn, to_harness}` -> `{files}`: the state the turn's cog kept on its
/// harness machine, copied to `to_harness` by the cog there, over an edge to the cog of the
/// turn's harness machine; both told the turn's own options.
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
    let Some(targeted) = &turn.targeted else {
        // A program of this machine alone keeps no state of a cog's.
        return Ok(json!({"files": 0}));
    };
    let again = &targeted.again;
    let options = Value::Object(again.options.clone());
    // Settled as the turn's were, so that the state it names is the turn's.
    let argv: Vec<OsString> = again.argv.iter().map(OsString::from).collect();
    crate::cog::options::of("turn.start", &again.options, &argv).map_err(Fault::refused)?;
    let from = attached(session, &again.harness).await?;
    let offered = from
        .call("state.offer", json!({"options": options.clone()}))
        .await;
    if let Err(fault) = offered {
        from.end();
        return Err(fault);
    }
    let into = match attached(session, &to).await {
        Ok(node) => node,
        Err(fault) => {
            from.end();
            return Err(fault);
        }
    };
    let ice = session.controller.ice_servers().to_vec();
    let edge = session.controller.next("edge");
    let copied = async {
        let joined = super::edges::join(&into, &from, &edge, &spelled, &ice, 0).await?;
        let pulled = into
            .call("state.pull", json!({"edge": edge, "options": options}))
            .await;
        if let Some(relay) = joined.relay {
            relay.end();
        }
        pulled
    }
    .await;
    into.end();
    from.end();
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

/// Starts a line in a process group of its own, its streams piped (stdin only where `input`).
fn spawned(line: &[OsString], p: &Params, input: bool) -> Result<Child, Fault> {
    let mut command = command(line, p)?;
    command
        .stdin(if input { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0);
    command.spawn().map_err(|e| not_started(line, &e))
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
