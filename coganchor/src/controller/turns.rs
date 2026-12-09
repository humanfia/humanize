//! Turns, programs and fences on this machine: `turns.*`, `procs.run`, `fence.able`.
//!
//! Every turn is a cog's. A turn without the JSON object `cog` is a plain one: `coganchor cog
//! --plain`, run here on pipes or a terminal of its own, which holds the program to the call's
//! `fence` and answers the paths its `cred` names ([`crate::cog::plain`]) -- and, holding it to
//! nothing, is the program itself. A turn with one is a node: `coganchor cog --control stdio`,
//! its options written out from `cog` -- the keys of the `coganchor cog` command line without
//! their leading `--` -- and from the call's `fence` and `cred`, started on its harness machine
//! (the binary shipped there first), joined by an edge to an anchor on its target, and asked
//! for its turn over its control channel. `procs.run` runs its program under a plain cog too.
//! The turn's output comes back as `turns.output` notifications, in base64, and its end as
//! `turns.exited`.

use std::ffi::OsString;
use std::fs::File;
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::process::ExitStatusExt;
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use serde_json::{Map, Value};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;

use super::link::{Node, Reach};
use super::server::{Fault, Params, Session, b64, blocking, locked};
use crate::cog::config::AnchorConfig;
use crate::proto::RemoteError;
use crate::transport::Target;

/// How long a stopped turn is given to end before it is killed, and how long the output of
/// a program killed for its time is waited on.
const STOPPING: Duration = Duration::from_secs(5);

/// How much output one notification carries at most.
const CHUNK: usize = 64 * 1024;

/// The most bytes `procs.run` answers on either output.
const OUTPUT_MOST: usize = 8 * 1024 * 1024;

/// What a running turn is handed.
enum Input {
    Data(Vec<u8>),
    Eof,
}

/// A turn, running or ended; it is the session's until the session ends.
pub struct Turn {
    how: How,
}

/// Where a turn runs.
enum How {
    /// Here, as a process of its own.
    Here {
        /// Its process group, which is its pid.
        group: i32,
        input: mpsc::UnboundedSender<Input>,
        /// The terminal it runs on, if any: what its window is set on.
        terminal: Option<OwnedFd>,
        /// Set once the turn's process has been reaped, after which its group is no longer
        /// its.
        reaped: Arc<AtomicBool>,
    },
    /// Beside a cog, joined to an anchor on its target by an edge kept up while it runs.
    Cog {
        cog: Arc<Node>,
        anchor: Arc<Node>,
        kept: super::edges::Kept,
        again: Again,
        /// What the session sends the turn, in order: a method of the cog's and its params.
        orders: mpsc::UnboundedSender<(String, Map<String, Value>)>,
    },
}

impl Turn {
    /// Ends the turn: `SIGTERM`, then `SIGKILL` after a while, or `SIGKILL` at once; a cog's
    /// turn by ending its nodes.
    pub fn stop(&self, now: bool) {
        let (group, reaped) = match &self.how {
            How::Cog {
                cog, anchor, kept, ..
            } => {
                kept.end();
                cog.end();
                anchor.end();
                return;
            }
            How::Here { group, reaped, .. } => (Pid::from_raw(*group), reaped),
        };
        if reaped.load(Ordering::SeqCst) {
            return;
        }
        if now {
            let _ = killpg(group, Signal::SIGKILL);
            return;
        }
        let _ = killpg(group, Signal::SIGTERM);
        let reaped = Arc::clone(reaped);
        std::thread::spawn(move || {
            std::thread::sleep(STOPPING);
            if !reaped.load(Ordering::SeqCst) {
                let _ = killpg(group, Signal::SIGKILL);
            }
        });
    }
}

/// What starts a turn's cog again, for `sessions.migrate`: its harness machine, its command
/// line there (`cog --control stdio <options> -- <argv>`), and whether the turn has ended.
struct Again {
    harness: Target,
    line: Vec<OsString>,
    ended: Arc<AtomicBool>,
}

