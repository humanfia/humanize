//! `hmz-daemon` (`protocol/daemon/hmz-daemon.1.scd`).
// `lifecycle::logs` instead: that panics where the log cannot be written.
#![deny(clippy::print_stderr)]

use std::fs::File;
use std::io::Write;
use std::num::NonZeroUsize;
use std::os::fd::{FromRawFd, RawFd};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{Args, Parser, Subcommand};
use hmz_daemon::api::{self, workspace};
use hmz_daemon::commands::{self, Doing};
use hmz_daemon::lifecycle::telemetry;
use hmz_daemon::places::Places;
use hmz_daemon::{lifecycle, plugins, reach, runner, server};

#[derive(Parser)]
#[command(
    name = "hmz-daemon",
    version = concat!(env!("CARGO_PKG_VERSION"), " (protocol 4.16.0)"),
    about = "This machine's Humanize daemon, and the runner of one host"
)]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Serves this machine in the foreground until SIGINT or SIGTERM.
    Run,
    /// Says whether a daemon of this machine runs. Starts none.
    Status(Written),
    /// Stops the daemon of this machine. Its runners go on.
    Stop(Written),
    /// Keeps a daemon of this machine and its connectors running until SIGINT or SIGTERM.
    Serve {
        /// A listener beside those of the setting `listen`: tcp://ADDR:PORT or p2p. Repeatable.
        #[arg(long, value_name = "SPEC", value_parser = listener)]
        listen: Vec<String>,
        /// Do not say what is skipped, or started again.
        #[arg(short, long, conflicts_with = "verbose")]
        quiet: bool,
        /// Without effect.
        #[arg(short, long)]
        verbose: bool,
        /// Without effect.
        #[arg(long)]
        no_color: bool,
    },
    /// Manages the login service that runs `serve` of this program.
    Service {
        #[command(subcommand)]
        doing: Service,
    },
    /// Brings Humanize's own drivers and the Python environments they and flows run in.
    Fetch,
    /// Detaches, and serves this machine until nobody is left.
    Daemon {
        /// An inherited descriptor `listening`, or why not, is written to.
        #[arg(long, value_parser = writable)]
        ready_fd: Option<RawFd>,
    },
    /// Holds the runs of one host. The daemon starts it.
    Runner {
        /// The workspace, as a whole path.
        #[arg(long, value_parser = whole)]
        workspace: PathBuf,
        /// Which of its hosts: empty for its own, or chat:HEX, ai:HEX or exec:HEX.
        #[arg(long, default_value = "", value_parser = slot)]
        slot: String,
        /// An inherited descriptor `listening`, or why not, is written to.
        #[arg(long, value_parser = writable)]
        ready_fd: Option<RawFd>,
    },
}

/// How a command writes what it did.
#[derive(Args)]
struct Written {
    /// Write one JSON document.
    #[arg(long)]
    json: bool,
}

#[derive(Subcommand)]
enum Service {
    /// Writes, enables and starts it.
    Install(Written),
    /// Stops, disables and removes it.
    Uninstall(Written),
    /// Says whether it is installed, enabled and active.
    Status(Written),
}

fn listener(said: &str) -> Result<String, String> {
    let is_one = api::is_listener(said).then(|| said.to_owned());
    is_one.ok_or_else(|| "neither tcp://ADDR:PORT nor p2p".to_owned())
}

fn writable(said: &str) -> Result<RawFd, String> {
    let fd: RawFd = said.parse().map_err(|_| "not a descriptor".to_owned())?;
    // SAFETY: a query of a descriptor by its number, which may be nobody's.
    let how = unsafe { libc::fcntl(fd, libc::F_GETFL) };
    if fd <= 2 || how < 0 || how & libc::O_ACCMODE == libc::O_RDONLY {
        return Err("not a descriptor to write to".to_owned());
    }
    Ok(fd)
}

fn whole(said: &str) -> Result<PathBuf, String> {
    let at = Path::new(said);
    let whole = at.is_absolute().then(|| at.to_owned());
    whole.ok_or_else(|| "not a whole path".to_owned())
}

fn slot(said: &str) -> Result<String, String> {
    workspace::slot(Some(said), false).map_err(|why| why.message)
}

/// Whoever waits for a daemon or a runner to come up, told once, of either.
struct Telling(Option<File>);

impl Telling {
    fn new(fd: Option<RawFd>) -> Self {
        // SAFETY: checked open as it was read, and owned here alone from now on.
        Self(fd.map(|fd| unsafe {
            libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC);
            File::from_raw_fd(fd)
        }))
    }

    fn says(&mut self, said: &str) {
        if let Some(mut to) = self.0.take() {
            let _ = writeln!(to, "{}", said.replace('\n', " "));
        }
    }
}

