//! A turn's callbacks: the connections a program under a turn makes back to the cog, each
//! carried to the flow that started the turn.
//!
//! A turn started with `--callbacks` is given a token of its own, which ends with it
//! ([`Given`]), and its program the variable `HMZ_CALLBACK`, `<token>:<socket>`, and a directory
//! of the turn's own ([`Dir`]) in `tmp` of the machine directory, first on its `PATH`:
//! `coganchor` (this program), a program per `--cli`, `said.cjs` under `--preload`, and the
//! socket `s`, on which the cog serves the callbacks of that turn and nothing else. What runs
//! there -- `coganchor internal tools`, `hook` or `cli` ([`crate::callbacks`]), or the preload
//! -- connects to the socket and says `callback.hello` with the token and its kind first
//! ([`Callbacks`]). The cog checks the token is the turn's, and hands every further line of the
//! connection, in order, to the controller of the turn's control channel as `turn.callback`,
//! writing back whatever line it is answered with. Any other token is refused, the connection
//! closed with nothing written to it. The cog's own socket takes no callbacks, so a fence the
//! turn is held to is widened for them by the turn's own directory alone, never by the cog's
//! socket.

use std::ffi::OsString;
use std::os::unix::fs::{OpenOptionsExt as _, PermissionsExt as _};
use std::path::{Path, PathBuf};
use std::time::Duration;

use futures_util::StreamExt as _;
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncWrite, AsyncWriteExt as _};
use tokio_util::codec::{FramedRead, LinesCodec};

use crate::node::control::Caller;

/// The variable a turn's program finds its token and its socket in.
pub const VARIABLE: &str = "HMZ_CALLBACK";

/// The socket of a turn's directory its callback connections are made to: the cog's, or on a
/// native turn's target its relay's.
pub const SOCKET: &str = "s";

/// What a turn's directory is named: six random characters, as short as it can be, for a
/// socket in it to fit.
const TURN: &str = "XXXXXX";

/// The kinds of callback connection.
pub const KINDS: [&str; 4] = ["tools", "cli", "hook", "said"];

/// The method a callback connection's first line calls.
pub const HELLO: &str = "callback.hello";

/// The preload, as the cog writes it into a turn's directory.
const SAID: &str = include_str!("said.cjs");

/// The longest line a callback connection may send.
const MAX_LINE: usize = 32 * 1024 * 1024;

/// How long a callback connection is given to say its `callback.hello`.
const HELLO_WITHIN: Duration = Duration::from_secs(30);

/// How long the socket of a turn's directory waits after a connection it could not accept.
const ACCEPTING: Duration = Duration::from_millis(100);

/// What serves the callbacks of one turn: each connection made for it, to the socket of its
/// directory here or, from a native turn's target, carried by its relay
/// ([`Callbacks::connection`]).
#[derive(Clone)]
pub struct Callbacks {
    /// The turn's token, which the `callback.hello` of each of its connections names.
    token: String,
    /// The name its channel knows it by.
    turn: String,
    /// What calls the controller of its channel.
    call: Caller,
    /// Set to true -- or dropped -- once it has ended, which closes its connections.
    ended: tokio::sync::watch::Receiver<bool>,
    /// The runtime its connections are served on.
    runtime: tokio::runtime::Handle,
}

impl std::fmt::Debug for Callbacks {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Callbacks")
            .field("turn", &self.turn)
            .finish_non_exhaustive()
    }
}

/// What a turn that takes callbacks holds while it runs: what serves them, and its directory
/// where it is this machine's; both taken away as it is dropped, and every connection of the
/// turn's closed.
pub struct Given {
    callbacks: Callbacks,
    /// The turn's directory, which the socket's listener holds, and takes away once it has
    /// closed the socket ([`Callbacks::listen`]).
    dir: Option<PathBuf>,
    /// The socket of `dir`, as allocated.
    allocated: Option<crate::transport::road::Allocated>,
    /// What tells the turn's connections, and the socket of its directory, it has ended.
    _ended: tokio::sync::watch::Sender<bool>,
}

