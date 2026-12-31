//! Stdio connector (`hmz-connector stdio [--route ROUTE]`).

use std::cell::Cell;
use std::fs::File;
use std::os::fd::{AsRawFd, IntoRawFd};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::Duration;

use anyhow::{Context, anyhow, bail};
use nix::errno::Errno;
use nix::sys::signal::{SaFlags, SigAction, SigHandler, SigSet, Signal, sigaction};
use serde::Deserialize;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::unix::pipe;
use tokio::net::{TcpStream, UnixStream};
use tokio::process::{Child, Command};
use tokio::time::Instant;

use crate::ingress::{PARTING, parts};
use crate::net::p2p::IceServers;
use crate::net::psk;
use crate::net::secret::Secret;
use crate::p2p::media::{Medium, default_media};
use crate::p2p::racing as p2p_racing;
use crate::paths;
use crate::route::{self, Route};
use crate::script;
use crate::settings;

const BANNER: &[u8] = b"{\"hmz\":\"stdio/1\"}\n";
const MAX_SECRET_LINE: usize = 4096;
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(30);
/// The ssh options whose value is one path or one name, which may hold a space. Of these ssh reads
/// one word and refuses a second, so such a value goes in double quotes. No other does: ssh keeps
/// the quotes of a command (`ProxyCommand`), and reads several words of a list (`SendEnv`,
/// `LocalForward`, `UserKnownHostsFile`), where single quotes hold one word together.
const ONE_WORD: [&str; 12] = [
    "CertificateFile",
    "ControlPath",
    "ForwardAgent",
    "HostKeyAlias",
    "IdentityAgent",
    "IdentityFile",
    "PKCS11Provider",
    "RevokedHostKeys",
    "SecurityKeyProvider",
    "Tag",
    "User",
    "XAuthLocation",
];
/// How long a session may take to end, from when its client was seen to leave until the other side
/// has heard of it. A client kills a connector it told to end after five seconds.
const LEAVING: Duration = Duration::from_secs(4);
/// How much of that may pass while the client still says something: the rest is for closing.
const LAST_WORDS: Duration = Duration::from_secs(3);
/// How long a client that leaves may say nothing, its standard input still open, before what it said
/// is taken for all.
const SILENCE: Duration = Duration::from_millis(500);
/// How long what it said before that is given to be read, where this process was itself held up.
const READING: Duration = Duration::from_millis(20);
/// This machine's daemon, and the version of it this program starts: its own.
const DAEMON: &str = "hmz-daemon";
const VERSION: &str = env!("CARGO_PKG_VERSION");
/// How long a program on `PATH` is given to say its version, which it does at once.
const SAYING: Duration = Duration::from_secs(5);
/// The most that is read of why a daemon did not come up, in bytes.
const MAX_REASON: u64 = 4096;
/// How long the daemon is given to come up.
const DAEMON_START_TIMEOUT: Duration = Duration::from_secs(30);
/// What a line on standard error that says why begins with, `hmz`'s own too.
const UNREACHED: &str = "hmz: the daemon cannot be reached: ";

#[derive(Deserialize)]
struct SecretLine {
    secret: String,
}

async fn read_secret_line<R: AsyncRead + Unpin>(reader: &mut R) -> anyhow::Result<Secret> {
    let mut buf = Vec::with_capacity(128);
    let mut byte = [0u8; 1];
    loop {
        let n = reader.read(&mut byte).await?;
        if n == 0 {
            bail!("unexpected EOF before secret handshake line");
        }
        if byte[0] == b'\n' {
            break;
        }
        buf.push(byte[0]);
        if buf.len() > MAX_SECRET_LINE {
            bail!("secret handshake line exceeded {MAX_SECRET_LINE} bytes");
        }
    }
    let line = std::str::from_utf8(&buf).context("secret line was not valid UTF-8")?;
    let parsed: SecretLine =
        serde_json::from_str(line.trim()).context("invalid JSON secret handshake line")?;
    Secret::read(&parsed.secret).map_err(|e| anyhow!("invalid secret: {e}"))
}

async fn connect_unix(path: &Path) -> anyhow::Result<UnixStream> {
    paths::connect_verified_unix(path)
        .await
        .with_context(|| format!("connecting to {}", path.display()))
}