/// Goes on as nobody's child, in a session of its own that it does not lead.
fn detaches() -> std::io::Result<()> {
    // SAFETY: no other thread runs yet, and each parent exits without unwinding.
    unsafe {
        for leads in [true, false] {
            match libc::fork() {
                0 if leads && libc::setsid() < 0 => return Err(std::io::Error::last_os_error()),
                0 => {}
                pid if pid < 0 => return Err(std::io::Error::last_os_error()),
                _ => libc::_exit(0),
            }
        }
    }
    let home = hmz_daemon::places::home();
    if !home.is_some_and(|home| std::env::set_current_dir(home).is_ok()) {
        std::env::set_current_dir("/")?;
    }
    Ok(())
}

/// How many threads a runner works on at most, one for each processor up to there. It holds one
/// host, for the few clients of it, and what blocks has threads of its own: more would only add up,
/// for a machine has as many runners as hosts are open on it.
const HOSTING: usize = 4;

/// How many processors this process may use.
fn processors() -> usize {
    std::thread::available_parallelism().map_or(1, NonZeroUsize::get)
}

/// Runs something to its end on so many threads. They are always said: tokio would ask
/// TOKIO_WORKER_THREADS for them, which is not among what a daemon reads, and panic at what is no
/// number there.
fn runs<T>(workers: usize, does: impl Future<Output = anyhow::Result<T>>) -> anyhow::Result<T> {
    let threads = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(workers)
        .enable_all()
        .build()?;
    telemetry::carried(threads, does)
}

fn main() -> ExitCode {
    let command = Cli::parse().command;
    lifecycle::leaves_no_core();
    // As it was given, for the service that is to have it.
    let path = std::env::var_os("PATH");
    // SAFETY: nothing has started another thread.
    unsafe {
        // What `serve` starts has the environment of `serve`, and takes it from its own.
        if !matches!(command, Commands::Serve { .. }) {
            plugins::takes_filled_in();
        }
        reach::path_kept_absolute();
    }
    let mut telling = Telling(None);
    let said = match command {
        Commands::Status(how) => {
            return commands::tells("status", commands::status(), how.json).into();
        }
        Commands::Stop(how) => return commands::tells("stop", commands::stop(), how.json).into(),
        Commands::Serve { listen, quiet, .. } => {
            // SAFETY: as above.
            unsafe { reach::home_kept() };
            return commands::serve(&listen, quiet).into();
        }
        Commands::Service { doing } => {
            let (doing, how) = match doing {
                Service::Install(how) => (Doing::Install, how),
                Service::Uninstall(how) => (Doing::Uninstall, how),
                Service::Status(how) => (Doing::Status, how),
            };
            return commands::tells("service", commands::service(doing, path), how.json).into();
        }
        Commands::Fetch => {
            // SAFETY: as above.
            unsafe { reach::home_kept() };
            return commands::tells("fetch", commands::fetch(), false).into();
        }
        Commands::Run => {
            lifecycle::signals::keeps();
            // SAFETY: as above.
            unsafe {
                reach::home_kept();
                reach::takes_login();
            }
            runs(processors(), server::serves(true, |_| {}))
        }
        Commands::Daemon { ready_fd } => {
            telling = Telling::new(ready_fd);
            lifecycle::signals::keeps();
            // SAFETY: as above.
            unsafe { reach::home_kept() };
            let listens = |places: &Places| {
                if let Err(why) = lifecycle::writes_to_log(places) {
                    lifecycle::logs(format_args!("daemon.log cannot be written: {why}"));
                }
                telling.says("listening");
            };
            detaches()
                .map_err(Into::into)
                .and_then(|()| runs(processors(), server::serves(false, listens)))
        }
        Commands::Runner {
            workspace,
            slot,
            ready_fd,
        } => {
            telling = Telling::new(ready_fd);
            // SAFETY: as above.
            unsafe { reach::home_kept() };
            let ready = || telling.says("listening");
            let workers = processors().min(HOSTING);
            runs(workers, runner::holds(&workspace, &slot, ready)).map(|()| 0)
        }
    };
    let why = match said {
        Ok(status) => return ExitCode::from(status),
        Err(why) => format!("{why:#}"),
    };
    // Told first: whoever waits for it learns it whatever becomes of the log.
    telling.says(&why);
    lifecycle::logs(&why);
    ExitCode::FAILURE
}
