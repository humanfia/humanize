//! Processes of a pipe: those whose standard input and output are its carrier --
//! `hmz connector stdio` on this Mac, in WSL or over `ssh` --
//! and those asked something on its way, each kept so that closing the pipe
//! or quitting the app stops it as `child.rs` stops every child.

use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::runtime::Handle;

use super::Stream;
use super::route::Ssh;
use crate::child::{self, Child};
use crate::lock;

/// The processes a pipe started; none more once it is closed.
#[derive(Default)]
pub struct Kids(Mutex<Option<Vec<Arc<Child>>>>);

impl Kids {
    pub fn new() -> Arc<Kids> {
        Arc::new(Kids(Mutex::new(Some(Vec::new()))))
    }

    /// Starts a command for the pipe.
    pub fn spawn(&self, command: &mut Command) -> Result<Arc<Child>, String> {
        let mut kids = lock(&self.0);
        let Some(kids) = kids.as_mut() else {
            return Err("the pipe is closed".into());
        };
        let program = command.get_program().to_string_lossy().into_owned();
        let kid = Arc::new(
            child::spawn(command).map_err(|why| format!("{program} could not be run: {why}"))?,
        );
        kids.push(kid.clone());
        Ok(kid)
    }

    /// Stops every process of the pipe, interrupting each and killing what does not stop.
    pub fn end(&self) {
        let kids = lock(&self.0).take().unwrap_or_default();
        for kid in kids {
            child::ended(&kid);
        }
    }
}

/// What a pipe's processes said last on their standard error.
pub type Said = Arc<Mutex<String>>;

/// What `hmz connector stdio` writes before the daemon's first byte, and what the
/// carrier begins after.
const SYNC: &[u8] = b"{\"hmz\":\"stdio/1\"}\n";

/// How many bytes may come before [`SYNC`] hold it.
const SYNCING: usize = 1 << 16;

/// Reads `out` up to and including the first [`SYNC`] -- what a shell printed before `hmz`
/// ran -- and answers what came after it in the same reads; None where `out` ended first.
fn synced(out: &mut impl Read) -> Result<Option<Vec<u8>>, String> {
    let mut seen = Vec::new();
    let mut chunk = vec![0; 1 << 14];
    loop {
        let n = match out.read(&mut chunk) {
            Ok(0) | Err(_) => return Ok(None),
            Ok(n) => n,
        };
        seen.extend_from_slice(&chunk[..n]);
        let within = &seen[..seen.len().min(SYNCING)];
        if let Some(at) = within.windows(SYNC.len()).position(|line| line == SYNC) {
            return Ok(Some(seen.split_off(at + SYNC.len())));
        }
        if seen.len() >= SYNCING {
            return Err(format!(
                "No {{\"hmz\":\"stdio/1\"}} line came within the first {SYNCING} bytes."
            ));
        }
    }
}

