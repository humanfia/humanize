//! The command line: `coganchor cog | anchor | host | controller | attach anchor | internal
//! {fence, cred, able, tools, cli}`.
//!
//! `cog` takes every option `hmz internal anchor` takes, with the same defaults; `anchor` is `hmz internal anchor serve`.
//! `hmz` keeps those older spellings as aliases that run this program.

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
    /// Beside the agent, on its harness machine: run PROGRAM with its work landing on the target.
    Cog(CogArgs),
    /// On the machine the work lands on: carry out what a cog asks for.
    Anchor(AnchorArgs),
    /// Apart from whatever starts it: run PROGRAM, handing it every connection to SOCKET.
    Host(HostArgs),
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
    /// Run a program with credentials from an account.
    Cred(CredArgs),
    /// Say what this machine can fence, as `{"fs": bool, "net": bool}`; with --policy, also
    /// why it cannot hold what that fence carves out of its grants, as `"unheld"`.
    Able(AbleArgs),
    /// Relay this process's standard input and output to a flow's tools, line by line.
    Tools(ToolsArgs),
    /// Run one of a flow's command lines, by asking the flow what it answers.
    Cli(CliArgs),
}

/// `coganchor internal tools`: the options of `hmz internal tools`.
#[derive(Clone, Debug, Args)]
pub struct ToolsArgs {
    /// The socket the flow serves its tools on.
    #[arg(long, value_name = "SOCKET")]
    pub at: PathBuf,
}

/// `coganchor internal cli`: the options of `hmz internal cli`.
#[derive(Clone, Debug, Args)]
pub struct CliArgs {
    /// The socket the flow serves its command lines on.
    #[arg(long, value_name = "SOCKET")]
    pub at: PathBuf,
    /// The name the command line was run as.
    #[arg(long)]
    pub name: String,
    /// The words it was run with, after --.
    #[arg(last = true, allow_hyphen_values = true, value_name = "WORDS")]
    pub words: Vec<OsString>,
}

/// `coganchor cog`: the options of `hmz internal anchor`.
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
    /// Answer absolute path FROM with TO; repeatable.
    #[arg(long = "redirect", value_name = "FROM=TO")]
    pub redirects: Vec<String>,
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
    /// A directory put first on the agent's PATH, on the machine it runs on; repeatable.
    #[arg(long = "path", value_name = "DIR")]
    pub paths: Vec<String>,
    /// The control channel the controller drives this node over: `stdio`.
    #[arg(long, required = true, value_name = "CHANNEL", value_parser = ["stdio"])]
    pub control: Option<String>,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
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

/// What `coganchor attach` reaches.
#[derive(Debug, Subcommand)]
pub enum Attach {
    /// This user's anchor on this machine, listening on `anchor.sock` in the machine directory.
    Anchor(AttachArgs),
}

/// `coganchor attach anchor`.
#[derive(Clone, Debug, Args)]
pub struct AttachArgs {
    /// How long an anchor started here stays with no control channel before it ends.
    #[arg(long, default_value_t = 600.0, value_name = "SECONDS")]
    pub idle: f64,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
}

/// `coganchor host`: a program held apart from its starter, reached through a socket.
#[derive(Clone, Debug, Args)]
pub struct HostArgs {
    /// The Unix-domain socket every connection to the program is made on.
    #[arg(long, value_name = "PATH")]
    pub socket: PathBuf,
    /// The JSON record of the host; `<PATH>.lock` is its lock.
    #[arg(long, value_name = "PATH")]
    pub record: PathBuf,
    /// How long a stopped program is given before it is killed.
    #[arg(long, default_value_t = 20.0, value_name = "SECONDS")]
    pub stop_wait: f64,
    /// One of debug, info, warning, error (default: warning).
    #[arg(long, value_parser = crate::log::LEVELS)]
    pub log_level: Option<String>,
    /// The program to run and its arguments, after --.
    #[arg(
        trailing_var_arg = true,
        allow_hyphen_values = true,
        value_name = "COMMAND"
    )]
    pub command: Vec<OsString>,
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
    /// Inside a network namespace bubblewrap made: carry loopback through DIR.
    #[arg(long, value_name = "DIR")]
    pub relay: Option<String>,
    /// What puts the fence up on Linux: auto, landlock or bwrap.
    #[arg(long, value_name = "BACKEND")]
    pub sandbox: Option<String>,
    /// The program to run and its arguments, after --. Not required here: an empty one is
    /// refused by the command itself, with the usage line `hmz internal ...` has always printed.
    #[arg(
        trailing_var_arg = true,
        allow_hyphen_values = true,
        value_name = "COMMAND"
    )]
    pub command: Vec<OsString>,
}

/// `coganchor internal cred`: the options of `hmz internal cred`.
#[derive(Clone, Debug, Args)]
pub struct CredArgs {
    /// Map absolute path FROM to TO; repeatable, and a directory includes everything in it.
    #[arg(long = "map", value_name = "FROM=TO")]
    pub maps: Vec<String>,
    /// As --map, but never by copying; FROM may hold a glob; repeatable.
    #[arg(long = "keep", value_name = "FROM=TO")]
    pub keeps: Vec<String>,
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
