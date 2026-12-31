//! `coganchor controller`: the one way the daemon side reaches cogs and anchors.
//!
//! The controller is held apart from whatever starts it ([`crate::detach`]).
//! The starter reads the one line of its standard input, takes the record's lock -- so that
//! another controller holding it is the starter's to report -- then forks twice and waits on a
//! pipe for the grandchild, the controller, in a session of its own, to write its record, bind
//! the socket and say `listening <pid>`, which the starter prints before it exits 0.
//!
//! The controller serves JSON-RPC 2.0 over NDJSON lines on that Unix socket alone, to
//! processes of its own user ([`server`]): it starts turns ([`turns`]), runs programs and asks
//! this machine what it can fence, opens channels to anchors on targets ([`nodes`]), and carries
//! filesystem calls, commands and tunnels to them ([`proxy`]). It ends once no client session
//! has been open for `--idle` seconds; everything a session started ends with that session, the
//! shared anchors it reached excepted: only its channels to them end.

pub mod edges;
pub mod flows;
mod homes;
pub mod link;
pub mod nodes;
pub mod proxy;
pub mod server;
pub mod turns;

use std::fs::File;
use std::io::{Read, Write};
use std::os::fd::OwnedFd;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use nix::fcntl::Flock;
use nix::unistd::{ForkResult, fork, setsid};

use crate::cli::ControllerArgs;
use crate::detach;
use crate::exit;

/// The controller protocol version, a version of SemVer.
pub const PROTOCOL: &str = "2.7.0";

/// What the controller says it is: `coganchor <version>`.
pub const VERSION: &str = concat!("coganchor ", env!("CARGO_PKG_VERSION"));

/// What a first line that is not the object of ICE servers is refused with.
const NOT_ICE: &str = "the first line of standard input is not {\"ice_servers\": [...]}";

/// Runs `coganchor controller`.
pub fn main(args: ControllerArgs) -> i32 {
    crate::log::init(args.log_level.as_deref(), "info");
    detach::of_no_turn();
    let idle = match Duration::try_from_secs_f64(args.idle) {
        Ok(idle) if !idle.is_zero() => idle,
        _ => {
            eprintln!("hmz: --idle must be a positive number of seconds");
            return exit::USAGE;
        }
    };
    // From a terminal nobody writes the line: none is read, as from an empty one.
    let stdin = std::io::stdin();
    let read = if std::io::IsTerminal::is_terminal(&stdin) {
        Ok(Vec::new())
    } else {
        ice_servers(stdin.lock())
    };
    let ice_servers = match read {
        Ok(servers) => servers,
        Err(why) => return exit::failed(why),
    };
    let held = Held {
        socket: detach::absolute(&args.socket),
        record: detach::absolute(&args.record),
        idle,
        ice_servers,
    };
    match held.start() {
        Ok(status) => status,
        Err(why) => exit::failed(why),
    }
}

/// Reads the one line the controller is started with, `{"ice_servers": [<server>, ...]}`, from
/// `input` (its standard input): never from its command line, which every user can read. A
/// server is a URL, or an object `{urls, username?, credential?}` as the setting `ice_servers`
/// holds one. An empty line, or none, is no servers beyond the ones every node knows.
pub fn ice_servers(mut input: impl std::io::BufRead) -> Result<Vec<serde_json::Value>, String> {
    let mut line = String::new();
    input
        .read_line(&mut line)
        .map_err(|e| format!("cannot read standard input: {e}"))?;
    if line.trim().is_empty() {
        return Ok(Vec::new());
    }
    let said: serde_json::Value = serde_json::from_str(line.trim()).map_err(|_| NOT_ICE)?;
    match said.get("ice_servers") {
        Some(serde_json::Value::Array(servers)) => servers
            .iter()
            .map(|one| match one {
                serde_json::Value::String(_) => Some(one.clone()),
                serde_json::Value::Object(said) if said.contains_key("urls") => Some(one.clone()),
                _ => None,
            })
            .collect::<Option<Vec<_>>>()
            .ok_or_else(|| NOT_ICE.to_owned()),
        _ => Err(NOT_ICE.to_owned()),
    }
}

