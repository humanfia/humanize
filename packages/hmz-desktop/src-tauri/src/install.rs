//! On Windows, the programs of the app's release in WSL: put there as the app starts, before the
//! page is shown, so that the splash can say how that goes, and why it cannot be.

use std::io::Read;
use std::process::Stdio;
use std::time::Duration;

use serde::{Deserialize, Serialize};

use crate::child;
use crate::pipes::place::Place;
use crate::pipes::stdio::Kids;
use crate::programs::{self, Carrier, Machine, Release};
use crate::shell_env::Env;

/// What an install that failed says first where there is no WSL to install in: the splash shows
/// it as such.
const NO_WSL: &str = "WSL missing";

/// How long WSL may take to start, its virtual machine with it.
const WAKING: Duration = Duration::from_secs(60);

/// An install that did not happen: what was said, and whether what is there already can be used
/// instead.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Failed {
    pub said: String,
    pub keep: bool,
}

/// Sees to it that WSL has the programs of the app's release, or, where the app is of none, any
/// that reach a daemon, telling how that goes. False where there are none, and nothing to put
/// there.
pub fn ready(version: &str, env: &Env, tell: &dyn Fn(&str)) -> Result<bool, Failed> {
    let failed = |said| Failed { said, keep: false };
    wsl().map_err(|why| failed(format!("{NO_WSL}: {why}")))?;
    if crate::config::hmz().is_some() {
        return Ok(true);
    }
    let machine = Machine {
        kids: &Kids::new(),
        place: &Place::Wsl(None),
        name: "WSL",
    };
    let found = machine.probe(version).map_err(failed)?;
    if found.carrier == Carrier::Own {
        return Ok(true);
    }
    let Some(release) = Release::of(version) else {
        return Ok(found.carrier != Carrier::None);
    };
    log::info!("putting the programs of hmz {version} in WSL");
    let fetches = |url: &str, until, told: &dyn Fn(usize)| programs::fetched(env, url, until, told);
    machine
        .provision(&release, &found, &fetches, tell)
        .map(|()| true)
        .map_err(|said| {
            log::warn!("the programs of hmz {version} are not in WSL: {said}");
            Failed {
                said,
                keep: found.carrier != Carrier::None,
            }
        })
}

/// Whether there is a WSL to install in: `wsl.exe`, and a distribution it starts.
fn wsl() -> Result<(), String> {
    let mut command = crate::wsl::command("true", None);
    // What `wsl.exe` says of itself in UTF-8, not UTF-16.
    command
        .env("WSL_UTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let child =
        child::spawn(&mut command).map_err(|why| format!("wsl.exe could not be run: {why}"))?;
    let reading = |out: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut said = String::new();
            if let Some(mut out) = out {
                let _ = out.read_to_string(&mut said);
            }
            said
        })
    };
    let out = reading(child.take_stdout().map(|out| Box::new(out) as _));
    let err = reading(child.take_stderr().map(|err| Box::new(err) as _));
    let status = child.wait_timeout(WAKING);
    if !matches!(status, Ok(Some(_))) {
        let _ = child.kill();
        let _ = child.wait();
    }
    let said = [out, err]
        .map(|said| said.join().unwrap_or_default())
        .concat();
    match status {
        Ok(Some(status)) if status.success() => Ok(()),
        _ if !said.trim().is_empty() => Err(said.trim().to_owned()),
        Ok(Some(status)) => Err(format!("wsl.exe exited: {status}")),
        Ok(None) => Err(format!("WSL did not start in {} s", WAKING.as_secs())),
        Err(why) => Err(format!("wsl.exe could not be waited for: {why}")),
    }
}
