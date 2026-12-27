//! The command line: `coganchor cog | anchor | controller | attach {anchor, cog} | internal
//! {fence, able, tools, cli}`.
//!
//! `cog` is the user's shared cog of a machine (`--listen`), or one program run here as it is
//! (`--plain`); the options of each of its turns ([`CogArgs`]) are every option `hmz internal
//! anchor` took, with the same defaults, given over its control channel. `anchor` is `hmz
//! internal anchor serve`.

use std::ffi::OsString;
use std::path::PathBuf;

use clap::{Args, Parser, Subcommand};

/// Running a coding agent on one machine with its work landing on another.
#[derive(Debug, Parser)]
#[command(name = "coganchor", version, about, disable_help_subcommand = true)]
pub struct Cli {
    /// Run every ssh command on a connection of its own, sharing none.
    #[arg(long, global = true)]
    pub no_ssh_reuse: bool,
    #[command(subcommand)]
    pub mode: Mode,
}

/// The parts of a session, each where it runs.
#[derive(Debug, Subcommand)]
#[allow(clippy::large_enum_variant)] // parsed once, at start-up
pub enum Mode {
    /// Unified shared node serving any combination of `work`, `harness`, and `flow` capabilities.
    Node(NodeArgs),
    /// Beside the agent, on its harness machine: run each turn's program with its work landing
    /// on the target.
    Cog(CogMode),
    /// On the machine the work lands on: carry out what a cog asks for.
    Anchor(AnchorArgs),
    /// Apart from whatever starts it: serve the controller API on SOCKET, to this user alone.
    Controller(ControllerArgs),
    /// On a machine: reach this user's shared node there, starting it if need be, as a control
    /// channel on standard input and output.
    #[command(subcommand)]
    Attach(Attach),
    /// Programs coganchor and Humanize start for themselves.
    #[command(hide = true, subcommand)]
    Internal(Internal),
}

/// The programs coganchor starts for itself.
#[derive(Debug, Subcommand)]
pub enum Internal {
    /// Run a program held to what its flow permits.
    Fence(FenceArgs),
    /// Say what this machine can fence, as `{"fs": bool, "net": bool}` and, on Linux, the
    /// probes behind them and what each backend lacks (`missing`); with --policy, also why it
    /// cannot hold what that fence carves out of its grants, as `"unheld"`.
    Able(AbleArgs),
    /// Relay this process's standard input and output to its turn's tools, line by line.
    Tools,
    /// Relay the one call a CLI's hook table makes on standard input to its turn's hooks.
    Hook,
    /// Run one of a flow's command lines, by asking its turn what it answers.
    Cli(CliArgs),
    /// Carry a native turn's callbacks on the target back over this process's own streams.
    Relay(RelayArgs),
    /// Make a native turn's directory on the target, in its machine directory, and say where.
    Session,
}

/// `coganchor internal relay`.
#[derive(Clone, Debug, Args)]
pub struct RelayArgs {
    /// A program of the turn's directory running one of the flow's command lines; repeatable.
    #[arg(long = "cli", value_name = "NAME")]
    pub clis: Vec<String>,
    /// The variable a Node.js program loads the turn's preload through.
    #[arg(long, value_name = "VARIABLE")]
    pub preload: Option<String>,
}

/// `coganchor internal cli`.
#[derive(Clone, Debug, Args)]
pub struct CliArgs {
    /// The name the command line was run as.
    #[arg(long)]
    pub name: String,
    /// The words it was run with, after --.
    #[arg(last = true, allow_hyphen_values = true, value_name = "WORDS")]
    pub words: Vec<OsString>,
}