/// Marks all file descriptors >= 3 as `FD_CLOEXEC` so the detached daemon cannot inherit any
/// caller-owned descriptors (such as saved shell redirection duplicates of `stdin`/`stdout`).
///
/// Using `FD_CLOEXEC` instead of `close(2)` preserves `std::process::Command`'s internal
/// CLOEXEC exec-error pipe until `execve` succeeds, while ensuring the kernel atomically closes
/// every inherited descriptor >= 3 upon `execve`.
///
/// SAFETY: Must only use async-signal-safe operations because it is invoked inside `pre_exec`.
fn set_cloexec_inherited_fds() {
    #[cfg(target_os = "linux")]
    {
        const CLOSE_RANGE_CLOEXEC: nix::libc::c_uint = 1 << 2;
        // SAFETY: `close_range` with `CLOSE_RANGE_CLOEXEC` is a single async-signal-safe
        // Linux syscall (5.11+) that only sets `FD_CLOEXEC` on open descriptors >= 3.
        let rc = unsafe {
            nix::libc::syscall(
                nix::libc::SYS_close_range,
                3 as nix::libc::c_uint,
                nix::libc::c_uint::MAX,
                CLOSE_RANGE_CLOEXEC,
            )
        };
        if rc == 0 {
            return;
        }
    }

    // SAFETY: `getrlimit` and `fcntl(F_SETFD, FD_CLOEXEC)` are async-signal-safe (POSIX.1-2008).
    unsafe {
        let mut rl = nix::libc::rlimit {
            rlim_cur: 0,
            rlim_max: 0,
        };
        let limit = if nix::libc::getrlimit(nix::libc::RLIMIT_NOFILE, &mut rl) == 0
            && rl.rlim_cur != nix::libc::RLIM_INFINITY
            && rl.rlim_cur > 0
        {
            rl.rlim_cur.clamp(1024, 65536) as nix::libc::c_int
        } else {
            4096
        };
        for fd in 3..limit {
            let _ = nix::libc::fcntl(fd, nix::libc::F_SETFD, nix::libc::FD_CLOEXEC);
        }
    }
}

/// Whether there is a file there that this user may run.
fn is_program(at: &Path) -> bool {
    use nix::unistd::{AccessFlags, access};
    at.is_file() && access(at, AccessFlags::X_OK).is_ok()
}

/// Whether a program says that it is the daemon of this version, which it does at once.
async fn is_of_this_version(at: &Path) -> bool {
    let mut asked = Command::new(at);
    asked
        .arg("--version")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    // SAFETY: `set_cloexec_inherited_fds` is async-signal-safe.
    unsafe {
        asked.pre_exec(|| {
            set_cloexec_inherited_fds();
            Ok(())
        });
    }
    let Ok(Ok(said)) = tokio::time::timeout(SAYING, asked.output()).await else {
        return false;
    };
    let words = String::from_utf8_lossy(&said.stdout);
    // And after these the protocol it speaks.
    let is_it = words.split_whitespace().take(2).eq([DAEMON, VERSION]);
    said.status.success() && is_it
}

/// The daemon to start: the one beside this program, links to it followed, else the one among the
/// programs of this version, else the first of this version on `PATH`.
async fn daemon_program() -> Option<PathBuf> {
    let own = std::env::current_exe().and_then(|one| one.canonicalize());
    let beside = own.ok().map(|one| one.with_file_name(DAEMON));
    let fetched = programs().join(DAEMON);
    let mut known = beside.into_iter().chain([fetched]);
    if let Some(one) = known.find(|one| is_program(one)) {
        return Some(one);
    }
    let path = std::env::var_os("PATH").unwrap_or_default();
    for directory in std::env::split_paths(&path).filter(|one| one.is_absolute()) {
        let one = directory.join(DAEMON);
        if is_program(&one) && is_of_this_version(&one).await {
            return Some(one);
        }
    }
    None
}

/// Where the programs of this version are put.
fn programs() -> PathBuf {
    paths::data_dir().join("programs").join(VERSION)
}