/// What one controller holds.
struct Held {
    socket: PathBuf,
    record: PathBuf,
    idle: Duration,
    ice_servers: Vec<serde_json::Value>,
}

impl Held {
    /// The starter's part: lock, detach, and wait to hear that the controller listens.
    fn start(&self) -> Result<i32, String> {
        let lock = detach::locked(&self.record)?;
        let (said, telling) = detach::pipe(false).map_err(|e| e.to_string())?;
        // SAFETY: nothing here has started a thread; the child forks again and the grandchild
        // starts its runtime only once it is alone.
        match unsafe { fork() }.map_err(|e| format!("cannot fork: {e}"))? {
            ForkResult::Parent { child } => {
                drop(telling);
                // Not dropped: unlocking here would unlock the controller's copy too.
                std::mem::forget(lock);
                let _ = nix::sys::wait::waitpid(child, None);
                let mut heard = String::new();
                let _ = File::from(said).read_to_string(&mut heard);
                match heard.strip_prefix("listening ") {
                    Some(pid) => {
                        println!("listening {}", pid.trim());
                        Ok(0)
                    }
                    // The controller has said why on standard error itself.
                    None => Ok(exit::FAILED),
                }
            }
            ForkResult::Child => {
                drop(said);
                let _ = setsid();
                // SAFETY: as above, a single thread.
                match unsafe { fork() } {
                    Ok(ForkResult::Child) => {}
                    _ => unsafe { libc::_exit(0) },
                }
                let status = match self.serve(lock, telling) {
                    Ok(status) => status,
                    Err(why) => exit::failed(why),
                };
                crate::killing::finish();
                std::process::exit(status);
            }
        }
    }

    /// The controller's part, from the grandchild: record, bind, serve until idle or told to
    /// stop.
    fn serve(&self, lock: Flock<File>, telling: OwnedFd) -> Result<i32, String> {
        // Before anything is said: the starter's caller reads its standard output to its end.
        detach::detach_streams();
        write_record(&self.record, &self.socket)?;
        if let Some(directory) = self.socket.parent() {
            // Made where it is missing, for this user alone; one that is there is checked.
            let _ = std::fs::DirBuilder::new()
                .recursive(true)
                .mode(0o700)
                .create(directory);
        }
        let listener = detach::bound(&self.socket)?;
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .map_err(|e| format!("cannot start the runtime: {e}"))?;
        let touched = [
            self.socket.clone(),
            self.record.clone(),
            detach::lock_of(&self.record),
        ];
        let status = runtime.block_on(async {
            let listener = tokio::net::UnixListener::from_std(listener)
                .map_err(|e| format!("cannot listen on {}: {e}", self.socket.display()))?;
            let controller = server::Controller::new(self.idle, self.ice_servers.clone());
            let mut told = File::from(telling);
            let _ = writeln!(told, "listening {}", std::process::id());
            drop(told);
            Ok::<_, String>(server::serve(listener, Arc::clone(&controller), &touched).await)
        })?;
        let _ = std::fs::remove_file(&self.socket);
        // Whatever blocking calls are still out are given up rather than waited on.
        runtime.shutdown_timeout(Duration::from_secs(1));
        drop(lock);
        Ok(status)
    }
}

/// Writes the controller record by atomic replacement, mode 0600.
fn write_record(path: &Path, socket: &Path) -> Result<(), String> {
    let pid = std::process::id();
    let said = serde_json::json!({
        "pid": pid,
        "started": detach::now(),
        "socket": socket.to_string_lossy(),
        "version": VERSION,
        "protocol": PROTOCOL,
    });
    let mut name = path.as_os_str().to_owned();
    name.push(format!(".{pid}.tmp"));
    let staged = PathBuf::from(name);
    let wrote = std::fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(0o600)
        .open(&staged)
        .and_then(|mut file| file.write_all(format!("{said}\n").as_bytes()))
        .and_then(|()| std::fs::rename(&staged, path));
    wrote.map_err(|e| {
        let _ = std::fs::remove_file(&staged);
        format!("cannot write {}: {e}", path.display())
    })
}
