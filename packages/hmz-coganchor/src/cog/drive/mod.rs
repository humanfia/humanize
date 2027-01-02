//! `--native`: the CLI installed on the target runs, and this side carries its streams. Port
//! of `drive` and its helpers in `hmz.coganchor.anchor` (lines 885-1692). [Unit 13]
//!
//! Nothing runs here: the CLI is started on the target, in the target's own copy of the
//! workspace, and this process is a pipe. Three things do not ride along on their own, and
//! each is answered here, in this order:
//!
//! 1. The environment is composed on the target, so what a provider hushes is taken off there
//!    with `env -u`, and what moves a home is set there with `env NAME=VALUE` ([`wrapping`]).
//!    Only names and paths go on that line; the account itself is the environment the CLI is
//!    given, which is no command line.
//! 2. Credentials go into a directory of the turn's own that only the target's user may enter
//!    (`0700`), in the target's machine directory, which no other fence there reaches,
//!    a file at a time through the command writing it, their contents on its stdin; they are
//!    named to the CLI by variable, and taken away whatever happens. A sign-in that refreshes
//!    itself is lent to one turn at a time and its refreshed copy is written back over the
//!    original first.
//! 3. The flow's skills go into the virtual home the CLI is started in, never the workspace.
//!
//! Before any of that the CLI is looked for: a turn that cannot run leaves nothing behind it,
//! and exits 127 with the line that installs it.

mod local;
mod remote;
mod scripts;
#[cfg(test)]
mod tests;
mod untar;

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::ffi::OsString;
use std::os::fd::OwnedFd;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex};
use std::time::{Duration, Instant};

use nix::unistd::{UnlinkatFlags, unlinkat};
use serde_json::Value;
use tracing::{info, warn};

use crate::beneath::Root;
use crate::client::RemoteClient;
use crate::cog::config::AnchorConfig;
use crate::cog::lending;
use crate::fence::Fence;
use crate::fence::judged::Judged;
use crate::proto::{Meta, RemoteError, hello_fences, json};

use local::{AT_MOST, Carried, Source, join, joined, normpath};
pub use remote::Signals;
pub(crate) use remote::{Feed, SETTLING};
use remote::{Interrupted, Io, Remote, Watched, drives, exchanged, ran};
use scripts::{BACK, FIND_PROGRAM, PACK, PATH_OF, READ_BACK, SCRIPT, SIMPLE_PATH_OF, SWEEP, Spec};
use scripts::{WRITE_PRIVATELY, WRITE_WHOLE, sh};

/// How long the end of a turn may spend bringing back what it wrote in a projected directory
/// (`_BRINGING`).
const BRINGING: Duration = Duration::from_secs(30);

/// How long probing the target's login shell for `PATH` may take before falling back.
const PATH_PROBE_TIMEOUT: Duration = Duration::from_secs(5);

/// How long a successful target `PATH` probe is cached in the shared cog process.
const PATH_CACHE_TTL: Duration = Duration::from_secs(60);

/// Upper bound on cached target `PATH` probes.
const PATH_CACHE_MAX: usize = 256;

/// System directories appended when the target's login or inherited `PATH` omits them.
const FALLBACK_PATHS: [&str; 4] = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"];

/// Resolved components of a target's own `PATH` and `HOME`.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct TargetPath {
    pub inherited: String,
    pub login: String,
    pub home: String,
}

/// Bounded short-TTL cache of successful target `PATH` probes, keyed by target spelling.
#[derive(Default)]
pub(super) struct PathCache {
    entries: Mutex<HashMap<String, (Instant, TargetPath)>>,
}

impl PathCache {
    fn get(&self, key: &str, ttl: Duration) -> Option<TargetPath> {
        let guard = self
            .entries
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        guard
            .get(key)
            .filter(|(seen, _)| seen.elapsed() < ttl)
            .map(|(_, value)| value.clone())
    }

    fn insert(&self, key: String, value: TargetPath, ttl: Duration) {
        let mut guard = self
            .entries
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        guard.retain(|_, (seen, _)| seen.elapsed() < ttl);
        if guard.len() >= PATH_CACHE_MAX {
            guard.clear();
        }
        guard.insert(key, (Instant::now(), value));
    }
}

static SHARED_PATH_CACHE: LazyLock<PathCache> = LazyLock::new(PathCache::default);

/// What `~` is said as in what the target is told of a fence (`abroad.HOME`).
const TILDE: &str = "~/";

/// The CLI a native turn was to run is not on the target (`NotInstalled`): the one failure
/// that means *install this there*, and so the one answered with 127.
#[derive(Debug, thiserror::Error)]
#[error("{0}")]
struct NotInstalled(String);

/// Runs `command` natively on the target `client` reaches, its streams `stdio` (standard
/// input, output and error), on top of the target's own environment `env`, the turn's
/// `signals` sent on to it, and what fenced it there told to `started`; returns its status
/// (127 where it is not installed there, having said so; 130 where it was given up on).
pub fn drive(
    config: &AnchorConfig,
    command: &[OsString],
    client: &RemoteClient,
    stdio: [std::os::fd::RawFd; 3],
    env: &[(OsString, OsString)],
    signals: &Signals,
    started: Option<&crate::fence::seat::Started>,
) -> anyhow::Result<i32> {
    let started_in = settled(config, command)?;
    // A sign-in that refreshes itself is held for the whole turn before anything is reached:
    // one copy of it out at a time, and that copy brought back over the original at the end.
    let refreshing = refreshing(&config.projects, here(config.fence.as_ref()).as_ref())?;
    let _held = if refreshing.is_empty() {
        None
    } else {
        Some(lending::lent(
            &refreshing.iter().cloned().collect::<Vec<_>>(),
            true,
        )?)
    };
    let copied = |fd: std::os::fd::RawFd| -> std::io::Result<std::fs::File> {
        // SAFETY: the descriptor is the caller's, open for the turn's length; it is copied.
        let borrowed = unsafe { std::os::fd::BorrowedFd::borrow_raw(fd) };
        Ok(std::fs::File::from(borrowed.try_clone_to_owned()?))
    };
    let (mut stdout, mut stderr) = (copied(stdio[1])?, copied(stdio[2])?);
    let mut io = Io {
        stdin: stdio[0],
        stdout: &mut stdout,
        stderr: &mut stderr,
    };
    driven(
        &Watched {
            remote: client,
            signals,
            started,
        },
        config,
        command,
        &started_in,
        &config.target.describe(),
        &refreshing,
        environ(env),
        &home(),
        &mut io,
        Some(&SHARED_PATH_CACHE),
    )
}