/// What starts one program: its command line.
struct Line {
    argv: Vec<OsString>,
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

/// `turns.start {cog?, argv, cwd?, env?, cred?, fence?, tty?, winsize?}` -> `{turn, sub}`.
pub async fn start(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[
        "cog", "argv", "cwd", "env", "cred", "fence", "tty", "winsize",
    ])?;
    let tty = p.opt_bool("tty")?.unwrap_or(false);
    let winsize = winsize(p)?;
    // A cog of no options is a plain one: the program runs here, under `cred` and `fence`.
    if let Some(cog) = p.opt_object("cog")?.filter(|cog| !cog.is_empty()) {
        return start_cog(session, p, cog, tty, winsize).await;
    }
    let line = planned(p).await?;
    let (mut child, terminal) = if tty {
        let (child, master) = on_terminal(&line, p, winsize)?;
        (child, Some(master))
    } else {
        (spawned(&line, p, true)?, None)
    };
    let group = child.id().map_or(0, |pid| pid as i32);
    let controller = &session.controller;
    let (turn, sub) = (controller.next("turn"), controller.next("sub"));
    let (input, inputs) = mpsc::unbounded_channel();
    let reaped = Arc::new(AtomicBool::new(false));
    let mut pumps = Vec::new();
    let resizing = match terminal {
        Some(master) => {
            let reading = master.try_clone().map_err(Fault::internal)?;
            let writing = master.try_clone().map_err(Fault::internal)?;
            tokio::spawn(feed(tokio::fs::File::from_std(File::from(writing)), inputs));
            pumps.push(pump(
                Arc::clone(session),
                sub.clone(),
                1,
                tokio::fs::File::from_std(File::from(reading)),
            ));
            Some(master)
        }
        None => {
            if let Some(stdin) = child.stdin.take() {
                tokio::spawn(feed(stdin, inputs));
            }
            if let Some(out) = child.stdout.take() {
                pumps.push(pump(Arc::clone(session), sub.clone(), 1, out));
            }
            if let Some(err) = child.stderr.take() {
                pumps.push(pump(Arc::clone(session), sub.clone(), 2, err));
            }
            None
        }
    };
    let held = Arc::new(Turn {
        how: How::Here {
            group,
            input,
            terminal: resizing,
            reaped: Arc::clone(&reaped),
        },
    });
    locked(&session.turns).insert(turn.clone(), Arc::clone(&held));
    if session.is_closed() {
        // The session ended while the turn was being started: so does the turn.
        held.stop(false);
    }
    let (session, told) = (Arc::clone(session), sub.clone());
    tokio::spawn(async move {
        let status = child.wait().await;
        reaped.store(true, Ordering::SeqCst);
        // What it wrote is sent before its end, however long a pipe it left behind holds on.
        for one in pumps {
            let _ = tokio::time::timeout(STOPPING, one).await;
        }
        let mut said = ended(status);
        said.insert("sub".into(), Value::from(told));
        session.notify("turns.exited", Value::Object(said));
    });
    Ok(serde_json::json!({"turn": turn, "sub": sub, "pid": group}))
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
    if let How::Cog { orders, .. } = &turn.how {
        let mut params = p.without(&["turn"]);
        match p.method.as_str() {
            "turns.stdin" => {
                p.only(&["turn", "data", "eof"])?;
                p.opt_bytes("data")?;
                p.opt_bool("eof")?;
            }
            "turns.signal" => {
                p.only(&["turn", "sig"])?;
                params.insert("sig".into(), Value::from(p.signal("sig")?));
            }
            _ => {
                p.only(&["turn", "rows", "cols"])?;
                for dim in ["rows", "cols"] {
                    u16::try_from(p.int(dim)?).map_err(|_| {
                        Fault::params(format!("turns.resize takes {dim} as a size."))
                    })?;
                }
            }
        }
        let method = p.method.replacen("turns.", "turn.", 1);
        let _ = orders.send((method, params));
        return Ok(Value::Object(Map::new()));
    }
    let How::Here {
        group,
        input,
        terminal,
        reaped,
    } = &turn.how
    else {
        return Ok(Value::Object(Map::new()));
    };
    let running = !reaped.load(Ordering::SeqCst);
    match p.method.as_str() {
        "turns.stdin" => {
            p.only(&["turn", "data", "eof"])?;
            let data = p.opt_bytes("data")?.unwrap_or_default();
            if !data.is_empty() {
                let _ = input.send(Input::Data(data));
            }
            if p.opt_bool("eof")?.unwrap_or(false) {
                let _ = input.send(Input::Eof);
            }
        }
        "turns.signal" => {
            p.only(&["turn", "sig"])?;
            let signal = Signal::try_from(p.signal("sig")?)
                .map_err(|_| Fault::params("turns.signal takes sig as a signal."))?;
            if running {
                let _ = killpg(Pid::from_raw(*group), signal);
            }
        }
        _ => {
            p.only(&["turn", "rows", "cols"])?;
            let dim = |name: &str| {
                u16::try_from(p.int(name)?)
                    .map_err(|_| Fault::params(format!("turns.resize takes {name} as a size.")))
            };
            let window = libc::winsize {
                ws_row: dim("rows")?,
                ws_col: dim("cols")?,
                ws_xpixel: 0,
                ws_ypixel: 0,
            };
            // A turn on pipes has no window: it is nothing to it.
            if let Some(master) = terminal
                && running
            {
                // SAFETY: TIOCSWINSZ reads one winsize from a valid pointer.
                unsafe { libc::ioctl(master.as_raw_fd(), libc::TIOCSWINSZ, &window) };
            }
        }
    }
    Ok(Value::Object(Map::new()))
}

