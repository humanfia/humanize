//! `coganchor attach anchor|cog`: run on a machine down its road, this user's shared anchor or
//! cog there as a control channel on standard input and output.
//!
//! The node listens on `<kind>.sock` in the machine directory
//! ([`crate::transport::road::machine`]), its record `<kind>.json` beside it
//! ([`crate::node::daemon`]). One of this very build (the record's `digest` is this
//! program's, [`crate::transport::ship::own`]) is spliced to at once, or refused where it was
//! started without a capability that is asked for. One of another build is
//! told `SIGUSR1`, to drain: it stops listening and gives up its lock, serving the channels it
//! has to their end, while this starts one of its own build in its place. Where none listens,
//! one is started (`coganchor <kind> --listen unix:… --record … --idle …`, held apart from
//! this); a race with another `attach` starting one at the same time is lost quietly, and the
//! winner's is used. Only a socket that is not there, or that nobody listens on, is taken for
//! none listening: any other failure to connect is tried again until it gives way or time is
//! up, and a node that holds the lock without listening is waited for, never signalled.
//!
//! The splice carries bytes unread both ways; an end of standard input ends the channel's
//! writing half, and the node ending the channel ends this, with status 0.

use std::fs::File;
use std::io::{self, Read};
use std::mem::ManuallyDrop;
use std::net::Shutdown;
use std::os::fd::FromRawFd;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use crate::cli::{AttachArgs, AttachNodeArgs, parse_capabilities};
use crate::exit;

/// A shared node `attach` reaches.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Node,
    Anchor,
    Cog,
}

impl Kind {
    /// Its mode of `coganchor`, which also names its files in the machine directory.
    pub fn name(self) -> &'static str {
        match self {
            Kind::Node => "node",
            Kind::Anchor => "anchor",
            Kind::Cog => "cog",
        }
    }

    /// Its socket in the machine directory: `node.sock`, `anchor.sock`, or `cog.sock`.
    pub fn socket(self) -> String {
        format!("{}.sock", self.name())
    }

    /// Its record in the machine directory, `<kind>.json`; `<kind>.json.lock` is its lock.
    pub fn record(self) -> String {
        format!("{}.json", self.name())
    }

    /// Its name with its article, as a sentence says it.
    fn spoken(self) -> &'static str {
        match self {
            Kind::Node => "a node",
            Kind::Anchor => "an anchor",
            Kind::Cog => "a cog",
        }
    }
}

/// How long a node is given to come to listen.
const STARTING: Duration = Duration::from_secs(30);
/// How long between two tries.
const AGAIN: Duration = Duration::from_millis(100);

/// The longest path a Unix socket is reached by, in bytes: macOS's, the shorter of the two.
pub(crate) const LONGEST: usize = 103;

/// Runs `coganchor attach anchor` or `coganchor attach cog`.
pub fn main(kind: Kind, args: AttachArgs) -> i32 {
    run_attach(kind, None, args.idle, args.log_level.as_deref())
}

/// Runs `coganchor attach node --cap ...`.
pub fn main_node(args: AttachNodeArgs) -> i32 {
    let caps = match parse_capabilities(&args.cap) {
        Ok(caps) => caps.join(","),
        Err(why) => {
            eprintln!("hmz: {why}");
            return exit::USAGE;
        }
    };
    run_attach(Kind::Node, Some(caps), args.idle, args.log_level.as_deref())
}

fn run_attach(kind: Kind, cap: Option<String>, idle: f64, log_level: Option<&str>) -> i32 {
    crate::log::init(log_level, "warning");
    if !(idle > 0.0 && idle.is_finite()) {
        eprintln!("hmz: --idle must be a positive number of seconds");
        return exit::USAGE;
    }
    let machine = match crate::transport::road::machine() {
        Ok(machine) => machine,
        Err(error) => return exit::failed(error),
    };
    let mine = match crate::transport::ship::own() {
        Ok(digest) => digest,
        Err(error) => return exit::failed(format!("cannot tell which build this is: {error}")),
    };
    let socket = machine.join(kind.socket());
    let record = machine.join(kind.record());
    let held = format!("it is held by another {}", kind.name());
    let deadline = Instant::now() + STARTING;
    let mut drained: Option<i32> = None;
    let mut last = held.clone();
    loop {
        match connect(&socket) {
            Ok(stream) => {
                // A listener another user put there is no node of this user's, nor absent:
                // refused at once, never waited out, and never a reason to start one.
                let stream = match crate::detach::mine(stream, &socket) {
                    Ok(stream) => stream,
                    Err(why) => return exit::failed(why),
                };
                // Connected, so the record is that of the node holding the lock: it is written
                // before the socket is bound.
                match running(&record) {
                    (Some(digest), _, offered) if digest == mine => {
                        let lacks: Vec<&str> = (cap.iter().flat_map(|cap| cap.split(',')))
                            .filter(|one| !offered.iter().any(|cap| cap == one))
                            .collect();
                        if lacks.is_empty() {
                            return splice(stream);
                        }
                        return exit::failed(format!(
                            "the {} that listens on {} was started without --cap {}",
                            kind.name(),
                            socket.display(),
                            lacks.join(",")
                        ));
                    }
                    (_, Some(pid), _) => {
                        drop(stream);
                        drain(pid, &mut drained);
                    }
                    // A record not readable yet: asked again.
                    (_, None, _) => drop(stream),
                }
            }
            Err(error) if none_listens(&error) => {
                match start(kind, cap.as_deref(), &socket, &record, idle, log_level) {
                    Started::Listening => continue,
                    // Held by a node starting this moment, or one draining.
                    Started::Held => last = held.clone(),
                    Started::Failed(why) => return exit::failed(why),
                }
            }
            Err(error) => last = error.to_string(),
        }
        if Instant::now() >= deadline {
            return exit::failed(format!(
                "no {} came to listen on {}: {last}",
                kind.name(),
                socket.display()
            ));
        }
        std::thread::sleep(AGAIN);
    }
}