/// Where the CLI starts, having checked there is a CLI and that it starts in the workspace.
fn settled(config: &AnchorConfig, command: &[OsString]) -> anyhow::Result<String> {
    if command.is_empty() {
        anyhow::bail!("no agent given");
    }
    let workspace = &config.workspace;
    let started_in = config.chdir.clone().unwrap_or_else(|| workspace.clone());
    if started_in != *workspace && !started_in.starts_with(&format!("{workspace}/")) {
        anyhow::bail!("{started_in} is not inside {workspace}");
    }
    Ok(started_in)
}

/// The turn's environment, which the CLI runs with on top of the target's own.
fn environ(env: &[(OsString, OsString)]) -> Meta {
    env.iter()
        .map(|(name, value)| (json::from_os(name), Value::from(json::from_os(value))))
        .collect()
}

/// This machine's home, as `os.path.expanduser("~")` finds it.
fn home() -> String {
    match std::env::var_os("HOME") {
        Some(home) if home.is_empty() => "/".into(),
        Some(home) => json::from_os(&home),
        None => nix::unistd::User::from_uid(nix::unistd::getuid())
            .ok()
            .flatten()
            .map_or_else(|| "/".into(), |user| json::from_os(user.dir.as_os_str())),
    }
}

/// A sign-in that refreshes itself, as it was put on the target for one turn (`_Lent`).
#[derive(Debug)]
struct Lent {
    /// The file on this machine it is a copy of, as its account's directory names it.
    here: PathBuf,
    /// The directory it was read in, held since: where the copy is written back, through no
    /// link.
    dir: OwnedFd,
    /// Its name there.
    name: OsString,
    /// Where the copy is on the target.
    there: String,
    /// What the copy held as it was sent, which the original must still hold for the copy to
    /// be brought back over it.
    sent: Vec<u8>,
}

/// What a turn put on the target and here, for the end of it to take away again.
#[derive(Default)]
struct Left {
    lent: Vec<Lent>,
    session: String,
    /// Where each projected variable landed, in the order projected.
    projected: Vec<(String, String)>,
    /// The file here naming where they landed, for the turn's `--tell`: the directory it was
    /// written in, held since, and its name there.
    told: Option<(Root, OsString)>,
    /// What the target is told to hold the CLI to ([`fenced`]), or `None` for nothing: what
    /// each command run there on what the CLI may change is held to as well, less the ports
    /// the CLI may listen on ([`helping`]), so that none reaches past what the CLI itself may.
    fence: Option<Meta>,
    /// What the CLI's virtual home linked to the user's own, as [`SCRIPT`] said it: a target a
    /// line, its bytes as they were said, which [`BACK`] is told on its standard input.
    linked: Vec<u8>,
    /// What the target found the CLI's command to be ([`installed`]), whose program what runs
    /// there on what the CLI may change keeps to reading as the CLI's fence does ([`helping`]).
    program: String,
}

/// The turn, against a connection, then everything it left taken away whatever became of it
/// (the `try`/`finally` of `drive`).
#[allow(clippy::too_many_arguments)]
fn driven(
    remote: &dyn Remote,
    config: &AnchorConfig,
    command: &[OsString],
    started_in: &str,
    whence: &str,
    refreshing: &BTreeSet<PathBuf>,
    environ: Meta,
    home: &str,
    io: &mut Io<'_>,
    cache: Option<&PathCache>,
) -> anyhow::Result<i32> {
    let mut left = Left::default();
    let ran = turn(
        remote, config, command, started_in, whence, refreshing, environ, home, io, &mut left,
        cache,
    );
    // Inside the channel rather than beside it: what this takes off the target is taken off
    // through it. And a refreshed sign-in is read back before the copy it is in is taken away.
    // Each held to the CLI's fence: what it reads and writes is what the CLI could change.
    let helping = helping(left.fence.as_ref(), &left.program);
    let fence = helping.as_ref();
    brought_back(remote, &left.lent, &config.workspace, fence);
    brought_home(
        remote,
        &config.brings,
        &left.projected,
        &config.workspace,
        fence,
    );
    if !left.session.is_empty()
        && let Some(virtual_home) = &config.home
    {
        written_back(
            remote,
            &left.session,
            virtual_home,
            &config.workspace,
            &left.linked,
            fence,
        );
    }
    if let Some((told, whose)) = &left.told {
        let _ = unlinkat(told.fd(), whose.as_os_str(), UnlinkatFlags::NoRemoveDir);
    }
    swept(remote, &left.session, &config.workspace);
    match ran {
        Err(why) if why.is::<NotInstalled>() => {
            // On the turn's own standard error, where whoever ran it reads what to install.
            let _ = writeln!(io.stderr, "hmz: {why}");
            let _ = io.stderr.flush();
            Ok(crate::exit::NOT_INSTALLED)
        }
        Err(why) if why.is::<Interrupted>() => Ok(crate::exit::INTERRUPTED),
        other => other,
    }
}

