//! Processes of a pipe: that whose standard input and output are its carrier --
//! `hmz-connector stdio` on this Mac, in WSL or over `ssh` -- and those that see to it first that
//! there is one, each kept so that closing the pipe or quitting the app stops it as `child.rs`
//! stops every child.

use std::cell::RefCell;
use std::ffi::OsStr;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, LazyLock, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::runtime::Handle;

use super::Stream;
use super::place::Place;
use crate::child::{self, Child};
use crate::lock;
use crate::programs::{self, Carrier, Fetches, Found, Machine, Release, script};
use crate::shell_env::Env;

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

    /// Whether the pipe is closed.
    pub fn ended(&self) -> bool {
        lock(&self.0).is_none()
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

/// What `hmz-connector stdio` writes before the daemon's first byte, and what the
/// carrier begins after.
const SYNC: &[u8] = b"{\"hmz\":\"stdio/1\"}\n";

/// How many bytes may come before [`SYNC`] hold it.
const SYNCING: usize = 1 << 16;

/// Reads `out` up to and including the first [`SYNC`] -- what a shell printed before
/// `hmz-connector` ran -- and answers what came after it in the same reads; None where `out` ended first.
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

/// What the script says last on its standard error where it carries a pipe over `ssh`, before
/// ` end`.
static OVER: LazyLock<String> = LazyLock::new(programs::token);

/// The carrier a started process's standard input and output are, from after the line
/// [`SYNC`], its standard error logged line by line and its last line kept. On Windows, the
/// first line a `wsl.exe` says there is the pid in WSL of what it runs, for what runs at `place`.
/// A `secret` is written first, as the line `{"secret":"<secret>"}`, before any byte of the page.
pub fn carried(
    kid: &Arc<Child>,
    said: &Said,
    place: Option<Place>,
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
    let id = kid.id();
    let (ended, errors) = mpsc::channel::<()>();
    let over = Arc::new(AtomicBool::new(false));
    let is_over = over.clone();
    thread::spawn(move || {
        let _ended = ended;
        let mut place = place;
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            if place
                .take()
                .is_some_and(|place| place.is_its_pid(id, &line))
            {
                continue;
            }
            // What `wsl.exe` says of itself is UTF-16.
            let line = line.replace('\0', "");
            if line.strip_prefix(OVER.as_str()) == Some(" end") {
                is_over.store(true, Ordering::SeqCst);
                break;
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
    let (heard, hear) = mpsc::sync_channel(4);
    thread::spawn(move || {
        let mut chunk = vec![0; 1 << 14];
        let first = synced(&mut stdout).transpose();
        let goes_on = matches!(first, Some(Ok(_)));
        if first.is_some_and(|first| heard.send(first).is_err()) || !goes_on {
            return;
        }
        while let Ok(n @ 1..) = stdout.read(&mut chunk) {
            if heard.send(Ok(chunk[..n].to_owned())).is_err() {
                break;
            }
        }
    });
    let ending = kid.clone();
    thread::spawn(move || {
        let mut gone: Option<Instant> = None;
        let mut why = None;
        loop {
            match hear.recv_timeout(Duration::from_millis(250)) {
                Ok(Ok(chunk)) => {
                    if reading.block_on(to.write_all(&chunk)).is_err() {
                        break;
                    }
                }
                Ok(Err(first)) => why = Some(first),
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                // What a login profile left behind may hold it open after the process.
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    if gone.is_some_and(|gone| gone.elapsed() >= child::LINGERING) {
                        break;
                    }
                    let over = over.load(Ordering::SeqCst);
                    if gone.is_none() && (over || !matches!(ending.try_wait(), Ok(None))) {
                        gone = Some(Instant::now());
                    }
                }
            }
        }
        // Ended once what it said last on its standard error is kept -- unless something it
        // left behind holds its standard error open.
        let _ = errors.recv_timeout(Duration::from_secs(1));
        if let Some(why) = why {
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
        // Its end of input: `hmz-connector stdio` exits on it.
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

/// Starts the `hmz-connector` at `place` that the script finds for `version`, with `route` where
/// one is given.
fn connected(
    kids: &Kids,
    place: &Place,
    version: &str,
    route: Option<&str>,
) -> Result<Arc<Child>, String> {
    // That it ended, `ssh` may not tell.
    let over = match place {
        Place::Ssh(_) => OVER.as_str(),
        _ => "",
    };
    let argv = script::asks("connect", &[version, route.unwrap_or_default(), over]);
    kids.spawn(piped(&mut place.command(&argv)))
}

/// Starts the program `config.json` names, an `hmz-connector` or an `hmz` that runs one, in the
/// login environment.
pub fn named(
    kids: &Kids,
    program: &Path,
    env: &Env,
    route: Option<&str>,
) -> Result<Arc<Child>, String> {
    let mut command = crate::hmz::command(program, env);
    if program.file_name() != Some(OsStr::new("hmz-connector")) {
        command.arg("connector");
    }
    command.arg("stdio");
    if let Some(route) = route {
        command.args(["--route", route]);
    }
    kids.spawn(piped(&mut command))
}

/// What is asked of a machine before a pipe is opened there.
pub struct Reached<'a> {
    pub machine: Machine<'a>,
    /// What it is called where the user reads of it.
    pub host: &'a str,
    /// The app's version.
    pub version: &'a str,
    /// Its release, None where nothing is to be put there.
    pub release: Option<&'a Release>,
    /// Downloads its programs here, for a machine that cannot.
    pub fetches: &'a Fetches<'a>,
    /// Told the state and what was said last.
    pub say: &'a dyn Fn(&'static str, &str),
    /// Called once the state is `asking`: waits for the user's answer, true to install. None
    /// where the machine is the user's own, and nobody is asked.
    pub asked: Option<&'a dyn Fn() -> bool>,
}

impl Reached<'_> {
    /// Starts `hmz-connector stdio` there, with `route` where one is given: that of the app's
    /// release, put there first where it is not there, or, where the user would not have that or
    /// it failed, what is there of another.
    pub fn opened(&self, route: Option<&str>) -> Result<Arc<Child>, String> {
        let Machine { kids, place, .. } = self.machine;
        let mut found = self.machine.probe(self.version)?;
        // One at a time on the user's own machine: the page may open several pipes there at once.
        let mut one = None;
        if found.carrier != Carrier::Own && self.release.is_some() && self.asked.is_none() {
            one = PUTTING.try_lock().ok();
            if one.is_none() {
                (self.say)("installing", &format!("hmz {}", self.version));
                one = Some(lock(&PUTTING));
                found = self.machine.probe(self.version)?;
                if found.carrier == Carrier::Own {
                    (self.say)("connecting", "");
                }
            }
        }
        if found.carrier != Carrier::Own
            && let Some(release) = self.release
            && self.agreed(&found)
        {
            let last = RefCell::new(String::new());
            let tell = |line: &str| {
                if *last.borrow() != line {
                    line.clone_into(&mut last.borrow_mut());
                    (self.say)("installing", line);
                }
            };
            match self.machine.provision(release, &found, self.fetches, &tell) {
                Ok(()) => (self.say)("connecting", ""),
                Err(why) if found.carrier == Carrier::None => return Err(why),
                Err(why) => {
                    log::warn!("{why}");
                    let there = found.named();
                    let ours = &release.version;
                    let kept = if self.lacks_its_programs(&found) {
                        format!(
                            "{there} is there without its programs, which could not be put there: \
                             {why}"
                        )
                    } else {
                        format!("{there} is there: hmz {ours} could not be put there: {why}")
                    };
                    (self.say)("connecting", &kept);
                }
            }
        } else if found.carrier == Carrier::None {
            return Err(match found.version {
                None => self.missing(),
                Some(_) => format!(
                    "{} on {} is too old to be reached: it has no daemon command.",
                    found.named(),
                    self.host
                ),
            });
        }
        drop(one);
        connected(kids, place, self.version, route)
    }

    /// Whether the programs may be put there: on a machine that is the user's own at once, and
    /// on another once the user said so. A no is kept while the app runs where there is something
    /// to go on with, which is not asked about again.
    fn agreed(&self, found: &Found) -> bool {
        let Some(asked) = self.asked else {
            return true;
        };
        let name = self.machine.name;
        let goes_on = found.carrier != Carrier::None;
        if goes_on && lock(&DECLINED).iter().any(|one| one == name) {
            return false;
        }
        let ours = &self.version;
        let there = found.named();
        let why = if self.lacks_its_programs(found) {
            format!("{there} is there without its programs.")
        } else if goes_on {
            format!("{there} is there, and not hmz {ours}.")
        } else if found.version.is_some() {
            format!("{there} is there, and is too old to be reached.")
        } else {
            self.missing()
        };
        (self.say)("asking", &why);
        let yes = asked();
        if yes {
            (self.say)("installing", &format!("hmz {ours}"));
        } else if goes_on {
            lock(&DECLINED).push(name.to_owned());
        }
        yes
    }

    /// Whether what is there is the `hmz` of the app's own release alone: it can carry a pipe only
    /// once it has fetched the programs itself.
    fn lacks_its_programs(&self, found: &Found) -> bool {
        found.carrier == Carrier::Other && found.version.as_deref() == Some(self.version)
    }

    fn missing(&self) -> String {
        format!("hmz is not installed on {}.", self.host)
    }
}

/// Held while programs are put on this machine, or in WSL.
static PUTTING: Mutex<()> = Mutex::new(());

/// The routes whose user would not have the programs put there, and that have others.
static DECLINED: Mutex<Vec<String>> = Mutex::new(Vec::new());
