//! The Python that the user names for the workers of flows, apart from that of the drivers: one that
//! has `hmz-flowrt` is used as it is, and on one that has not an environment is made.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use serde_json::Value;

use super::python::{NAMED, named};

/// How long one is given to say whether it has the package.
const ANSWERING: Duration = Duration::from_secs(20);

/// Prints where the package is, where packages are looked for, and which Python it is. Of the last it says all or nothing: those directories of its
/// own that it would look in were they there are among them, and one that is no text is told nobody.
const ASKS: &str = r#"
import importlib.util as u, json, platform, site, sys
def at(name):
    try:
        one = u.find_spec(name)
    except ImportError:
        return None
    return next(iter(one.submodule_search_locations or []), None) if one else None
said = {"hmz.flows": at("hmz.flows"), "version": platform.python_version()}
try:
    own = site.getsitepackages() + [site.getusersitepackages()] * bool(site.ENABLE_USER_SITE)
    said["path"] = [one.encode().decode() for one in sys.path + own]
except (AttributeError, UnicodeError):
    pass
json.dump(said, sys.stdout)
"#;

/// A Python that has `hmz-flowrt`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FlowPython {
    pub program: PathBuf,
    /// The directory of the package `hmz.flows`, and those it looks for packages in, whether or not
    /// they are there: none where it did not say.
    pub flows: PathBuf,
    pub path: Vec<PathBuf>,
}

/// A Python that has it not, on which an environment that does is made.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Base {
    pub program: PathBuf,
    /// Its version, as `3.13`.
    pub version: String,
}

/// What the one the user names is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Named {
    Has(FlowPython),
    Lacks(Base),
}

/// The one the user names, once it was found to have the package, which it stays for as long as this
/// process runs.
static HAS: OnceLock<FlowPython> = OnceLock::new();

/// The one the user names for flows, or None where they name none: refused where it runs no Python.
/// It is started to ask, until it is found to have the package.
pub fn asked_named() -> Result<Option<Named>, String> {
    let Some(program) = named() else {
        return Ok(None);
    };
    if let Some(python) = HAS.get() {
        return Ok(Some(Named::Has(python.clone())));
    }
    let said = says(&program).map_err(|why| {
        format!(
            "{NAMED} names {}, which is no Python: {why}",
            program.display()
        )
    })?;
    if let Some(python) = said.python(&program) {
        return Ok(Some(Named::Has(HAS.get_or_init(|| python).clone())));
    }
    let version = said.version()?;
    let version = version.split('.').take(2).collect::<Vec<_>>().join(".");
    Ok(Some(Named::Lacks(Base { program, version })))
}

/// What an interpreter answered [`ASKS`].
struct Said(Value);

impl Said {
    /// It, where it has the package.
    fn python(&self, program: &Path) -> Option<FlowPython> {
        let flows = self.0["hmz.flows"].as_str().map(PathBuf::from)?;
        let path = self.0["path"].as_array().into_iter().flatten();
        Some(FlowPython {
            program: program.to_owned(),
            flows,
            path: path.filter_map(Value::as_str).map(PathBuf::from).collect(),
        })
    }

    fn version(&self) -> Result<String, String> {
        let said = self.0["version"].as_str().map(str::to_owned);
        said.ok_or_else(|| "it did not say its version".to_owned())
    }
}

/// Starts an interpreter to ask whether it has the package, and which it is.
fn says(program: &Path) -> Result<Said, String> {
    if !program.is_absolute() {
        return Err("not an absolute path".to_owned());
    }
    let mut child = Command::new(program)
        .args(["-BPc", ASKS])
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
    let answer = serde_json::from_slice(&said.stdout)
        .map_err(|_| format!("it ended with {} and said nothing", said.status))?;
    Ok(Said(answer))
}