/// `procs.run {argv, cred?, fence?, cwd?, env?, input?, timeout?}`.
pub async fn run(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["argv", "cred", "fence", "cwd", "env", "input", "timeout"])?;
    let input = p.opt_bytes("input")?;
    let timeout = p.opt_seconds("timeout")?;
    let line = planned(p).await?;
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
        return Ok(
            serde_json::json!({"signal": Signal::SIGKILL as i32, "stdout": "", "stderr": ""}),
        );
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
            tracing::warn!("cannot wait for a turn: {e}");
            said.insert("exit_code".into(), Value::from(crate::exit::FAILED))
        }
    };
    said
}

/// Reads one of a turn's streams to its end, a notification per piece.
fn pump(
    session: Arc<Session>,
    sub: String,
    stream: u8,
    mut from: impl AsyncRead + Unpin + Send + 'static,
) -> tokio::task::JoinHandle<()> {
    tokio::spawn(async move {
        let mut buffer = vec![0u8; CHUNK];
        loop {
            // A terminal whose last writer is gone reads as an error on Linux: its end.
            match from.read(&mut buffer).await {
                Ok(0) | Err(_) => break,
                Ok(n) => session.notify(
                    "turns.output",
                    serde_json::json!({"sub": sub, "stream": stream, "data": b64(&buffer[..n])}),
                ),
            }
        }
    })
}

/// Hands a turn what it is sent, in order, until it is sent its end.
async fn feed(mut to: impl AsyncWrite + Unpin, mut inputs: mpsc::UnboundedReceiver<Input>) {
    while let Some(input) = inputs.recv().await {
        match input {
            Input::Data(data) => {
                if to.write_all(&data).await.is_err() || to.flush().await.is_err() {
                    break;
                }
            }
            Input::Eof => break,
        }
    }
}

/// This program, as it runs here.
fn me() -> Result<OsString, Fault> {
    std::env::current_exe()
        .map(OsString::from)
        .map_err(|e| Fault::internal(format!("cannot find this program: {e}")))
}

/// This program, and how it runs `ssh`: the start of a cog's command line here.
fn cog_here() -> Result<Vec<OsString>, Fault> {
    let mut line = vec![me()?];
    if !crate::transport::road::shared() {
        line.push("--no-ssh-reuse".into());
    }
    Ok(line)
}

/// A call's `fence`, `{policy, sandbox?}`, as options of `coganchor cog`: `--fence` and, for a
/// plain cog, `--sandbox`. A cog that mirrors walls its agent with Landlock, and is refused
/// bubblewrap rather than held some other way.
fn fenced(p: &Params, plain: bool) -> Result<Vec<String>, Fault> {
    let Some(fence) = p.opt_object("fence")? else {
        return Ok(Vec::new());
    };
    let wrong = || Fault::params(format!("{} takes fence as {{policy, sandbox}}.", p.method));
    if fence.keys().any(|key| key != "policy" && key != "sandbox") {
        return Err(wrong());
    }
    let mut written = match fence.get("policy") {
        Some(policy @ Value::Object(_)) => vec![format!("--fence={policy}")],
        _ => return Err(wrong()),
    };
    match fence.get("sandbox") {
        None | Some(Value::Null) => {}
        Some(Value::String(sandbox)) if plain => written.push(format!("--sandbox={sandbox}")),
        Some(Value::String(sandbox)) if sandbox == "bwrap" => {
            return Err(Fault::refused(
                "A cog walls its agent with Landlock, never with bwrap.",
            ));
        }
        Some(Value::String(_)) => {}
        Some(_) => return Err(wrong()),
    }
    Ok(written)
}