/// `coganchor cog`: this user's shared cog of this machine (`--listen`), or one program run
/// here as it is (`--plain`).
#[derive(Clone, Debug, Args)]
#[command(group(clap::ArgGroup::new("how").required(true).args(["listen", "plain"])))]
pub struct CogMode {
    /// Apart from whatever starts it: serve a control channel on every connection to the
    /// Unix-domain socket PATH, to this user alone, until idle.
    #[arg(long, value_name = "unix:PATH", requires = "record")]
    pub listen: Option<String>,
    /// (--listen) The JSON record of the cog; `<PATH>.lock` is its lock.
    #[arg(long, value_name = "PATH", requires = "listen")]
    pub record: Option<PathBuf>,
    /// (--listen) How long the cog stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// Run PROGRAM here as it is: no target, no mirror and no control channel; held only by
    /// --fence, --sandbox, --map and --redirect.
    #[arg(long)]
    pub plain: bool,
    /// (--plain) The fence the program is held to, as JSON.
    #[arg(long, value_name = "JSON", requires = "plain")]
    pub fence: Option<String>,
    /// (--plain) What puts the fence up on Linux: auto, landlock or bwrap.
    #[arg(long, value_name = "BACKEND", requires = "plain")]
    pub sandbox: Option<String>,
    /// (--plain) Answer absolute path FROM with TO, a read of it from a copy of TO; repeatable.
    #[arg(long = "map", value_name = "FROM=TO", requires = "plain")]
    pub maps: Vec<String>,
    /// (--plain) Answer absolute path FROM with TO, never from a copy; repeatable.
    #[arg(long = "redirect", value_name = "FROM=TO", requires = "plain")]
    pub redirects: Vec<String>,
    /// (--plain) Keep the copies --map answers reads with in DIR, an absolute directory.
    #[arg(long, value_name = "DIR", requires = "plain")]
    pub stage: Option<String>,
    /// (--plain) Run PROGRAM with the environment and in the directory the pipe FD hands
    /// over, in place of this process's own.
    #[arg(long, value_name = "FD", requires = "plain")]
    pub seat: Option<i32>,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
    /// (--plain) The program to run and its arguments.
    #[arg(
        trailing_var_arg = true,
        allow_hyphen_values = true,
        value_name = "PROGRAM",
        conflicts_with = "listen"
    )]
    pub command: Vec<OsString>,
}