impl Given {
    /// The turn's directory on this machine, where it has one: a native turn's is the
    /// target's.
    pub fn dir(&self) -> Option<&Path> {
        self.dir.as_deref()
    }

    /// What serves the turn's callbacks: what a native turn's relay hands its connections to.
    pub fn callbacks(&self) -> &Callbacks {
        &self.callbacks
    }

    /// The socket of the turn's directory on this machine, as allocated for its callbacks:
    /// what a fence the turn is held to lets it connect to.
    pub fn allocated(&self) -> Option<&crate::transport::road::Allocated> {
        self.allocated.as_ref()
    }
}

/// The directory of a turn or a flow, held locked while it is in use and taken away, with
/// everything in it, as it is dropped.
pub struct Dir {
    path: PathBuf,
    /// The directory, opened and locked: what tells a sweep ([`swept`]) it is in use, and what
    /// its socket is bound through where its path is too long for an address ([`Dir::bound`]).
    held: std::fs::File,
}

impl Dir {
    /// A new directory of mode 0700, `XXXXXX` in the directory of this machine's turns, `tmp`
    /// of the machine directory ([`crate::transport::road::turns`]), where those its makers
    /// left behind are swept first.
    ///
    /// Named by its real path, links resolved: what Node names a file it loads by, and what
    /// the preload takes itself out of `NODE_OPTIONS` by.
    pub fn made() -> std::io::Result<Dir> {
        use std::io::Error;
        let under = crate::transport::road::turns()?;
        swept(&under);
        let path = nix::unistd::mkdtemp(&under.join(TURN)).map_err(Error::from)?;
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o700))?;
        let held = std::fs::File::open(&path)?;
        locked(&held)?;
        Ok(Dir { path, held })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Binds the socket [`SOCKET`] of this directory: by its path where that fits an address,
    /// and otherwise through the directory held open -- never with this process inside it,
    /// which would move every thread of this process. A callback program reaches one that long
    /// from inside its directory ([`crate::node::attach::connect`]).
    pub fn bound(&self) -> std::io::Result<std::os::unix::net::UnixListener> {
        // Made, and marked close-on-exec, while no turn's program is forked: where the system
        // does the two in calls of their own (macOS), a program forked between them would hold
        // this turn's listener.
        let _making = crate::fence::seat::making();
        let socket = self.path.join(SOCKET);
        if socket.as_os_str().len() <= crate::transport::road::LONGEST {
            return std::os::unix::net::UnixListener::bind(&socket);
        }
        self.bound_beneath(SOCKET)
    }

    /// Binds `name` in this directory through this process's own name for the descriptor
    /// holding it open, as short as a name can be.
    #[cfg(target_os = "linux")]
    fn bound_beneath(&self, name: &str) -> std::io::Result<std::os::unix::net::UnixListener> {
        use std::os::fd::AsRawFd as _;
        let beneath = format!("/proc/self/fd/{}/{name}", self.held.as_raw_fd());
        std::os::unix::net::UnixListener::bind(beneath)
    }

    /// Binds `name` in this directory from inside it, in a child forked for that alone: it
    /// moves into the directory held open, binds the socket made here, and exits, so that no
    /// thread of this process moves and no name another program could change is used. The
    /// socket is listened on once it is found in the directory.
    #[cfg(target_os = "macos")]
    fn bound_beneath(&self, name: &str) -> std::io::Result<std::os::unix::net::UnixListener> {
        use nix::sys::socket::SockaddrLike;
        use nix::sys::wait::WaitStatus;
        use std::os::fd::AsRawFd as _;
        let made = nix::sys::socket::socket(
            nix::sys::socket::AddressFamily::Unix,
            nix::sys::socket::SockType::Stream,
            nix::sys::socket::SockFlag::empty(),
            None,
        )?;
        let closing = nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC);
        nix::fcntl::fcntl(&made, closing)?;
        let address = nix::sys::socket::UnixAddr::new(name)?;
        let (named, length) = (SockaddrLike::as_ptr(&address), address.len());
        let (held, socket) = (self.held.as_raw_fd(), made.as_raw_fd());
        // SAFETY: the child calls nothing but fchdir, bind and _exit, which are
        // async-signal-safe, on what was made before it was forked, and allocates nothing.
        let child = match unsafe { nix::unistd::fork() }? {
            nix::unistd::ForkResult::Parent { child } => child,
            nix::unistd::ForkResult::Child => unsafe {
                let bound = libc::fchdir(held) == 0 && libc::bind(socket, named, length) == 0;
                let code = if bound {
                    0
                } else {
                    nix::errno::Errno::last_raw()
                };
                libc::_exit(code)
            },
        };
        let ended = loop {
            match nix::sys::wait::waitpid(child, None) {
                Err(nix::errno::Errno::EINTR) => {}
                ended => break ended?,
            }
        };
        match ended {
            WaitStatus::Exited(_, 0) => {}
            WaitStatus::Exited(_, errno) => return Err(std::io::Error::from_raw_os_error(errno)),
            ended => {
                return Err(std::io::Error::other(format!(
                    "binding {name} in {} ended as {ended:?}",
                    self.path.display()
                )));
            }
        }
        let found =
            nix::sys::stat::fstatat(&self.held, name, nix::fcntl::AtFlags::AT_SYMLINK_NOFOLLOW);
        if !found.is_ok_and(|found| found.st_mode & libc::S_IFMT == libc::S_IFSOCK) {
            return Err(std::io::Error::other(format!(
                "{name} was not bound in {}",
                self.path.display()
            )));
        }
        nix::sys::socket::listen(&made, nix::sys::socket::Backlog::MAXCONN)?;
        Ok(std::os::unix::net::UnixListener::from(made))
    }
}

