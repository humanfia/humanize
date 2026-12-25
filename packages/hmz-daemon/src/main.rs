//! `hmz-daemon` CLI entrypoint (`protocol/daemon/hmz-daemon.1.scd`).

use clap::{Parser, Subcommand};

#[derive(Parser)]
#[command(
    name = "hmz-daemon",
    version,
    about = "Humanize local JSON-RPC daemon, plugin supervisor, and workspace runner"
)]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Run the daemon in the foreground on daemon.sock and ingress.sock.
    Run,
    /// Detach into a background daemon via POSIX double-fork.
    Daemon {
        /// File descriptor to write READY to once sockets are bound.
        #[arg(long = "ready-fd")]
        ready_fd: Option<i32>,
    },
    /// Run a workspace host runner process.
    Runner {
        /// Workspace path owned by this runner.
        #[arg(long)]
        workspace: String,
        /// Optional host slot name (defaults to empty string).
        #[arg(long, default_value = "")]
        slot: String,
        /// Optional file descriptor to signal readiness.
        #[arg(long = "ready-fd")]
        ready_fd: Option<i32>,
    },
}

fn main() {
    let cli = Cli::parse();

    let result = match cli.command {
        Commands::Run => {
            let rt = tokio::runtime::Builder::new_multi_thread()
                .enable_all()
                .build();
            match rt {
                Ok(rt) => rt.block_on(hmz_daemon::server::run_foreground(None)),
                Err(e) => Err(e.into()),
            }
        }
        Commands::Daemon { ready_fd } => hmz_daemon::server::run_detached(ready_fd),
        Commands::Runner {
            workspace,
            slot,
            ready_fd,
        } => {
            let rt = tokio::runtime::Builder::new_multi_thread()
                .enable_all()
                .build();
            match rt {
                Ok(rt) => rt.block_on(hmz_daemon::server::run_runner(workspace, slot, ready_fd)),
                Err(e) => Err(e.into()),
            }
        }
    };

    if let Err(err) = result {
        eprintln!("hmz-daemon: {err}");
        std::process::exit(1);
    }
}