/// Everything up to and including the CLI's run, noting in `left` what it put anywhere.
#[allow(clippy::too_many_arguments)]
fn turn(
    remote: &dyn Remote,
    config: &AnchorConfig,
    command: &[OsString],
    started_in: &str,
    whence: &str,
    refreshing: &BTreeSet<PathBuf>,
    environ: Meta,
    home: &str,
    io: &mut Io<'_>,
    left: &mut Left,
    cache: Option<&PathCache>,
) -> anyhow::Result<i32> {
    let mut environ = environ;
    let workspace = &config.workspace;
    // What is carried from here is judged by the CLI's fence as it holds here.
    let judged = here(config.fence.as_ref());
    remote.start()?;
    if remote.interrupts() > 0 {
        return Err(Interrupted.into());
    }
    let target_path = probe_target_path(remote, workspace, whence, cache, PATH_CACHE_TTL)?;
    let search_path = merge_paths(&config.paths, &config.target_paths, &target_path);
    let program = installed(
        remote,
        &json::from_os(&command[0]),
        &search_path,
        workspace,
        config,
        whence,
    )?;
    left.program.clone_from(&program);
    let mut said = BTreeMap::from([
        ("HUMANIZE".to_owned(), env!("CARGO_PKG_VERSION").to_owned()),
        ("HUMANIZE_TARGET".to_owned(), whence.to_owned()),
        // Agents surface this to the model; being explicit beats it guessing.
        ("HUMANIZE_WORKSPACE".to_owned(), workspace.clone()),
    ]);
    left.fence = fenced(remote, config.fence.as_ref(), home)?;
    if !config.projects.is_empty() || config.home.is_some() {
        left.session = session(remote, workspace)?;
        // The turn's own directory: the CLI may write it, and so may what is held to its fence.
        if let Some(Value::Array(write)) =
            left.fence.as_mut().and_then(|told| told.get_mut("write"))
        {
            write.push(Value::from(left.session.clone()));
        }
    }
    if !config.projects.is_empty() {
        // Noted only once every one has landed, as the Python's `projected` is: a turn that
        // failed half way brings nothing home.
        left.projected = projected(
            remote,
            &config.projects,
            judged.as_ref(),
            &left.session,
            workspace,
            refreshing,
            &mut left.lent,
        )?;
        said.extend(left.projected.iter().cloned());
        if !config.tell.is_empty() {
            // Nobody told is a session copied as the turn ends rather than as it goes.
            let whose = OsString::from(hex::encode(rand::random::<[u8; 16]>()));
            let lines: String = left
                .projected
                .iter()
                .map(|(name, landed)| format!("{name}={landed}\n"))
                .collect();
            if let Ok(told) = Root::reach(Path::new(&config.tell))
                && local::writes(told.fd(), &whose, lines.as_bytes(), None).is_ok()
            {
                left.told = Some((told, whose));
            }
        }
    }
    if let Some(virtual_home) = &config.home {
        let spec = Spec::of(virtual_home)?;
        said.extend(homed(
            remote,
            &spec,
            &left.session,
            workspace,
            &left.projected,
            judged.as_ref(),
            helping(left.fence.as_ref(), &left.program).as_ref(),
            &mut left.linked,
        )?);
    }
    let mut paths = config.paths.clone();
    // The turn's callbacks, carried back from its directory there by a relay of its own; in
    // its environment rather than on its command line, where the token would be anybody's.
    let relay = match &config.relayed {
        Some(relayed) => {
            let relay = Relay::started(remote, relayed, workspace)?;
            environ.insert(
                crate::cog::callbacks::VARIABLE.into(),
                Value::from(format!(
                    "{}:{}/{}",
                    relayed.callbacks.token(),
                    relay.dir,
                    crate::cog::callbacks::SOCKET
                )),
            );
            if let Some(variable) = &relayed.preload {
                let before = environ.get(variable).and_then(Value::as_str).unwrap_or("");
                let after = crate::cog::callbacks::preloading(Path::new(&relay.dir), before);
                environ.insert(variable.clone(), Value::from(after));
            }
            paths.insert(0, relay.dir.clone());
            Some(relay)
        }
        None => None,
    };
    // The turn's directory there, its socket among what it holds, and what the directory's
    // `coganchor` links to, which the CLI runs inside its fence: read, and nothing more. The
    // CLI's alone: what runs on the target once the CLI is done needs none of it, and the relay
    // takes its directory away as the turn's command ends ([`helping`]).
    let relaying = relay.as_ref().map_or_else(Vec::new, |relay| {
        vec![
            serde_json::json!([relay.dir, "read"]),
            serde_json::json!([relay.exe, "read"]),
        ]
    });
    if let Some(Value::Array(rules)) = left.fence.as_mut().and_then(|told| told.get_mut("rules")) {
        for dir in &config.target_paths {
            if let Some(expanded) = expand_target_dir(dir, &target_path.home) {
                rules.push(serde_json::json!([expanded, "read"]));
            }
        }
    }
    said.insert(
        "PATH".into(),
        merge_paths(&paths, &config.target_paths, &target_path),
    );
    if !config.paths.is_empty()
        && let Some(Value::Array(write)) =
            left.fence.as_mut().and_then(|told| told.get_mut("write"))
    {
        write.extend(config.paths.iter().cloned().map(Value::from));
    }
    info!("driving {program} on {whence}");
    let mut argv = wrapping(&config.hushes, &said);
    argv.push(program);
    argv.extend(command[1..].iter().map(|word| json::from_os(word)));
    // The socket its relay allocated, which the fence there lets the CLI connect to.
    let callback = relay
        .as_ref()
        .map(|relay| format!("{}/{}", relay.dir, crate::cog::callbacks::SOCKET));
    let mut fence = left.fence.clone();
    if let Some(Value::Array(rules)) = fence.as_mut().and_then(|told| told.get_mut("rules")) {
        rules.extend(relaying);
    }
    drives(
        remote,
        &argv,
        started_in,
        environ,
        fence.as_ref(),
        callback,
        io,
    )
}