impl Drop for Dir {
    fn drop(&mut self) {
        // Taken away while it is still held: a sweep never finds it in use and gone at once.
        // A network file system keeps a socket another descriptor still holds, renamed aside,
        // in the directory until that one is closed, which a connection ending as the turn
        // ends is a moment after; one held longer leaves the directory to a sweep.
        for _ in 0..REMOVING {
            match std::fs::remove_dir_all(&self.path) {
                Ok(()) => return,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => return,
                Err(_) => std::thread::sleep(Duration::from_millis(25)),
            }
        }
    }
}

/// How many times a turn's directory is tried to be taken away, 25 milliseconds apart.
const REMOVING: u32 = 20;

/// How old a directory of turns must be for a sweep to look at it: its maker locks it the
/// moment it is made, so one older than this that nothing holds is one its maker left behind.
const SWEPT_AFTER: Duration = Duration::from_secs(60);

/// Takes away every directory in `under`, the directory of a machine's turns, that the cog or
/// relay that made it left behind as it went -- killed, or crashed: one older than
/// [`SWEPT_AFTER`] that no process holds locked. Nothing else cleans them away there.
fn swept(under: &Path) {
    let Ok(entries) = std::fs::read_dir(under) else {
        return;
    };
    for entry in entries.flatten() {
        let old = entry.file_type().is_ok_and(|kind| kind.is_dir())
            && entry
                .metadata()
                .and_then(|seen| seen.modified())
                .ok()
                .and_then(|when| when.elapsed().ok())
                .is_some_and(|age| age > SWEPT_AFTER);
        if !old {
            continue;
        }
        let path = entry.path();
        if std::fs::File::open(&path).is_ok_and(|held| locked(&held).is_ok()) {
            let _ = std::fs::remove_dir_all(&path);
        }
    }
}

/// Locks `held`, a directory opened, for as long as it is open: `Err` where another process
/// holds it.
fn locked(held: &std::fs::File) -> std::io::Result<()> {
    use std::os::fd::AsRawFd as _;
    // SAFETY: `flock` on a descriptor `held` owns, never waiting.
    if unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        return Ok(());
    }
    Err(std::io::Error::last_os_error())
}

impl Drop for Given {
    fn drop(&mut self) {
        let _ = self._ended.send(true);
    }
}

