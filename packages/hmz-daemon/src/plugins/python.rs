//! The Python interpreter flows and drivers run on (REQ-DAEMON-018).

use std::env;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::session::lock;

/// The variable that names one, alone.
pub const NAMED: &str = "HMZ_PYTHON";
/// How long one is given to say whether it has both packages.
const ANSWERING: Duration = Duration::from_secs(20);

/// Prints where Humanize's own drivers are, where both packages are installed.
const ASKS: &str = r#"
import importlib.util as u, json, sys
def at(name):
    try:
        one = u.find_spec(name)
    except ImportError:
        return None
    return list(one.submodule_search_locations or [])[:1] if one else None
said = [at(one) for one in ("hmz.flows", "hmz.drivers", "hmz.harnessdrivers", "hmz.envdrivers")]
json.dump([one[0] if one else None for one in said], sys.stdout)
"#;

/// An interpreter that has both `hmz-flowrt` and `hmz-drivers`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Python {
    pub program: PathBuf,
    /// The directories of the packages `hmz.harnessdrivers` and `hmz.envdrivers`.
    pub harnessdrivers: PathBuf,
    pub envdrivers: PathBuf,
}

/// The one found, which stays the one for as long as this process runs.
static FOUND: Mutex<Option<Python>> = Mutex::new(None);

/// The interpreter to run Python on, or why there is none, naming those tried.
pub fn find() -> Result<Python, String> {
    // Held while one is looked for: whoever asks meanwhile is answered with it.
    let mut found = lock(&FOUND);
    if let Some(found) = &*found {
        return Ok(found.clone());
    }
    let mut tried = Vec::new();
    for program in candidates() {
        match asked(&program) {
            Ok(python) => {
                *found = Some(python.clone());
                return Ok(python);
            }
            Err(why) => tried.push(format!("{} ({why})", program.display())),
        }
    }
    Err(if tried.is_empty() {
        "There is no Python with hmz-flowrt and hmz-drivers: no python3 is beside hmz-daemon, \
         and no hmz is on PATH."
            .to_owned()
    } else {
        let tried = tried.join(", ");
        format!("There is no Python with hmz-flowrt and hmz-drivers; tried {tried}.")
    })
}

fn candidates() -> Vec<PathBuf> {
    if let Some(named) = env::var_os(NAMED).filter(|one| !one.is_empty()) {
        return vec![named.into()];
    }
    let mut all = Vec::new();
    let own = env::current_exe().ok();
    all.extend(own.as_deref().and_then(beside));
    let path = env::var_os("PATH").unwrap_or_default();
    let mut on_path = env::split_paths(&path).filter(|one| one.is_absolute());
    let hmz = on_path.find_map(|one| {
        let hmz = one.join("hmz");
        nix::unistd::access(&hmz, nix::unistd::AccessFlags::X_OK).ok()?;
        hmz.is_file().then(|| hmz.canonicalize().ok()).flatten()
    });
    all.extend(hmz.as_deref().and_then(beside));
    all.dedup();
    all
}

fn beside(program: &Path) -> Option<PathBuf> {
    // Not followed itself: in a virtual environment it is a link, which says which one it is.
    let python = program.parent()?.join("python3");
    python.is_file().then_some(python)
}

fn asked(program: &Path) -> Result<Python, String> {
    if !program.is_absolute() {
        return Err("not an absolute path".to_owned());
    }
    let mut child = Command::new(program)
        .args(["-Pc", ASKS])
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|why| why.to_string())?;
    let until = Instant::now() + ANSWERING;
    while matches!(child.try_wait(), Ok(None)) {
        if Instant::now() > until {
            let _ = child.kill();
            let _ = child.wait();
            return Err("it did not answer".to_owned());
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    let said = child.wait_with_output().map_err(|why| why.to_string())?;
    let said: Vec<Value> = serde_json::from_slice(&said.stdout)
        .map_err(|_| format!("it ended with {} and said nothing", said.status))?;
    let at = |which: usize, package: &str| {
        let at = said.get(which).and_then(Value::as_str).map(PathBuf::from);
        at.ok_or_else(|| format!("it has no {package}"))
    };
    at(0, "hmz-flowrt")?;
    at(1, "hmz-drivers")?;
    Ok(Python {
        program: program.to_owned(),
        harnessdrivers: at(2, "hmz-drivers")?,
        envdrivers: at(3, "hmz-drivers")?,
    })
}