/// The fence what is run on the target on what the CLI may change is held to: the CLI's own,
/// as far as it is drawn, but for the ports the CLI may listen on, which none of them does and
/// which, held there by another program, would keep it from starting; and never with its
/// relay's directory, which only the CLI is given ([`turn`]). With the program the target found
/// the CLI to be (`cli`), which the target keeps to reading for it as for the CLI, and the
/// links on the way to it.
fn helping(fence: Option<&Meta>, cli: &str) -> Option<Meta> {
    fence.map(|told| {
        let mut held = told.clone();
        held.remove("listen");
        if !cli.is_empty() {
            held.insert("cli".into(), Value::from(cli));
        }
        held
    })
}

/// A native turn's relay on the target (`coganchor internal relay`), carrying the callbacks
/// made there to what serves them here until it is dropped ([`crate::cog::relay`]).
struct Relay {
    /// The turn's directory there.
    dir: String,
    /// The `coganchor` there it runs as, which the directory's links to.
    exe: String,
    feed: std::sync::Arc<dyn Feed>,
}

impl Relay {
    /// Starts the relay with the `coganchor` serving the anchor there, and waits for it to say
    /// where the turn's directory is.
    fn started(
        remote: &dyn Remote,
        relayed: &crate::cog::config::Relayed,
        workspace: &str,
    ) -> anyhow::Result<Relay> {
        let exe = remote
            .info()
            .get("exe")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_owned();
        if exe.is_empty() {
            anyhow::bail!("the target cannot say where its coganchor is, to carry callbacks");
        }
        let mut argv = vec![exe.clone(), "internal".into(), "relay".into()];
        for name in &relayed.clis {
            argv.push(format!("--cli={name}"));
        }
        if let Some(variable) = &relayed.preload {
            argv.push(format!("--preload={variable}"));
        }
        let running = remote.exec(remote::request(&argv, workspace, Meta::new(), None))?;
        let Some(begun) = crate::cog::relay::begun(&running.events) else {
            anyhow::bail!("the target's relay of the turn's callbacks ended before it began");
        };
        let feed = std::sync::Arc::clone(&running.feed);
        let callbacks = relayed.callbacks.clone();
        std::thread::Builder::new()
            .name("hmz-relay".into())
            .spawn(move || {
                crate::cog::relay::spliced(running.events, begun.rest, running.feed, &callbacks);
            })?;
        Ok(Relay {
            dir: begun.dir,
            exe,
            feed,
        })
    }
}

impl Drop for Relay {
    fn drop(&mut self) {
        // The end of its input is the relay's end: it takes the directory away and exits.
        let _ = self.feed.end();
    }
}

/// Parses `PATH_OF` / `SIMPLE_PATH_OF` output into inherited `PATH`, login `PATH`, and `HOME`.
pub(super) fn parse_target_path(output: &str) -> TargetPath {
    let mut parsed = TargetPath::default();
    let mut structured = false;
    for line in output.lines() {
        if let Some(val) = line.strip_prefix("inherited=") {
            if !structured || parsed.inherited.is_empty() {
                parsed.inherited = val.trim_end_matches('\r').to_owned();
            }
            structured = true;
        } else if let Some(val) = line.strip_prefix("login=") {
            if parsed.login.is_empty() {
                parsed.login = val.trim_end_matches('\r').to_owned();
            }
            structured = true;
        } else if let Some(val) = line.strip_prefix("home=") {
            if parsed.home.is_empty() {
                parsed.home = val.trim_end_matches('\r').to_owned();
            }
            structured = true;
        }
    }
    if !structured {
        parsed.inherited = output.trim().to_owned();
    }
    parsed
}

/// Expands a leading `~` or `~/` against the target's `HOME` when known.
pub(super) fn expand_target_dir(dir: &str, home: &str) -> Option<String> {
    if dir == "~" {
        return home.starts_with('/').then(|| home.to_owned());
    }
    if let Some(rest) = dir.strip_prefix("~/") {
        return home
            .starts_with('/')
            .then(|| format!("{}/{rest}", home.trim_end_matches('/')));
    }
    dir.starts_with('/').then(|| dir.to_owned())
}

/// Composes the effective `PATH` for a native turn:
/// 1. `front` (`--callbacks` relay dir, `--path` dirs),
/// 2. expanded `--target-path` dirs,
/// 3. inherited `PATH` entries absent from the login shell's `PATH` (preserving custom
///    container/Slurm/test environments),
/// 4. login shell `PATH` entries in their own order,
/// 5. common user (`$HOME/.local/bin`, `$HOME/.cargo/bin`) and system fallback directories.
pub(super) fn merge_paths(
    front: &[String],
    target_paths: &[String],
    target: &TargetPath,
) -> String {
    let mut seen: HashSet<String> = HashSet::new();
    let mut out: Vec<String> = Vec::new();
    let mut push = |dir: &str| {
        if dir.is_empty() || dir.contains(['\n', '\r', '\0']) {
            return;
        }
        if seen.insert(dir.to_owned()) {
            out.push(dir.to_owned());
        }
    };

    for dir in front {
        push(dir);
    }
    for dir in target_paths {
        if let Some(expanded) = expand_target_dir(dir, &target.home) {
            push(&expanded);
        }
    }

    let login_entries: Vec<&str> = target
        .login
        .split(':')
        .filter(|dir| !dir.is_empty() && !dir.contains(['\n', '\r', '\0']))
        .collect();
    let login_set: HashSet<&str> = login_entries.iter().copied().collect();

    for dir in target.inherited.split(':') {
        if !login_set.contains(dir) {
            push(dir);
        }
    }
    for dir in login_entries {
        push(dir);
    }

    if target.home.starts_with('/') {
        let base = target.home.trim_end_matches('/');
        push(&format!("{base}/.local/bin"));
        push(&format!("{base}/.cargo/bin"));
    }
    for dir in FALLBACK_PATHS {
        push(dir);
    }
    out.join(":")
}