/// The command line a call's `argv`, `cred` and `fence` say to run here: the program under a
/// plain cog, or the program itself where nothing holds it.
async fn planned(p: &Params) -> Result<Line, Fault> {
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params(format!(
            "{} needs a program in argv.",
            p.method
        )));
    }
    let mut options = fenced(p, true)?;
    if let Some(cred) = p.opt_object("cred")? {
        options.extend(swaps(&p.method, &cred)?);
    }
    // A plain cog that holds its program to nothing is the program itself, which spawning it
    // directly says without a process in between: one that is not there is refused now.
    let mut line = Vec::new();
    if !options.is_empty() {
        line = cog_here()?;
        line.extend(["cog", "--plain"].map(OsString::from));
        line.extend(options.into_iter().map(OsString::from));
        line.push("--".into());
    }
    line.extend(argv.into_iter().map(OsString::from));
    Ok(Line { argv: line })
}

/// A turn beside a cog: an anchor on the cog's target serving its workspace, the cog
/// on its harness machine, the edge between them up, and then the cog's `turn.start`.
async fn start_cog(
    session: &Arc<Session>,
    p: &Params,
    cog: Map<String, Value>,
    tty: bool,
    window: libc::winsize,
) -> Result<Value, Fault> {
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params("turns.start needs a program in argv."));
    }
    let mut options = Options::of(&p.method, &cog)?;
    let spelled = cog
        .get("target")
        .and_then(Value::as_str)
        .unwrap_or("local")
        .to_owned();
    let target = Target::parse(&spelled).map_err(Fault::refused)?;
    let harness = match options.harness.as_deref() {
        None | Some("local") => "local".to_owned(),
        Some("same") => spelled.clone(),
        Some(other) => other.to_owned(),
    };
    let harnessed = Target::parse(&harness).map_err(Fault::refused)?;
    let local = harnessed.scheme == "local";
    // The call's fence and cred are the cog's own: what it holds its agent to, and the paths
    // it answers. A cog's fence is said once.
    let fence = fenced(p, false)?;
    if !fence.is_empty() && cog.contains_key("fence") {
        return Err(Fault::params(
            "turns.start takes a cog's fence once: in cog or beside it.",
        ));
    }
    options.written.extend(fence);
    if let Some(cred) = p.opt_object("cred")? {
        let swapped = swaps(&p.method, &cred)?;
        if !swapped.is_empty() && !local {
            return Err(Fault::refused(
                "A turn whose harness is another machine takes no cred: its credentials are \
                 answered on this machine.",
            ));
        }
        options.written.extend(swapped);
    }
    if !cog.contains_key("workspace") {
        // As the cog would take it: where it starts.
        let here = match p.opt_text("cwd")? {
            Some(cwd) => cwd,
            None => std::env::current_dir()
                .map(|cwd| cwd.to_string_lossy().into_owned())
                .map_err(Fault::internal)?,
        };
        options.written.push(format!("--workspace={here}"));
    }
    // The settings the cog will read, read here first: what it is refused with is refused
    // now, and its workspace is what the anchor serves.
    let mut line: Vec<String> = ["coganchor", "cog", "--control", "stdio"]
        .map(str::to_owned)
        .to_vec();
    line.extend(options.written.iter().cloned());
    line.push("--".into());
    line.extend(argv.iter().cloned());
    let settled = <crate::cli::Cli as clap::Parser>::try_parse_from(&line)
        .map_err(|e| Fault::refused(e.render().to_string().trim().to_owned()))
        .and_then(|cli| match cli.mode {
            crate::cli::Mode::Cog(args) => AnchorConfig::from_args(&args).map_err(Fault::refused),
            _ => Err(Fault::internal("not a cog")),
        })?;
    let export = settled.export();
    let (virtual_path, real) = export
        .split_once(':')
        .map_or((export.as_str(), export.as_str()), |(v, r)| (v, r));
    let exports = vec![serde_json::json!({"virtual": virtual_path, "real": real})];
    let ice = session.controller.ice_servers().to_vec();
    let anchor = super::nodes::start_anchor(&target, exports, options.token.take(), &ice).await?;
    let mut inner: Vec<OsString> = ["cog", "--control", "stdio"].map(OsString::from).to_vec();
    inner.extend(options.written.iter().map(OsString::from));
    inner.push("--".into());
    inner.extend(argv.iter().map(OsString::from));
    let again = Again {
        harness: harnessed.clone(),
        line: inner.clone(),
        ended: Arc::new(AtomicBool::new(false)),
    };
    let ended = Arc::clone(&again.ended);
    let reach = if local {
        let mut whole = cog_here()?;
        whole.extend(inner);
        Reach::Started {
            argv: whole,
            cwd: p.opt_text("cwd")?,
            env: p.opt_env("env")?,
        }
    } else {
        Reach::Started {
            argv: super::nodes::line(&harnessed, inner).await?,
            cwd: None,
            env: None,
        }
    };
    let opened = Node::open(harnessed.describe(), local, reach).await;
    let cog_node = match opened {
        Ok(node) => node,
        Err(fault) => {
            anchor.end();
            return Err(Fault::unreachable(format!(
                "The cog cannot be started: {}",
                fault.message
            )));
        }
    };
    let edge = session.controller.next("edge");
    let joined = async {
        let mut said = Map::new();
        said.insert("target_edge".into(), Value::from(edge.clone()));
        said.insert("ice_servers".into(), serde_json::json!(ice));
        cog_node.configure(Some("cog"), said).await?;
        super::edges::join(&cog_node, &anchor, &edge, &spelled, &ice, 0).await
    };
    let joined = match joined.await {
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
    let heard = cog_node.listen("turn");
    let mut asked = Map::new();
    if tty {
        asked.insert("tty".into(), Value::Bool(true));
        asked.insert(
            "winsize".into(),
            serde_json::json!([window.ws_row, window.ws_col]),
        );
    }
    if let Err(fault) = cog_node.call("turn.start", Value::Object(asked)).await {
        kept.end();
        cog_node.end();
        anchor.end();
        return Err(fault);
    }
    let controller = &session.controller;
    let (turn, sub) = (controller.next("turn"), controller.next("sub"));
    let (orders, queued) = mpsc::unbounded_channel();
    tokio::spawn(hand_on(Arc::clone(&cog_node), queued));
    let held = Arc::new(Turn {
        how: How::Cog {
            cog: Arc::clone(&cog_node),
            anchor: Arc::clone(&anchor),
            kept,
            again,
            orders,
        },
    });
    locked(&session.turns).insert(turn.clone(), Arc::clone(&held));
    if session.is_closed() {
        held.stop(true);
    }
    tokio::spawn(relayed(
        Arc::clone(session),
        held,
        heard,
        sub.clone(),
        ended,
    ));
    let mut answer = serde_json::json!({"turn": turn, "sub": sub});
    if let Some(pid) = cog_node.pid() {
        answer["pid"] = Value::from(pid);
    }
    Ok(answer)
}