/// The carrier a started process's standard input and output are, from after the line
/// [`SYNC`], its standard error logged line by line and its last line kept. On Windows, the
/// first line a `wsl.exe` says there is the pid in WSL of what it runs. A `secret` is written
/// first, as the line `{"secret":"<secret>"}`, before any byte of the page.
pub fn carried(
    kid: &Arc<Child>,
    said: &Said,
    wsl: bool,
    secret: Option<&str>,
) -> Result<Stream, String> {
    let first = secret.map(|secret| format!("{}\n", serde_json::json!({ "secret": secret })));
    let (Some(mut stdin), Some(mut stdout), Some(stderr)) =
        (kid.take_stdin(), kid.take_stdout(), kid.take_stderr())
    else {
        return Err("the process could not be read".into());
    };
    let failed = said.clone();
    let said = said.clone();
    #[cfg(windows)]
    let pid = kid.id();
    let (ended, errors) = mpsc::channel::<()>();
    thread::spawn(move || {
        let _ended = ended;
        let mut first = wsl;
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            if std::mem::take(&mut first)
                && let Ok(inside) = line.trim().parse::<u32>()
            {
                #[cfg(windows)]
                child::inside(pid, inside);
                #[cfg(not(windows))]
                let _ = inside;
                continue;
            }
            log::info!("pipe: {line}");
            if !line.trim().is_empty() {
                *lock(&said) = line.trim().to_owned();
            }
        }
    });
    let (ours, theirs) = tokio::io::duplex(1 << 16);
    let (mut from, mut to) = tokio::io::split(theirs);
    let handle = Handle::current();
    let reading = handle.clone();
    thread::spawn(move || {
        let mut chunk = vec![0; 1 << 14];
        let first = synced(&mut stdout);
        if let Ok(Some(first)) = &first
            && reading.block_on(to.write_all(first)).is_ok()
        {
            while let Ok(n @ 1..) = stdout.read(&mut chunk) {
                if reading.block_on(to.write_all(&chunk[..n])).is_err() {
                    break;
                }
            }
        }
        // Ended once what it said last on its standard error is kept -- unless something it
        // left behind holds its standard error open.
        let _ = errors.recv_timeout(Duration::from_secs(1));
        if let Err(why) = first {
            *lock(&failed) = why;
        }
        let _ = reading.block_on(to.shutdown());
    });
    thread::spawn(move || {
        if let Some(first) = first
            && stdin
                .write_all(first.as_bytes())
                .and_then(|()| stdin.flush())
                .is_err()
        {
            return;
        }
        let mut chunk = vec![0; 1 << 14];
        while let Ok(n @ 1..) = handle.block_on(from.read(&mut chunk)) {
            if stdin
                .write_all(&chunk[..n])
                .and_then(|()| stdin.flush())
                .is_err()
            {
                break;
            }
        }
        // Its end of input: `hmz connector stdio` exits on it.
    });
    Ok(Box::new(ours))
}

/// `command` with its standard streams piped, as a carrier's process is started.
fn piped(command: &mut Command) -> &mut Command {
    command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
}

/// What `"$SHELL" -lc` runs, through `sh` whatever that shell is, for `unix` and, on macOS,
/// `tcp` and `p2p`: the `hmz` its first argument names, or else,
/// where that is empty, the one on the `PATH` it gives, `$HOME/.local/bin` added where it lacks
/// it, connecting with the arguments after it.
#[cfg(unix)]
const LOCALLY: &str = r#"case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$PATH:$HOME/.local/bin"; export PATH ;; esac; h=${1:-hmz}; shift; exec "$h" connector stdio "$@""#;

/// `"$SHELL" -lc` running [`LOCALLY`] with the `hmz` named, where one is, and `--route
/// <route>` where a route is given, `/bin/sh` standing for `$SHELL` where it is not set, in the
/// environment given, from `home`.
#[cfg(unix)]
pub fn local(
    env: &crate::shell_env::Env,
    named: Option<&std::path::Path>,
    route: Option<&str>,
) -> Command {
    let shell = env
        .get(std::ffi::OsStr::new("SHELL"))
        .filter(|shell| !shell.is_empty())
        .cloned()
        .unwrap_or_else(|| "/bin/sh".into());
    let mut command = Command::new(shell);
    command
        .arg("-lc")
        .arg(locally(named, route))
        .env_clear()
        .envs(env)
        .current_dir(crate::shell_env::home(env));
    piped(&mut command);
    command
}

/// What the login shell runs: [`LOCALLY`], handed the `hmz` named, empty where none is, and
/// `--route <route>` where a route is given.
#[cfg(unix)]
fn locally(named: Option<&std::path::Path>, route: Option<&str>) -> String {
    let named = named.map_or_else(String::new, |named| named.to_string_lossy().into_owned());
    let mut line = format!("exec /bin/sh -c {} sh {}", quoted(LOCALLY), quoted(&named));
    if let Some(route) = route {
        line.push_str(&format!(" --route {}", quoted(route)));
    }
    line
}

/// What WSL runs for `wsl` and, on Windows, `tcp` and `p2p`: says its pid on its standard
/// error, then becomes, through a login shell, the `hmz` its first argument names, or else,
/// where that is empty, the one it finds with `$HOME/.local/bin` put in front of its `PATH`,
/// connecting with the arguments after it.
#[cfg(windows)]
const IN_WSL: &str = r#"echo $$ >&2; exec "${SHELL:-/bin/sh}" -lc "exec /bin/sh -c 'PATH=\"\$HOME/.local/bin:\$PATH\"; export PATH; h=\${1:-hmz}; shift; exec \"\$h\" connector stdio \"\$@\"' sh \"\$@\"" sh "$@""#;