/// Probes the target's login and inherited `PATH` (bounded, cached on success, falling back
/// to a lightweight probe on failure or timeout).
pub(super) fn probe_target_path(
    remote: &dyn Remote,
    workspace: &str,
    whence: &str,
    cache: Option<&PathCache>,
    ttl: Duration,
) -> anyhow::Result<TargetPath> {
    if let Some(cache) = cache
        && let Some(hit) = cache.get(whence, ttl)
    {
        return Ok(hit);
    }
    match exchanged(
        remote,
        &sh(PATH_OF, &[]),
        workspace,
        b"",
        PATH_PROBE_TIMEOUT,
        None,
    ) {
        Ok((0, stdout)) => {
            let parsed = parse_target_path(&String::from_utf8_lossy(&stdout));
            if let Some(cache) = cache {
                cache.insert(whence.to_owned(), parsed.clone(), ttl);
            }
            return Ok(parsed);
        }
        Err(err) if err.is::<Interrupted>() || err.is::<RemoteError>() => return Err(err),
        Ok((status, _)) => {
            warn!("login PATH probe on {whence} exited {status}; falling back to inherited PATH");
        }
        Err(err) => {
            warn!("login PATH probe on {whence} failed ({err}); falling back to inherited PATH");
        }
    }
    match exchanged(
        remote,
        &sh(SIMPLE_PATH_OF, &[]),
        workspace,
        b"",
        SETTLING,
        None,
    ) {
        Ok((0, stdout)) => Ok(parse_target_path(&String::from_utf8_lossy(&stdout))),
        Err(err) if err.is::<Interrupted>() || err.is::<RemoteError>() => Err(err),
        _ => Ok(TargetPath::default()),
    }
}

/// What the target is told to hold a native CLI to, having said it can (`_fenced`): None for
/// a session held to nothing.
fn fenced(remote: &dyn Remote, fence: Option<&Fence>, home: &str) -> anyhow::Result<Option<Meta>> {
    let Some(fence) = fence else {
        return Ok(None);
    };
    if fence.open() {
        return Ok(None);
    }
    if !hello_fences(&remote.info(), !fence.online) {
        let more = if fence.online {
            " ABI 3 and seccomp, or a bwrap that starts there"
        } else {
            " ABI 4 and seccomp, or a bwrap that starts there with a network namespace of its own"
        };
        return Err(RemoteError::new(
            libc::EPERM,
            format!("the target cannot fence the CLI: it needs Landlock{more}"),
        )
        .into());
    }
    told(fence, home).map(Some)
}

/// The CLI's fence as it holds on this machine, by which what a native turn carries from here
/// is judged ([`Source::at`]): what it writes here, the writes its rules ask for among them,
/// which the target is told apart ([`told`]) -- and the device files every drawn fence writes
/// and, where they write the home as the home, everything the user may change, as
/// [`Fence::of`] draws it here.
fn here(fence: Option<&Fence>) -> Option<Fence> {
    use crate::fence::policy::{DEVICES, users, writes_home};

    fence.map(|one| {
        let mut write: Vec<String> = one.write.iter().chain(&one.requested).cloned().collect();
        write.extend(DEVICES.iter().map(|one| (*one).to_owned()));
        // Judged without the workdir, whose writes are among `requested`: a rule there taking
        // the home back is not seen, which only counts more links as a fenced program's.
        if writes_home(&one.drawn, &[], &home()).unwrap_or(true) {
            write.extend(users());
        }
        Fence {
            write,
            ..one.clone()
        }
    })
}

/// What the target is told of a fence for a CLI that runs there (`abroad.told`, native): the
/// rules, each `[path, access]` in the order they are said, `online`, the model's `hosts`, the
/// state the CLI writes under this machine's home as `~/...`, `programs`, what of its program
/// is kept to reading under that home as `~/...` where anything is, and the ports it may
/// `listen` on where it names any.
fn told(fence: &Fence, home: &str) -> anyhow::Result<Meta> {
    if fence.drawn.is_empty() {
        anyhow::bail!("a fence drawn path by path cannot be drawn again on another machine");
    }
    let root = Judged::of(&normpath(home));
    let tilded = |paths: &[String]| -> Vec<String> {
        let all = paths.iter().map(|one| Judged::of(&normpath(one)));
        all.filter_map(|one| Some(one.beneath(&root)?.join("/")))
            .filter(|one| !one.is_empty())
            .map(|one| format!("{TILDE}{one}"))
            .collect()
    };
    let mut said = Meta::new();
    said.insert("rules".into(), serde_json::json!(fence.drawn));
    said.insert("online".into(), Value::from(fence.online));
    said.insert("hosts".into(), Value::from(fence.hosts.clone()));
    said.insert("write".into(), Value::from(tilded(&fence.write)));
    said.insert("programs".into(), Value::Bool(true));
    let keep = tilded(&fence.keep);
    if !keep.is_empty() {
        said.insert("keep".into(), Value::from(keep));
    }
    if !fence.listen.is_empty() {
        said.insert("listen".into(), Value::from(fence.listen.clone()));
    }
    Ok(said)
}

/// Finds the CLI on the target before anything is put there on its behalf (`_installed`): as
/// named, then by its last component, on the target's resolved `PATH`.
fn installed(
    remote: &dyn Remote,
    named: &str,
    search_path: &str,
    workspace: &str,
    config: &AnchorConfig,
    whence: &str,
) -> anyhow::Result<String> {
    let base = named.rsplit('/').next().unwrap_or(named);
    let mut candidates = vec![named];
    if base != named {
        candidates.push(base);
    }
    for candidate in candidates {
        let (status, found) = ran(
            remote,
            &sh(FIND_PROGRAM, &[search_path, candidate]),
            workspace,
            b"",
        )?;
        if status == 0 && !found.is_empty() {
            return Ok(found);
        }
    }
    let fix = if config.installs.is_empty() {
        String::new()
    } else {
        format!("; install it there with `{}`", config.installs)
    };
    Err(NotInstalled(format!("{named} is not installed on {whence}{fix}")).into())
}

