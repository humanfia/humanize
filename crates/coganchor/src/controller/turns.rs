//! Turns, programs and fences on this machine: `turns.*`, `procs.run`, `fence.able`.
//!
//! A turn is a `coganchor cog` the controller starts, or the program itself where there is no
//! cog, its options written out from the JSON object `cog` -- the keys of the `coganchor cog`
//! command line without their leading `--` -- and, outermost first, held inside
//! `coganchor internal fence` where `fence` is given and run under `coganchor internal cred`
//! where `cred` is. A cog whose `harness` is another machine is started there, the binary
//! shipped first. A program without a cog may run on a terminal of its own. The turn's output
//! comes back as `turns.output` notifications, in base64, and its end as `turns.exited`.

use std::ffi::OsString;
use std::fs::File;
use std::io::Write as _;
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

use super::server::{Fault, Params, Session, b64, blocking, locked};
use crate::proto::RemoteError;
use crate::transport::{Road, Target, ship};

/// The descriptor a cog finds its token on.
const TOKEN_FD: i32 = 3;

/// The longest token handed over: what any pipe holds unread (`PIPE_BUF`'s least).
const TOKEN_MOST: usize = 4096;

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
    /// Its process group, which is its pid.
    group: i32,
    input: mpsc::UnboundedSender<Input>,
    /// The terminal it runs on, if any: what its window is set on.
    terminal: Option<OwnedFd>,
    /// Set once the turn's process has been reaped, after which its group is no longer its.
    reaped: Arc<AtomicBool>,
}

impl Turn {
    /// Ends the turn: `SIGTERM`, then `SIGKILL` after a while, or `SIGKILL` at once.
    pub fn stop(&self, now: bool) {
        let group = Pid::from_raw(self.group);
        if self.reaped.load(Ordering::SeqCst) {
            return;
        }
        if now {
            let _ = killpg(group, Signal::SIGKILL);
            return;
        }
        let _ = killpg(group, Signal::SIGTERM);
        let reaped = Arc::clone(&self.reaped);
        std::thread::spawn(move || {
            std::thread::sleep(STOPPING);
            if !reaped.load(Ordering::SeqCst) {
                let _ = killpg(group, Signal::SIGKILL);
            }
        });
    }
}

/// What starts one turn or program: its command line, the token its cog reads, and whether a
/// cog is what it starts.
struct Line {
    argv: Vec<OsString>,
    token: Option<String>,
    cog: bool,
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
    if tty && p.get("cog").is_some() {
        return Err(Fault::new(
            501,
            "This controller does not run a cog's program on a terminal yet.",
        ));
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
        group,
        input,
        terminal: resizing,
        reaped: Arc::clone(&reaped),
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
    Ok(serde_json::json!({"turn": turn, "sub": sub}))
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
    let running = !turn.reaped.load(Ordering::SeqCst);
    match p.method.as_str() {
        "turns.stdin" => {
            p.only(&["turn", "data", "eof"])?;
            let data = p.opt_bytes("data")?.unwrap_or_default();
            if !data.is_empty() {
                let _ = turn.input.send(Input::Data(data));
            }
            if p.opt_bool("eof")?.unwrap_or(false) {
                let _ = turn.input.send(Input::Eof);
            }
        }
        "turns.signal" => {
            p.only(&["turn", "sig"])?;
            let signal = Signal::try_from(p.signal("sig")?)
                .map_err(|_| Fault::params("turns.signal takes sig as a signal."))?;
            if running {
                let _ = killpg(Pid::from_raw(turn.group), signal);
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
            if let Some(master) = &turn.terminal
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

/// The command line a call's `cog`, `argv`, `cred` and `fence` say to run.
async fn planned(p: &Params) -> Result<Line, Fault> {
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params(format!(
            "{} needs a program in argv.",
            p.method
        )));
    }
    let cog = p.opt_object("cog")?;
    let cred = p.opt_object("cred")?;
    let fence = p.opt_object("fence")?;
    let mut wrappers: Vec<OsString> = Vec::new();
    let me = || {
        std::env::current_exe()
            .map(OsString::from)
            .map_err(|e| Fault::internal(format!("cannot find this program: {e}")))
    };
    if let Some(fence) = &fence {
        let wrong = || Fault::params(format!("{} takes fence as {{policy, sandbox}}.", p.method));
        let policy = match fence.get("policy") {
            Some(policy @ Value::Object(_)) => policy.to_string(),
            _ => return Err(wrong()),
        };
        wrappers.push(me()?);
        wrappers.extend(["internal", "fence"].map(OsString::from));
        wrappers.push(format!("--policy={policy}").into());
        match fence.get("sandbox") {
            None | Some(Value::Null) => {}
            Some(Value::String(sandbox)) => wrappers.push(format!("--sandbox={sandbox}").into()),
            Some(_) => return Err(wrong()),
        }
        if fence.keys().any(|key| key != "policy" && key != "sandbox") {
            return Err(wrong());
        }
        wrappers.push("--".into());
    }
    if let Some(cred) = &cred {
        let swaps = swaps(&p.method, cred)?;
        if !swaps.is_empty() {
            wrappers.push(me()?);
            wrappers.extend(["internal", "cred"].map(OsString::from));
            wrappers.extend(swaps.into_iter().map(OsString::from));
            wrappers.push("--".into());
        }
    }
    let Some(cog) = cog else {
        let mut line = wrappers;
        line.extend(argv.into_iter().map(OsString::from));
        return Ok(Line {
            argv: line,
            token: None,
            cog: false,
        });
    };
    let options = Options::of(&p.method, &cog)?;
    let mut inner: Vec<OsString> = Vec::new();
    if !crate::transport::road::shared() {
        inner.push("--no-ssh-reuse".into());
    }
    inner.push("cog".into());
    inner.extend(options.written.iter().map(OsString::from));
    match options.harness.filter(|harness| harness != "local") {
        None => {
            if options.token.is_some() {
                inner.push(format!("--token-file=/dev/fd/{TOKEN_FD}").into());
            }
            inner.push("--".into());
            inner.extend(argv.into_iter().map(OsString::from));
            let mut line = wrappers;
            line.push(me()?);
            line.extend(inner);
            Ok(Line {
                argv: line,
                token: options.token,
                cog: true,
            })
        }
        Some(harness) => {
            if !wrappers.is_empty() || options.token.is_some() {
                return Err(Fault::refused(
                    "A turn whose harness is another machine takes its fence in cog and no \
                     cred or token.",
                ));
            }
            let target = Target::parse(&harness).map_err(Fault::refused)?;
            inner.push("--".into());
            inner.extend(argv.into_iter().map(OsString::from));
            let line = blocking(move || {
                ship::command(&Road::to(&target), &inner).map_err(|e| {
                    Fault::unreachable(format!(
                        "cannot put coganchor on {}: {e}",
                        target.describe()
                    ))
                })
            })
            .await?;
            Ok(Line {
                argv: line,
                token: None,
                cog: true,
            })
        }
    }
}

/// `cred`'s `map` and `keep`, as `--map=FROM=TO` and `--keep=FROM=TO`; each pair either
/// `[FROM, TO]` or `"FROM=TO"`.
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
            written.push(format!("--{key}={spelled}"));
        }
    }
    Ok(written)
}