/// Hands on what the session sends a cog's turn, one call after another.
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
/// `turns.exited`; then ends the turn's nodes.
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
    turn.stop(false);
}

/// `sessions.migrate {turn, to_harness}` -> `{files}`: the state the turn's cog kept
/// on its harness machine, copied to `to_harness` by a cog started there, over an edge to the
/// turn's cog started again; both started with the turn's own options.
pub async fn migrate(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["turn", "to_harness"])?;
    let name = p.text("turn")?;
    let spelled = p.text("to_harness")?;
    let to = Target::parse(&spelled).map_err(Fault::refused)?;
    let turn = locked(&session.turns)
        .get(&name)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no turn {name}.")))?;
    let again = match &turn.how {
        How::Cog { again, .. } => again,
        How::Here { reaped, .. } => {
            if !reaped.load(Ordering::SeqCst) {
                return Err(Fault::new(409, format!("The turn {name} still runs.")));
            }
            // A program of this machine alone keeps no state of a cog's.
            return Ok(serde_json::json!({"files": 0}));
        }
    };
    if !again.ended.load(Ordering::SeqCst) {
        return Err(Fault::new(409, format!("The turn {name} still runs.")));
    }
    let ice = session.controller.ice_servers().to_vec();
    let started = |harness: Target| {
        let line = again.line.clone();
        let ice = ice.clone();
        async move {
            let local = harness.scheme == "local";
            let argv = super::nodes::line(&harness, line).await?;
            let node = Node::open(
                harness.describe(),
                local,
                Reach::Started {
                    argv,
                    cwd: None,
                    env: None,
                },
            )
            .await?;
            let mut said = Map::new();
            said.insert("ice_servers".into(), serde_json::json!(ice));
            node.configure(Some("cog"), said).await?;
            Ok::<_, Fault>(node)
        }
    };
    let unreachable =
        |fault: Fault| Fault::unreachable(format!("The cog cannot be started: {}", fault.message));
    let from = started(again.harness.clone()).await.map_err(unreachable)?;
    let into = match started(to).await {
        Ok(node) => node,
        Err(fault) => {
            from.end();
            return Err(unreachable(fault));
        }
    };
    let edge = session.controller.next("edge");
    let copied = async {
        let joined = super::edges::join(&into, &from, &edge, &spelled, &ice, 0).await?;
        let pulled = into
            .call("state.pull", serde_json::json!({"edge": edge}))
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
    Ok(serde_json::json!({"files": files}))
}