/// Makes the directory this turn keeps its credentials and home in on the target, which only
/// its owner may enter (`_session`): made by the target's own `coganchor` ([`session_here`]),
/// in the machine directory there, which every fence put up there is kept out of but for what
/// it grants there. This turn's fence alone is granted it.
fn session(remote: &dyn Remote, workspace: &str) -> anyhow::Result<String> {
    let exe = remote
        .info()
        .get("exe")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_owned();
    if exe.is_empty() {
        return Err(RemoteError::new(
            libc::EACCES,
            "the target cannot say where its coganchor is, to keep the turn's files in",
        )
        .into());
    }
    let mut argv = vec![exe];
    argv.extend(SESSION.iter().map(|word| (*word).to_owned()));
    let (status, made) = ran(remote, &argv, workspace, b"")?;
    if status != 0 || !made.starts_with('/') {
        let mut why = RemoteError::new(
            libc::EACCES,
            "could not make a private directory on the target",
        );
        if !made.is_empty() {
            why = why.with_filename(made);
        }
        return Err(why.into());
    }
    Ok(made)
}

/// `coganchor internal session`, run on a native turn's target by the turn ([`session`]):
/// makes the turn's directory there, of mode 0700 in [`road::natives`] of the machine
/// directory, held through no link and named as a virtual home is ([`homes::made_in`]), and
/// writes its path and a line feed. 0 once it is said; 1, having said why, where it cannot be
/// made.
///
/// [`road::natives`]: crate::transport::road::natives
/// [`homes::made_in`]: crate::cog::homes::made_in
pub fn session_here() -> i32 {
    use std::io::Write as _;
    use std::os::unix::ffi::OsStringExt as _;

    use crate::cog::homes;

    let made = crate::transport::road::natives().and_then(|under| {
        let held = nix::fcntl::open(&under, homes::HELD, nix::sys::stat::Mode::empty())?;
        Ok(under.join(homes::made_in(&held)?))
    });
    match made {
        Ok(made) => {
            let mut said = made.into_os_string().into_vec();
            said.push(b'\n');
            let mut out = std::io::stdout().lock();
            if out.write_all(&said).and_then(|()| out.flush()).is_ok() {
                0
            } else {
                1
            }
        }
        Err(why) => {
            eprintln!("coganchor internal session: {why}");
            1
        }
    }
}

/// What the target's own `coganchor` is told, after its path, to make a turn's directory there
/// ([`session_here`]).
const SESSION: [&str; 2] = ["internal", "session"];

/// Sets `name` to `value` in an ordered map kept as pairs, as a `dict` assignment does.
fn put(pairs: &mut Vec<(String, String)>, name: &str, value: String) {
    match pairs.iter_mut().find(|(one, _)| one == name) {
        Some(pair) => pair.1 = value,
        None => pairs.push((name.to_owned(), value)),
    }
}

/// Puts this turn's credentials on the target, one file at a time through the command that
/// writes it, the contents on its stdin and never in an argument (`_projected`). Each is read
/// from its account's directory through no link, a regular file no larger than a credential
/// and none of Humanize's stores ([`Source`]). Each sign-in that refreshes itself is noted in
/// `lent` as it lands, so it is brought back however the turn ends; answers where each
/// variable landed.
fn projected(
    remote: &dyn Remote,
    projects: &[(String, String)],
    here: Option<&Fence>,
    session: &str,
    workspace: &str,
    refreshing: &BTreeSet<PathBuf>,
    lent: &mut Vec<Lent>,
) -> anyhow::Result<Vec<(String, String)>> {
    let landed = |variable: &str| join(session, &variable.to_lowercase());
    carried(projects, here, |variable, parts, here, one| {
        let at = joined(&landed(variable), parts.iter().map(String::as_str));
        let (status, said) = ran(remote, &sh(WRITE_PRIVATELY, &[&at]), workspace, &one.said)?;
        if status != 0 {
            return Err(RemoteError::new(
                libc::EACCES,
                format!("could not put {variable} on the target: {said}"),
            )
            .with_filename(at)
            .into());
        }
        if refreshing.contains(&here) {
            lent.push(Lent {
                here,
                dir: one.dir,
                name: one.name,
                there: at,
                sent: one.said,
            });
        }
        Ok(())
    })?;
    let mut named = Vec::new();
    for (variable, _) in projects {
        put(&mut named, variable, landed(variable));
    }
    Ok(named)
}

/// The sign-ins that refresh themselves among what a turn projects (`_lending.refreshing`,
/// looking inside), each by its path, found as [`projected`] finds and reads what it carries.
fn refreshing(
    projects: &[(String, String)],
    here: Option<&Fence>,
) -> anyhow::Result<BTreeSet<PathBuf>> {
    let mut found = BTreeSet::new();
    carried(projects, here, |_, _, here, one| {
        if local::refreshes(&one.said) {
            found.insert(here);
        }
        Ok(())
    })?;
    Ok(found)
}

/// Each file `projects` carries to the target, given to `each` with its variable, its parts
/// beneath its directory and its path here, read through no link as a credential is
/// ([`Source::read`]), each directory reached as the CLI's fence here reads it (`here`); a
/// directory missing is nothing to carry. Where a directory cannot be opened or listed, leads
/// through a link a program that fence holds could have made, or a file cannot be read, the
/// turn fails ([`unread`]).
fn carried(
    projects: &[(String, String)],
    here: Option<&Fence>,
    mut each: impl FnMut(&str, &[String], PathBuf, Carried) -> anyhow::Result<()>,
) -> anyhow::Result<()> {
    for (variable, whence) in projects {
        let what = format!("{variable} for the target");
        let unsaid = |at: &Path, why: std::io::Error| unread(&what, at, &why);
        let Some(source) =
            Source::at(whence, here).map_err(|why| unsaid(Path::new(whence), why))?
        else {
            continue;
        };
        let files = source
            .files()
            .map_err(|why| unsaid(Path::new(whence), why))?;
        for parts in files {
            let here = source.path(&parts);
            let one = source
                .read(&parts, Some(AT_MOST))
                .map_err(|why| unsaid(&here, why))?;
            each(variable, &parts, here, one)?;
        }
    }
    Ok(())
}