/// A cog's options, written out from its JSON object.
struct Options {
    written: Vec<String>,
    token: Option<String>,
    harness: Option<String>,
}

impl Options {
    /// Each key is an option of `coganchor cog` without its `--` (`_` read as `-`): a text or
    /// a number is `--key=value`, `true` is `--key`, `false` and `null` are left out, an
    /// array repeats the option once per item (a pair `[A, B]` as `A=B`), and an object is
    /// its JSON. `token` is handed over on a descriptor rather than on the command line, and
    /// `harness` says where the cog is started.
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
                        // Written to a pipe before the cog reads it: no more than one holds.
                        if text.len() > TOKEN_MOST {
                            return Err(Fault::params(format!(
                                "{method} takes cog.token of at most {TOKEN_MOST} bytes."
                            )));
                        }
                        options.token = Some(text);
                    } else {
                        options.harness = Some(text);
                    }
                    continue;
                }
                // The controller's to say, not a turn's.
                "check" | "control" | "log-level" => return Err(wrong(&key)),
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
/// where given; the token, if any, on descriptor [`TOKEN_FD`]. Returns the token's pipe, to
/// be closed once the command has started.
fn command(line: &Line, p: &Params) -> Result<(Command, Option<OwnedFd>), Fault> {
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
    let Some(token) = &line.token else {
        return Ok((command, None));
    };
    let (reading, writing) = crate::host::pipe(false)
        .map_err(|e| Fault::internal(format!("cannot make a pipe: {e}")))?;
    File::from(writing)
        .write_all(token.as_bytes())
        .map_err(|e| Fault::internal(format!("cannot hand the token over: {e}")))?;
    let raw = reading.as_raw_fd();
    // SAFETY: only async-signal-safe calls, between fork and exec.
    unsafe {
        command.pre_exec(move || {
            if raw == TOKEN_FD {
                let flags = libc::fcntl(raw, libc::F_GETFD);
                libc::fcntl(raw, libc::F_SETFD, flags & !libc::FD_CLOEXEC);
            } else if libc::dup2(raw, TOKEN_FD) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    Ok((command, Some(reading)))
}

/// Why a line could not be started: a cog's is 503, a program's 409 with its errno.
fn not_started(line: &Line, error: &std::io::Error) -> Fault {
    let named = line.argv[0].to_string_lossy();
    if line.cog {
        return Fault::unreachable(format!("cannot start the cog: {error}"));
    }
    let mut said = RemoteError::from_io(error, Some(&named));
    if said.strerror.is_empty() {
        said.strerror = error.to_string();
    }
    Fault::remote(&said)
}

/// Starts a line in a process group of its own, its streams piped (stdin only where `input`).
fn spawned(line: &Line, p: &Params, input: bool) -> Result<Child, Fault> {
    let (mut command, handed) = command(line, p)?;
    command
        .stdin(if input { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0);
    let child = command.spawn().map_err(|e| not_started(line, &e));
    drop(handed);
    child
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
    let (mut command, handed) = command(line, p)?;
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
    drop(handed);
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
        for key in ["", "-x", "Target", "a b", "check", "control", "log_level"] {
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
        assert_eq!(said, ["--map=/a=/b", "--keep=/c=/d"]);
        assert!(swaps("turns.start", &object(serde_json::json!({"other": []}))).is_err());
    }
}