/// `cred`'s `map` and `keep`, as a cog's `--map=FROM=TO` and `--redirect=FROM=TO`; each pair
/// either `[FROM, TO]` or `"FROM=TO"`.
fn swaps(method: &str, cred: &Map<String, Value>) -> Result<Vec<String>, Fault> {
    let wrong = || {
        Fault::params(format!(
            "{method} takes cred as {{map, keep}} of path pairs."
        ))
    };
    let mut written = Vec::new();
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
            let option = if key == "map" { "map" } else { "redirect" };
            written.push(format!("--{option}={spelled}"));
        }
    }
    Ok(written)
}

/// A cog's options, written out from its JSON object.
#[derive(Debug)]
struct Options {
    written: Vec<String>,
    token: Option<String>,
    harness: Option<String>,
}

impl Options {
    /// Each key is an option of `coganchor cog` without its `--` (`_` read as `-`): a text or
    /// a number is `--key=value`, `true` is `--key`, `false` and `null` are left out, an
    /// array repeats the option once per item (a pair `[A, B]` as `A=B`), and an object is
    /// its JSON. `token`, the secret of a `tcp://` target, is the controller's to reach it with,
    /// and `harness` says where the cog is started.
    fn of(method: &str, cog: &Map<String, Value>) -> Result<Options, Fault> {
        let wrong = |key: &str| Fault::params(format!("{method} takes cog.{key} as a cog option."));
        let mut options = Options {
            written: Vec::new(),
            token: None,
            harness: None,
        };
        for (key, value) in cog {
            let key = key.replace('_', "-");
            let named = key.chars().next().is_some_and(|c| c.is_ascii_lowercase())
                && key
                    .chars()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-');
            if !named {
                return Err(wrong(&key));
            }
            match key.as_str() {
                "token" | "harness" => {
                    let text = match value {
                        Value::Null => continue,
                        Value::String(text) => text.clone(),
                        _ => return Err(wrong(&key)),
                    };
                    if key == "token" {
                        options.token = Some(text);
                    } else {
                        options.harness = Some(text);
                    }
                    continue;
                }
                // The controller's to say, not a turn's.
                "check" | "control" | "log-level" | "plain" | "sandbox" => {
                    return Err(wrong(&key));
                }
                _ => {}
            }
            let items: Vec<&Value> = match value {
                Value::Array(items) => items.iter().collect(),
                one => vec![one],
            };
            for item in items {
                match item {
                    Value::Null | Value::Bool(false) => {}
                    Value::Bool(true) => options.written.push(format!("--{key}")),
                    Value::String(text) => options.written.push(format!("--{key}={text}")),
                    Value::Number(n) => options.written.push(format!("--{key}={n}")),
                    Value::Object(_) => options.written.push(format!("--{key}={item}")),
                    Value::Array(pair) => {
                        let words: Option<Vec<&str>> = pair.iter().map(Value::as_str).collect();
                        match words {
                            Some(words) if !words.is_empty() => {
                                options.written.push(format!("--{key}={}", words.join("=")));
                            }
                            _ => return Err(wrong(&key)),
                        }
                    }
                }
            }
        }
        Ok(options)
    }
}