/// The daemon's log, in its directory, which is made where it is not there, this user's alone.
fn daemon_log() -> anyhow::Result<File> {
    let at = paths::machine_dir();
    match std::fs::DirBuilder::new().mode(0o700).create(&at) {
        Err(why) if why.kind() != std::io::ErrorKind::AlreadyExists => {
            return Err(why).with_context(|| format!("making {}", at.display()));
        }
        _ => {}
    }
    let found = std::fs::symlink_metadata(&at)?;
    let is_own = found.is_dir() && found.uid() == nix::unistd::geteuid().as_raw();
    if !is_own || found.mode() & 0o022 != 0 {
        bail!(
            "{} is not a directory only this user can write; remove it",
            at.display()
        );
    }
    let at = at.join(paths::DAEMON_LOG);
    let mut log = std::fs::OpenOptions::new();
    log.append(true).create(true).mode(0o600);
    log.open(&at)
        .with_context(|| format!("opening {}", at.display()))
}

/// Starts a daemon apart, in a session of its own, with none of this process's descriptors but its
/// log and a pipe, down which it says that it listens or why it does not. It has this process's
/// environment.
fn starts(program: &Path) -> anyhow::Result<(Child, pipe::Receiver)> {
    let log = daemon_log()?;
    let (hears, tells) = std::io::pipe()?;
    let told = tells.as_raw_fd();
    let mut command = Command::new(program);
    command
        .args(["daemon", "--ready-fd", &told.to_string()])
        .stdin(Stdio::null())
        .stdout(log.try_clone()?)
        .stderr(log);
    // SAFETY: `setsid`, `fcntl` and `set_cloexec_inherited_fds` are async-signal-safe
    // (POSIX.1-2008), and `told` is open for as long as `tells` is.
    unsafe {
        command.pre_exec(move || {
            if nix::libc::setsid() == -1 {
                return Err(std::io::Error::last_os_error());
            }
            set_cloexec_inherited_fds();
            if nix::libc::fcntl(told, nix::libc::F_SETFD, 0) == -1 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let started = command
        .spawn()
        .with_context(|| format!("starting it with {}", program.display()))?;
    drop(tells);
    Ok((started, pipe::Receiver::from_owned_fd(hears.into())?))
}

/// Reaches this machine's daemon, started where none runs: it comes up apart, goes once nobody needs
/// it, and why it could not come up is said here.
async fn ensure_local_daemon() -> anyhow::Result<UnixStream> {
    let sock = paths::daemon_socket_path();
    if let Ok(stream) = connect_unix(&sock).await {
        return Ok(stream);
    }
    let Some(program) = daemon_program().await else {
        bail!(
            "{DAEMON} is not installed: none is beside this program, in {}, nor, of version \
             {VERSION}, on PATH",
            programs().display()
        );
    };
    let (mut starting, hears) = starts(&program)?;

    let comes = async {
        loop {
            if let Ok(stream) = connect_unix(&sock).await {
                return stream;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
    };
    let fails = async {
        let mut said = Vec::new();
        let _ = hears.take(MAX_REASON).read_to_end(&mut said).await;
        let said = String::from_utf8_lossy(&said).trim().to_owned();
        if said == "listening" {
            // Which is seen as it is connected to.
            return std::future::pending().await;
        }
        (starting.wait().await, said)
    };
    tokio::select! {
        biased;
        stream = comes => Ok(stream),
        (status, said) = fails => {
            // Another started one in the same breath.
            if let Ok(stream) = connect_unix(&sock).await {
                return Ok(stream);
            }
            match (said.as_str(), status?) {
                ("", status) if !status.success() => bail!("starting it ended with {status}"),
                ("", _) => bail!(
                    "it ended before it came up; {} says why",
                    paths::machine_dir().join(paths::DAEMON_LOG).display()
                ),
                (why, _) => bail!("{why}"),
            }
        }
        () = tokio::time::sleep(DAEMON_START_TIMEOUT) => bail!(
            "local daemon socket {} did not become ready within {}s",
            sock.display(),
            DAEMON_START_TIMEOUT.as_secs()
        ),
    }
}

/// What is known of the client of a session.
struct Client {
    /// Since when it has said nothing: `None` while something of it is on its way.
    silent: Cell<Option<Instant>>,
    /// When it was seen to leave: it told this process to end, or reads no more.
    left: Cell<Option<Instant>>,
    /// Where SIGTERM is heard of, which ends this process no more by itself.
    told: UnixStream,
}

impl Client {
    fn new() -> std::io::Result<Self> {
        let (told, tells) = UnixStream::pair()?;
        TOLD.store(tells.into_std()?.into_raw_fd(), Ordering::Relaxed);
        Ok(Self {
            silent: Cell::new(Some(Instant::now())),
            left: Cell::new(None),
            told,
        })
    }

    /// Until SIGTERM, and then until it falls silent: a client closes the standard input and sends
    /// one, and what it said last may be still in between.
    async fn tells_to_end(&self) {
        let _ = self.told.readable().await;
        self.falls_silent().await;
    }

    /// As it leaves: waits until it has said nothing for [`SILENCE`], or [`LAST_WORDS`] are over.
    async fn falls_silent(&self) {
        let left = self.left.get().unwrap_or_else(Instant::now);
        self.left.set(Some(left));
        // Whether nothing more was there to be read when it was last looked at.
        let mut is_read = false;
        loop {
            let now = Instant::now();
            let since = self.silent.get().map_or(now, |since| since.max(left));
            let until = since + SILENCE;
            if left + LAST_WORDS <= now || until <= now && is_read {
                return;
            }
            // Silent by the clock alone: held up itself, this process has not read all it said.
            let is_over = until <= now;
            is_read = is_over && !says_more();
            let looks = if is_over { now + READING } else { until };
            tokio::time::sleep_until(looks.min(left + LAST_WORDS)).await;
        }
    }

    /// Until SIGTERM, and then until something of it has stood on its way for a while: a daemon with
    /// much to say hears nothing more before that is taken.
    async fn stands_still(&self) {
        let _ = self.told.readable().await;
        loop {
            tokio::time::sleep(SILENCE).await;
            if self.silent.get().is_none() {
                return;
            }
        }
    }

    /// Waits for what closes its session, for as long as it leaves it.
    async fn waits(&self, closes: impl Future) {
        let left = self.left.get().unwrap_or_else(Instant::now);
        let _ = tokio::time::timeout_at(left + LEAVING, closes).await;
    }
}

/// Whether something of the client is on the standard input, and not read yet.
fn says_more() -> bool {
    use nix::libc::{POLLIN, STDIN_FILENO, poll, pollfd};
    let mut stdin = pollfd {
        fd: STDIN_FILENO,
        events: POLLIN,
        revents: 0,
    };
    // SAFETY: one structure of this frame, and a call that waits for nothing.
    unsafe { poll(&raw mut stdin, 1, 0) == 1 && stdin.revents & POLLIN != 0 }
}

/// Carries the session over `stream`, and lets the other side hear and say the last of it.
async fn carries<S>(stream: S) -> anyhow::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let client = Client::new()?;
    let (reads, writes) = tokio::io::split(splice_stdio(stream, &client).await?);
    client.waits(parts(reads, writes)).await;
    Ok(())
}

/// Splices the standard streams to `stream` until either ends, or the client told this process to and
/// said its last, and gives it back.
async fn splice_stdio<S>(stream: S, client: &Client) -> anyhow::Result<S>
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let mut stdout = tokio::io::stdout();
    stdout.write_all(BANNER).await?;
    stdout.flush().await?;

    let (mut sr, mut sw) = tokio::io::split(stream);
    let mut stdin = tokio::io::stdin();

    let in_to_remote = async {
        let mut buf = [0u8; 16 * 1024];
        loop {
            client.silent.set(Some(Instant::now()));
            let n = stdin.read(&mut buf).await?;
            if n == 0 {
                break;
            }
            client.silent.set(None);
            let sends = async {
                sw.write_all(&buf[..n]).await?;
                sw.flush().await
            };
            if let Err(why) = sends.await {
                // What the daemon said last may be on its way out still, which ends as that has
                // gone; one that is there and only reads no more has half-closed.
                tracing::debug!("the daemon takes no more: {why}");
                client.silent.set(Some(Instant::now()));
                tokio::time::sleep(PARTING).await;
                break;
            }
        }
        Ok::<(), std::io::Error>(())
    };

    let remote_to_out = async {
        let mut buf = [0u8; 16 * 1024];
        loop {
            let n = sr.read(&mut buf).await?;
            if n == 0 {
                break;
            }
            let passes = async {
                stdout.write_all(&buf[..n]).await?;
                stdout.flush().await
            };
            let passed = tokio::select! {
                passed = passes => passed,
                () = client.stands_still() => Err(std::io::ErrorKind::TimedOut.into()),
            };
            if let Err(why) = passed {
                // A client that reads no more may have something to say before it is gone.
                let reads_on = async { while let Ok(1..) = sr.read(&mut buf).await {} };
                tokio::select! {
                    () = reads_on => {}
                    () = client.falls_silent() => {}
                }
                return Err(why);
            }
        }
        Ok::<(), std::io::Error>(())
    };

    tokio::select! {
        res = in_to_remote => {
            if let Err(e) = res {
                tracing::debug!("stdio stdin->remote ended: {e}");
            }
        }
        res = remote_to_out => {
            if let Err(e) = res {
                tracing::debug!("stdio remote->stdout ended: {e}");
            }
        }
        () = client.tells_to_end() => {}
    }
    Ok(sr.unsplit(sw))
}

/// Runs what carries a route, and answers its status where that is one of this connector's own:
/// what ends otherwise -- 255 is `ssh` that did not connect, 127 a far shell with no such program --
/// has not reached the daemon.
async fn run_child_proxy(mut cmd: Command) -> anyhow::Result<i32> {
    let mut child = cmd
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .spawn()?;
    let status = child.wait().await?;
    match status.code() {
        Some(code @ (0 | 1 | 2 | 130)) => Ok(code),
        _ => {
            let program = cmd.as_std().get_program().display();
            bail!("{program} ended with {status}")
        }
    }
}

/// Carries the session over `route`, spelled `raw`: `None` where none was, for which alone this
/// machine's daemon is started. A route by p2p is met by what `meets` answers.
async fn run_inner(
    route: Route,
    raw: Option<&str>,
    meets: impl FnOnce() -> (Vec<Arc<dyn Medium>>, IceServers),
) -> anyhow::Result<i32> {
    match route {
        Route::Unix { path: Some(p) } => {
            let stream = connect_unix(Path::new(&p)).await?;
            carries(stream).await?;
            Ok(0)
        }
        Route::Unix { path: None } => {
            let stream = match raw {
                None => ensure_local_daemon().await?,
                Some(_) => connect_unix(&paths::daemon_socket_path()).await?,
            };
            carries(stream).await?;
            Ok(0)
        }
        Route::Tcp { host, port } => {
            let mut stdin = tokio::io::stdin();
            let secret = read_secret_line(&mut stdin).await?;
            let tls = tokio::time::timeout(HANDSHAKE_TIMEOUT, async {
                let tcp = TcpStream::connect((host.as_str(), port))
                    .await
                    .with_context(|| format!("connecting to tcp://{host}:{port}"))?;
                crate::tcp::kept(&tcp);
                psk::dial(tcp, &secret).await.map_err(anyhow::Error::from)
            })
            .await
            .map_err(|_| anyhow!("TCP/TLS handshake timed out"))??;
            carries(tls).await?;
            Ok(0)
        }
        Route::P2p => {
            let mut stdin = tokio::io::stdin();
            let secret = read_secret_line(&mut stdin).await?;
            let (media, ice) = meets();
            let channel =
                p2p_racing::dial(secret.clone(), ice, Some(media), HANDSHAKE_TIMEOUT).await?;
            // The system tells a peer of tcp that this end is gone; here nothing does after it.
            let closed = channel.closed();
            let client = Client::new()?;
            let carried = async {
                let shaken = tokio::time::timeout(HANDSHAKE_TIMEOUT, psk::dial(channel, &secret));
                let tls = tokio::select! {
                    shaken = shaken => {
                        shaken.map_err(|_| anyhow!("P2P TLS-PSK handshake timed out"))??
                    }
                    () = client.tells_to_end() => return Ok(()),
                };
                splice_stdio(tls, &client).await.map(drop)
            };
            let carried = carried.await;
            client.waits(closed).await;
            carried?;
            Ok(0)
        }
        Route::Ssh {
            user,
            host,
            port,
            options,
        } => {
            let target = route::destination(user.as_deref(), &host).ok_or_else(|| {
                let raw = raw.unwrap_or_default();
                anyhow!("{raw} cannot be reached from here.")
            })?;
            let mut cmd = Command::new("ssh");
            cmd.args([
                "-o",
                "BatchMode=yes",
                "-o",
                "ServerAliveInterval=15",
                "-o",
                "ServerAliveCountMax=3",
                "-T",
            ]);
            for (k, v) in options {
                cmd.args(["-o", &ssh_option(&k, &v)]);
            }
            if let Some(p) = port {
                cmd.args(["-p", &p.to_string()]);
            }
            cmd.arg(target);
            cmd.arg(script::told(&script::asks("connect", &[VERSION])));
            run_child_proxy(cmd).await
        }
        Route::Wsl { distro } => {
            let mut cmd = Command::new("wsl.exe");
            if let Some(d) = distro {
                cmd.args(["-d", &d]);
            }
            cmd.arg("--exec").args(script::asks("connect", &[VERSION]));
            run_child_proxy(cmd).await
        }
    }
}

/// `KEYWORD=VALUE` as ssh reads it back: a route's value holds no double quote.
fn ssh_option(keyword: &str, value: &str) -> String {
    let one_word = ONE_WORD.iter().any(|one| one.eq_ignore_ascii_case(keyword));
    if one_word && value.contains(char::is_whitespace) {
        format!("{keyword}=\"{value}\"")
    } else {
        format!("{keyword}={value}")
    }
}

extern "C" fn handle_sigint(_: nix::libc::c_int) {
    // SAFETY: `_exit` is async-signal-safe (POSIX.1-2008).
    unsafe {
        nix::libc::_exit(130);
    }
}

/// Where a byte is written on SIGTERM for this process to end by itself, or -1 to end it there.
static TOLD: AtomicI32 = AtomicI32::new(-1);

extern "C" fn handle_sigterm(_: nix::libc::c_int) {
    let told = TOLD.load(Ordering::Relaxed);
    let before = Errno::last_raw();
    // SAFETY: `_exit` and `write` are async-signal-safe (POSIX.1-2008); the descriptor is never
    // closed once it is there.
    unsafe {
        if told < 0 {
            nix::libc::_exit(0);
        }
        nix::libc::write(told, [0_u8].as_ptr().cast(), 1);
    }
    Errno::set_raw(before);
}

fn install_signal_handlers() -> nix::Result<()> {
    // Preserve inherited SIG_IGN on SIGINT without opening any window where SIGINT is caught.
    let mut old: nix::libc::sigaction = unsafe { std::mem::zeroed() };
    // SAFETY: Querying SIGINT with a null new-action pointer does not alter signal disposition.
    let queried = unsafe { nix::libc::sigaction(nix::libc::SIGINT, std::ptr::null(), &mut old) };
    if queried != 0 || old.sa_sigaction != nix::libc::SIG_IGN {
        let sigint_action = SigAction::new(
            SigHandler::Handler(handle_sigint),
            SaFlags::empty(),
            SigSet::empty(),
        );
        // SAFETY: `handle_sigint` only invokes async-signal-safe `_exit(130)`.
        unsafe {
            sigaction(Signal::SIGINT, &sigint_action)?;
        }
    }

    let sigterm_action = SigAction::new(
        SigHandler::Handler(handle_sigterm),
        SaFlags::empty(),
        SigSet::empty(),
    );
    // SAFETY: `handle_sigterm` only invokes async-signal-safe `_exit(0)`.
    unsafe {
        sigaction(Signal::SIGTERM, &sigterm_action)?;
    }
    Ok(())
}

pub async fn run(route_arg: Option<&str>) -> i32 {
    run_meeting(route_arg, || {
        let ice = IceServers::with_setting(settings::read_ice_servers());
        (default_media(), ice)
    })
    .await
}

/// Runs over a route, a `p2p:` one by the media and the ICE servers it is given.
pub async fn run_meeting(
    route_arg: Option<&str>,
    meets: impl FnOnce() -> (Vec<Arc<dyn Medium>>, IceServers),
) -> i32 {
    let route = match route_arg {
        Some(raw) => match Route::parse(raw) {
            Ok(r) => r,
            Err(why) => {
                eprintln!("error: {why}");
                return 2;
            }
        },
        None => Route::Unix { path: None },
    };

    if let Err(why) = install_signal_handlers() {
        eprintln!("hmz: failed to install signal handlers: {why}");
        return 1;
    }

    match run_inner(route, route_arg, meets).await {
        Ok(code) => code,
        Err(why) => {
            eprintln!("{UNREACHED}{why:#}");
            1
        }
    }
}
