//! Asking after the daemon of this machine, and stopping it.

use std::io::ErrorKind;
use std::time::Duration;

use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;
use tokio::time::{Instant, timeout};

use super::{Refused, Told};
use crate::places::{self, Places};
use crate::rpc::PROTOCOL_VERSION;
use crate::server::{self, Recorded};

/// How long the daemon is given to answer, in all, and to stop.
const ANSWERING: Duration = Duration::from_secs(10);
const STOPPING: Duration = Duration::from_secs(5);
/// How often one that takes no more connections for now is tried, and one that is to stop.
const LOOKED: Duration = Duration::from_millis(50);

/// The code of a daemon of another protocol, which says no more to this one.
const OTHER_PROTOCOL: i64 = 426;

/// Runs what asks the daemon, on this thread alone.
pub(super) fn waits<T>(does: impl Future<Output = Result<T, Refused>>) -> Result<T, Refused> {
    let threads = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build();
    threads.map_err(Refused::failed)?.block_on(does)
}

/// The places of this machine, refused where its directory is one somebody else could have put
/// there, whose word about a daemon is nobody's.
fn own_places() -> Result<Places, Refused> {
    let places = Places::resolve().map_err(Refused::failed)?;
    let own = places::is_own_dir(&places.machine);
    own.map_err(|why| Refused::new(3, 503, format!("{why:#}")))?;
    Ok(places)
}

/// Whether a daemon has the socket no more, by why it could not be connected to.
pub(super) fn is_gone(why: &std::io::Error) -> bool {
    matches!(
        why.kind(),
        ErrorKind::NotFound | ErrorKind::ConnectionRefused
    )
}

/// The daemon that runs, and a connection to it: None where none does.
async fn found(places: &Places) -> Result<Option<(Recorded, UnixStream)>, Refused> {
    let Some(who) = server::recorded(places) else {
        return Ok(None);
    };
    loop {
        match server::connects(places).await {
            Ok(stream) => return Ok(Some((who, stream))),
            Err(why) if is_gone(&why) => return Ok(None),
            // Linux says so at once where more wait to be taken than there is room for.
            Err(why) if why.kind() == ErrorKind::WouldBlock => tokio::time::sleep(LOOKED).await,
            Err(why) => return Err(Refused::new(3, 503, why.to_string())),
        }
    }
}

fn is_slow<T>(_late: T) -> Refused {
    let within = ANSWERING.as_secs();
    let message = format!("the daemon did not answer within {within} seconds");
    Refused::new(3, 504, message)
}

/// What a daemon says of itself: its version, its runners, and those with something going.
struct Says {
    version: Value,
    runners: usize,
    active: usize,
}

/// A session of the daemon's, for a few calls.
struct Session {
    stream: BufReader<UnixStream>,
    asked: u64,
}

impl Session {
    async fn call(&mut self, method: &str, params: Value) -> Result<Value, Refused> {
        let ended = || Refused::new(3, 503, "the daemon ended the session");
        self.asked += 1;
        let ask = json!({
            "jsonrpc": "2.0", "id": self.asked, "method": method, "params": params,
        });
        let line = format!("{ask}\n");
        let sent = self.stream.write_all(line.as_bytes()).await;
        sent.map_err(|_| ended())?;
        loop {
            let mut line = Vec::new();
            let read = self.stream.read_until(b'\n', &mut line).await;
            if read.map_err(|_| ended())? == 0 {
                return Err(ended());
            }
            let mut said: Value = serde_json::from_slice(&line).map_err(|_| ended())?;
            // Else it is told of something, which nobody here asked for.
            if said["id"] != self.asked || said.get("method").is_some() {
                continue;
            }
            let why = &said["error"];
            if !why.is_null() {
                let message = why["message"].as_str().unwrap_or("it is refused");
                return Err(Refused::new(1, why["code"].as_i64().unwrap_or(0), message));
            }
            return Ok(said["result"].take());
        }
    }
}

