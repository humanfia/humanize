//! Standalone `hmz-connector` binary entry point.

use clap::{Parser, Subcommand};

#[derive(Parser)]
#[command(
    name = "hmz-connector",
    version,
    about = "Unified Humanize transport connector (stdio, tcp, p2p)"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Bridge stdin/stdout to a local or remote Humanize daemon.
    Stdio {
        /// Destination route (unix:[PATH], tcp://HOST:PORT, ssh://..., wsl[:DISTRO], p2p).
        #[arg(long)]
        route: Option<String>,
    },
    /// Accept TLS 1.3 PSK connections over TCP and bridge them to ingress.sock.
    Tcp {
        /// Bind address in ADDR:PORT form (port 0 for ephemeral).
        addr: String,
    },
    /// Accept TLS 1.3 PSK connections over WebRTC DataChannels and bridge them to ingress.sock.
    P2p,
}

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr)
        .with_max_level(tracing::Level::WARN)
        .without_time()
        .init();

    let cli = Cli::parse();
    let code = match cli.command {
        Command::Stdio { route } => hmz_connector::stdio::run(route.as_deref()).await,
        Command::Tcp { addr } => hmz_connector::tcp::run(&addr).await,
        Command::P2p => hmz_connector::p2p::run().await,
    };
    std::process::exit(code);
}