/// The options of one turn of a cog, those of `hmz internal anchor`: what the JSON object
/// `options` of the control channel's `turn.start` says ([`crate::cog::options`]).
#[derive(Clone, Debug, Default, Args)]
pub struct CogArgs {
    /// Where the work lands: ssh://[USER@]HOST[:PORT], docker://CONTAINER[@ENDPOINT],
    /// apple-container://NAME, slurm://JOBID, tcp://HOST:PORT, or local[:DIR].
    #[arg(long, default_value = "local", value_name = "URL")]
    pub target: String,
    /// Where the harness runs: local, or a target URL of its own.
    #[arg(long, default_value = "local", value_name = "WHERE")]
    pub harness: String,
    /// The project directory as it exists on the target (default: this directory).
    #[arg(long, value_name = "PATH")]
    pub workspace: Option<String>,
    /// The directory standing in for the target's copy of the workspace.
    #[arg(long, value_name = "PATH")]
    pub remote_path: Option<String>,
    /// Mirror directory on the harness's machine (default: the workspace).
    #[arg(long, value_name = "PATH")]
    pub shadow: Option<String>,
    /// A path that stays on this machine; repeatable.
    #[arg(long = "local-path", value_name = "PATH")]
    pub local_paths: Vec<String>,
    /// A program that runs on this machine; repeatable.
    #[arg(long = "local-exec", value_name = "PATH")]
    pub local_execs: Vec<String>,
    /// Answer absolute path FROM with TO, never from a copy; FROM may hold a glob; repeatable.
    #[arg(long = "redirect", value_name = "FROM=TO")]
    pub redirects: Vec<String>,
    /// Answer absolute path FROM with TO, a read of it from a copy of TO: a credential;
    /// repeatable, and a directory includes everything in it.
    #[arg(long = "map", value_name = "FROM=TO")]
    pub maps: Vec<String>,
    /// Where the agent starts (default: the workspace).
    #[arg(long, value_name = "PATH")]
    pub chdir: Option<String>,
    /// A variable not passed to commands run on the target; repeatable.
    #[arg(long = "private", value_name = "NAME")]
    pub private: Vec<String>,
    /// Where the agent's own TCP connections go.
    #[arg(long, default_value = "local", value_parser = ["local", "remote"])]
    pub net: String,
    /// A host whose connections stay local under --net=remote; repeatable.
    #[arg(long = "net-allow", value_name = "HOST[:PORT]")]
    pub net_allow: Vec<String>,
    /// Use the mirror directory even if it holds something else.
    #[arg(long)]
    pub force: bool,
    /// Run the CLI installed on the target rather than this one.
    #[arg(long)]
    pub native: bool,
    /// A file of the CLI's home not carried to the target (native); repeatable.
    #[arg(long = "hush", value_name = "NAME")]
    pub hushes: Vec<String>,
    /// A project directory to keep for the CLI (native); repeatable.
    #[arg(long = "project", value_name = "NAME=DIR")]
    pub projects: Vec<String>,
    /// A file to bring back from the target (native); repeatable.
    #[arg(long = "bring", value_name = "NAME/PATH=DIR")]
    pub brings: Vec<String>,
    /// Where to tell the target's CLI its state is kept (native).
    #[arg(long, default_value = "", value_name = "DIR")]
    pub tell: String,
    /// The CLI's virtual home, as JSON.
    #[arg(long, value_name = "JSON")]
    pub home: Option<String>,
    /// The shell line that installs what the CLI needs on the target (native).
    #[arg(long, default_value = "", value_name = "LINE")]
    pub installs: String,
    /// The fence the agent is held to, as JSON.
    #[arg(long, value_name = "JSON")]
    pub fence: Option<String>,
    /// What puts the fence of a plain turn up on Linux: auto, landlock or bwrap.
    #[arg(long, requires = "plain", value_name = "BACKEND")]
    pub sandbox: Option<String>,
    /// Run PROGRAM here as it is: no target and no mirror; held only by --fence, --sandbox,
    /// --map and --redirect.
    #[arg(long)]
    pub plain: bool,
    /// Where a plain turn walled in by nothing keeps the copies --map answers reads with.
    #[arg(long, requires = "plain", value_name = "DIR")]
    pub stage: Option<String>,
    /// A directory put first on the agent's PATH, on the machine it runs on; repeatable.
    #[arg(long = "path", value_name = "DIR")]
    pub paths: Vec<String>,
    /// A directory put ahead of the target's resolved PATH (native, read-only under fence); repeatable.
    #[arg(long = "target-path", value_name = "DIR")]
    pub target_paths: Vec<String>,
    /// Give the turn a callback token, its variable and a directory of its own on its PATH.
    #[arg(long)]
    pub callbacks: bool,
    /// A program of the turn's directory running one of the flow's command lines; repeatable.
    #[arg(long = "cli", value_name = "NAME", requires = "callbacks")]
    pub clis: Vec<String>,
    /// The variable a Node.js program loads the turn's preload through.
    #[arg(long, value_name = "VARIABLE", requires = "callbacks")]
    pub preload: Option<String>,
    /// The agent to run and its arguments.
    #[arg(
        trailing_var_arg = true,
        allow_hyphen_values = true,
        value_name = "PROGRAM"
    )]
    pub command: Vec<OsString>,
}

