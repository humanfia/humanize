//! The controller itself: started where none runs, and connected to.

use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde_json::{Value, json};
use tokio::io::AsyncWriteExt;
use tokio::net::UnixStream;
use tokio::process::Command;
use tokio::time::Instant;

use super::{failure, program};
use crate::hosts::running;
use crate::lifecycle::{adds, apart, logs};
use crate::places::{Places, ensure_own_dir};
use crate::seam::Failure;
use crate::server::{Whose, whose};
use crate::store::settings::read_settings_json;

/// How long one is given to listen, and to take a connection.
pub(super) const PATIENCE: Duration = Duration::from_secs(10);
/// How long to wait before looking again.
pub(super) const AGAIN: Duration = Duration::from_millis(100);

/// Connects to the controller, having started one where none runs. One about to end for want of
/// anything to do holds its record for a moment more, and is waited out.
pub(super) async fn reached(places: &Places) -> Result<UnixStream, Failure> {
    let (at, until) = (places.coganchor_sock(), Instant::now() + PATIENCE);
    loop {
        ensured(places).await?;
        let connects = async {
            let way = crate::places::reached(&at)?;
            UnixStream::connect(&way.at).await
        };
        match connects.await {
            Ok(stream) => return ours(stream, &at),
            Err(_) if Instant::now() < until => tokio::time::sleep(AGAIN).await,
            Err(why) => {
                let why = format!("{} cannot be connected to: {why}", at.display());
                return Err(failure::unreachable(why));
            }
        }
    }
}

/// What listens there, where the system says it is this user's. Nothing is written to another's.
fn ours(stream: UnixStream, at: &Path) -> Result<UnixStream, Failure> {
    let why = match whose(&stream) {
        Whose::Ours => return Ok(stream),
        Whose::Gone => "ended as it was connected to",
        Whose::Others => "is another user's",
    };
    Err(failure::unreachable(format!("{} {why}.", at.display())))
}

/// What the controller running says of itself, which it holds the lock of.
fn record(places: &Places) -> PathBuf {
    places.machine.join("coganchor.json")
}

async fn ensured(places: &Places) -> Result<(), Failure> {
    if running(&record(places)) {
        return Ok(());
    }
    let places = places.clone();
    super::carried(async move { starts(&places).await }).await
}

/// Starts one, and answers once it listens, or another holds the record already.
async fn starts(places: &Places) -> Result<(), Failure> {
    let failed = |why: String| failure::unreachable(why);
    let settings = read_settings_json(&places.settings_toml()).unwrap_or_else(|why| {
        logs(format_args!(
            "the coganchor controller is started with no settings: {why}"
        ));
        json!({})
    });
    let asked = settings.clone();
    let found = tokio::task::spawn_blocking(move || program::find(&asked)).await;
    let program = found.map_err(|why| failed(why.to_string()))?;
    let program = program.map_err(failed)?;

    ensure_own_dir(&places.machine).map_err(|why| failed(why.to_string()))?;
    let log = places.machine.join("daemon.log");
    let mut opening = fs::OpenOptions::new();
    let opened = opening.create(true).append(true).mode(0o600).open(&log);
    let opened = opened.map_err(|why| failed(format!("{}: {why}", log.display())))?;
    let already = opened.metadata().map_or(0, |one| one.len());

    let mut command = Command::new(&program);
    if settings["ssh_reuse"] == false {
        command.arg("--no-ssh-reuse");
    }
    command
        .args(["controller", "--socket"])
        .arg(places.coganchor_sock())
        .arg("--record")
        .arg(record(places))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(opened)
        .process_group(0)
        .kill_on_drop(true);
    apart(command.as_std_mut());
    let mut child = command
        .spawn()
        .map_err(|why| failed(format!("{}: {why}", program.display())))?;
    let servers = settings.get("ice_servers").filter(|said| said.is_array());
    let told = json!({ "ice_servers": servers.unwrap_or(&json!([])) });
    if let Some(mut to) = child.stdin.take() {
        // One that ended already says why in the log.
        let _ = to.write_all(format!("{told}\n").as_bytes()).await;
    }
    // Listening, it runs on in a session of its own, and what was started here ends.
    let ended = tokio::time::timeout(PATIENCE, child.wait_with_output()).await;
    let ended =
        ended.map_err(|_| failed("coganchor controller did not come up in time".to_owned()))?;
    let how = match ended {
        Ok(said) if said.stdout.starts_with(b"listening") => return Ok(()),
        Ok(said) => said.status.to_string(),
        Err(why) => why.to_string(),
    };
    // The log is shared: its last line may be another's, or half written.
    if running(&record(places)) {
        return Ok(());
    }
    match last(&log, already) {
        Some(why) if why.contains(" is held by pid ") => Ok(()),
        Some(why) => Err(failed(why)),
        None => {
            let why = "coganchor controller ended before it came up";
            let program = program.display();
            let said = format!("hmz-daemon: {why} and said nothing: {program}: {how}\n");
            adds(&log, said.as_bytes());
            Err(failed(format!("{why}; daemon.log says why")))
        }
    }
}

/// The last line written to a log since it was this long.
fn last(log: &Path, since: u64) -> Option<String> {
    let mut log = fs::File::open(log).ok()?;
    log.seek(SeekFrom::Start(since)).ok()?;
    let mut said = Vec::new();
    log.read_to_end(&mut said).ok()?;
    let said = String::from_utf8_lossy(&said);
    let line = said.trim().lines().last()?;
    let line = ["hmz: ", "coganchor: "]
        .iter()
        .find_map(|one| line.strip_prefix(one))
        .unwrap_or(line);
    (!line.is_empty()).then(|| line.to_owned())
}

/// What a controller of another Humanize is refused with, saying what to do about it. Its
/// process is named only where its record is of the protocol it spoke: never another's.
pub(super) fn another(places: &Places, refused: &Value) -> String {
    let theirs = refused.get("protocol").and_then(Value::as_str);
    let said = fs::read(record(places)).ok();
    let record: Value = said
        .and_then(|said| serde_json::from_slice(&said).ok())
        .unwrap_or_default();
    let pid = record["pid"].as_i64().filter(|pid| *pid > 0);
    let pid = pid.filter(|_| theirs.is_some() && record["protocol"].as_str() == theirs);
    let who = pid.map(|pid| format!(" (pid {pid})")).unwrap_or_default();
    let speaks = match theirs {
        Some(theirs) => format!("protocol {theirs}"),
        None => "another protocol".to_owned(),
    };
    let then = match pid {
        Some(pid) => {
            format!("Let that Humanize's runs end, then stop it with `kill {pid}` and try again.")
        }
        None => "Try again once that Humanize's runs have ended and its controller has stopped."
            .to_owned(),
    };
    format!(
        "This machine's coganchor controller{who} speaks {speaks}, which this Humanize, speaking \
         {}, cannot use: another Humanize started it. {then}",
        super::PROTOCOL
    )
}