/// What a turn asks of its callbacks: the programs of its directory.
pub struct Asked<'a> {
    /// Each `--cli` name.
    pub clis: &'a [String],
    /// The variable `--preload` names, if any.
    pub preload: Option<&'a str>,
}

/// Fills a turn's directory: `coganchor`, a link to this program; a program per `--cli`
/// running `coganchor internal cli` of it; and the preload under `--preload`, as
/// `said.cjs`.
pub fn furnished(dir: &Path, asked: &Asked<'_>) -> std::io::Result<()> {
    if let Some(name) = asked.clis.iter().find(|name| !plain(name)) {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            format!("{name:?} is no name of a command line"),
        ));
    }
    let me = crate::transport::ship::my_path()?;
    std::os::unix::fs::symlink(&me, dir.join("coganchor"))?;
    for name in asked.clis {
        let script = format!(
            "#!/bin/sh\nexec {} internal cli --name {} -- \"$@\"\n",
            quoted(&me.to_string_lossy()),
            quoted(name),
        );
        written(&dir.join(name), script.as_bytes(), 0o700)?;
    }
    if let Some(variable) = asked.preload {
        let said = SAID.replacen(
            "const OPTIONS = \"NODE_OPTIONS\";",
            &format!("const OPTIONS = {};", Value::from(variable)),
            1,
        );
        written(&dir.join("said.cjs"), said.as_bytes(), 0o600)?;
    }
    Ok(())
}

/// Whether `name` may be a `--cli`: one file name of at most 64 bytes, not beginning with
/// `.`, and none the directory holds already.
pub fn plain(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && !name.starts_with('.')
        && !name.contains(['/', '\0'])
        && !["coganchor", "said.cjs", SOCKET].contains(&name)
}

/// What the variable `--preload` names holds once the preload of `dir` is added after
/// `before`, what it held.
pub fn preloading(dir: &Path, before: &str) -> String {
    let file = dir.join("said.cjs").to_string_lossy().into_owned();
    let require = if file.chars().any(char::is_whitespace) {
        format!("--require \"{file}\"")
    } else {
        format!("--require {file}")
    };
    format!("{before} {require}").trim().to_owned()
}

/// Gives the turn `turn` of the channel `call` reaches a token, its callbacks served on the
/// runtime this is called on; and, where `env` is given, a directory of its own on this
/// machine, furnished as `asked` says, with the socket its callbacks are served on and its
/// variables set in `env`. `Err` with why where the directory or the socket cannot be made.
pub fn give(
    turn: &str,
    call: Caller,
    asked: &Asked<'_>,
    env: Option<&mut Vec<(OsString, OsString)>>,
) -> Result<Given, String> {
    let made = |why: std::io::Error| format!("Something went wrong here: {why}");
    let (ended, watching) = tokio::sync::watch::channel(false);
    let callbacks = Callbacks {
        token: hex::encode(rand::random::<[u8; 32]>()),
        turn: turn.to_owned(),
        call,
        ended: watching,
        runtime: tokio::runtime::Handle::current(),
    };
    let mut allocated = None;
    let dir = match env {
        None => None,
        Some(env) => {
            let dir = Dir::made().map_err(made)?;
            furnished(dir.path(), asked).map_err(made)?;
            let socket = dir.path().join(SOCKET);
            let listening = dir.bound().and_then(|bound| {
                bound.set_nonblocking(true)?;
                tokio::net::UnixListener::from_std(bound)
            });
            let listening = listening.map_err(made)?;
            let turns = dir.path().parent().unwrap_or(dir.path());
            allocated = Some(crate::transport::road::allocated(&socket, turns).map_err(made)?);
            if let Some(variable) = asked.preload {
                let before = value_of(env, variable).unwrap_or_default();
                set(env, variable, preloading(dir.path(), &before));
            }
            set(
                env,
                VARIABLE,
                format!("{}:{}", callbacks.token, socket.to_string_lossy()),
            );
            let rest = value_of(env, "PATH").unwrap_or_else(|| "/usr/bin:/bin".to_owned());
            set(
                env,
                "PATH",
                format!("{}:{rest}", dir.path().to_string_lossy()),
            );
            let path = dir.path().to_path_buf();
            callbacks.listen(listening, dir);
            Some(path)
        }
    };
    Ok(Given {
        callbacks,
        dir,
        allocated,
        _ended: ended,
    })
}