/// A command for a line, in the call's `cwd` and with its `env` as the whole environment
/// where given.
fn command(line: &Line, p: &Params) -> Result<Command, Fault> {
    let (program, args) = line
        .argv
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
fn not_started(line: &Line, error: &std::io::Error) -> Fault {
    let named = line.argv[0].to_string_lossy();
    let mut said = RemoteError::from_io(error, Some(&named));
    if said.strerror.is_empty() {
        said.strerror = error.to_string();
    }
    Fault::remote(&said)
}

/// Starts a line in a process group of its own, its streams piped (stdin only where `input`).
fn spawned(line: &Line, p: &Params, input: bool) -> Result<Child, Fault> {
    let mut command = command(line, p)?;
    command
        .stdin(if input { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0);
    command.spawn().map_err(|e| not_started(line, &e))
}

/// Starts a line on a new terminal of `window`, as the leader of a session of its own, the
/// terminal its controlling one; returns it and the terminal's master side.
fn on_terminal(line: &Line, p: &Params, window: libc::winsize) -> Result<(Child, OwnedFd), Fault> {
    let size = nix::pty::Winsize {
        ws_row: window.ws_row,
        ws_col: window.ws_col,
        ws_xpixel: 0,
        ws_ypixel: 0,
    };
    let pty = nix::pty::openpty(Some(&size), None)
        .map_err(|e| Fault::internal(format!("cannot open a terminal: {e}")))?;
    for fd in [&pty.master, &pty.slave] {
        let _ = nix::fcntl::fcntl(
            fd,
            nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC),
        );
    }
    let mut command = command(line, p)?;
    let stream = |fd: &OwnedFd| {
        fd.try_clone()
            .map(Stdio::from)
            .map_err(|e| Fault::internal(format!("cannot hand the terminal over: {e}")))
    };
    command
        .stdin(stream(&pty.slave)?)
        .stdout(stream(&pty.slave)?)
        .stderr(stream(&pty.slave)?);
    // SAFETY: setsid and ioctl are async-signal-safe.
    unsafe {
        command.pre_exec(|| {
            if libc::setsid() < 0 {
                return Err(std::io::Error::last_os_error());
            }
            if libc::ioctl(0, libc::TIOCSCTTY as _, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let child = command.spawn().map_err(|e| not_started(line, &e));
    drop(pty.slave);
    Ok((child?, pty.master))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn object(value: Value) -> Map<String, Value> {
        value.as_object().unwrap().clone()
    }

    #[test]
    fn a_cog_object_is_written_out_as_its_options() {
        let options = Options::of(
            "turns.start",
            &object(serde_json::json!({
                "target": "ssh://box",
                "local-path": ["/a", "/b"],
                "redirect": [["/x", "/y"]],
                "force": true,
                "native": false,
                "net_allow": "h:1",
                "fence": {"fs": []},
                "token": "s3cret",
                "harness": "local",
            })),
        )
        .unwrap();
        assert_eq!(
            options.written,
            [
                "--target=ssh://box",
                "--local-path=/a",
                "--local-path=/b",
                "--redirect=/x=/y",
                "--force",
                "--net-allow=h:1",
                "--fence={\"fs\":[]}",
            ]
        );
        assert_eq!(options.token.as_deref(), Some("s3cret"));
        assert_eq!(options.harness.as_deref(), Some("local"));
    }

    #[test]
    fn a_key_that_is_no_option_is_refused() {
        for key in [
            "",
            "-x",
            "Target",
            "a b",
            "check",
            "control",
            "log_level",
            "plain",
            "sandbox",
        ] {
            let mut cog = Map::new();
            cog.insert(key.into(), Value::Bool(true));
            assert!(Options::of("turns.start", &cog).is_err(), "{key}");
        }
    }

    #[test]
    fn cred_takes_pairs_either_way() {
        let said = swaps(
            "turns.start",
            &object(serde_json::json!({"map": [["/a", "/b"]], "keep": ["/c=/d"]})),
        )
        .unwrap();
        assert_eq!(said, ["--map=/a=/b", "--redirect=/c=/d"]);
        assert!(swaps("turns.start", &object(serde_json::json!({"other": []}))).is_err());
    }
}