/// The turn's failure where a file it was to carry to the target as `what` could not be read
/// here, worded as the target's failures are: why, and the file.
fn unread(what: &str, here: &Path, why: &std::io::Error) -> anyhow::Error {
    let errno = crate::fence::policy::errno_of(why).unwrap_or(libc::EACCES);
    let said = RemoteError::from_io(why, None).strerror;
    RemoteError::new(errno, format!("could not read {what}: {said}"))
        .with_filename(here.display().to_string())
        .into()
}

/// Builds the CLI's virtual home in the turn's directory on the target and writes the flow's
/// skills into it (`_homed`), noting in `linked` what the home linked to the user's own
/// ([`Left::linked`]); answers the variables to start the CLI with. Built held to `fence`, the
/// CLI's as far as it is drawn ([`helping`]): what is copied into the home from the user's,
/// which the CLI may have changed in an earlier turn, is only what the CLI may read. Each
/// skill is read here as the CLI's fence on this machine reads it (`here`): one that leads
/// through a link a program that fence holds could have made is not carried.
#[allow(clippy::too_many_arguments)]
fn homed(
    remote: &dyn Remote,
    spec: &Spec,
    session: &str,
    workspace: &str,
    projected: &[(String, String)],
    here: Option<&Fence>,
    fence: Option<&Meta>,
    linked: &mut Vec<u8>,
) -> anyhow::Result<Vec<(String, String)>> {
    let landed = join(session, &spec.variable.to_lowercase());
    let words = spec.words();
    let mut args = vec![
        landed.as_str(),
        spec.variable.as_str(),
        spec.default.as_str(),
        spec.lodges.as_str(),
    ];
    args.extend(words.iter().map(String::as_str));
    let (status, said) = exchanged(remote, &sh(SCRIPT, &args), workspace, b"", SETTLING, fence)?;
    // The user's own value of the variable, then, past a NUL, what the home linked.
    let (moved, links) = said.split_at(
        said.iter()
            .position(|byte| *byte == 0)
            .unwrap_or(said.len()),
    );
    *linked = links.get(1..).unwrap_or_default().to_vec();
    let moved = String::from_utf8_lossy(moved).trim().to_owned();
    if status != 0 {
        let held = if fence.is_some() {
            ", held to the CLI's fence"
        } else {
            ""
        };
        return Err(RemoteError::new(
            libc::EACCES,
            format!("could not build {} on the target{held}", spec.variable),
        )
        .into());
    }
    for (name, whence) in &spec.skills {
        let what = format!("the skill {name}");
        // A skill a fenced program may have put a link at, which the CLI's fence refuses
        // (`ELOOP` or `ENOTDIR`: the walk does not follow the way to it), is a turn that runs
        // without it, as one that could not be written is.
        let found = match Source::at(whence, here) {
            Err(why)
                if here.is_some()
                    && matches!(
                        crate::fence::policy::errno_of(&why),
                        Some(libc::ELOOP | libc::ENOTDIR)
                    ) =>
            {
                warn!(
                    "could not carry {whence}: {}",
                    crate::fence::policy::spelled(&why)
                );
                continue;
            }
            found => found.map_err(|why| unread(&what, Path::new(whence), &why))?,
        };
        let Some(source) = found else {
            continue;
        };
        let files = source
            .files()
            .map_err(|why| unread(&what, Path::new(whence), &why))?;
        for parts in files {
            let at = joined(
                &landed,
                [spec.lodges.as_str(), name.as_str()]
                    .into_iter()
                    .chain(parts.iter().map(String::as_str)),
            );
            // Read as a credential is, through no link and none of Humanize's stores; whole,
            // as a skill's file has no size a credential has.
            let one = source
                .read(&parts, None)
                .map_err(|why| unread(&what, &source.path(&parts), &why))?;
            // Its owner's bits alone, a script's among them: the target need not be one user's.
            let mode = format!("{:o}", one.mode & 0o700);
            let feeding = &one.said;
            let (status, said) = ran(remote, &sh(WRITE_WHOLE, &[&at, &mode]), workspace, feeding)?;
            if status != 0 {
                // A skill that could not be written is a turn that runs without it, and
                // without all of it rather than half.
                warn!("could not carry {whence} to {at}: {said}");
                let half = joined(&landed, [spec.lodges.as_str(), name.as_str()]);
                let _ = ran(remote, &sh(SWEEP, &[&half]), workspace, b"");
                break;
            }
        }
    }
    let mut told = vec![(spec.variable.clone(), landed.clone())];
    if !spec.secures.is_empty() {
        let projected_here = projected.iter().any(|(one, _)| *one == spec.variable);
        told.push((
            spec.secures.clone(),
            if projected_here { landed } else { moved },
        ));
    }
    Ok(told)
}

/// Writes what the CLI refreshed each lent sign-in to back over the original (`_brought_back`),
/// only over one still holding exactly what was sent, read there held to the CLI's `fence`.
/// Never fails: it is the way out.
fn brought_back(remote: &dyn Remote, lent: &[Lent], workspace: &str, fence: Option<&Meta>) {
    for one in lent {
        let here = one.here.display();
        let (status, now) = match exchanged(
            remote,
            &sh(READ_BACK, &[&one.there]),
            workspace,
            b"",
            SETTLING,
            fence,
        ) {
            Ok(said) => said,
            Err(why) => {
                warn!("could not read {here} back from the target: {why}");
                continue;
            }
        };
        if now == one.sent {
            continue; // not refreshed, which is most turns
        }
        if now.len() as u64 > AT_MOST {
            warn!(
                "could not bring {here} back from the target, where it grew larger than a \
                 sign-in may be ({} bytes); if the account was refreshed there, it needs \
                 signing in again",
                now.len()
            );
            continue;
        }
        if status != 0
            || !local::refreshes(&now)
            || (local::is_json(&one.sent) && !local::is_json(&now))
        {
            warn!(
                "could not bring {here} back from the target, which left no whole sign-in \
                 there; if the account was refreshed there, it needs signing in again"
            );
            continue;
        }
        // What the original holds now and its mode, and the copy put over it, each in the
        // directory it was read in, held since, and never through a link.
        match local::read_in(&one.dir, &one.name, Some(AT_MOST), |_| true) {
            Ok((was, _)) if was != one.sent => warn!(
                "{here} was refreshed both here and on the target during one turn; the vendor \
                 may have revoked it, and the account may need signing in again"
            ),
            Ok((_, mode)) => {
                if let Err(why) = local::writes(&one.dir, &one.name, &now, Some(mode)) {
                    warn!("could not bring {here} back from the target: {why}");
                }
            }
            Err(why) => warn!("could not bring {here} back from the target: {why}"),
        }
    }
}

