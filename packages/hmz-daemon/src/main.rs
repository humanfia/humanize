//! `hmz-daemon` (`protocol/daemon/hmz-daemon.1.scd`).

use std::fs::File;
use std::io::Write;
use std::os::fd::{FromRawFd, RawFd};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{Parser, Subcommand};
use hmz_daemon::api::workspace;
use hmz_daemon::{runner, server};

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

/// Drops the entries of `PATH` that are not whole paths, for this process and all it starts: a
/// program found by name comes from a directory named in full.
fn path_kept_absolute() {
    let path = std::env::var_os("PATH").unwrap_or_default();
    let kept: Vec<_> = std::env::split_paths(&path)
        .filter(|one| one.is_absolute())
        .collect();
    let path = match std::env::join_paths(&kept) {
        Ok(path) if !path.is_empty() => path,
        _ => "/bin:/usr/bin".into(),
    };
    // SAFETY: before any other thread is started.
    unsafe { std::env::set_var("PATH", path) };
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
    let home = std::env::var_os("HOME").map(PathBuf::from);
    if !home.is_some_and(|home| std::env::set_current_dir(home).is_ok()) {
        std::env::set_current_dir("/")?;
    }
    Ok(())
}

fn runs<T>(does: impl Future<Output = anyhow::Result<T>>) -> anyhow::Result<T> {
    let threads = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?;
    let said = threads.block_on(does);
    threads.shutdown_background();
    said
}

fn main() -> ExitCode {
    let command = Cli::parse().command;
    path_kept_absolute();
    let mut telling = Telling(None);
    let said = match command {
        Commands::Run => runs(server::serves(true, || {})),
        Commands::Daemon { ready_fd } => {
            telling = Telling::new(ready_fd);
            detaches()
                .map_err(Into::into)
                .and_then(|()| runs(server::serves(false, || telling.says("listening"))))
        }
        Commands::Runner {
            workspace,
            slot,
            ready_fd,
        } => {
            telling = Telling::new(ready_fd);
            runs(runner::holds(&workspace, &slot, || {
                telling.says("listening")
            }))
        }
    };
    let Err(why) = said else {
        return ExitCode::SUCCESS;
    };
    let why = format!("{why:#}");
    eprintln!("hmz-daemon: {why}");
    telling.says(&why);
    ExitCode::FAILURE
}