/// `wsl.exe [-d <distro>] --exec /bin/sh -c … sh <hmz> [--route <route>]`, with `hmz`, a path
/// in WSL, where one is given, and empty where not.
#[cfg(windows)]
pub fn wsl(distro: Option<&str>, hmz: Option<&str>, route: Option<&str>) -> Command {
    let mut command = crate::wsl::command_in(distro, "/bin/sh", None);
    command.args(["-c", IN_WSL, "sh", hmz.unwrap_or_default()]);
    if let Some(route) = route {
        command.args(["--route", route]);
    }
    piped(&mut command);
    command
}

/// What every command run over ssh is run with: where `uv tool` and astral's installer put
/// what they install, which a shell that is not a login one may not have on its `PATH`.
const THERE: &str = r#"export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; "#;

/// Asked of the host before anything is started there: the version of its `hmz`, and whether
/// its daemon is running, as `hmz` itself asks it.
const PROBE: &str = r#"echo "hmz: $(hmz --version 2>/dev/null | sed -n 's/^hmz //p' | tail -n 1)"
echo "connect: $(hmz connector stdio --help >/dev/null 2>&1 && echo yes || echo no)"
daemon=none
u=$(id -u)
set --
case ${XDG_RUNTIME_DIR:-} in /*) set -- "$XDG_RUNTIME_DIR/hmz" ;; esac
for under in "$TMPDIR" "$TEMP" "$TMP" "$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)" \
    /tmp /var/tmp; do
  [ -n "$under" ] && set -- "$@" "${under%/}/hmz-$u" "${under%/}/humanize-$u"
done
for dir in "$@"; do
  record="$dir/daemon.json"
  [ -e "$record" ] || continue
  if [ ! -r "$record" ]; then daemon=unknown; continue; fi
  pid=$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$record" | head -n 1)
  if [ -z "$pid" ]; then daemon=unknown
  elif kill -0 "$pid" 2>/dev/null || ps -p "$pid" >/dev/null 2>&1; then
    daemon=running; break
  fi
done
echo "daemon: $daemon"
"#;

/// The uv fetched where the host has none: the one `hmz` itself pins.
const UV: &str = "0.13.17";

/// What follows every install: the programs that release runs are fetched there, since opening a
/// route has not the time to. Failing to is no failure of the install: a release older than this
/// knows no `--programs`, and the first use of the daemon tries again.
const PROGRAMS: &str = " && { hmz update --programs || :; }";

/// What follows that of a release the app did not pick: one with no `hmz connector stdio` is
/// removed again, and said to be too old.
const CHECKED: &str = " && { hmz connector stdio --help >/dev/null 2>&1 || \
    { uv tool uninstall hmz >/dev/null 2>&1; \
    echo 'The latest release of hmz is too old to be reached: it has no daemon command.'; \
    exit 1; }; }";

/// Installs `hmz` of a version, or of the release uv picks where none is given, fetching uv
/// first where there is none.
fn installing(version: Option<&str>) -> String {
    let hmz = version.map_or("hmz".to_owned(), |version| format!("hmz=={version}"));
    let checked = if version.is_some() { "" } else { CHECKED };
    format!(
        "export UV_NO_MODIFY_PATH=1; \
         if ! command -v uv >/dev/null 2>&1; then \
         echo 'Getting uv {UV}'; \
         if command -v curl >/dev/null 2>&1; \
         then curl -LsSf https://astral.sh/uv/{UV}/install.sh | sh; \
         else wget -qO- https://astral.sh/uv/{UV}/install.sh | sh; fi; \
         command -v uv >/dev/null 2>&1 || exit 1; fi; \
         uv tool install --force --python '>=3.13' '{hmz}'{PROGRAMS}{checked}"
    )
}

/// Connects, for as long as the ssh holding its standard input lives.
const CONNECT: &str = "exec hmz connector stdio";

/// How long asking the host may take.
const PROBING: Duration = Duration::from_secs(30);

/// How long installing `hmz` there may take.
const INSTALLING: Duration = Duration::from_secs(900);

/// `ssh` reaching the route's host, asking nothing of anybody, running `script` there with
/// `sh`. On Windows it is WSL's `ssh`, run through `wsl.exe`: the hosts the page offers and
/// the identity files it imports are those of Local's ssh config, which is WSL's, and Windows' own
/// `ssh` reads another.
/// Killing that `wsl.exe` hangs up the `ssh` it runs, which ends on it.
pub fn ssh(route: &Ssh, script: &str) -> Command {
    #[cfg(not(windows))]
    let mut command = Command::new("ssh");
    #[cfg(windows)]
    let mut command = crate::wsl::command("ssh", None);
    // First, so that no option given after takes it back: ssh keeps the first of each.
    command.args(["-T", "-o", "BatchMode=yes"]);
    if let Some(port) = route.port {
        command.arg("-p").arg(port.to_string());
    }
    if let Some(identity) = &route.identity {
        command.arg("-i").arg(identity);
    }
    if let Some(jump) = &route.jump {
        command.arg("-J").arg(jump);
    }
    for option in &route.options {
        command.arg("-o").arg(option);
    }
    command.args(["-o", "ConnectTimeout=20", "--"]);
    command.arg(match &route.user {
        Some(user) => format!("{user}@{}", route.host),
        None => route.host.clone(),
    });
    command.arg(format!("sh -c {}", quoted(&format!("{THERE}{script}"))));
    command
}

/// `text` in single quotes, as a shell reads it back.
fn quoted(text: &str) -> String {
    format!("'{}'", text.replace('\'', r"'\''"))
}

/// Runs a command to its end, telling each line it says on its standard output or error --
/// `ssh`'s own, and what the host's says -- within `limit`, failing with `late` beyond it.
fn ran(
    kids: &Kids,
    command: &mut Command,
    limit: Duration,
    late: &str,
    each: &dyn Fn(&str),
) -> Result<(bool, Vec<String>), String> {
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let kid = kids.spawn(command)?;
    let (Some(stdout), Some(stderr)) = (kid.take_stdout(), kid.take_stderr()) else {
        return Err("the process could not be read".into());
    };
    let (heard, hear) = mpsc::channel();
    let heard_too = heard.clone();
    thread::spawn(move || lines(stdout, &heard));
    thread::spawn(move || lines(stderr, &heard_too));
    let began = Instant::now();
    let mut lines = Vec::new();
    loop {
        let left = limit.saturating_sub(began.elapsed());
        match hear.recv_timeout(left) {
            Ok(line) => {
                each(&line);
                lines.push(line);
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                child::ended(&kid);
                return Err(late.to_owned());
            }
        }
    }
    let ok = kid.wait().is_ok_and(|status| status.success());
    Ok((ok, lines))
}

/// Each line `out` says, sent on until it ends.
fn lines(out: impl Read, heard: &mpsc::Sender<String>) {
    for line in BufReader::new(out).lines().map_while(Result::ok) {
        if heard.send(line).is_err() {
            break;
        }
    }
}

/// What the probe found: the version of `hmz` there, empty where none, whether it has `hmz
/// connector stdio`, and whether its daemon is `none`, `running` or `unknown`; `name` is the route, said where the host is silent
/// beyond [`PROBING`].
fn probed(kids: &Kids, route: &Ssh, name: &str) -> Result<(String, bool, String), String> {
    let late = format!("{name} did not open within {} seconds.", PROBING.as_secs());
    let (ok, lines) = ran(kids, &mut ssh(route, PROBE), PROBING, &late, &|_| {})?;
    let field = |key: &str| {
        lines.iter().find_map(|line| {
            let (k, v) = line.split_once(':')?;
            (k == key).then(|| v.trim().to_owned())
        })
    };
    match (ok, field("hmz"), field("daemon")) {
        (true, Some(hmz), Some(daemon)) => {
            Ok((hmz, field("connect").as_deref() == Some("yes"), daemon))
        }
        _ => Err(last(&lines, &format!("{} did not answer.", route.host))),
    }
}

/// The last line said that is not blank, or `otherwise`.
fn last(lines: &[String], otherwise: &str) -> String {
    lines
        .iter()
        .rev()
        .map(|line| line.trim())
        .find(|line| !line.is_empty())
        .unwrap_or(otherwise)
        .to_owned()
}

/// What is done about the `hmz` found on a host before connecting there.
#[derive(Debug, PartialEq)]
enum Found {
    /// None is there: the user is asked.
    Ask,
    /// The one there is used.
    Use,
    /// The one there would be used, and has no `hmz connector stdio`.
    Old,
    /// The one there is used, and not replaced, for what is said.
    Keep(String),
    /// The app's own release replaces the one there.
    Install,
}

/// What installing `hmz` there has done where the probe found `hmz` `there`, empty where
/// none, having `hmz connector stdio` or not, and its daemon `none`, `running` or `unknown`,
/// for an app wanting `wanted`.
fn found(wanted: Option<&str>, there: &str, connects: bool, daemon: &str) -> Found {
    let used = if connects { Found::Use } else { Found::Old };
    match wanted {
        _ if there.is_empty() => Found::Ask,
        // A development build replaces nothing, and uses what is there.
        None => used,
        Some(wanted) if wanted == there => used,
        Some(wanted) if daemon == "running" => Found::Keep(format!(
            "hmz {there} there holds running epics; hmz {wanted} waits"
        )),
        Some(_) if daemon != "none" => Found::Keep(format!(
            "Whether hmz {there} there runs epics is unknown; not replaced"
        )),
        Some(_) => Found::Install,
    }
}

/// Installs `hmz` on the route's host, of the version `wanted` or, for a development build,
/// of the release uv picks, and sees that it answers.
fn installed(
    kids: &Kids,
    route: &Ssh,
    name: &str,
    wanted: Option<&str>,
    say: &dyn Fn(&'static str, &str),
) -> Result<(), String> {
    let hmz = wanted.map_or("hmz".to_owned(), |wanted| format!("hmz {wanted}"));
    say("installing", &hmz);
    let tell = |line: &str| {
        if !line.trim().is_empty() {
            say("installing", line.trim());
        }
    };
    let script = installing(wanted);
    let late = format!(
        "{hmz} was not installed within {} seconds.",
        INSTALLING.as_secs()
    );
    let (ok, lines) = ran(kids, &mut ssh(route, &script), INSTALLING, &late, &tell)?;
    if !ok {
        let why = last(&lines, &format!("{hmz} could not be installed."));
        let unpublished = wanted.and_then(|wanted| super::unpublished(wanted, &lines.join(" ")));
        return Err(match unpublished {
            Some(wait) => format!("{wait} {why}"),
            None => why,
        });
    }
    let (there, _, _) = probed(kids, route, name)?;
    match wanted {
        Some(wanted) if there != wanted => Err(format!(
            "hmz {wanted} was installed, and hmz {there} answers."
        )),
        None if there.is_empty() => Err("hmz could not be installed.".into()),
        _ => Ok(()),
    }
}

/// Finds the `hmz` on the route's host and installs the app's own there where it must, asking
/// first where none is there, then starts `hmz connector
/// stdio` there. `wanted` is the app's version as PyPI has it, None for a development build;
/// `name` is the route as written; `say` is told the state and what was said last; `asked`,
/// called once the state is `asking`, waits for the user's answer, true to install.
pub fn reach_ssh(
    kids: &Kids,
    route: &Ssh,
    name: &str,
    wanted: Option<&str>,
    say: &dyn Fn(&'static str, &str),
    asked: &dyn Fn() -> bool,
) -> Result<Arc<Child>, String> {
    let host = &route.host;
    say("connecting", &format!("ssh {host}"));
    let (there, connects, daemon) = probed(kids, route, name)?;
    match found(wanted, &there, connects, &daemon) {
        Found::Ask => {
            let none = format!("hmz is not installed on {host}.");
            say("asking", &none);
            if !asked() {
                return Err(none);
            }
            installed(kids, route, name, wanted, say)?;
        }
        Found::Use => {}
        Found::Old => {
            return Err(format!(
                "hmz {there} on {host} is too old to be reached: it has no daemon command."
            ));
        }
        Found::Keep(why) => say("connecting", &why),
        Found::Install => installed(kids, route, name, wanted, say)?,
    }
    let mut connect = ssh(route, CONNECT);
    kids.spawn(piped(&mut connect))
}