/// Whether a failure to connect says that no node listens: no socket, or nobody on it.
fn none_listens(error: &io::Error) -> bool {
    matches!(
        error.kind(),
        io::ErrorKind::NotFound | io::ErrorKind::ConnectionRefused
    )
}

/// What the record says of the node: the digest of its build, its pid and its capabilities.
fn running(record: &Path) -> (Option<String>, Option<i32>, Vec<String>) {
    let said = std::fs::read(record)
        .ok()
        .and_then(|raw| serde_json::from_slice::<serde_json::Value>(&raw).ok())
        .unwrap_or_default();
    let digest = said
        .get("digest")
        .and_then(serde_json::Value::as_str)
        .map(str::to_owned);
    let pid = said
        .get("pid")
        .and_then(serde_json::Value::as_i64)
        .and_then(|pid| i32::try_from(pid).ok())
        .filter(|pid| *pid > 1);
    let offered = said
        .get("capabilities")
        .and_then(|listed| serde_json::from_value(listed.clone()).ok())
        .unwrap_or_default();
    (digest, pid, offered)
}

/// Tells the node `pid` to drain, once.
fn drain(pid: i32, drained: &mut Option<i32>) {
    if *drained == Some(pid) {
        return;
    }
    *drained = Some(pid);
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(pid),
        nix::sys::signal::Signal::SIGUSR1,
    );
}

/// How starting a node went.
enum Started {
    Listening,
    /// Another node holds the lock.
    Held,
    Failed(String),
}

/// Starts a node of this build on `socket`, held apart from this.
fn start(
    kind: Kind,
    cap: Option<&str>,
    socket: &Path,
    record: &Path,
    idle: f64,
    log_level: Option<&str>,
) -> Started {
    let program = match crate::transport::ship::myself() {
        Ok(program) => program,
        Err(error) => return Started::Failed(format!("cannot find this program: {error}")),
    };
    let mut command = Command::new(program);
    command.arg(kind.name());
    if let Some(cap) = cap {
        command.arg("--cap").arg(cap);
    }
    command
        .arg(format!("--listen=unix:{}", socket.display()))
        .arg("--record")
        .arg(record)
        .arg(format!("--idle={idle}"));
    if let Some(level) = log_level {
        command.arg(format!("--log-level={level}"));
    }
    let done = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output();
    let done = match done {
        Ok(done) => done,
        Err(error) => {
            return Started::Failed(format!("cannot start {}: {error}", kind.spoken()));
        }
    };
    let said = String::from_utf8_lossy(&done.stdout);
    if done.status.success() && said.starts_with("listening ") {
        return Started::Listening;
    }
    let why = String::from_utf8_lossy(&done.stderr);
    let why = why.trim();
    if why.contains(" is held by pid ") {
        return Started::Held;
    }
    let why = why.strip_prefix("hmz: ").unwrap_or(why);
    Started::Failed(if why.is_empty() {
        format!("the {} could not be started", kind.name())
    } else {
        why.to_owned()
    })
}

/// Connects to `socket` however long its path: one too long for an address is reached from
/// inside its directory, which is safe only in a process with a single thread, as this one and
/// the callback programs ([`crate::callbacks`]) are while they connect.
pub(crate) fn connect(socket: &Path) -> io::Result<UnixStream> {
    if socket.as_os_str().len() <= LONGEST {
        return UnixStream::connect(socket);
    }
    let (Some(directory), Some(name)) = (socket.parent(), socket.file_name()) else {
        return UnixStream::connect(socket);
    };
    let was: PathBuf = std::env::current_dir()?;
    std::env::set_current_dir(directory)?;
    let connected = UnixStream::connect(name);
    std::env::set_current_dir(was)?;
    connected
}

/// Carries standard input to `stream` and `stream` to standard output, unread, until the
/// node ends the channel.
fn splice(stream: UnixStream) -> i32 {
    let mut sending = match stream.try_clone() {
        Ok(sending) => sending,
        Err(error) => return exit::failed(error),
    };
    std::thread::spawn(move || {
        // SAFETY: descriptor 0 is this process's standard input, read here alone and never
        // closed (the `File` is not dropped).
        let mut input = ManuallyDrop::new(unsafe { File::from_raw_fd(0) });
        let _ = io::copy(&mut *input, &mut sending);
        let _ = sending.shutdown(Shutdown::Write);
    });
    // SAFETY: as above, descriptor 1, written here alone and unbuffered.
    let mut output = ManuallyDrop::new(unsafe { File::from_raw_fd(1) });
    let mut receiving = stream;
    let mut buffer = vec![0u8; 64 * 1024];
    loop {
        match receiving.read(&mut buffer) {
            Ok(0) => break,
            Ok(n) => {
                if io::Write::write_all(&mut *output, &buffer[..n]).is_err() {
                    break;
                }
            }
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }
    0
}