/// `name` in single quotes, as `/bin/sh` reads it back.
fn quoted(name: &str) -> String {
    format!("'{}'", name.replace('\'', "'\\''"))
}

/// Writes a new file of `mode`, whole.
fn written(path: &Path, data: &[u8], mode: u32) -> std::io::Result<()> {
    use std::io::Write as _;
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(mode)
        .open(path)?
        .write_all(data)
}

fn value_of(env: &[(OsString, OsString)], name: &str) -> Option<String> {
    env.iter()
        .rev()
        .find(|(named, _)| named == name)
        .map(|(_, value)| value.to_string_lossy().into_owned())
}

fn set(env: &mut Vec<(OsString, OsString)>, name: &str, value: String) {
    env.retain(|(named, _)| named != name);
    env.push((name.into(), value.into()));
}

impl Callbacks {
    /// The turn's token.
    pub fn token(&self) -> &str {
        &self.token
    }

    /// Serves every connection made to `listener`, the socket of the turn's directory `dir`,
    /// until the turn ends; then closes it, and only then takes the directory away: a network
    /// file system keeps a socket still bound, renamed aside, in the directory.
    fn listen(&self, listener: tokio::net::UnixListener, dir: Dir) {
        let callbacks = self.clone();
        self.runtime.spawn(async move {
            let mut ended = callbacks.ended.clone();
            loop {
                tokio::select! {
                    accepted = listener.accept() => match accepted {
                        Ok((stream, _)) => {
                            let (reading, writing) = stream.into_split();
                            tokio::spawn(callbacks.clone().serve(reading, writing));
                        }
                        Err(_) => tokio::time::sleep(ACCEPTING).await,
                    },
                    _ = ended.changed() => break,
                }
            }
            drop(listener);
            // Waits, where it must, for the connections ending with the turn to be closed.
            let _ = tokio::task::spawn_blocking(move || drop(dir)).await;
        });
    }

    /// A connection served as one made to the socket of the turn's directory, its other end
    /// returned: what a native turn's relay carries each connection made to the turn's socket
    /// on the target over ([`crate::cog::relay::spliced`]).
    pub fn connection(&self) -> std::io::Result<std::os::unix::net::UnixStream> {
        let (carried, served) = {
            // Made, and marked close-on-exec, while no turn's program is forked, as in
            // [`Dir::bound`].
            let _making = crate::fence::seat::making();
            std::os::unix::net::UnixStream::pair()?
        };
        served.set_nonblocking(true)?;
        let _entered = self.runtime.enter();
        let (reading, writing) = tokio::net::UnixStream::from_std(served)?.into_split();
        self.runtime.spawn(self.clone().serve(reading, writing));
        Ok(carried)
    }

    /// The kind of callback connection its first line, `first`, says, where that is the turn's:
    /// `callback.hello` with the turn's token, compared in constant time, and a kind there is.
    fn admitted(&self, first: &str) -> Option<String> {
        let said: Value = serde_json::from_str(first).ok()?;
        if said.get("method").and_then(Value::as_str) != Some(HELLO) {
            return None;
        }
        let text = |key: &str| said.get("params")?.get(key)?.as_str();
        let (token, kind) = (text("token")?, text("kind")?);
        let ours = self.token.as_bytes();
        let theirs = token.as_bytes();
        let same = ours.len() == theirs.len() && openssl::memcmp::eq(ours, theirs);
        (same && KINDS.contains(&kind)).then(|| kind.to_owned())
    }

