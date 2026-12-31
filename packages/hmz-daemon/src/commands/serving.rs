//! `hmz-daemon serve`: a daemon of this machine and its connectors, kept running for as long as this
//! process is there.

use std::io::{BufRead, BufReader};
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::process::{Child, ChildStdout, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;
use serde_json::Value;

use super::control::{is_gone, waits};
use super::{Refused, complains, connector, writes};
use crate::api::is_listener;
use crate::hosts;
use crate::lifecycle::{apart, signals};
use crate::places::{self, Places};
use crate::server::{self, Recorded};
use crate::store::settings;

const TICK: Duration = Duration::from_millis(100);

/// How long after a connector ended it is started again, first and at most.
const RESTARTING: Duration = Duration::from_secs(1);
const RESTARTED: Duration = Duration::from_secs(60);

/// How long after another's daemon ended one is started: its record goes before its hold on this
/// machine does.
const AFTER: Duration = Duration::from_secs(1);

/// How long another daemon is looked for where the one started here ended without ever being this
/// machine's: whoever came first holds the machine before it says so.
const LOOKING: Duration = Duration::from_secs(5);

/// How often another's daemon is asked whether it listens still. One that was killed leaves its
/// record. One that stops listens no more a while before its record goes, so that it has to refuse
/// twice in a row. Rarer than the two seconds after its last client that a detached one goes in,
/// for which this counts as one.
const ASKING: Duration = Duration::from_secs(5);

/// How long what was started here is given to end, once it is told to.
const ENDING: Duration = Duration::from_secs(5);

/// How often it is seen whether the settings were written since.
const SETTINGS: Duration = Duration::from_secs(1);

const NONE: &str = "there is no hmz-connector";
/// What to do about a service that skips a listener, its program being there for its user.
const AGAIN: &str = "A login service looks on the PATH it was installed with: run `hmz-daemon \
                     service install` again after a change of it";

/// The daemon of this machine, as this process has to do with it.
enum Daemon {
    /// One somebody else started, which is let be: asked again whether it listens at a time, and
    /// whether it refused the last time.
    Theirs {
        who: Recorded,
        asked: Instant,
        refused: bool,
    },
    /// None, until one is started at a time.
    Due(Instant),
    /// The one started here, and whether it has been this machine's.
    Ours { child: Child, held: bool },
    /// None, as the one started here was not taken: until when another is looked for.
    Refused { how: ExitStatus, until: Instant },
}

/// A listener, and the connector that opens it.
struct Listener {
    spec: String,
    child: Option<Child>,
    due: Instant,
    pause: Duration,
}

/// Which file the settings are, as it was read: another once somebody wrote them.
type Written = Option<(u64, u64, i64, i64)>;

struct Serving {
    places: Places,
    quiet: bool,
    daemon: Daemon,
    connector: Option<PathBuf>,
    /// The listeners the command line names, which stay whatever the settings say.
    named: Vec<String>,
    listeners: Vec<Listener>,
    /// Those of the settings that nobody is there to open, each said once.
    skipped: Vec<String>,
    /// The connectors told to end, and when each is killed.
    ending: Vec<(Child, Instant)>,
    written: Written,
    looks: Instant,
    /// Whether each was started once: from then on, one that cannot be ends nothing else.
    begun: bool,
}

/// Serves this machine until it is told to stop, and gives the status to end with.
pub fn serve(listen: &[String], quiet: bool) -> u8 {
    let said = Serving::new(listen, quiet).and_then(|mut serving| {
        let said = serving.goes_on();
        serving.ends();
        said
    });
    said.map_or_else(
        |why| {
            complains("serve", &why.message);
            why.status
        },
        |()| 0,
    )
}

impl Serving {
    /// All there is to serve, of which nothing is started yet.
    fn new(listen: &[String], quiet: bool) -> Result<Self, Refused> {
        signals::keeps_serving();
        let places = Places::resolve().map_err(Refused::failed)?;
        places::is_own_dir(&places.machine).map_err(Refused::failed)?;
        let now = Instant::now();
        let mut serving = Self {
            written: written(&places),
            places,
            quiet,
            daemon: Daemon::Due(now),
            connector: None,
            named: listen.to_vec(),
            listeners: Vec::new(),
            skipped: Vec::new(),
            ending: Vec::new(),
            looks: now + SETTINGS,
            begun: false,
        };
        serving.takes(&settings::read(&serving.places.settings_toml()));
        if !listen.is_empty() && serving.connector.is_none() {
            let message = format!("{NONE}; {}", connector::GIVES);
            return Err(Refused::new(4, 0, message));
        }
        Ok(serving)
    }

    /// Has a listener be opened for each that is named now, and none for any other.
    fn takes(&mut self, held: &Value) {
        let set = held["listen"].as_array().into_iter().flatten();
        let set = set.filter_map(|one| one.as_str().filter(|one| is_listener(one)));
        let mut specs: Vec<&str> = Vec::new();
        for one in self.named.iter().map(String::as_str).chain(set) {
            if !specs.contains(&one) {
                specs.push(one);
            }
        }
        if !specs.is_empty() {
            // One that is there goes on being it, where none is found now.
            let found = connector::find(held, &self.places);
            self.connector = found.or(self.connector.take());
        }
        if self.connector.is_none() && self.named.is_empty() {
            let skipped: Vec<String> = specs.drain(..).map(str::to_owned).collect();
            for one in skipped.iter().filter(|one| !is_in(&self.skipped, one)) {
                let gives = connector::GIVES;
                self.says(&format!(
                    "the listener {one} of the settings is skipped: {NONE}; {gives}. {AGAIN}"
                ));
            }
            self.skipped = skipped;
        }
        let gone = self
            .listeners
            .extract_if(.., |one| !specs.contains(&one.spec.as_str()));
        for child in gone.filter_map(|one| one.child) {
            tells_to_end(&child);
            self.ending.push((child, Instant::now() + ENDING));
        }
        for spec in specs {
            if self.listeners.iter().all(|one| one.spec != spec) {
                self.listeners.push(Listener {
                    spec: spec.to_owned(),
                    child: None,
                    due: Instant::now(),
                    pause: RESTARTING,
                });
            }
        }
    }

    /// Reads the settings again where they were written since. Those that cannot be read, as
    /// while somebody edits them, change nothing.
    fn looks_at_settings(&mut self) {
        let now = Instant::now();
        if now < self.looks {
            return;
        }
        self.looks = now + SETTINGS;
        let written = written(&self.places);
        if written == self.written {
            return;
        }
        self.written = written;
        if let Ok(held) = settings::read_settings_json(&self.places.settings_toml()) {
            self.takes(&held);
        }
    }

    fn goes_on(&mut self) -> Result<(), Refused> {
        while signals::told().is_none() {
            self.looks_at_settings();
            let said = self.looks_after_daemon();
            let said = said.and_then(|()| self.looks_after_connectors());
            self.begun = true;
            if said.is_err() {
                // What a signal ended, which this process was sent as well, did not end unasked.
                return signals::told().map_or(said, |_| Ok(()));
            }
            std::thread::sleep(TICK);
        }
        Ok(())
    }

    fn says(&self, what: &str) {
        if !self.quiet {
            complains("serve", what);
        }
    }

    /// The daemon somebody else runs here, where one listens.
    fn another(&self) -> Option<Daemon> {
        let who = server::recorded(&self.places)?;
        self.connects().ok()?;
        Some(Daemon::Theirs {
            who,
            asked: Instant::now() + ASKING,
            refused: false,
        })
    }

    fn connects(&self) -> std::io::Result<()> {
        let mut said = Ok(());
        let asks = waits(async {
            said = server::connects(&self.places).await.map(drop);
            Ok(())
        });
        asks.map_err(|why| std::io::Error::other(why.message))?;
        said
    }

    fn looks_after_daemon(&mut self) -> Result<(), Refused> {
        let now = Instant::now();
        let next = match &mut self.daemon {
            Daemon::Theirs {
                who,
                asked,
                refused,
            } => {
                let who = who.clone();
                let mut has_ended = server::recorded(&self.places).as_ref() != Some(&who);
                if !has_ended && now >= *asked {
                    *asked = now + ASKING;
                    let before = *refused;
                    let refuses = self.connects().is_err_and(|why| is_gone(&why));
                    if let Daemon::Theirs { refused, .. } = &mut self.daemon {
                        *refused = refuses;
                    }
                    has_ended = before && refuses;
                }
                has_ended.then(|| {
                    let pid = who.pid;
                    self.says(&format!("the daemon (pid {pid}) ended; starting one"));
                    Daemon::Due(now + AFTER)
                })
            }
            Daemon::Due(at) if now < *at => None,
            Daemon::Due(_) => Some(match self.another() {
                Some(theirs) => theirs,
                None => Daemon::Ours {
                    child: runs().map_err(|why| {
                        Refused::failed(format!("the daemon cannot be started: {why}"))
                    })?,
                    held: false,
                },
            }),
            Daemon::Ours { child, held } => {
                let is_it = |who: Recorded| u32::try_from(who.pid) == Ok(child.id());
                *held = *held || server::recorded(&self.places).is_some_and(is_it);
                match child.try_wait().map_err(Refused::failed)? {
                    Some(how) if *held => return Err(exited(how)),
                    Some(how) => Some(Daemon::Refused {
                        how,
                        until: now + LOOKING,
                    }),
                    None => None,
                }
            }
            Daemon::Refused { how, until } => {
                let (how, until) = (*how, *until);
                let theirs = self.another();
                if theirs.is_none() && now > until {
                    return Err(exited(how));
                }
                theirs
            }
        };
        if let Some(next) = next {
            self.daemon = next;
        }
        Ok(())
    }

    fn looks_after_connectors(&mut self) -> Result<(), Refused> {
        let Some(program) = &self.connector else {
            return Ok(());
        };
        let now = Instant::now();
        self.ending.retain_mut(|(child, until)| {
            let is_there = matches!(child.try_wait(), Ok(None));
            if is_there && now > *until {
                let _ = child.kill();
            }
            is_there
        });
        let mut said = Vec::new();
        for one in &mut self.listeners {
            let ended = if let Some(child) = &mut one.child {
                let Some(how) = child.try_wait().map_err(Refused::failed)? else {
                    continue;
                };
                format!("the connector of {} ended with {how}", one.spec)
            } else if now < one.due {
                continue;
            } else {
                match connects(program, &one.spec) {
                    Ok(mut child) => {
                        if let Some(routes) = child.stdout.take() {
                            std::thread::spawn(|| announces(routes));
                        }
                        one.child = Some(child);
                        continue;
                    }
                    // Its program may be being replaced, for which nothing that runs is ended.
                    Err(why) if self.begun => {
                        format!("the connector of {} cannot be started: {why}", one.spec)
                    }
                    Err(why) => {
                        let at = program.display();
                        return Err(Refused::failed(format!("{at} cannot be started: {why}")));
                    }
                }
            };
            one.child = None;
            let again = one.pause.as_secs();
            said.push(format!("{ended}; starting it again in {again} s"));
            one.due = now + one.pause;
            one.pause = (one.pause * 2).min(RESTARTED);
        }
        if signals::told().is_none() {
            said.iter().for_each(|one| self.says(one));
        }
        Ok(())
    }

    /// Has all that was started here end. What it does not reach is not its own.
    fn ends(&mut self) {
        let ours = match &mut self.daemon {
            Daemon::Ours { child, .. } => Some(child),
            _ => None,
        };
        let connectors = self
            .listeners
            .iter_mut()
            .filter_map(|one| one.child.as_mut());
        let ending = self.ending.iter_mut().map(|(child, _)| child);
        let mut left: Vec<&mut Child> = connectors.chain(ending).chain(ours).collect();
        let still = |child: &mut &mut Child| matches!(child.try_wait(), Ok(None));
        left.retain_mut(still);
        for one in &left {
            tells_to_end(one);
        }
        let until = Instant::now() + ENDING;
        while !left.is_empty() && Instant::now() < until {
            std::thread::sleep(TICK / 10);
            left.retain_mut(still);
        }
        for one in left {
            let _ = one.kill();
            let _ = one.wait();
        }
    }
}

/// Tells a child to end, which is not waited for yet, so that its number is its own still.
fn tells_to_end(child: &Child) {
    let _ = kill(Pid::from_raw(child.id().cast_signed()), Signal::SIGTERM);
}

fn is_in(all: &[String], one: &str) -> bool {
    all.iter().any(|held| held == one)
}

fn written(places: &Places) -> Written {
    let at = places.settings_toml().metadata().ok()?;
    Some((at.ino(), at.len(), at.mtime(), at.mtime_nsec()))
}

fn exited(how: ExitStatus) -> Refused {
    Refused::failed(format!("the daemon ended with {how}"))
}

/// Starts the daemon: this very program, which asks the login shell for its environment itself.
fn runs() -> std::io::Result<Child> {
    let mut command = hosts::myself()?;
    apart(&mut command);
    command.arg("run").spawn()
}

/// Starts the connector of a listener.
///
/// On Linux it is told to end by the kernel as the thread that starts it is no longer there, which
/// is this process's main one: one left behind would hold its port against the next one's.
fn connects(program: &PathBuf, spec: &str) -> std::io::Result<Child> {
    let mut command = Command::new(program);
    apart(&mut command);
    match spec.strip_prefix("tcp://") {
        Some(at) => command.args(["tcp", at]),
        None => command.arg(spec),
    };
    command.stdin(Stdio::null()).stdout(Stdio::piped());
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::process::CommandExt;

        let parent = nix::unistd::getpid();
        let ties = move || {
            // SAFETY: plain system calls. A signal of now on is to end it, rather than to be kept
            // by a handler that goes as the program runs.
            unsafe {
                libc::signal(libc::SIGTERM, libc::SIG_DFL);
                if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM as libc::c_ulong) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
            }
            if nix::unistd::getppid() != parent {
                return Err(std::io::ErrorKind::Interrupted.into());
            }
            Ok(())
        };
        // SAFETY: async-signal-safe calls alone, and nothing allocated.
        unsafe { command.pre_exec(ties) };
    }
    command.spawn()
}

/// Passes on each route a connector says it listens on, until it writes no more.
fn announces(routes: ChildStdout) {
    for line in BufReader::new(routes).split(b'\n').map_while(Result::ok) {
        let line = String::from_utf8_lossy(&line);
        if !line.trim().is_empty() {
            writes(&format!("hmz-daemon serve: listening on {}", line.trim()));
        }
    }
}