/// `coganchor anchor`: a node of role `anchor` (or `relay`) the controller drives.
#[derive(Clone, Debug, Args)]
#[command(group(clap::ArgGroup::new("channel").required(true).args(["control", "listen"])))]
pub struct AnchorArgs {
    /// The control channel: `stdio`, or `tcp:[HOST:]PORT` keyed by the secret on the first
    /// line of standard input.
    #[arg(long, value_name = "CHANNEL")]
    pub control: Option<String>,
    /// Apart from whatever starts it: serve a control channel on every connection to the
    /// Unix-domain socket PATH, to this user alone, until idle.
    #[arg(long, value_name = "unix:PATH", requires = "record")]
    pub listen: Option<String>,
    /// (--listen) The JSON record of the anchor; `<PATH>.lock` is its lock.
    #[arg(long, value_name = "PATH", requires = "listen")]
    pub record: Option<PathBuf>,
    /// (--listen) How long the anchor stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// A directory to serve, VIRTUAL[:REAL]; repeatable. Without any, the control channel
    /// names what is served.
    #[arg(long = "export", value_name = "VIRTUAL[:REAL]")]
    pub exports: Vec<String>,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// `coganchor node`: unified shared node serving `work`, `harness`, and/or `flow` capabilities.
#[derive(Clone, Debug, Args)]
pub struct NodeArgs {
    /// Comma-separated capabilities from `work`, `harness`, `flow`.
    #[arg(long = "cap", value_name = "CAPS")]
    pub cap: String,
    /// Apart from whatever starts it: serve a control channel on every connection to the
    /// Unix-domain socket PATH, to this user alone, until idle.
    #[arg(long, value_name = "unix:PATH")]
    pub listen: String,
    /// The JSON record of the node; `<PATH>.lock` is its lock.
    #[arg(long, value_name = "PATH")]
    pub record: PathBuf,
    /// How long the node stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// A directory to serve when `work` capability is enabled, VIRTUAL[:REAL]; repeatable.
    #[arg(long = "export", value_name = "VIRTUAL[:REAL]")]
    pub exports: Vec<String>,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// What `coganchor attach` reaches.
#[derive(Debug, Subcommand)]
pub enum Attach {
    /// This user's unified shared node on this machine, listening on `node.sock`.
    Node(AttachNodeArgs),
    /// This user's anchor on this machine, listening on `anchor.sock` in the machine directory.
    Anchor(AttachArgs),
    /// This user's cog on this machine, listening on `cog.sock` in the machine directory.
    Cog(AttachArgs),
}

/// `coganchor attach node`.
#[derive(Clone, Debug, Args)]
pub struct AttachNodeArgs {
    /// Comma-separated capabilities from `work`, `harness`, `flow`.
    #[arg(long = "cap", default_value = "work,harness", value_name = "CAPS")]
    pub cap: String,
    /// How long a node started here stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// Parse and validate a comma-separated capability list (`work`, `harness`, `flow`).
pub fn parse_capabilities(spec: &str) -> Result<Vec<String>, String> {
    let mut caps = Vec::new();
    for raw in spec.split(',') {
        let cap = raw.trim();
        if cap.is_empty() {
            return Err(format!("invalid --cap value {spec:?}: empty capability"));
        }
        if !matches!(cap, "work" | "harness" | "flow") {
            return Err(format!(
                "unknown capability {cap:?}; expected one of work, harness, flow"
            ));
        }
        if !caps.iter().any(|existing| existing == cap) {
            caps.push(cap.to_owned());
        }
    }
    if caps.is_empty() {
        return Err("at least one capability must be specified with --cap".to_owned());
    }
    Ok(caps)
}

/// `coganchor attach anchor` and `coganchor attach cog`.
#[derive(Clone, Debug, Args)]
pub struct AttachArgs {
    /// How long a node started here stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// `coganchor controller`: the one way the daemon side reaches cogs and anchors.
#[derive(Clone, Debug, Args)]
pub struct ControllerArgs {
    /// The Unix-domain socket the controller API is served on.
    #[arg(long, value_name = "PATH")]
    pub socket: PathBuf,
    /// The JSON record of the controller; `<PATH>.lock` is its lock.
    #[arg(long, value_name = "PATH")]
    pub record: PathBuf,
    /// How long the controller stays with no client session before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// `coganchor internal able`: what this machine can fence.
#[derive(Clone, Debug, Default, Args)]
pub struct AbleArgs {
    /// A fence, as JSON or @PATH, whose carve-outs to ask about.
    #[arg(long, value_name = "JSON")]
    pub policy: Option<String>,
    /// What puts a fence up on Linux: auto, landlock or bwrap.
    #[arg(long, value_name = "BACKEND")]
    pub sandbox: Option<String>,
}

/// `coganchor internal fence`: the options of `hmz internal fence`.
#[derive(Clone, Debug, Args)]
#[command(group(clap::ArgGroup::new("held").required(true).args(["policy", "relay"])))]
pub struct FenceArgs {
    /// The fence, as JSON, or @PATH for a file holding it.
    #[arg(long, value_name = "JSON")]
    pub policy: Option<String>,
    /// Run as bubblewrap's PID 1, carrying the fence's proxy out through DIR if given.
    #[arg(long, value_name = "DIR", num_args = 0..=1, requires = "report")]
    pub relay: Option<Option<String>>,
    /// (--relay) The descriptor to say on why the program is not started.
    #[arg(long, value_name = "FD", requires = "relay", conflicts_with = "policy")]
    pub report: Option<i32>,
    /// (--relay) The socket each connection taken at a port the program listens on is handed
    /// over, with the port it was taken at.
    #[arg(long, value_name = "FD", requires = "relay", conflicts_with = "policy")]
    pub inward: Option<i32>,
    /// (--relay) The descriptor to say on, with one byte, that the fence is up: the relay set up
    /// inside it, just before it starts the program.
    #[arg(long, value_name = "FD", requires = "relay", conflicts_with = "policy")]
    pub ready: Option<i32>,
    /// (--relay) The pipe the program's environment and directory are handed over on.
    #[arg(long, value_name = "FD", requires = "relay", conflicts_with = "policy")]
    pub seat: Option<i32>,
    /// What puts the fence up on Linux: auto, landlock or bwrap.
    #[arg(long, value_name = "BACKEND")]
    pub sandbox: Option<String>,
    /// (--policy) The descriptor to say what put the fence up on, as one line, once the fence
    /// is up: `landlock`, `bwrap` or `seatbelt` -- on a Mac once `sandbox-exec`, which applies
    /// its profile, has started -- or `open` where the fence holds nothing and the program runs
    /// as it is. After it `unhidden`, as a second line, where Landlock holds a flow's worker and
    /// no mount hides the machine directory from it: it can connect to a socket there. Closed
    /// then, and never the program's; nothing is said where no fence could be put up.
    #[arg(long, value_name = "FD", conflicts_with = "relay")]
    pub fenced_fd: Option<i32>,
    /// The socket a native turn's relay, or the node of a flow's worker (--hide), allocated for its
    /// callbacks, which the fence lets the program connect to.
    #[arg(long, value_name = "SOCKET")]
    pub callback: Option<String>,
    /// (--policy) The machine directory hidden from the program, a flow's worker, but for what the
    /// fence grants there, where Landlock holds it and a mount can be made.
    #[arg(long, value_name = "DIR", conflicts_with = "relay")]
    pub hide: Option<std::path::PathBuf>,
    /// (--policy) A directory that holds one of the machine's shared ssh connections, which the
    /// program, a flow's worker, is kept from. Repeatable.
    #[arg(long, value_name = "DIR", conflicts_with = "relay")]
    pub ssh_under: Vec<std::path::PathBuf>,
    /// The program to run and its arguments, after --. Not required here: an empty one is
    /// refused by the command itself, with the usage line `hmz internal ...` has always printed.
    #[arg(
        trailing_var_arg = true,
        allow_hyphen_values = true,
        value_name = "COMMAND"
    )]
    pub command: Vec<OsString>,
}

/// Reads a secret from `--token-file` verbatim, else `--token`.
pub fn secret(
    token: Option<&str>,
    file: Option<&std::path::Path>,
) -> std::io::Result<Option<String>> {
    match file {
        Some(path) => std::fs::read_to_string(path).map(Some),
        None => Ok(token.map(str::to_owned)),
    }
}