    /// Serves one connection made for the turn, from its first line: one that is not the
    /// turn's, or that says none within [`HELLO_WITHIN`], is closed with nothing written to it.
    async fn serve<R, W>(self, reading: R, mut writing: W)
    where
        R: AsyncRead + Unpin + Send + 'static,
        W: AsyncWrite + Unpin + Send + 'static,
    {
        let mut ended = self.ended.clone();
        if *ended.borrow_and_update() {
            return;
        }
        let mut lines = FramedRead::new(reading, LinesCodec::new_with_max_length(MAX_LINE));
        let first = tokio::select! {
            first = tokio::time::timeout(HELLO_WITHIN, lines.next()) => first,
            _ = ended.changed() => return,
        };
        let kind = first
            .ok()
            .flatten()
            .and_then(Result::ok)
            .and_then(|first| self.admitted(&first));
        let Some(kind) = kind else {
            tracing::info!("closed a callback connection that is not of its turn");
            return;
        };
        if kind == "said" {
            // Never answered, and read as fast as it is written: a preload drops what it cannot
            // write at once, so its lines are handed on, in order, apart from their reading.
            let (told, mut telling) = tokio::sync::mpsc::unbounded_channel::<String>();
            let (callbacks, mut over) = (self.clone(), ended.clone());
            tokio::spawn(async move {
                while let Some(line) = telling.recv().await {
                    let asked = json!({"turn": callbacks.turn, "kind": "said", "line": line});
                    let answered = tokio::select! {
                        answered = (callbacks.call)("turn.callback", asked) => answered,
                        _ = over.changed() => return,
                    };
                    if answered.is_err() {
                        return;
                    }
                }
            });
            loop {
                let line = tokio::select! {
                    line = lines.next() => line,
                    _ = ended.changed() => break,
                };
                let Some(Ok(line)) = line else {
                    break;
                };
                if told.send(line).is_err() {
                    break;
                }
            }
            let _ = writing.shutdown().await;
            return;
        }
        loop {
            let line = tokio::select! {
                line = lines.next() => line,
                _ = ended.changed() => break,
            };
            let Some(Ok(line)) = line else {
                break;
            };
            let asked = json!({"turn": self.turn, "kind": kind, "line": line});
            let answer = tokio::select! {
                answer = (self.call)("turn.callback", asked) => answer,
                _ = ended.changed() => break,
            };
            let Ok(answer) = answer else {
                break;
            };
            if let Some(back) = answer.get("line").and_then(Value::as_str) {
                let wrote = async {
                    writing.write_all(back.as_bytes()).await?;
                    writing.write_all(b"\n").await?;
                    writing.flush().await
                };
                if wrote.await.is_err() {
                    break;
                }
            }
        }
        let _ = writing.shutdown().await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_sweep_takes_away_what_was_left_behind_and_nothing_in_use() {
        let dir = tempfile::tempdir().unwrap();
        let under = dir.path();
        let made = |name: &str, age: Duration| {
            let path = under.join(name);
            std::fs::create_dir(&path).unwrap();
            let then = std::time::SystemTime::now() - age;
            std::fs::File::open(&path)
                .unwrap()
                .set_modified(then)
                .unwrap();
            path
        };
        let left = made("leftxx", SWEPT_AFTER * 2);
        let used = made("usedxx", SWEPT_AFTER * 2);
        let fresh = made("freshx", Duration::ZERO);
        let holding = std::fs::File::open(&used).unwrap();
        locked(&holding).unwrap();
        swept(under);
        assert!(!left.exists());
        assert!(used.exists() && fresh.exists());
    }

    #[test]
    fn a_name_is_quoted_as_the_shell_reads_it() {
        assert_eq!(quoted("tix"), "'tix'");
        assert_eq!(quoted("it's"), "'it'\\''s'");
    }

    #[test]
    fn a_variable_set_replaces_every_earlier_one() {
        let mut env: Vec<(OsString, OsString)> =
            vec![("PATH".into(), "/a".into()), ("PATH".into(), "/b".into())];
        assert_eq!(value_of(&env, "PATH").as_deref(), Some("/b"));
        set(&mut env, "PATH", "/c".into());
        assert_eq!(env, vec![("PATH".into(), "/c".into())]);
    }
}