/// Brings what a turn wrote under a projected directory back here, one `tar` per directory,
/// packed there held to the CLI's `fence`, in at most [`BRINGING`] all told
/// (`_brought_home`). Never fails.
fn brought_home(
    remote: &dyn Remote,
    brings: &[(String, String)],
    projected: &[(String, String)],
    workspace: &str,
    fence: Option<&Meta>,
) {
    let mut wanted: Vec<((String, String), Vec<String>)> = Vec::new();
    for (named, into) in brings {
        let (variable, under) = named.split_once('/').unwrap_or((named, ""));
        let Some((_, landed)) = projected.iter().find(|(one, _)| one == variable) else {
            continue;
        };
        let key = (landed.clone(), into.clone());
        match wanted.iter_mut().find(|(one, _)| *one == key) {
            Some((_, paths)) => paths.push(under.to_owned()),
            None => wanted.push((key, vec![under.to_owned()])),
        }
    }
    let until = Instant::now() + BRINGING;
    for ((landed, into), paths) in wanted {
        let left = until.saturating_duration_since(Instant::now());
        if left.is_zero() {
            warn!("ran out of time bringing {into} back from the target");
            return;
        }
        let mut args = vec![landed.as_str()];
        args.extend(paths.iter().map(String::as_str));
        let unpacked = exchanged(remote, &sh(PACK, &args), workspace, b"", left, fence).and_then(
            |(status, packed)| {
                // PACK itself ends 0: anything else is the fence it is held to, refusing it.
                if status != 0 {
                    warn!("could not bring all of {into} back from the target: exited {status}");
                }
                if !packed.is_empty() {
                    untar::extract(&packed, Path::new(&into))?;
                }
                Ok(())
            },
        );
        if let Err(why) = unpacked {
            warn!("could not bring {into} back from the target: {why}");
        }
    }
}

/// Writes back what the CLI replaced of the links in its virtual home ([`BACK`],
/// `_written_back`), told what was `linked` as the home was built, held to the CLI's `fence`:
/// what it writes, however the links lead, is only where the CLI may write. Never fails.
fn written_back(
    remote: &dyn Remote,
    session: &str,
    virtual_home: &crate::cog::homes::Virtual,
    workspace: &str,
    linked: &[u8],
    fence: Option<&Meta>,
) {
    let spec = match Spec::of(virtual_home) {
        Ok(spec) => spec,
        Err(why) => {
            warn!("could not write back what the home replaced: {why}");
            return;
        }
    };
    let landed = join(session, &spec.variable.to_lowercase());
    let words = spec.words();
    let mut args = vec![landed.as_str()];
    args.extend(words.iter().map(String::as_str));
    match exchanged(remote, &sh(BACK, &args), workspace, linked, SETTLING, fence) {
        Err(why) => warn!("could not write back what {landed} replaced: {why}"),
        Ok((status, said)) if status != 0 => warn!(
            "could not write back what {landed} replaced: {}",
            String::from_utf8_lossy(&said).trim()
        ),
        // Each it could not write back: where the fence keeps the CLI from writing, or where
        // writing failed. Named as the CLI named them, so said escaped, and only the first few.
        Ok((_, missed)) if !missed.is_empty() => {
            let missed = String::from_utf8_lossy(&missed);
            let all: Vec<&str> = missed.lines().filter(|one| !one.is_empty()).collect();
            let named: Vec<String> = all
                .iter()
                .take(SAID_MISSED)
                .map(|one| one.escape_debug().to_string())
                .collect();
            let more = match all.len().saturating_sub(SAID_MISSED) {
                0 => String::new(),
                more => format!(" and {more} more"),
            };
            warn!(
                "could not write back what the CLI replaced in {landed} to {}{more}",
                named.join(", ")
            );
        }
        Ok(_) => {}
    }
}

/// How many of the files a write-back could not write back [`written_back`] names.
const SAID_MISSED: usize = 8;

/// Takes away everything this turn put on the target, its directory whole (`_swept`). Never
/// fails: a turn that failed to tidy up must not turn into a turn that failed.
fn swept(remote: &dyn Remote, session: &str, workspace: &str) {
    if session.is_empty() {
        return;
    }
    match ran(remote, &sh(SWEEP, &[session]), workspace, b"") {
        Err(why) => warn!("could not clear {session} from the target: {why}"),
        Ok((status, said)) if status != 0 => {
            warn!("could not clear {session} from the target: {said}")
        }
        Ok(_) => {}
    }
}

/// The `env` the CLI is started behind on the target (`_wrapping`): `-u NAME` for each hushed
/// variable, then `NAME=VALUE` for each it must have, both sorted. Every one a name or a
/// path, never a secret.
fn wrapping(hushes: &[String], said: &BTreeMap<String, String>) -> Vec<String> {
    let mut hushed = hushes.to_vec();
    hushed.sort();
    let mut argv = vec!["env".to_owned()];
    for name in hushed {
        argv.push("-u".into());
        argv.push(name);
    }
    argv.extend(said.iter().map(|(name, value)| format!("{name}={value}")));
    argv
}