/// What the daemon at the other end says. None where it is of another protocol.
async fn says(stream: UnixStream) -> Result<Option<Says>, Refused> {
    let mut session = Session {
        stream: BufReader::new(stream),
        asked: 0,
    };
    let client = json!({"name": "hmz-daemon", "kind": "cli"});
    let hello = json!({"protocol": PROTOCOL_VERSION, "client": client});
    let hello = match session.call("session.hello", hello).await {
        Err(why) if why.code == OTHER_PROTOCOL => return Ok(None),
        hello => hello?,
    };
    let held = session.call("hosts.list", json!({})).await?;
    let going = session.call("hosts.running", json!({})).await?;
    let count = |said: &Value| said.as_array().map_or(0, Vec::len);
    Ok(Some(Says {
        version: hello["version"].clone(),
        runners: count(&held["held"]),
        active: count(&going["running"]),
    }))
}

/// `hmz-daemon status`: whether a daemon of this machine runs, and what it says of itself.
pub fn status() -> Result<Told, Refused> {
    let places = own_places()?;
    let asks = async {
        let Some((who, stream)) = found(&places).await? else {
            return Ok(None);
        };
        Ok(Some((who.pid, says(stream).await?)))
    };
    let state = waits(async { timeout(ANSWERING, asks).await.map_err(is_slow)? })?;
    let (socket, ingress) = (places.daemon_sock(), places.ingress_sock());
    let (at, untrusted) = (socket.display(), ingress.display());
    let text = match &state {
        None => format!("not running ({at})"),
        Some((pid, says)) => {
            let version = says.as_ref().map(|says| says.version.as_str());
            let version = version.map_or("another, which does not say more", |one| {
                one.unwrap_or("unknown")
            });
            let runners = says.as_ref().map_or_else(String::new, |says| {
                format!("\n  runners  {} ({} active)", says.runners, says.active)
            });
            format!(
                "running (pid {pid}) at {at}\n  version  {version}\n  ingress  {untrusted}{runners}"
            )
        }
    };
    let says = state.as_ref().and_then(|(_, says)| says.as_ref());
    let json = json!({
        "running": state.is_some(),
        "pid": state.as_ref().map(|(pid, _)| pid),
        "socket": socket.to_string_lossy(),
        "ingress": ingress.to_string_lossy(),
        "version": says.map(|says| &says.version),
        "runners": says.map(|says| says.runners),
        "active": says.map(|says| says.active),
    });
    Ok(Told {
        text,
        json,
        status: if state.is_some() { 0 } else { 3 },
    })
}

/// `hmz-daemon stop`: has the daemon of this machine end, and waits until it takes no more
/// connections. One started in its place meanwhile is another.
pub fn stop() -> Result<Told, Refused> {
    let places = own_places()?;
    let pid = waits(async {
        let found = timeout(ANSWERING, found(&places))
            .await
            .map_err(is_slow)??;
        let Some((who, _)) = found else {
            return Err(Refused::failed("no daemon runs"));
        };
        match kill(Pid::from_raw(who.pid), Signal::SIGTERM) {
            Ok(()) | Err(nix::errno::Errno::ESRCH) => {}
            Err(why) => return Err(Refused::failed(format!("pid {}: {why}", who.pid))),
        }
        let until = Instant::now() + STOPPING;
        while server::recorded(&places).is_none_or(|now| now == who) {
            if server::connects(&places)
                .await
                .is_err_and(|why| is_gone(&why))
            {
                break;
            }
            if Instant::now() > until {
                let within = STOPPING.as_secs();
                let message = format!(
                    "the daemon (pid {}) did not stop within {within} seconds",
                    who.pid
                );
                return Err(Refused::new(3, 504, message));
            }
            tokio::time::sleep(LOOKED).await;
        }
        Ok(who.pid)
    })?;
    Ok(Told {
        text: format!("stopped hmz-daemon (pid {pid})"),
        json: json!({"stopped": true, "pid": pid}),
        status: 0,
    })
}
